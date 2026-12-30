"""Separate sensitivity checks when the unknown receiver clock is nearly stable."""
from pathlib import Path
import argparse,json,multiprocessing as mp
import numpy as np
from bench import scenario,observed
from clocks import parameters,codes,reference,distort
from clockrx import ClockModem,decode
from clockreplay import apply
from clockstats import paired
from clockbench import digest,filehash

def task(inp):
    lib,seed,i=inp
    m=ClockModem(lib)
    body,_,sites=scenario(m,seed,i,'flat')
    rng=np.random.default_rng([seed,i,221])
    truth=[parameters(rng,.03) for _ in sites]
    lf=[reference(c,codes(seed,i),seed,i,j) for j,c in enumerate(truth)]
    errors=[(*[distort(v,**c) for v in (s,n)],f) for (s,n,f),c in zip(sites,truth)]
    row=dict(index=i,expected=body.hex(),truth=truth,lf_sha256=[digest(v) for v in lf],records=[])
    for db in [-15.5,-15.]:
        x=observed(errors,db)
        corrected,estimated=apply(x,lf)
        row['records'].append(dict(db=db,hf_sha256=[digest(v) for v in x],estimates=estimated,
                                   alone=decode(m,x,'fixed'),assisted=decode(m,corrected,'fixed')))
    return row

def run(a):
    a.dest.mkdir(exist_ok=False)
    path=a.dest/'events.jsonl'
    with mp.Pool(a.jobs) as pool,path.open('x') as fp:
        for r in pool.imap(task,[(a.library,a.seed,i) for i in range(a.count)]):
            fp.write(json.dumps(r,allow_nan=False)+'\n')
            if (r['index']+1)%10==0:
                print(r['index']+1,flush=True)
                fp.flush()
    rows=[json.loads(x) for x in path.read_text().splitlines()]
    report=dict(args=vars(a),sha256=filehash(path),rates=[])
    for j,db in enumerate([-15.5,-15.]):
        records=[r['records'][j] for r in rows]
        def outcome(k):
            return np.array([v[k]['outputs']['m']==r['expected'] for v,r in zip(records,rows)])
        x,y=outcome('alone'),outcome('assisted')
        wrong=sum(v is not None and v!=r['expected'] for row,r in zip(records,rows)
                  for k in ['alone','assisted'] for v in row[k]['outputs'].values())
        report['rates'].append(dict(db=db,alone=int(x.sum()),assisted=int(y.sum()),wrong=wrong,**paired(x,y)))
    print(report)
    (a.dest/'summary.json').write_text(json.dumps(report,indent=2,default=str)+'\n')
if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('library')
    p.add_argument('dest',type=Path)
    p.add_argument('--seed',type=int,default=6122721)
    p.add_argument('--jobs',type=int,default=2)
    p.add_argument('--count',type=int,default=100)
    run(p.parse_args())
