"""Exploratory resolution check using the same follow-up events."""
import argparse,json,multiprocessing as mp
from pathlib import Path
import numpy as np
from clockbench import prepare,observed,ClockModem,decode,digest,filehash
from clockstats import read,sensitivity,paired
from report import threshold
from jointcaf import evaluate

GRID=[-15.4,-15.3,-15.2,-15.1]
def task(job):
    lib,seed,i,original=job
    m=ClockModem(lib)
    r,src,_=prepare(m,seed,i,False)
    if r['expected']!=original['expected']:
        raise ValueError('seed mismatch')
    for name in ['chirp','wwvb']:
        x=observed(src[name],-15.)
        v=next(t for t in original['records'] if t['db']==-15)
        if [digest(z) for z in x]!=v['results'][name]['sha256']:
            raise ValueError('anchor mismatch')
    records=[]
    for db in GRID:
        x=observed(src['chirp'],db)
        y=observed(src['wwvb'],db)
        base=decode(m,x,'chirp')
        results=dict(joint=evaluate(m,x,base),wwvb=decode(m,y,'fixed'))
        records.append(dict(db=db,results=results))
    return dict(index=i,expected=original['expected'],records=records)

def summarize(folder,dest):
    grid,rows=read(folder)
    raw=[json.loads(s) for s in (dest/'events.jsonl').read_text().splitlines()]
    if len(raw)!=len(rows) or any(a['expected']!=b['expected'] or a['index']!=b['index'] for a,b in zip(raw,rows)):
        raise ValueError('unpaired')
    for a,b in zip(rows,raw):
        a['records']=sorted(a['records']+b['records'],key=lambda v:v['db'])
    grid=np.sort(np.r_[grid,GRID])
    methods=['joint','wwvb']
    hit={k:np.array([[r['results'][k]['outputs']['m']==row['expected'] for r in row['records']] for row in rows]) for k in methods}
    wrong=[(row['index'],r['db'],k,arm) for row in raw for r in row['records'] for k in methods
           for arm,val in r['results'][k]['outputs'].items() if val and val!=row['expected']]
    n=len(rows)
    w=np.vstack([np.ones(n),np.random.default_rng(70103).multinomial(n,np.full(n,1/n),size=10000)])/n
    th={k:threshold(np.round(w@hit[k],10),grid) for k in methods}
    th['difference']=th['joint']-th['wwvb']
    table=[dict(db=db,joint=int(hit['joint'][:,i].sum()),wwvb=int(hit['wwvb'][:,i].sum()),
                **paired(hit['joint'][:,i],hit['wwvb'][:,i])) for i,db in enumerate(grid) if -15.5<=db<=-15]
    return dict(n=n,sha256=filehash(dest/'events.jsonl'),wrong=wrong,rates=table,
                sensitivity_db={k:sensitivity(v) for k,v in th.items()})

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('library')
    p.add_argument('folder',type=Path)
    p.add_argument('dest',type=Path)
    p.add_argument('--jobs',type=int,default=3)
    a=p.parse_args()
    _,rows=read(a.folder)
    seed=json.loads((a.folder/'setup.json').read_text())['args']['seed']
    a.dest.mkdir(exist_ok=False)
    with mp.Pool(a.jobs) as pool,(a.dest/'events.jsonl').open('x') as out:
        for row in pool.imap(task,[(a.library,seed,i,r) for i,r in enumerate(rows)]):
            out.write(json.dumps(row,allow_nan=False)+'\n')
            if (row['index']+1)%10==0:
                print(row['index']+1,flush=True)
                out.flush()
    info=summarize(a.folder,a.dest)
    (a.dest/'summary.json').write_text(json.dumps(info,indent=2))
    print(info)
