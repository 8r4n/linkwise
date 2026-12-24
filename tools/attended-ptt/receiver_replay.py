"""Offline coherent search of a saved 12 kHz USB recording. See README.md."""

import argparse
import hashlib
import io
import json
from pathlib import Path
import wave

import numpy as np
from scipy.signal import resample_poly

RATE = 1000
FRAME = 5376
SPAN = 2000
WINDOW = FRAME + 2 * SPAN
FFT = 10000


def baseband(data, rate):
    with wave.open(io.BytesIO(data)) as w:
        if w.getparams()[:3] != (1, 2, rate):
            raise ValueError("unexpected WAV format")
        n = w.getnframes()
        pcm = np.frombuffer(w.readframes(n), dtype="<i2")
        if len(pcm) != n or (rate == 48000 and n != 258048):
            raise ValueError("incomplete audio or wrong reference duration")
    mixed = pcm * np.exp(-2j * np.pi * 1500 / rate * np.arange(n))
    return resample_poly(mixed, 1, rate // RATE)


def search(audio, reference):
    """Score full overlaps only, with both signals normalized for each lag."""
    if len(audio) != WINDOW or len(reference) != FRAME:
        raise ValueError("wrong search length")
    power = np.cumsum(np.r_[0., abs(audio)**2])
    norm = np.sqrt(np.maximum(power[FRAME:] - power[:-FRAME], 0) * np.sum(abs(reference)**2))
    if not np.all(np.isfinite(norm) & (norm > 0)):
        raise ValueError("silent reference or window")
    template = np.fft.fft(reference, FFT).conj()
    shifted = np.fft.fft(audio, FFT)
    best = (-1., 0, 0)
    # A shift by one FFT bin mixes the recording down by 0.1 Hz.
    for k in range(-200, 201):
        values = np.fft.ifft(np.roll(shifted, -k) * template)[:len(norm)]
        scores = abs(values) / norm
        i = int(np.argmax(scores))
        if scores[i] > best[0]:
            best = float(scores[i]), i - SPAN, k / 10
    return dict(score=best[0], lag_ms=best[1], offset_hz=best[2])


def capture(folder, seen, center_hz=7098000):
    actual = json.loads((folder / "request.json").read_text())["center_hz"]
    if type(actual) is not int or actual != center_hz or actual not in (7098000, 14106500, 14115000):
        raise ValueError("wrong receive center")
    data = (folder / "target.wav").read_bytes()
    info = json.loads((folder / "result.json").read_text())
    if hashlib.sha256(data).hexdigest() != info["audio_sha256"]:
        raise ValueError("capture hash mismatch")
    if info["audio_sha256"] in seen:
        raise ValueError("duplicate capture")
    seen.add(info["audio_sha256"])
    return baseband(data, 12000)


def compare(run, controls):
    data = (run / "reference/reference.wav").read_bytes()
    profile = json.loads((run / "profile.json").read_text())
    dial = profile["dial_hz"]
    if type(dial) is not int or dial not in (7096500, 14105000, 14113500):
        raise ValueError("wrong comparison dial")
    center = dial + 1500
    if hashlib.sha256(data).hexdigest() != profile["sha256"]:
        raise ValueError("wrong reference or dial")
    ref = baseband(data, 48000)
    seen = set()
    audio = capture(run / "ucsd", seen, center)
    start = json.loads((run / "window.json").read_text())["estimated_offset_ms"] - SPAN
    if type(start) is not int or start < 0 or start + WINDOW > len(audio):
        raise ValueError("search window outside capture")
    observed = search(audio[start:start + WINDOW], ref)
    windows = []
    for folder in controls:
        control = capture(folder, seen, center)
        for pos in range(0, len(control) - WINDOW + 1, WINDOW):
            windows.append(control[pos:pos + WINDOW])
    if not windows:
        raise ValueError("missing control windows")
    null = [search(w, ref)["score"] for w in windows]
    # Synthetic check in a separate copy of the first control. Never written to audio hardware.
    check = windows[0].copy()
    idx = SPAN + 137
    segment = check[idx:idx + FRAME]
    scale = 0.1 * np.linalg.norm(segment) / np.linalg.norm(ref)
    segment += scale * ref * np.exp(2j * np.pi * 3.2 / RATE * np.arange(FRAME))
    injected = search(check, ref)
    return dict(observed=observed, controls=len(null), median=float(np.median(null)),
                maximum=max(null), at_least_as_high=sum(s >= observed["score"] for s in null),
                synthetic=injected, recovered=abs(injected["lag_ms"] - 137) <= 1
                and abs(injected["offset_hz"] - 3.2) < .11 and injected["score"] > max(null))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("controls", nargs="+", type=Path)
    args = parser.parse_args()
    result = compare(args.run, args.controls)
    print(json.dumps(result, allow_nan=False))
    raise SystemExit(0 if result["recovered"] else 1)
