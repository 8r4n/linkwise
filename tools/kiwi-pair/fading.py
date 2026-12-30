"""Supplementary two-path stress test. No weights use the true taps.
The adaptive arm estimates a changing complex gain at each site from
nearby known tones. This is a two-sided smoother for offline use only.
"""
import argparse
import hashlib
import json
import multiprocessing as mp
from pathlib import Path
import sys
import numpy as np
from pair import SYMBOL,LEAD,DATA,TAU,FS,phase,align,Modem,receive,data_audio
from bench import N,scenario,observed
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'hf-live'))
import watterson

def track(modem,signals,fits):
    n=LEAD+DATA
    symbols=modem.symbols
    mixer=phase(-TAU*modem.offsets[:,None]*np.arange(SYMBOL)/SYMBOL)
    local=(np.arange(n)[:,None]-symbols)*SYMBOL/FS
    kernel=np.exp(-.5*(local/.16)**2)
    kernel/=kernel.sum(axis=1,keepdims=True)
    bursts=[]
    gains=[]
    for x,f in zip(signals,fits):
        v=align(x,f).reshape(n,SYMBOL)
        phasors=1j*np.mean(v[symbols]*mixer,axis=1)
        gains.append(kernel@phasors)
        bursts.append(v)
    # Unit noise gain. A common per-symbol phase has no payload information.
    w=np.conj(gains)/np.maximum(1e-12,np.linalg.norm(gains,axis=0))
    return np.sum(w[:,:,None]*np.asarray(bursts),axis=0).ravel()

def channel(x,seed,index,site):
    t=np.arange(N)*watterson.COEFFICIENT_RATE/FS
    key=('two-site',seed,index,site)
    taps=watterson.coefficients(0,int(t[-1])+2,seed=seed,path_key=key)
    a,b=[np.interp(t,np.arange(len(h)),h) for h in taps]
    # 1 ms delay. Carrier phase is absorbed in the circular complex tap.
    return x*a+np.pad(x[:-6],(6,0))*b

def task(job):
    path,seed,idx,grid=job
    m=Modem(path)
    body,_,branches=scenario(m,seed,idx,'flat')
    faded=[(channel(s,seed,idx,i),n,f) for i,(s,n,f) in enumerate(branches)]
    rows=[]
    for db in grid:
        signals=observed(faded,db)
        r=receive(m,*signals)
        r['outputs']['tracked']=m.decode(data_audio(track(m,signals,r['fits'])))
        y=sorted({v for v in r['outputs'].values() if v})
        r.update(unique=y,conflict=len(y)>1,index=idx,db=db,expected=body.hex(),
                 input_sha256=[hashlib.sha256(v.tobytes()).hexdigest() for v in signals])
        rows.append(r)
    return rows

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('library')
    p.add_argument('directory',type=Path)
    p.add_argument('--grid',nargs='+',type=float,default=[-15,-12,-9,-6])
    p.add_argument('--count',type=int,default=40)
    p.add_argument('--seed',type=int,default=6122707)
    p.add_argument('--jobs',type=int,default=2)
    args=p.parse_args()
    args.directory.mkdir(exist_ok=False)
    (args.directory/'setup.json').write_text(json.dumps(vars(args),default=str,indent=2))
    jobs=[(args.library,args.seed,i,args.grid) for i in range(args.count)]
    with mp.Pool(args.jobs) as pool,(args.directory/'events.jsonl').open('x') as fp:
        for i,rows in enumerate(pool.imap(task,jobs)):
            for r in rows:
                fp.write(json.dumps(r,allow_nan=False)+'\n')
            fp.flush()
            if i==0 or (i+1)%10==0:
                print(i+1,flush=True)
    print('db n A B union static soft tracked extra_tracked lost_tracked extra_vs_union_soft wrong')
    rows=[json.loads(s) for s in (args.directory/'events.jsonl').read_text().splitlines()]
    for db in args.grid:
        data=[r for r in rows if r['db']==db]
        a,b,m,s,t=[np.array([r['outputs'][k]==r['expected'] for r in data]) for k in ('a','b','m','soft','tracked')]
        u=a|b
        print(db,len(data),*[int(v.sum()) for v in (a,b,u,m,s,t,t&~u,u&~t,t&~(u|s))],
              sum(v is not None and v!=r['expected'] for r in data for v in r['outputs'].values()))
