"""Resolve BW500 reference-tone ambiguity before voltage combining."""
import numpy as np
from pair import FS,LEN,SYMBOL,TAU,phase
from clockrx import rotate,audio

# Mean reference interval (104/11 symbols) in BW500 level 2.
ALIAS=FS/SYMBOL*11/104
T=np.arange(LEN)/FS
BAND=np.abs(np.fft.fftfreq(32768,1/FS))<=310.
def alternatives(m,x,fit):
    y=rotate(x,fit,m.length)
    mid=m.length/(2*FS)
    times=T if m.length==LEN else np.arange(m.length)/FS
    # Keep the individual pilot fit and test both adjacent ambiguity lobes.
    # Refit frequency and drift at fixed delay for those neighbors.
    ref=(1j*y.reshape(-1,m.symbol)[m.symbols]*
         phase(-TAU*m.offsets[:,None]*np.arange(m.symbol)/m.symbol))
    freqs=np.arange(-10,11)*.006
    slopes=np.arange(-10,11)*.004
    kernel=m.kernel(freqs,slopes)
    mid_hz=fit['hz']+mid*fit['slope']
    result=[(0,fit,y)]
    for k in [-1,1]:
        shift=k*getattr(m,'alias_hz',ALIAS)
        if abs(mid_hz+shift)>getattr(m,'max_hz',m.rates[-1])+.2:
            continue
        v=np.mean(ref*phase(-TAU*shift*times.reshape(-1,m.symbol)[m.symbols]),axis=1)
        scores=kernel@v
        j=abs(scores).argmax()
        df=freqs[j%len(freqs)]
        dr=slopes[j//len(freqs)]
        start_hz=shift+df-mid*dr
        start_phase=np.angle(scores[j])+TAU*(-df*mid+.5*dr*mid**2)
        candidate=dict(start=fit['start'],hz=float(fit['hz']+start_hz),
                       phi=float(fit['phi']+start_phase),slope=float(fit['slope']+dr),
                       amp=float(abs(scores[j])/len(v)))
        z=y*phase(-start_phase-TAU*(start_hz*times+.5*dr*times*times))
        result.append((k,candidate,z))
    return result

def joint(m,x,fits):
    """Use observed voltage agreement to select the relative frequency.
    No CRC, decoded symbols, LF reference or source parameters enter scoring.
    """
    a,b=[alternatives(m,z,f) for z,f in zip(x,fits)]
    def spectra(options):
        s=np.array([np.fft.fft(z,32768)[BAND] for _,_,z in options])
        return s/np.linalg.norm(s,axis=1)[:,None]
    # Real cross-ambiguity at the fitted lag for each pair of phase laws.
    scores=(spectra(a)@spectra(b).conj().T).real
    # A common frequency translation cannot resolve a relative error.
    allowed=np.array([[ka!=kb or ka==0 for kb,_,_ in b] for ka,_,_ in a])
    i,j=np.unravel_index(np.where(allowed,scores,-np.inf).argmax(),scores.shape)
    ka,fa,y=a[i]
    kb,fb,z=b[j]
    den=fa['amp']+fb['amp']
    w=fa['amp']/den if den else .5
    info=dict(fits=[fa,fb],weight_a=w,lobes=[ka,kb],original=float(scores[0,0]),peak=float(scores[i,j]))
    return info,w*y+(1-w)*z

def evaluate(m,x,blind):
    log,wave=joint(m,x,blind['fits'])
    outputs=dict(blind['outputs'])
    outputs['m']=m.decode(audio(wave))
    unique=sorted({v for v in outputs.values() if v})
    log.update(outputs=outputs,decision='quarantine' if len(unique)>1 else 'candidate' if unique else 'no_decode')
    return log
