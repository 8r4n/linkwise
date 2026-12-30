"""Post-score pilot diagnostics and reproducible CRC regression. Uses truth only here."""
from pathlib import Path
import argparse,json
import numpy as np
from clockbench import prepare,observed,digest,ClockModem,decode
from clocks import RF
from clockstats import read
from pair import FS,LEN
from bench import N

def investigate(rows):
    failures=separated=coincident=0
    residual=[]
    for r in rows:
        res=next(g['results']['chirp'] for g in r['records'] if g['db']==-15)
        err=[]
        for f,hf,c in zip(res['fits'],r['hf'],r['truth']):
            u=(f['start']+LEN/2-N/2)/FS
            predicted=hf['hz']-(RF+hf['hz'])*1e-6*(c['ppm']+c['drift']*u)
            err.append(float(f['hz']+f['slope']*LEN/(2*FS)-predicted))
        failed=res['outputs']['m']!=r['expected']
        split=abs(err[0]-err[1])>1
        failures+=int(failed)
        separated+=int(split)
        coincident+=int(failed and split)
        residual.append(err)
    return dict(n=len(rows),misses=failures,separated=separated,misses_with_separation=coincident,
                individual_aliases=int((abs(np.array(residual))>1).sum()),hz=residual)

def regression(m):
    event,sites,_=prepare(m,6122720,64,False)
    hf=observed(sites['wide'],-12.5)
    result=decode(m,hf,'wide')
    return event['expected'],hf,result

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('library')
    p.add_argument('study',type=Path)
    p.add_argument('dest',type=Path)
    a=p.parse_args()
    _,rows=read(a.study)
    expected,x,result=regression(ClockModem(a.library))
    v=next(s['results']['wide'] for s in rows[64]['records'] if s['db']==-12.5)
    if v['sha256']!=[digest(z) for z in x] or v['outputs']!=result['outputs']:
        raise ValueError('CRC regression mismatch')
    a.dest.mkdir(exist_ok=False)
    np.savez_compressed(a.dest/'conflict.npz',a=x[0],b=x[1])
    (a.dest/'conflict.json').write_text(json.dumps(dict(expected=expected,result=result),indent=2))
    report=investigate(rows)
    (a.dest/'diagnostic.json').write_text(json.dumps(report,indent=2))
    print({k:v for k,v in report.items() if k!='hz'},result['decision'])
