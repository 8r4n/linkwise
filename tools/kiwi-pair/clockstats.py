"""Thresholds, paired uncertainty, and independent clock diagnostics."""
from pathlib import Path
import argparse,csv,json,math
import numpy as np
from clockbench import MAIN,AUX,filehash
from clocks import RF
from pair import FS
from report import threshold,summary

def read(folder):
    plan=json.loads((folder/'setup.json').read_text())
    args=plan['args']
    path=folder/'events.jsonl'
    if filehash(path)!=json.loads((folder/'complete.json').read_text())['sha256']:
        raise ValueError('events hash mismatch')
    rows=[json.loads(s) for s in path.read_text().splitlines()]
    if [r['index'] for r in rows]!=list(range(args['count'])):
        raise ValueError('invalid event list')
    if len({r['expected'] for r in rows})!=len(rows):
        raise ValueError('repeated source payload')
    for row in rows:
        if [r['db'] for r in row['records']]!=args['grid']:
            raise ValueError('incomplete grid')
        for r in row['records']:
            arms=set(plan.get('arms',MAIN))
            if r['db']==-15 and not args['no_controls']:
                arms.update(AUX)
            if set(r['results'])!=arms:
                raise ValueError('incomplete arm list')
    return np.asarray(args['grid']),rows

def paired(a,b):
    # Exact two-sided conditional binomial test of equal marginal success.
    win=int((b&~a).sum())
    loss=int((a&~b).sum())
    n=win+loss
    p=min(1.,2*sum(math.comb(n,j) for j in range(min(win,loss)+1))/(2**n))
    return dict(rescues=win,losses=loss,exact_p=p)

def sensitivity(v):
    return dict(point=float(v[0]) if np.isfinite(v[0]) else None,**summary(v[1:]))

def stats(folder):
    grid,rows=read(folder)
    methods=json.loads((folder/'setup.json').read_text()).get('arms',MAIN)
    n=len(rows)
    w=np.vstack([np.ones(n),np.random.default_rng(70103).multinomial(n,np.full(n,1/n),size=10000)])/n
    curves={}
    table=[]
    power={}
    focus={}
    wrong=[]
    for j,d in enumerate(grid):
        for name in rows[0]['records'][j]['results']:
            obs=[r['records'][j]['results'][name] for r in rows]
            def scores(k):
                return np.array([o['outputs'][k]==r['expected'] for r,o in zip(rows,obs)])
            a,b,m=map(scores,('a','b','m'))
            u=a|b
            errors=[(r['index'],k) for r,o in zip(rows,obs) for k,v in o['outputs'].items()
                    if v is not None and v!=r['expected']]
            wrong.extend((name,float(d),i,k) for i,k in errors)
            data=dict(a=a,b=b,union=u,m=m)
            table.append(dict(db=float(d),method=name,n=n,**{k:int(v.sum()) for k,v in data.items()},
                              rescues=int((m&~u).sum()),losses=int((u&~m).sum()),wrong=len(errors),
                              quarantine=sum(o['decision']=='quarantine' for o in obs)))
            if d==-15:
                focus[name]=m
                if name in methods:
                    x=np.array([10**(o['gain_db']/10) for o in obs])
                    power[name]=sensitivity(10*np.log10(w@x))
            if name in methods:
                for k,v in data.items():
                    curves.setdefault(name+'_'+k,[]).append(v)
    with (folder/'rates.csv').open('w',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=table[0].keys())
        writer.writeheader()
        writer.writerows(table)
    th={name:threshold(np.round(w@np.array(x).T,10),grid) for name,x in curves.items()}
    for name in methods:
        ref=th[name+'_m']
        th[name+'_gain']=np.minimum(th[name+'_a'],th[name+'_b'])-ref
        th[name+'_gain_vs_union']=th[name+'_union']-ref
        th[name+'_gap_to_perfect']=ref-th['perfect_m']
    th['wwvb_benefit_vs_chirp']=th['chirp_m']-th['wwvb_m']
    for other in ('wide','joint'):
        if other in methods:
            th['wwvb_benefit_vs_'+other]=th[other+'_m']-th['wwvb_m']
    def rms(x):
        return float(np.sqrt(np.mean(np.square(x))))
    errors={}
    for kind in ['clock','degraded']:
        if kind not in rows[0]['lf'][0]: continue
        errs=np.array([[obs[kind][k]-c[k] for k in ('epoch','ppm','drift')]
                       for r in rows for obs,c in zip(r['lf'],r['truth'])])
        errors[kind]=dict(epoch_ms=rms(errs[:,0])*1000/FS,rate_ppm=rms(errs[:,1]),drift_ppm_s=rms(errs[:,2]),
                          offset_Hz=rms(errs[:,1])*RF*1e-6,slope_Hz_s=rms(errs[:,2])*RF*1e-6)
    offsets=[f['hz']-RF*1e-6*c['ppm'] for r in rows for f,c in zip(r['hf'],r['truth'])]
    comparisons=[('chirp','wwvb'),('wide','epoch'),('wide','wwvb'),('wwvb','path'),
                 ('perfect','wwvb'),('clean','envelope'),('chirp','wwvb_chirp'),('wide','wwvb_wide')]
    comparisons += [('joint','wwvb'),('chirp','joint')]
    study=dict(n=n,wrong=wrong,outside_2Hz=sum(int(abs(x)>2) for x in offsets),
               thresholds_db={k:sensitivity(v) for k,v in th.items()},component_gain_db=power,
               rms_errors=errors,focus_pairs={a+'_to_'+b:paired(focus[a],focus[b])
                                  for a,b in comparisons if a in focus and b in focus})
    (folder/'summary.json').write_text(json.dumps(study,indent=2,allow_nan=False)+'\n')
    return study
if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder',type=Path)
    print(json.dumps(stats(parser.parse_args().folder),indent=2))
