"""Tabulate the separate faded-channel sweep and native CLI cross-checks."""
from pathlib import Path
import json
import csv
import argparse
import numpy as np
from report import threshold,summary

def save(path,rows):
    with path.open('w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)

def hf(folder):
    args=json.loads((folder/'setup.json').read_text())
    grid=np.array(args['grid'])
    n=args['count']
    rows=[json.loads(x) for x in (folder/'events.jsonl').read_text().splitlines()]
    if [(r['index'],r['db']) for r in rows]!=[(i,d) for i in range(n) for d in grid]:
        raise ValueError('incomplete or reordered observations')
    arms={k:np.array([r['outputs'][k]==r['expected'] for r in rows]).reshape(n,-1)
          for k in rows[0]['outputs']}
    u=arms['a']|arms['b']
    t=arms['tracked']
    s=arms['soft']
    arms.update(union=u,union_soft=u|s,union_tracked=u|t,augmented=u|t|s)
    results=[]
    for j,db in enumerate(grid):
        results.append(dict(db=int(db),count=n,**{k:int(v[:,j].sum()) for k,v in arms.items()},
                            new_tracked=int((t[:,j]&~u[:,j]).sum()),
                            lost_tracked=int((u[:,j]&~t[:,j]).sum()),
                            tracked_beyond_soft_and_union=int((t[:,j]&~(u[:,j]|s[:,j])).sum()),
                            wrong=sum(v is not None and v!=r['expected'] for r in rows
                                      if r['db']==db for v in r['outputs'].values())))
    save(folder/'rates.csv',results)
    rng=np.random.default_rng(965005)
    weights=np.vstack([np.ones(n),rng.multinomial(n,np.full(n,1/n),size=10000)])/n
    w={k:threshold(np.round(weights@a,10),grid) for k,a in arms.items()}
    w.update(tracked_vs_better=np.minimum(w['a'],w['b'])-w['tracked'],
             tracked_vs_union=w['union']-w['tracked'],soft_vs_union=w['union']-w['soft'])
    info=dict(point_db={k:float(v[0]) if np.isfinite(v[0]) else None for k,v in w.items()},
              bootstrap_db={k:summary(v[1:]) for k,v in w.items()})
    (folder/'summary.json').write_text(json.dumps(info,indent=2)+'\n')
    print(info['point_db'])

def cli(folder):
    cal=json.loads((folder/'calibration.json').read_text())
    rows=[json.loads(x) for x in (folder/'cli.jsonl').read_text().splitlines()]
    n=len(cal['snr_error_db'])//2
    if [(r['index'],r['db']) for r in rows]!=[(i,d) for i in range(n) for d in (-15,-13,-12)]:
        raise ValueError('incomplete or reordered CLI cross-check')
    counts=[]
    for db in (-15,-13,-12):
        batch=[r for r in rows if r['db']==db]
        def exact(frame,event):
            return frame['level']==2 and frame['body']==event['body']
        a,b,m=[np.array([any(exact(frame,r) for frame in r['outputs'][arm]) for r in batch])
               for arm in ('raw_a','raw_b','combined')]
        wrong=sum(not exact(frame,r) for r in batch for arm in r['outputs'].values() for frame in arm)
        counts.append(dict(db=db,n=n,a=int(a.sum()),b=int(b.sum()),union=int((a|b).sum()),
                      combined=int(m.sum()),extra=int((m&~(a|b)).sum()),lost=int(((a|b)&~m).sum()),
                      wrong=wrong))
    save(folder/'rates.csv',counts)
    print(counts)

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('mode',choices=['hf','cli'])
    p.add_argument('folder',type=Path)
    args=p.parse_args()
    (hf if args.mode=='hf' else cli)(args.folder)
