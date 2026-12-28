#!/usr/bin/env python3
"""Offline simulation. Generate a native BW500 L2 burst once per event.
Reuse each event and noise draw down the SNR sweep to allow paired inference.
"""
import argparse
import hashlib
import json
import multiprocessing as mp
from pathlib import Path
import time
import numpy as np
import scipy
from scipy.signal import firwin
from pair import (FS,SYMBOL,LEAD,LEN,TAU,UPSAMPLE,phase,align,to_audio,
                  data_audio,receive,Modem)

N=32768
G=(N-LEN)//2
FREQ=np.fft.fftfreq(N)
TIMES=np.arange(N)/FS
FIR=firwin(513,[300,3300],fs=48000,pass_zero=False)
PASS=np.zeros(N)
PASS[:3*N//4]=abs(np.fft.rfft(FIR,N*UPSAMPLE)[:3*N//4])
PASS=np.roll(PASS,-N//4)
def filtered(x):
    return np.fft.ifft(np.fft.fft(x)*PASS)

def baseband(real):
    # Positive-frequency analytic sideband below 4.5 kHz, translated to 1.5 kHz center.
    spec=np.zeros(N,complex)
    spec[1:3*N//4]=np.fft.rfft(np.pad(real,(G*UPSAMPLE,G*UPSAMPLE)))[1:3*N//4]*(2/UPSAMPLE)
    return np.fft.ifft(np.roll(spec,-N//4))

def rms(x,fit):
    i=round(fit['start'])
    return np.mean(abs(filtered(x)[i+LEAD*SYMBOL:i+LEN])**2)**.5

def scenario(modem,seed,idx,kind):
    rng=np.random.default_rng([seed,idx])
    body=rng.bytes(22)+b'\x80'
    raw=modem.encode(body)
    source=baseband(raw)
    s=np.fft.fft(source)
    jitter=rng.uniform(-1200,1200)
    branches=[]
    for site in range(2):
        d=jitter+site*rng.uniform(-48,48)
        f=dict(start=G+d,hz=rng.uniform(-1.5,1.5),phi=rng.uniform(-np.pi,np.pi))
        sig=np.fft.ifft(s*phase(-TAU*FREQ*d))*phase(f['phi']+TAU*f['hz']*(TIMES-f['start']/FS))
        noise=filtered(rng.standard_normal(N)+1j*rng.standard_normal(N))
        noise*=rms(sig,f)/rms(noise,f)
        if kind=='drift':
            # Quadratic phase, independent signed rate changes after the start.
            slope=rng.choice([-1.,1.])*.12
            sig*=phase(np.pi*slope*(TIMES-f['start']/FS)**2)
            f['slope']=slope
        if kind=='unequal' and site:
            sig*=10**(-10/20)
        if kind=='negative':
            sig*=0
        if kind=='erased':
            # Keep only lead and pilot symbols in this control, no unknown DATA.
            p=np.zeros_like(source)
            for k in modem.symbols:
                start=G+k*SYMBOL
                p[start:start+SYMBOL]=source[start:start+SYMBOL]
            sig=np.fft.ifft(np.fft.fft(p)*phase(-TAU*FREQ*d))*phase(f['phi']+TAU*f['hz']*(TIMES-f['start']/FS))
        branches.append((sig,noise,f))
    if kind=='duplicate':
        branches[1]=branches[0]
    return body,raw,branches

def observed(branches,db):
    # One fixed headroom factor for all receivers, no clipping or AGC.
    return [((s+n*10**(-db/20))/32).astype(np.complex64) for s,n,_ in branches]

def oracle(x,info):
    if 'slope' in info:
        x=x*phase(-np.pi*info['slope']*(TIMES-info['start']/FS)**2)
    return align(x,info)

def run(job):
    path,seed,idx,kind,grid=job
    m=Modem(path)
    body,raw,branches=scenario(m,seed,idx,kind)
    gold=body.hex()
    truth=[f for _,_,f in branches]
    if m.decode(raw[4096:])!=gold:
        raise RuntimeError('clean native round trip failed')
    rows=[]
    for db in grid:
        x=observed(branches,db)
        result=receive(m,*x)
        out=result['outputs']
        if kind not in ('negative','erased'):
            wa=1 if kind!='unequal' else 10**(-10/20)
            ideal=(oracle(x[0],truth[0])+wa*oracle(x[1],truth[1]))/(1+wa)
            out['oracle']=m.decode(data_audio(ideal))
        result.update(index=idx,kind=kind,db=db,truth=truth,
                      expected=gold if kind not in ('negative','erased') else None,
                      input_sha256=[hashlib.sha256(y.tobytes()).hexdigest() for y in x])
        rows.append(result)
    return rows

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('library')
    parser.add_argument('directory',type=Path)
    parser.add_argument('--count',type=int,required=True)
    parser.add_argument('--grid',type=float,nargs='+',required=True)
    parser.add_argument('--seed',type=int,required=True)
    parser.add_argument('--jobs',type=int,default=2)
    parser.add_argument('--kind',choices=['flat','duplicate','unequal','negative','erased','drift'],default='flat')
    a=parser.parse_args()
    if a.count<1 or a.grid!=sorted(set(a.grid)) or not np.all(np.isfinite(a.grid)):
        parser.error('need count>=1 and a strictly increasing finite grid')
    a.directory.mkdir(parents=True,exist_ok=False)
    hashfile=lambda p:hashlib.sha256(Path(p).read_bytes()).hexdigest()
    meta=dict(args={**vars(a),'directory':str(a.directory)},numpy=np.__version__,scipy=scipy.__version__,
              library_sha256=hashfile(a.library),source={f.name:hashfile(f) for f in Path(__file__).parent.glob('*.py')})
    (a.directory/'setup.json').write_text(json.dumps(meta,indent=2))
    t0=time.monotonic()
    jobs=[(a.library,a.seed,i,a.kind,a.grid) for i in range(a.count)]
    with mp.Pool(a.jobs) as pool,(a.directory/'events.jsonl').open('x') as fp:
        for idx,rows in enumerate(pool.imap(run,jobs)):
            for row in rows:
                fp.write(json.dumps(row,allow_nan=False)+'\n')
            fp.flush()
            if idx<3 or (idx+1)%10==0 or idx+1==a.count:
                print(idx+1,'events, seconds',round(time.monotonic()-t0,2),flush=True)
    (a.directory/'complete.json').write_text(json.dumps(dict(seconds=time.monotonic()-t0,sha256=hashfile(a.directory/'events.jsonl'))))

if __name__=='__main__':
    main()
