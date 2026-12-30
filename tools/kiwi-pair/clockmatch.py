"""Match the local SNR resolution of the single receivers to the pair."""
import argparse,json,multiprocessing as mp
from pathlib import Path
import numpy as np
import clockfine
from clockbench import filehash
from clockstats import read,sensitivity
from report import threshold
LEVELS=[-12.9,-12.8,-12.7,-12.6,-12.4,-12.3,-12.2,-12.1]

def one(job):
    clockfine.GRID=LEVELS
    return clockfine.task(job)

def analyze(folder,fine,matched):
    _,rows=read(folder)
    n=len(rows)
    wrong=[]
    for directory in [fine,matched]:
        path=directory/'events.jsonl'
        if directory==fine and filehash(path)!=json.loads((directory/'summary.json').read_text())['sha256']:
            raise ValueError('invalid refinement digest')
        new=[json.loads(s) for s in path.read_text().splitlines()]
        if len(new)!=n:
            raise ValueError('incomplete refinement')
        for r,v in zip(rows,new):
            if (r['index'],r['expected'])!=(v['index'],v['expected']):
                raise ValueError('unpaired event')
            for g in v['records']:
                for k,arm in g['results'].items():
                    for tag,body in arm['outputs'].items():
                        if body and body!=r['expected']:
                            wrong.append([v['index'],g['db'],k,tag])
            r['records'].extend(v['records'])
            r['records'].sort(key=lambda z:z['db'])
    grid=np.array([s['db'] for s in rows[0]['records']])
    if len(grid)!=26 or not np.all(np.diff(grid)>0):
        raise ValueError('unexpected levels')
    w=np.vstack([np.ones(n),np.random.default_rng(70103).multinomial(n,np.full(n,1/n),size=10000)])/n
    thresholds={}
    rates=[]
    for k in ['joint','wwvb']:
        def scores(arm):
            return np.array([[v['results'][k]['outputs'][arm]==r['expected'] for v in r['records']] for r in rows])
        a,b,m=map(scores,['a','b','m'])
        arms=dict(a=a,b=b,m=m,union=a|b)
        for j,d in enumerate(grid):
            rates.append(dict(method=k,db=d,**{key:int(x[:,j].sum()) for key,x in arms.items()}))
        t={key:threshold(np.round(w@x,10),grid) for key,x in arms.items()}
        t['gain']=np.minimum(t['a'],t['b'])-t['m']
        t['gain_vs_union']=t['union']-t['m']
        thresholds.update({k+'_'+name:x for name,x in t.items()})
    thresholds['wwvb_advantage']=thresholds['joint_m']-thresholds['wwvb_m']
    return dict(n=n,sha256=filehash(matched/'events.jsonl'),wrong=wrong,
                thresholds={k:sensitivity(v) for k,v in thresholds.items()},rates=rates)

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('library')
    p.add_argument('folder',type=Path)
    p.add_argument('fine',type=Path)
    p.add_argument('dest',type=Path)
    p.add_argument('--jobs',type=int,default=3)
    a=p.parse_args()
    _,rows=read(a.folder)
    seed=json.loads((a.folder/'setup.json').read_text())['args']['seed']
    a.dest.mkdir(exist_ok=False)
    with mp.Pool(a.jobs) as pool,(a.dest/'events.jsonl').open('x') as fp:
        for r in pool.imap(one,[(a.library,seed,i,r) for i,r in enumerate(rows)]):
            fp.write(json.dumps(r,allow_nan=False)+'\n')
            fp.flush()
            if (r['index']+1)%10==0:
                print(r['index']+1,flush=True)
    report=analyze(a.folder,a.fine,a.dest)
    (a.dest/'summary.json').write_text(json.dumps(report,indent=2))
    print(report['wrong'],report['thresholds'])
