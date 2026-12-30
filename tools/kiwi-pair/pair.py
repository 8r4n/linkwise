"""Two one-burst complex recordings -> site, coherent and soft L2 results.

All rates are in samples/s or Hz. A complex sinusoid exp(+2j*pi*f*t) is
above the 1500 Hz center. The estimator sees only the samples and the
native four lead tones + 24 known references, never the expected bytes.
"""
import ctypes as ct
from pathlib import Path
import numpy as np

FS, UPSAMPLE, CENTER = 6000, 8, 1500
SYMBOL, LEAD, DATA = 128, 4, 228
LEN = (LEAD+DATA)*SYMBOL
NS = DATA*SYMBOL*UPSAMPLE
TAU = 2*np.pi
RAD = TAU/FS
TIME = np.arange(LEN)/FS
TONE = np.arange(SYMBOL)

def phase(x):
    return np.exp(1j*x).astype(np.complex64)

def vec(t,n):
    return np.ctypeslib.ndpointer(dtype=t,ndim=1,shape=(n,),flags=('C_CONTIGUOUS','ALIGNED'))

class Modem:
    """Shape-checked FFI to the repo's level-2 synthesize and decode_aligned."""
    def __init__(self,path):
        self.dll = ct.CDLL(str(Path(path).resolve()))
        wire,frame=vec(np.uint8,23),vec(np.float32,NS)
        for name,result,args in [
            ('render',None,[wire,vec(np.float32,LEN*UPSAMPLE)]),
            ('references',None,[vec(np.int32,LEAD+DATA)]),
            ('recover',ct.c_int,[frame,wire]),
            ('combine_bits',ct.c_int,[frame,frame,ct.c_double,wire])]:
            f=getattr(self.dll,name)
            f.restype,f.argtypes=result,args
        bins=np.empty(LEAD+DATA,np.int32)
        self.dll.references(bins)
        self.symbols=np.flatnonzero(bins>=0)
        self.offsets=bins[self.symbols]-32
        if len(self.symbols)!=28:
            raise ValueError("Unexpected L2 geometry")
        self.mid=(self.symbols+.5)*SYMBOL/FS
        self.coarse=np.arange(-40,41)/20
        self.bank=phase(-TAU*self.coarse[:,None]*self.mid)
    def encode(self,body):
        x=np.empty(LEN*UPSAMPLE,np.float32)
        self.dll.render(np.frombuffer(body,dtype=np.uint8),x)
        return x
    def decode(self,x):
        raw=np.empty(23,np.uint8)
        if self.dll.recover(x,raw):
            return raw.tobytes().hex()
    def soft(self,a,b,w=.5):
        raw=np.empty(23,np.uint8)
        if self.dll.combine_bits(a,b,w,raw):
            return raw.tobytes().hex()
    def acquire(self,x):
        if x.ndim!=1 or not np.iscomplexobj(x) or not np.isfinite(x).all():
            raise ValueError('expected finite complex baseband')
        extra=len(x)-LEN
        if not 0<=extra<=FS*2:
            raise ValueError('provide a complete event with 0 to 2 seconds total guard')
        # Sliding tone projections for the entire unknown start interval.
        t=np.arange(SYMBOL+extra)
        mixer=phase(-TAU*self.offsets[:,None]*TONE/SYMBOL)
        mix=mixer[:,t%SYMBOL]
        v=x[self.symbols[:,None]*SYMBOL+t]*mix
        acc=np.empty((len(mix),len(t)+1),np.complex128)
        acc[:,0]=0
        np.cumsum(v,axis=1,dtype=np.complex128,out=acc[:,1:])
        proj=((acc[:,SYMBOL:]-acc[:,:-SYMBOL])*mix[:,:extra+1].conj()*1j/SYMBOL).astype(np.complex64)
        coarse=abs(self.bank @ np.ascontiguousarray(proj[:,::4]))
        j,d=np.unravel_index(coarse.argmax(),coarse.shape)
        ds=np.arange(max(0,4*d-6),min(extra,4*d+6)+1)
        rates=self.coarse[j]+np.arange(-15,16)*.0025
        bank=phase(-TAU*rates[:,None]*self.mid)
        fine=bank@np.ascontiguousarray(proj[:,ds])
        j,d=np.unravel_index(abs(fine).argmax(),fine.shape)
        # Quadratic refinement between adjacent delay samples.
        frac=0.
        if 0<d<len(ds)-1:
            l,c,r=map(float,abs(fine[j,d-1:d+2]))
            if 2*c>l+r:
                frac=.5*(r-l)/(2*c-l-r)
        z=proj[:,ds[d]]*bank[j]*phase(TAU*frac*self.offsets/SYMBOL)
        h=z.mean()
        coh=float(abs(h)**2/max(float(np.mean(abs(z)**2)),1e-20))
        return dict(start=float(ds[d]+frac),hz=float(rates[j]),phi=float(np.angle(h)),
                    amp=float(abs(h)),coherence=coh)

def align(x,fit,length=LEN):
    # Fractional baseband advance before derotation. Use all available guard.
    start=int(round(fit['start']))
    frac=fit['start']-start
    if abs(frac)>1e-9:
        x=np.fft.ifft(np.fft.fft(x)*phase(TAU*frac*np.fft.fftfreq(len(x))))
    return (x[start:start+length]*phase(-fit['phi']-TAU*fit['hz']*(TIME if length==LEN else np.arange(length)/FS))).astype(np.complex64)

def to_audio(z):
    """Complex 6 kHz centered at 1500 Hz -> real 48 kHz, positive sideband."""
    n=len(z)
    if n%4:
        raise ValueError('length must be a multiple of four')
    spec=np.roll(np.fft.fft(z),n//4)
    spec[0]=0
    return np.fft.irfft(spec[:3*n//4]*(UPSAMPLE/2),n=n*UPSAMPLE).astype(np.float32)

def data_audio(z):
    return to_audio(z)[LEAD*SYMBOL*UPSAMPLE:]

def receive(modem,a,b,keep=False):
    """Equal-noise sites. Weight voltages by fitted pilot amplitude.
    Retain both single decodes even when a combination fails or conflicts.
    """
    if a.shape!=b.shape:
        raise ValueError('equal-length recordings required')
    fits=[modem.acquire(x) for x in (a,b)]
    x,y=[align(v,f) for v,f in zip((a,b),fits)]
    ca,cb=[fit['amp'] for fit in fits]
    w=ca/(ca+cb) if ca+cb else .5
    joint=w*x+(1-w)*y
    aa,bb,mm=map(data_audio,(x,y,joint))
    outputs={'a':modem.decode(aa),'b':modem.decode(bb),
             'm':modem.decode(mm),'soft':modem.soft(aa,bb)}
    decisions=sorted({val for val in outputs.values() if val is not None})
    log=dict(fits=fits,weight_a=w,outputs=outputs,unique=decisions,
             conflict=len(decisions)>1)
    return (log,joint) if keep else log

if __name__=='__main__':
    import argparse,json
    from scipy.io import wavfile
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('library')
    p.add_argument('pair',help='npz containing complex arrays a and b, 6 ksample/s')
    p.add_argument('--wav',help='new output WAV for the fitted combination')
    args=p.parse_args()
    with np.load(args.pair,allow_pickle=False) as f:
        result,joint=receive(Modem(args.library),f['a'],f['b'],True)
    if args.wav:
        with open(args.wav,'xb') as out:
            wavfile.write(out,48000,to_audio(np.pad(joint,(1536,1536))))
    print(json.dumps(result,indent=2))
