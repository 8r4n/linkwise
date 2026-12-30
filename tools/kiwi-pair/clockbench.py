#!/usr/bin/env python3
"""Paired two-site clock test using the native encoder and decoder."""
import argparse, hashlib, json, multiprocessing as mp, time
from pathlib import Path
import numpy as np
import scipy
from bench import scenario, observed
from clockrx import ClockModem, decode, rotate
from clocks import RF, codes, reference, estimate, parameters, distort, correct
from voltage import energy

GRID=[-16.5,-16.,-15.5,-15.,-14.5,-14.,-13.5,-13.,-12.5,-12.,-11.5,-11.,-10.,-8.]
MAIN={'wide':'wide','chirp':'chirp','wwvb':'fixed','perfect':'fixed'}
AUX={'legacy':'fixed','epoch':'wide','path':'fixed','clean':'fixed',
     'envelope':'fixed','wwvb_wide':'wide','wwvb_chirp':'chirp'}
def digest(y):
    return hashlib.sha256(y.tobytes()).hexdigest()

def filehash(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()

def prepare(m,seed,i,extras):
    body,raw,branches=scenario(m,seed,i,'flat')
    if m.decode(raw[4096:])!=body.hex():
        raise ValueError('native round trip failed')
    rng=np.random.default_rng([seed,i,221])
    shared=codes(seed,i)
    truth,lf,refs,original,shifted,good,ideal,edges,bad,env=[],[],[],[],[],[],[],[],[],[]
    for j,(s,n,f) in enumerate(branches):
        c=parameters(rng)
        truth.append(c)
        ref=reference(c,shared,seed,i,j)
        obs,res=estimate(ref)
        refs.append(ref)
        report=dict(clock=obs,residual_rad=res,reference_sha256=digest(ref))
        lf.append(report)
        original.append((s,n,f))
        data=[distort(v,**c) for v in (s,n)]
        shifted.append((*data,f))
        # The LF estimate is fixed across the HF grid. Applying each
        # linear correction to components separately speeds replay.
        good.append((*[correct(z,**obs) for z in data],f))
        ideal.append((*[correct(z,**c) for z in data],f))
        if extras:
            degraded=reference(c,shared,seed,i,j,wander_us=2.)
            err,res=estimate(degraded)
            report.update(degraded=err,degraded_rad=res,degraded_sha256=digest(degraded))
            edges.append((*[np.roll(z,obs['epoch']) for z in data],f))
            bad.append((*[correct(z,**err) for z in data],f))
            env.append((*[distort(v,**c,rf=0.) for v in (s,n)],f))
    setups=dict(wide=shifted,chirp=shifted,wwvb=good,perfect=ideal,
                legacy=shifted,epoch=edges,path=bad,clean=original,envelope=env,
                wwvb_wide=good,wwvb_chirp=good)
    return dict(index=i,expected=body.hex(),native_sha256=digest(raw),truth=truth,lf=lf,
                hf=[f for _,_,f in branches]),setups,refs

def power(result,sites):
    # Frozen fits only. Components are inaccessible to the detector.
    w=result['weight_a']
    pair=[]
    for k in (0,1):
        a,b=[rotate(br[k],f) for br,f in zip(sites,result['fits'])]
        pair.append(energy(w*a+(1-w)*b))
    return float(10*np.log10(pair[0]/pair[1]))

def run(job):
    path,seed,i,grid,extras=job
    m=ClockModem(path)
    row,sites,_=prepare(m,seed,i,extras)
    records=[]
    for db in grid:
        arms=dict(MAIN)
        if extras and db==-15:
            arms.update(AUX)
        results={}
        for name,mode in arms.items():
            x=observed(sites[name],db)
            r=decode(m,x,mode)
            r['sha256']=[digest(v) for v in x]
            if db==-15 and name in MAIN:
                r['gain_db']=power(r,sites[name])
            results[name]=r
        records.append(dict(db=db,results=results))
    row['records']=records
    return row

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('library')
    p.add_argument('directory',type=Path)
    p.add_argument('--seed',type=int,default=6122720)
    p.add_argument('--count',type=int,default=100)
    p.add_argument('--jobs',type=int,default=3)
    p.add_argument('--grid',type=float,nargs='+',default=GRID)
    p.add_argument('--no-controls',action='store_true')
    a=p.parse_args()
    if a.count<1 or a.grid!=sorted(set(a.grid)) or not np.isfinite(a.grid).all():
        p.error('positive count and sorted finite grid required')
    a.directory.mkdir(exist_ok=False,parents=True)
    metadata=dict(args=vars(a),numpy=np.__version__,scipy=scipy.__version__,
                  library=filehash(a.library),rf=RF,
                  scripts={x.name:filehash(x) for x in Path(__file__).parent.glob('*.py')})
    (a.directory/'setup.json').write_text(json.dumps(metadata,indent=2,default=str))
    inputs=[(a.library,a.seed,i,a.grid,not a.no_controls) for i in range(a.count)]
    t=time.monotonic()
    dest=a.directory/'events.jsonl'
    with mp.Pool(a.jobs) as pool,dest.open('x') as f:
        for row in pool.imap(run,inputs):
            f.write(json.dumps(row,allow_nan=False)+'\n')
            f.flush()
            print(row['index']+1,round(time.monotonic()-t,2),flush=True)
    (a.directory/'complete.json').write_text(json.dumps(dict(seconds=time.monotonic()-t,sha256=filehash(dest))))
if __name__=='__main__':
    main()
