"""Clock time maps and a synthetic, downconverted WWVB reference.

An error is parameterized by the epoch in samples, and a positive fast
clock in ppm and ppm/s. The receiver may only call estimate() on LF data.
"""
import numpy as np
from pair import FS, TAU
from bench import N, FREQ
RF = 7_100_000.
LF = 60_000.
FR = 200
SECONDS = 32
U = (np.arange(N)-N//2)/FS
V = np.arange(-SECONDS*FR//2,SECONDS*FR//2)/FR

def parameters(rng, scale=1.):
    return dict(epoch=int(rng.integers(-120,121)),ppm=rng.uniform(-1,1)*scale,
                drift=rng.uniform(-.020,.020)*scale)

def offset(t, ppm, drift):
    """True seconds relative to nominal local seconds, excluding epoch."""
    return -1e-6*t*(ppm+.5*drift*t)

def interp(z, samples):
    """Bandlimited Taylor interpolation about each nominal sample.

    Periodic extension only touches noisy guards. At 0.025 sample the
    worst pure-tone remainder at Nyquist is below 1.6e-6 in amplitude.
    """
    if np.max(abs(samples))>.025:
        raise ValueError('outside interpolation budget')
    y=z.astype(complex,copy=True)
    spec=np.fft.fft(z)
    weight=1.
    for j in range(1,4):
        spec*=1j*TAU*FREQ
        weight=weight*samples/j
        y+=weight*np.fft.ifft(spec)
    return y

def distort(z, epoch, ppm, drift, rf=RF):
    dt=offset(U,ppm,drift)
    # Any constant RF phase from epoch is absorbed into random site phase.
    return interp(np.roll(z,-epoch),dt*FS)*np.exp(1j*TAU*rf*dt)

def correct(z, epoch, ppm=0., drift=0., rf=RF):
    # Derotate before interpolating onto the nominal grid. Solve the
    # inverse time map twice to account for the changing frequency.
    dt=offset(U,ppm,drift)
    y=z*np.exp(-1j*TAU*rf*dt)
    delta=-offset(U-dt,ppm,drift)
    return np.roll(interp(y,delta*FS),epoch)

def codes(seed, i):
    rng=np.random.default_rng([seed,i,714])
    k=np.arange(-18,19)
    length=np.where((k%10==9)|(k==0),.8,rng.choice([.2,.5],len(k)))
    return length,rng.choice([-1.,1.],len(k))

def reference(clock, code, seed, i, site, wander_us=.05, cn0=40.):
    """LF simulation only. Independent LF noise, clock common with HF.

    Random symbols preserve the AM and BPSK transition structure. No UTC
    message or validity bits are assumed. Static nominal delay is removed.
    """
    rng=np.random.default_rng([seed,i,site,376])
    bias=rng.uniform(-.0002,.0002)
    path=bias+wander_us*1.e-6*np.sin(TAU*V/24+rng.uniform(-np.pi,np.pi))
    err=clock['epoch']/FS+offset(V,clock['ppm'],clock['drift'])-path
    t=V+err
    k=np.floor(t).astype(int)
    length,bpsk=code
    gain=np.where(t-k<length[k+18],10**(-17/20),1.)
    sign=bpsk[np.floor(t-.1).astype(int)+18]
    carrier=gain*sign*np.exp(1j*(rng.uniform(-np.pi,np.pi)+TAU*LF*err))
    sigma=(FR/(2*10**(cn0/10)))**.5
    return (carrier+sigma*(rng.standard_normal(len(V))+1j*rng.standard_normal(len(V)))).astype(np.complex64)

def estimate(lf):
    """Fold AM edges for a coarse epoch. Remove BPSK with squared per-second
    phasors, unwrap and fit a quadratic, ignoring the constant RF phase.
    The common timestamp is already known to within a fraction of a second.
    """
    if lf.shape!=V.shape or not np.isfinite(lf).all():
        raise ValueError('expected a finite 32 s complex LF recording at 200 sps')
    y=lf.reshape(SECONDS,FR)
    fold=np.mean(abs(y),axis=0)
    positions=np.arange(-10,11)
    strength=fold[(positions-1)%FR]-fold[positions%FR]
    epoch=int(round((.5-positions[np.argmax(strength)])*FS/FR))
    # The BPSK bit is constant from 100 ms to 1.1 s (±clock error).
    # Use the last 150 ms of guaranteed high amplitude in each second.
    phasor=y[:,int(.83*FR):int(.98*FR)].mean(axis=1)
    t=V.reshape(SECONDS,FR)[:,int(.83*FR):int(.98*FR)].mean(axis=1)
    theta=np.unwrap(np.angle(phasor**2))/2
    a,b,c=np.polyfit(t,theta,2)
    residual=np.std(theta-np.polyval([a,b,c],t))
    return dict(epoch=epoch,ppm=float(-b*1e6/(TAU*LF)),drift=float(-2*a*1e6/(TAU*LF))),float(residual)
