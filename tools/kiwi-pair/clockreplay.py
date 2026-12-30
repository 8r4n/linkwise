"""Offline, observation-only clock alignment. No transmitter or clock truth."""
from pathlib import Path
import argparse,json
import numpy as np
from scipy.io import wavfile
from clockrx import ClockModem,decode
from clocks import estimate,correct,N
from bench import FREQ,G,FS,TAU,phase,to_audio

def apply(hf,lf):
    xs,estimates=[],[]
    if len(hf)!=2 or len(lf)!=2:
        raise ValueError('requires two HF and two LF clips')
    for x,v in zip(hf,lf):
        if x.shape!=(N,) or not np.iscomplexobj(x) or not np.isfinite(x).all():
            raise ValueError('invalid HF snippet')
        if not np.iscomplexobj(v):
            raise ValueError('complex LF reference required')
        params,r=estimate(v)
        estimates.append(dict(clock=params,residual_rad=r))
        xs.append(correct(x,**params).astype(np.complex64))
    return xs,estimates

def combine(x,result):
    """Assemble full noisy guards for unmodified CLI cross-check."""
    buf=[]
    t=(np.arange(N)-G)/FS
    for z,fit in zip(x,result['fits']):
        y=np.fft.ifft(np.fft.fft(z)*phase(TAU*(fit['start']-G)*FREQ))
        buf.append(y*phase(-fit['phi']-TAU*(fit['hz']*t+.5*fit.get('slope',0)*t*t)))
    w=result['weight_a']
    return w*buf[0]+(1-w)*buf[1]

def replay(modem,hf,lf):
    blind=decode(modem,hf,'chirp')
    xs,params=apply(hf,lf)
    aid=decode(modem,xs,'fixed')
    unique=sorted({v for arm in (blind,aid) for v in arm['outputs'].values() if v})
    report=dict(chirp=blind,wwvb=aid,estimates=params,
                decision='quarantine' if len(unique)>1 else 'candidate' if unique else 'no_decode',
                candidate=unique[0] if len(unique)==1 else None)
    return report,dict(raw_a=hf[0],raw_b=hf[1],unaided=combine(hf,blind),assisted=combine(xs,aid))

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('library')
    p.add_argument('npz')
    p.add_argument('--save',type=Path)
    a=p.parse_args()
    with np.load(a.npz,allow_pickle=False) as f:
        result,signals=replay(ClockModem(a.library),[f['a'],f['b']],[f['lf_a'],f['lf_b']])
    if a.save:
        a.save.mkdir(exist_ok=False)
        for key,z in signals.items():
            wavfile.write(str(a.save/(key+'.wav')),48000,to_audio(z))
        (a.save/'result.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(result,indent=2))
