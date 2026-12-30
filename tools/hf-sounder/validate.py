"""Seeded, file-only detector evaluation for the native level-1 waveform."""
import argparse
import json
import math
from pathlib import Path

import numpy as np

from analysis import (BASE, PROFILE, THRESHOLD, Detector, baseband, digest, estimate,
                      generate, invoke, read_audio)


def evaluate(binary, seed):
    rng = np.random.RandomState(seed)
    data, oracle = generate(binary, "HTEST0001", 1)
    ref = baseband(read_audio(data, reference=True)[1])
    detector = Detector(ref)
    t = np.arange(len(ref)) / BASE
    # White complex noise of unit power in 1 kHz, half that in 500 Hz.
    def noise(n):
        return ((rng.randn(n) + 1j * rng.randn(n)) / math.sqrt(2)).astype('complex64')

    def offset():
        return np.exp(2j * np.pi * (t * rng.uniform(-10, 10) + rng.rand()))

    results = {}
    for kind, count in (("noise", 400), ("tone", 300), ("other_frame", 300)):
        scores = []
        for i in range(count):
            samples = noise(len(ref) + 1000)
            pos = 500 + rng.randint(-250, 251)
            if kind == "other_frame":
                payload = ("N%08d" % i).encode()
                raw = invoke(binary, "encode-frame", "1", "153", "-", "-", "wav", data=payload)
                other = baseband(read_audio(raw, reference=True)[1])
                samples[pos:pos + len(ref)] += other * offset() * rng.uniform(1, 30)
            elif kind == "tone":
                samples += rng.uniform(1, 10) * np.exp(
                    2j * np.pi * rng.uniform(-250, 250) * np.arange(len(samples)) / BASE)
            scores.append(detector.find(samples, 500)["score"])
        results[kind] = dict(trials=count, peak=max(scores),
                             false_alarms=sum(s >= THRESHOLD
                                              for s in scores))
    errors = []
    hits = 0
    for _ in range(200):
        samples = noise(len(ref) + 62000)
        pos = 31000 + rng.randint(-250, 251)
        burst = ref * offset()
        # Normalize to known energy in ±250 Hz before adding independent noise.
        spectrum = np.fft.fft(burst, norm="ortho")
        in_band = np.abs(np.fft.fftfreq(len(ref), 1 / BASE)) <= 250
        power = np.sum(abs(spectrum[in_band])**2) / len(ref)
        samples[pos:pos + len(ref)] += burst * math.sqrt(0.5 * 10**0.6 / power)
        hit = detector.find(samples, 31000)
        hits += hit["detected"]
        snr = estimate(samples, 31000 + hit["lag_ms"], len(ref), hit["detected"])
        if snr["snr_db"] is not None:
            errors.append(abs(snr["snr_db"] - 6))
    error = float(np.median(errors)) if errors else None
    false = sum(group["false_alarms"] for group in results.values())
    return dict(seed=seed, profile=PROFILE, binary=oracle["binary_sha256"],
                reference=digest(data), negative=results, hits=hits, injections=200,
                estimates=len(errors), median_abs_error_db=error,
                passed=false <= 10 and min(hits, len(errors)) >= 190 and error <= 1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--seed", type=int, default=20261222)
    args = parser.parse_args()
    report = evaluate(args.binary, args.seed)
    print(json.dumps(report, indent=2))
    raise SystemExit(0 if report["passed"] else 1)
