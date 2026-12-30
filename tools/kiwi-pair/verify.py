"""Cross-check the stand-alone receiver and SNR calibration against the native CLI."""
import argparse,hashlib,json,subprocess,os,io
from pathlib import Path
import numpy as np
from scipy.signal import fftconvolve
from scipy.io import wavfile
from pair import Modem,receive,to_audio,phase,TAU,FS,SYMBOL,LEAD,LEN,UPSAMPLE
from bench import scenario,observed,G,FIR,N,FREQ

def decode(cli,x):
    wav=io.BytesIO()
    wavfile.write(wav,48000,x)
    run=subprocess.run([cli,'decode-wav','-'],input=wav.getvalue(),stdout=subprocess.PIPE,check=True,timeout=60)
    frames=json.loads(run.stdout)['bw500_data_frames']
    return [dict(level=r['level'],body=r['payload_hex']+format(r['control'],'02x'),samples=r['samples']) for r in frames]

def project(x,f):
    # Preserve noisy guard before and after the signal. Only guard noise wraps.
    d=f['start']-G
    y=np.fft.ifft(np.fft.fft(x)*phase(TAU*d*FREQ))
    return y*phase(-f['phi']-TAU*f['hz']*(np.arange(N)-G)/FS)

def calibration(branch):
    sig,noise,fit=branch
    i=round(fit['start']*UPSAMPLE)
    def power(x):
        mono=to_audio(x)
        band=fftconvolve(mono,FIR,mode='same')
        return np.mean(band[i+LEAD*SYMBOL*UPSAMPLE:i+LEN*UPSAMPLE]**2)
    return 10*np.log10(power(sig)/power(noise))

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('library')
    p.add_argument('cli')
    p.add_argument('flat',type=Path)
    p.add_argument('output',type=Path)
    p.add_argument('--count',type=int,default=20)
    args=p.parse_args()
    for k in ('LINKWISE_BW500_PROFILE','LINKWISE_TONE_PROFILE','LINKWISE_BW500_TONE_PROFILE'):
        os.environ.pop(k,None)
    m=Modem(args.library)
    plan=json.loads((args.flat/'setup.json').read_text())['args']
    if plan['kind']!='flat':
        raise ValueError('needs a flat bench')
    records={(r['index'],r['db']):r for r in map(json.loads,(args.flat/'events.jsonl').read_text().splitlines())}
    args.output.mkdir(parents=True,exist_ok=False)
    cal=[]
    with (args.output/'cli.jsonl').open('x') as fp:
        for i in range(args.count):
            body,raw,branches=scenario(m,plan['seed'],i,'flat')
            check=subprocess.run([args.cli,'encode-frame','2','0x80','-','-','pcm-f32le'],
                        input=body[:-1],stdout=subprocess.PIPE,check=True,timeout=30)
            if raw.tobytes()!=check.stdout:
                raise ValueError('waveform differs from the CLI')
            cal.extend(map(calibration,branches))
            for db in (-15.,-13.,-12.):
                original=records[i,db]
                x=observed(branches,db)
                if [hashlib.sha256(v.tobytes()).hexdigest() for v in x]!=original['input_sha256']:
                    raise ValueError('input hash mismatch')
                log=receive(m,*x)
                if log['fits']!=original['fits']:
                    raise ValueError('alignment changed')
                a,b=[project(z,f) for z,f in zip(x,log['fits'])]
                w=log['weight_a']
                audio=[to_audio(z) for z in (x[0],x[1],a*w+b*(1-w))]
                peak=float(max(np.max(abs(y)) for y in audio))
                if peak>=1:
                    raise ValueError('headroom exhausted')
                arms={k:decode(args.cli,y) for k,y in zip(('raw_a','raw_b','combined'),audio)}
                row=dict(index=i,db=db,body=body.hex(),outputs=arms,peak=peak)
                fp.write(json.dumps(row)+'\n')
                fp.flush()
                if i==0 and db==-15:
                    np.savez_compressed(args.output/'example.npz',a=x[0],b=x[1])
                    (args.output/'example-truth.txt').write_text(body.hex()+'\n')
            print(i+1,'native cross-checks',flush=True)
    details=dict(sha256_cli=hashlib.sha256(Path(args.cli).read_bytes()).hexdigest(),
                 snr_error_db=cal,max_abs_snr_error_db=float(max(map(abs,cal))))
    (args.output/'calibration.json').write_text(json.dumps(details,indent=2)+'\n')
    if details['max_abs_snr_error_db']>.25:
        raise ValueError('calibration tolerance exceeded')

if __name__=='__main__':
    main()
