#!/usr/bin/env python3
"""Compare two offline receive-pcm builds on identical synthetic audio.

See test-bw500-weak.md for prerequisites, settings and interpretation.
"""
import argparse
import csv
import json
from pathlib import Path
import resource
import subprocess
import sys

import numpy as np
from scipy.signal import hilbert

RATE = 48000
LENGTH = 126 * 2048
CASES = ("fading", "drift", "interference", "combined", "control")


def trial(encoder, case, seed):
    random = np.random.RandomState(seed)
    payload = random.bytes(9)
    control = int(random.randint(256))
    rendered = subprocess.check_output(
        [encoder, "encode-frame", "1", str(control), "-", "-", "pcm-f32le"],
        input=payload, env={}, timeout=30,
    )
    x = np.frombuffer(rendered, "<f4")
    assert x.size == LENGTH
    start = int(random.randint(1024, 12000))
    size = start + LENGTH + 4800
    n = 1 << (size - 1).bit_length()
    f = np.fft.rfftfreq(n, 1 / RATE)
    spectrum = np.fft.rfft(random.standard_normal(n))
    spectrum[(f < 300) | (f > 2600)] = 0
    y = np.fft.irfft(spectrum)[:size]
    y *= random.uniform(1.30, 1.68) / np.std(y)
    t = np.arange(LENGTH) / RATE
    offset = random.choice([-1, 1]) * random.uniform(5, 15)
    drift = 0.0
    gain = 1.0
    if case in ("fading", "combined"):
        gain = 1 - 0.83 * np.exp(-0.5 * ((t - random.uniform(1, 4)) / 0.5) ** 2)
    if case in ("drift", "combined"):
        drift = random.choice([-1, 1]) * random.uniform(0.10, 0.32)
    phase = 2 * np.pi * (offset * t + drift * t * t / 2) + random.uniform(-np.pi, np.pi)
    if case != "control":
        y[start:start + LENGTH] += gain * (hilbert(x) * np.exp(1j * phase)).real
    if case in ("interference", "combined", "control"):
        tone = random.uniform(1280, 1720)
        y += random.uniform(0.16, 0.35) * np.sin(2 * np.pi * tone * np.arange(size) / RATE)
    pcm = np.rint(y * (24000 / max(abs(y.min()), abs(y.max())))).astype("<i2")
    return pcm.tobytes(), (1, control, payload.hex()) if case != "control" else None


def cpu():
    usage = resource.getrusage(resource.RUSAGE_CHILDREN)
    return usage.ru_utime + usage.ru_stime


def receive(binary, pcm):
    start = cpu()
    lines = subprocess.check_output([binary, "receive-pcm"], input=pcm, env={}, timeout=60)
    elapsed = cpu() - start
    results = [(f["level"], f["control"], f["payload_hex"])
               for line in lines.splitlines()
               for f in json.loads(line)["bw500_data_frames"]]
    return results, elapsed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("--seed", type=int, default=208000)
    parser.add_argument("--count", type=int, default=12, help="examples per condition")
    args = parser.parse_args()
    if args.count < 1 or not 0 <= args.seed <= 2**32 - args.count * len(CASES):
        parser.error("choose a positive count and valid 32-bit seed range")
    older, newer = args.baseline.resolve(), args.candidate.resolve()
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(["condition", "seed", "audio_s", "build", "exact", "unexpected", "cpu_s"])
    for index, case in enumerate(CASES):
        for i in range(args.count):
            seed = args.seed + i * len(CASES) + index
            pcm, expected = trial(older, case, seed)
            builds = [("baseline", older), ("candidate", newer)]
            for name, binary in builds[::1 if i % 2 else -1]:
                frames, seconds = receive(binary, pcm)
                exact = int(expected is not None and expected in frames)
                writer.writerow([case, seed, len(pcm) / (2 * RATE), name,
                                 exact, len(frames) - exact, round(seconds, 6)])
            sys.stdout.flush()


if __name__ == "__main__":
    main()
