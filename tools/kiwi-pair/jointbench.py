"""Independent follow-up after identifying the ambiguity of the sparse pilots."""
import argparse,json,multiprocessing as mp,time
from pathlib import Path
import numpy as np
from clockbench import GRID,prepare,power,digest,filehash,ClockModem,decode,observed
from jointcaf import evaluate

def run(job):
    lib,seed,i,grid=job
    m=ClockModem(lib)
    r,sites,_=prepare(m,seed,i,False)
    r['records']=[]
    for db in grid:
        x=observed(sites['chirp'],db)
        raw=decode(m,x,'chirp')
        joint=evaluate(m,x,raw)
        results=dict(chirp=raw,joint=joint)
        for name in ('wwvb','perfect'):
            y=observed(sites[name],db)
            results[name]=decode(m,y,'fixed')
            results[name]['sha256']=[digest(v) for v in y]
        for name in ('chirp','joint'):
            results[name]['sha256']=[digest(v) for v in x]
        if db==-15:
            for name,val in results.items():
                val['gain_db']=power(val,sites['chirp' if name=='joint' else name])
        r['records'].append(dict(db=db,results=results))
    return r

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('library')
    p.add_argument('dest',type=Path)
    p.add_argument('--count',type=int,default=100)
    p.add_argument('--seed',type=int,default=6122722)
    p.add_argument('--jobs',type=int,default=3)
    a=p.parse_args()
    a.dest.mkdir(exist_ok=False)
    plan=dict(args=dict(**vars(a),grid=GRID,no_controls=True),arms=['chirp','joint','wwvb','perfect'],
              hashes={f.name:filehash(f) for f in Path(__file__).parent.glob('*.py')},lib=filehash(a.library))
    (a.dest/'setup.json').write_text(json.dumps(plan,default=str,indent=2))
    path=a.dest/'events.jsonl'
    start=time.monotonic()
    with mp.Pool(a.jobs) as pool,path.open('x') as fp:
        for r in pool.imap(run,[(a.library,a.seed,i,GRID) for i in range(a.count)]):
            fp.write(json.dumps(r,allow_nan=False)+'\n')
            fp.flush()
            print(r['index']+1,round(time.monotonic()-start,2),flush=True)
    (a.dest/'complete.json').write_text(json.dumps(dict(sha256=filehash(path),seconds=time.monotonic()-start)))
