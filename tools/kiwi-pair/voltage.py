#!/usr/bin/env python3
"""After acquisition, replay the frozen linear corrections on the separated
signal and noise components. No truth is returned to the receiver.
"""
from pathlib import Path
import argparse,json
import numpy as np
from pair import Modem,align,LEAD,SYMBOL
from bench import scenario,filtered,G
from report import load

def energy(y):
    return float(np.mean(abs(filtered(np.pad(y,(G,G)))[G+LEAD*SYMBOL:-G])**2))

def db(v):
    return 10*np.log10(v)

def measure(r,sites):
    w=r['weight_a']
    gains=[w,1-w]
    aligned=[[align(site[k],fit) for site,fit in zip(sites,r['fits'])] for k in (0,1)]
    z=[gains[0]*a+gains[1]*b for a,b in aligned]
    # Noise arrays are calibrated to the source RMS (0 dB); linear gain is
    # unchanged by actual noise scale. Fits are from the specified noisy event.
    gain=db(energy(z[0])/energy(z[1]))
    return dict(index=r['index'],gain_db=gain)

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('library')
    p.add_argument('folder',type=Path)
    p.add_argument('--db',type=float,default=-15.)
    a=p.parse_args()
    plan,rows=load(a.folder)
    if plan['kind'] not in ('flat','duplicate') or a.db not in plan['grid']:
        raise ValueError('use an equal-input flat or duplicate case on the tested grid')
    m=Modem(a.library)
    out=[]
    for r in rows:
        if r['db']==a.db:
            _,_,branches=scenario(m,plan['seed'],r['index'],plan['kind'])
            out.append(measure(r,branches))
    x=np.array([v['gain_db'] for v in out])
    stats=dict(per_site_db=a.db,n=len(x),mean_linear_db=db(np.mean(10**(x/10))),
               percentiles_5_50_95=np.percentile(x,[5,50,95]).tolist())
    print(json.dumps(stats,indent=2))
    (a.folder/'voltage.json').write_text(json.dumps(dict(summary=stats,records=out),indent=2)+'\n')
