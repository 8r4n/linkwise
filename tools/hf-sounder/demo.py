"""Run a synthetic one-burst campaign with a real Linkwise executable."""
import argparse
from datetime import datetime, timedelta
import os
from pathlib import Path

import numpy as np
from scipy import signal
from scipy.io import wavfile

from analysis import RATE, digest, read_audio
from sounder import UTC, load_json, prepare, run, save


def fixture(root, binary):
    root.mkdir(parents=True, exist_ok=False)
    token = prepare(root, binary, "HTEST0001")
    folder = root / "references" / token
    oracle = load_json(folder / "oracle.json")
    x = read_audio((folder / "reference.wav").read_bytes())[1]
    receivers = ["R01", "R02", "R03", "R04", "R05"]
    utc = datetime(2026, 1, 1, 20)
    slot = dict(token=token, utc=utc.strftime(UTC), band="40m", center_hz=7100000,
                receivers=receivers)
    save(root / "plan.json", dict(kind="synthetic", slots=[slot]))
    visit = root / "visits" / token
    visit.mkdir(parents=True)
    stop = utc + timedelta(seconds=len(x) / RATE)
    save(visit / "proof.json", dict(kind="synthetic", confirmed=True, token=token,
         reference_sha256=oracle["sha256"], center_hz=7100000, start_utc=slot["utc"],
         end_utc=stop.isoformat() + "Z"))
    rng = np.random.RandomState(20261222)
    for receiver in receivers[:-1]:
        dest = visit / receiver
        dest.mkdir()
        # 12 kHz capture, with a slightly mistimed signal and fixed-gain noise.
        y = rng.randn(68 * 12000) * 0.002
        if receiver != "R03":
            samples = signal.resample_poly(x, 1, 4)
            if receiver == "R02":
                # Partial erasure keeps substantial correlation but damages data.
                samples[len(samples) // 3:2 * len(samples) // 3] = 0
            start = 31 * 12000 + 1200
            y[start:start + len(samples)] += samples
        path = dest / "audio.wav"
        wavfile.write(path, 12000, np.rint(y * 32767).astype("<i2"))
        save(dest / "capture.json", dict(
            kind="synthetic", token=token, receiver=receiver, mode="USB",
            dial_hz=7098500, low_hz=1000, high_hz=2000, fixed_gain=True,
            start_utc=(utc - timedelta(seconds=31)).strftime(UTC),
            continuous=receiver != "R04", overload=False, uncertainty_ms=150,
            sha256=digest(path.read_bytes())))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("root", type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    fixture(args.root, args.binary)
    rows = run(args.root, args.binary, clock=lambda: datetime(2026, 1, 2))
    outcomes = [r["outcome"] for r in rows]
    print(outcomes)
    if outcomes != ["exact", "detected_only", "miss", "excluded", "missing"]:
        raise SystemExit("unexpected outcome, inspect observations.csv")
