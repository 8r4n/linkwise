"""Independent CLI check and replay of combined noisy HF snippets."""
import argparse,subprocess,json
from pathlib import Path
import numpy as np
from clockrx import ClockModem
from clockbench import prepare,digest,filehash
from bench import observed,to_audio
from verify import decode as cli_decode

def check(lib,cli,directory,dest,count,joint=False):
    if joint:
        from jointreplay import replay
    else:
        from clockreplay import replay
    meta=json.loads((directory/'setup.json').read_text())['args']
    rows=[json.loads(s) for s in (directory/'events.jsonl').read_text().splitlines()[:count]]
    if count<1 or len(rows)<count:
        raise ValueError('missing events')
    dest.mkdir(exist_ok=False)
    m=ClockModem(lib)
    with (dest/'checks.jsonl').open('x') as out:
        for i,row in enumerate(rows):
            event,sites,refs=prepare(m,meta['seed'],i,False)
            if event['expected']!=row['expected'] or row['index']!=i:
                raise ValueError('inconsistent setup')
            expected=event['expected']
            pcm=subprocess.run([cli,'encode-frame','2','0x80','-','-','pcm-f32le'],
                               input=bytes.fromhex(expected)[:-1],stdout=subprocess.PIPE,check=True,timeout=30).stdout
            if digest(np.frombuffer(pcm,dtype='<f4'))!=row['native_sha256']:
                raise ValueError('waveform differs')
            x=observed(sites['wide'],-15.)
            bench=next(v for v in row['records'] if v['db']==-15)['results']
            if [digest(v) for v in x]!=bench['chirp']['sha256'] or \
                [digest(v) for v in refs]!=[lf['reference_sha256'] for lf in row['lf']]:
                raise ValueError('observation mismatch')
            result,clips=replay(m,x,refs)
            same={k:result[k]['outputs']==bench[k]['outputs'] for k in ['joint' if joint else 'chirp','wwvb']}
            audio={k:to_audio(z) for k,z in clips.items()}
            peak=max(float(np.max(abs(v))) for v in audio.values())
            if peak>=1: raise ValueError('headroom exceeded')
            outcomes={k:cli_decode(cli,v) for k,v in audio.items()}
            record=dict(index=i,body=expected,same=same,peak=peak,outputs=outcomes)
            out.write(json.dumps(record)+'\n')
            out.flush()
            if i==0:
                np.savez_compressed(dest/'example.npz',a=x[0],b=x[1],lf_a=refs[0],lf_b=refs[1])
                (dest/'expected.txt').write_text(expected+'\n')
            print(i+1,flush=True)
    rows=[json.loads(s) for s in (dest/'checks.jsonl').read_text().splitlines()]
    ok={k:sum(any(y['body']==r['body'] and y['level']==2 for y in r['outputs'][k]) for r in rows) for k in outcomes}
    different=sum(sum(not z for z in r['same'].values()) for r in rows)
    wrong=sum(y['body']!=r['body'] for r in rows for arm in r['outputs'].values() for y in arm)
    info=dict(n=count,cli=filehash(cli),exact=ok,wrong=wrong,changed_arm_replays=different)
    print(info)
    (dest/'summary.json').write_text(json.dumps(info,indent=2)+'\n')
if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('lib')
    p.add_argument('cli')
    p.add_argument('study',type=Path)
    p.add_argument('dest',type=Path)
    p.add_argument('--count',type=int,default=20)
    p.add_argument('--joint',action='store_true',help='use the ambiguity-resolution follow-up')
    a=p.parse_args()
    check(a.lib,a.cli,a.study,a.dest,a.count,a.joint)
