"""Acquisition of a BW500 burst with time-varying frequency error."""
import numpy as np
from scipy import fftpack as fft
from pair import Modem, FS, LEN, TAU, LEAD, SYMBOL, phase, align, data_audio

class ClockModem(Modem):
    """Search residual offset and optionally linear drift on BW500 pilots.
    No transmitted bytes, channel or clock truth are used here.
    """
    length=LEN
    symbol=SYMBOL
    def __init__(self,path):
        super().__init__(path)
        self.t=self.mid-LEN/(2*FS)
        self.rates=np.arange(-125,126)*.08
        self.slopes=np.arange(-1,2)*.10
        self.sweep=self.kernel(self.rates,self.slopes)
        self.constant=self.kernel(self.rates,np.zeros(1))

    def kernel(self,f,s):
        return phase(-TAU*(self.t*f[:,None]+.5*self.t**2*s[:,None,None])).reshape(-1,len(self.t))

    def search(self,x,chirp):
        extra=len(x)-self.length
        if not 0<=extra<=2*FS or x.ndim!=1 or not np.iscomplexobj(x) or not np.isfinite(x).all():
            raise ValueError('expected one burst and up to 2 s guard')
        t=np.arange(self.symbol+extra)
        mix=phase(-TAU*self.offsets[:,None]*(t%self.symbol)/self.symbol)
        y=x[self.symbols[:,None]*self.symbol+t]*mix
        acc=np.empty((len(mix),len(t)+1),np.complex128)
        acc[:,0]=0
        np.cumsum(y,axis=1,out=acc[:,1:])
        proj=((acc[:,self.symbol:]-acc[:,:-self.symbol])*mix[:,:extra+1].conj()*1j/self.symbol).astype(np.complex64)
        bank=self.sweep if chirp else self.constant
        score=abs(bank@np.ascontiguousarray(proj[:,::8]))
        j,d=np.unravel_index(score.argmax(),score.shape)
        f=self.rates[j%len(self.rates)]
        slope=self.slopes[j//len(self.rates)] if chirp else 0.
        d*=8
        for width,df,ds,span in [(8,.01,.01,10),(2,.002,.002,7)]:
            delays=np.arange(max(0,d-width),min(extra,d+width)+1)
            freq=f+np.arange(-span,span+1)*df
            drift=slope+np.arange(-span,span+1)*ds if chirp else np.zeros(1)
            kernel=self.kernel(freq,drift)
            score=abs(kernel@np.ascontiguousarray(proj[:,delays]))
            j,k=np.unravel_index(score.argmax(),score.shape)
            f,slope,d=freq[j%len(freq)],drift[j//len(freq)],delays[k]
        frac=0.
        if 0<k<len(delays)-1:
            a,b,c=map(float,score[j,k-1:k+2])
            if 2*b>a+c:
                frac=.5*(c-a)/(2*b-a-c)
        z=proj[:,d]*kernel[j]*phase(TAU*frac*self.offsets/self.symbol)
        h=z.mean()
        mid=self.length/(2*FS)
        return dict(start=float(d+frac),hz=float(f-slope*mid),slope=float(slope),
                    phi=float(np.angle(h)+TAU*(-f*mid+.5*slope*mid**2)),amp=float(abs(h)),
                    coherence=float(abs(h)**2/max(float(np.mean(abs(z)**2)),1e-20)))

def rotate(x,fit,length=LEN):
    y=align(x,fit,length)
    if fit.get('slope',0):
        y*=phase(-np.pi*fit['slope']*(np.arange(length)/FS)**2)
    return y

def audio(z):
    """Equivalent to pair.data_audio, with single-precision FFTs."""
    n=len(z)
    spec=np.roll(fft.fft(z),n//4)
    spec[0]=0
    # FFTPACK stores DC then interleaved real/imaginary positive bins.
    packed=np.zeros(8*n,np.float32)
    packed[1:3*n//2-1]=(4*spec[1:3*n//4]).astype(np.complex64).view(np.float32)
    return fft.irfft(packed,overwrite_x=True)[LEAD*SYMBOL*8:]

def decode(modem,x,mode):
    if mode not in ('wide','chirp','fixed') or len(x)!=2:
        raise ValueError('two sites and a supported acquisition mode required')
    fits=[modem.acquire(v) if mode=='fixed' else modem.search(v,mode=='chirp') for v in x]
    a,b=[audio(rotate(v,f,modem.length)) for v,f in zip(x,fits)]
    ca,cb=[f['amp'] for f in fits]
    w=ca/(ca+cb) if ca+cb else .5
    outputs=dict(a=modem.decode(a),b=modem.decode(b),m=modem.decode(w*a+(1-w)*b))
    unique=sorted({v for v in outputs.values() if v})
    return dict(fits=fits,weight_a=w,outputs=outputs,
                decision='quarantine' if len(unique)>1 else 'candidate' if unique else 'no_decode',
                candidate=unique[0] if len(unique)==1 else None)
