#!/usr/bin/env python3
"""Score each method separately against the transmitted bytes, including misses."""
import argparse,csv,json,hashlib
from pathlib import Path
import numpy as np

def load(directory):
    setup=json.loads((directory/'setup.json').read_text())
    done=json.loads((directory/'complete.json').read_text())
    raw=(directory/'events.jsonl').read_bytes()
    if hashlib.sha256(raw).hexdigest()!=done['sha256']:
        raise ValueError('event hash mismatch')
    rows=[json.loads(row) for row in raw.splitlines()]
    args=setup['args']
    if [(r['index'],r['db']) for r in rows]!=[(i,d) for i in range(args['count']) for d in args['grid']]:
        raise ValueError('missing or repeated observation')
    return args,rows

def threshold(draws,grid):
    # Lowest grid point passing through all higher settings. Never extrapolate.
    ok=np.minimum.accumulate(draws[:,::-1],axis=1)[:,::-1]>=.95
    pos=ok.argmax(axis=1)
    return np.where(pos==0,np.nan,grid[pos])

def summary(values):
    valid=values[np.isfinite(values)]
    return dict(valid=int(valid.size),censored=int(values.size-valid.size),
                percentiles_2_5_50_97_5=np.percentile(valid,[2.5,50,97.5]).tolist() if valid.size else [])

def analyze(folder):
    args,rows=load(folder)
    n=args['count']
    ds=np.array(args['grid'])
    arms=list(rows[0]['outputs'])
    def mat(values):
        return np.array(values).reshape(n,len(ds))
    scored={k:mat([r['expected'] is not None and r['outputs'][k]==r['expected'] for r in rows]) for k in arms}
    u=scored['a']|scored['b']
    m=scored['m']
    s=scored['soft']
    scored.update(union=u,union_m=u|m,union_soft=u|s,all_three=u|s|m)
    wrong=mat([sum(bool(val) and val!=r['expected'] for val in r['outputs'].values()) for r in rows])
    counts=[]
    for j,d in enumerate(ds):
        cases=[r for r in rows if r['db']==d]
        terr=[(f['start']-t['start'])/6 for r in cases for f,t in zip(r['fits'],r['truth'])]
        ferr=[f['hz']-t['hz'] for r in cases for f,t in zip(r['fits'],r['truth'])]
        counts.append(dict(db=d,n=n,**{k:int(a[:,j].sum()) for k,a in scored.items()},
                    m_rescues=int((m[:,j]&~u[:,j]).sum()),m_losses=int((~m[:,j]&u[:,j]).sum()),
                    m_unique_vs_u_soft=int((m[:,j]&~u[:,j]&~s[:,j]).sum()),
                    wrong=int(wrong[:,j].sum()),conflicts=sum(r['conflict'] for r in cases),
                    median_abs_timing_ms=float(np.median(np.abs(terr))),
                    median_abs_rate_hz=float(np.median(np.abs(ferr)))))
    for row in counts:
        print(' '.join('%s=%s'%(k,v) for k,v in row.items() if not k.startswith('median')))
    with (folder/'rates.csv').open('w',newline='') as f:
        out=csv.DictWriter(f,fieldnames=counts[0].keys())
        out.writeheader()
        out.writerows(counts)
    info=dict(unique_sources=len({r['expected'] for r in rows if r['expected']}),
              wrong_outputs=int(wrong.sum()),events_with_wrong=int(np.sum(wrong>0)))
    if len(ds)>1 and info['unique_sources']:
        # One row of multiplicities per draw. Share it across all grid cells.
        rng=np.random.default_rng(965004)
        weights=np.vstack([np.ones(n),rng.multinomial(n,np.full(n,1/n),size=10000)])/n
        w={k:threshold(np.round(weights@a,10),ds) for k,a in scored.items()}
        better=np.minimum(w['a'],w['b'])
        w.update(gain_vs_better=better-w['m'],gain_vs_union=w['union']-w['m'],
                 gain_vs_soft=w['soft']-w['m'],ideal_gain=better-w['oracle'])
        info['point_db']={k:float(v[0]) if np.isfinite(v[0]) else None for k,v in w.items()}
        info['paired_resample_db']={k:summary(v[1:]) for k,v in w.items()}
    (folder/'summary.json').write_text(json.dumps(info,indent=2)+'\n')
    print(json.dumps(info,indent=2))

if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('folder',type=Path)
    analyze(ap.parse_args().folder)
