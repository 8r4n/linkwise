"""One supervised UCSD receive-only timing check. No field admission or transmit path."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import time
import wave

import bracket
import wwvb_time
from analysis import read_audio
from sounder import save


def run(folder, onset, center):
    pre, post = wwvb_time.windows(onset)
    delay = pre - 50 - time.time()
    bracket.check(0 <= delay <= 600, "start within ten minutes before the launch window")
    folder.mkdir(mode=0o700, parents=True, exist_ok=False)
    save(folder / "request.json", dict(onset=onset, center_hz=center,
         reference_utc=[datetime.fromtimestamp(t, timezone.utc).isoformat() for t in (pre, post)],
         purpose="supervised receiver check", field_eligible=False))
    print("Waiting for one supervised receiver visit", flush=True)
    time.sleep(max(0, pre - 50 - time.time()))
    print("Checking availability for one channel", flush=True)
    trace, pcm = bracket.acquire(onset, center, wwvb=True)
    save(folder / "trace.json", trace)
    rows, _, _ = bracket.check_packets(trace, wwvb_time.DIAL)
    bracket.check(len(pcm) == bracket.BLOCKS * 1024, "incomplete PCM")
    audio = folder / "target.wav"
    with wave.open(str(audio), "wb") as out:
        out.setparams((1, 2, bracket.RATE, 0, "NONE", ""))
        out.writeframes(pcm)
    with wave.open(str(audio), "rb") as src:
        bracket.check(src.getnframes() == bracket.BLOCKS * bracket.BLOCK and
                      src.readframes(src.getnframes()) == pcm, "PCM write mismatch")
    data = audio.read_bytes()
    _, derived = read_audio(data, headroom=True)
    result = wwvb_time.measure(trace)
    result.update(audio_sha256=hashlib.sha256(data).hexdigest(),
                  packets=len(rows), samples=len(pcm)//2, analysis_gain=0.5,
                  converted_peak=float(abs(derived).max()), field_eligible=False)
    save(folder / "result.json", result)
    print(json.dumps(result, indent=2))
    return result["interval_ok"]


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("folder", type=Path)
    ap.add_argument("onset", help="planned receiver window anchor in YYYY-MM-DDTHH:MM:SSZ")
    ap.add_argument("--center-hz", type=int, required=True, choices=(7100000, 14106500))
    ap.add_argument("--supervised-recording-permitted", action="store_true", required=True)
    args = ap.parse_args()
    os.umask(0o077)
    stamp = datetime.strptime(args.onset, "%Y-%m-%dT%H:%M:%SZ")
    ok = run(args.folder, bracket.epoch_seconds(stamp), args.center_hz)
    raise SystemExit(0 if ok else 1)
