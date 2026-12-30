"""Two-site, observation-only BW500 combining with optional simultaneous LF clips."""
import argparse,json
from pathlib import Path
import numpy as np
from scipy.io import wavfile
from clockrx import ClockModem,decode
from clockreplay import apply,combine
from jointcaf import evaluate
from bench import to_audio,N

def replay(m,hf,lf=None):
    if len(hf)!=2 or any(x.shape!=(N,) or not np.iscomplexobj(x) or not np.isfinite(x).all() for x in hf):
        raise ValueError('two finite complex HF clips required')
    blind=decode(m,hf,'chirp')
    joint=evaluate(m,hf,blind)
    report=dict(original=blind,joint=joint)
    waves=dict(raw_a=hf[0],raw_b=hf[1],joint=combine(hf,joint))
    if lf is not None:
        corrected,lf_report=apply(hf,lf)
        aid=decode(m,corrected,'fixed')
        report.update(wwvb=aid)
        waves['wwvb']=combine(corrected,aid)
    unique=sorted({v for r in report.values() for v in r['outputs'].values() if v})
    report.update(unique=unique,decision='quarantine' if len(unique)>1 else 'candidate' if unique else 'no_decode',
                  candidate=unique[0] if len(unique)==1 else None)
    if lf is not None:
        report.update(lf=lf_report)
    return report,waves

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('library')
    p.add_argument('npz')
    p.add_argument('--save',type=Path)
    p.add_argument('--hf-only',action='store_true',help='ignore all LF data even if present')
    a=p.parse_args()
    with np.load(a.npz,allow_pickle=False) as f:
        refs=None
        if not a.hf_only and ('lf_a' in f or 'lf_b' in f):
            refs=[f['lf_a'],f['lf_b']]
        result,waves=replay(ClockModem(a.library),[f['a'],f['b']],refs)
    if a.save:
        a.save.mkdir(exist_ok=False)
        for name,clip in waves.items():
            wavfile.write(str(a.save/(name+'.wav')),48000,to_audio(clip))
        (a.save/'result.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(result,indent=2))
