"""File-only BW500 synthesis, decoder verification and independent DSP."""
import hashlib
import io
import json
import math
import os
from pathlib import Path
import re
import subprocess
import tempfile
import warnings

import numpy as np
from scipy import fftpack, signal
from scipy.io import wavfile

RATE = 48000
BASE = 1000
SEARCH = 250                 # ±250 ms at 1 kHz
STEP = 500                   # coherent samples per segment
OFFSETS = np.arange(-10, 11)
THRESHOLD = 0.60
SIZES = {1: 9, 2: 22, 3: 34}
PROFILE = "bw500-correlation-v1"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def invoke(binary, *args, data=b""):
    # Never inherit a local receiver override or invoke an audio device command.
    if args[0] not in ("encode-frame", "decode-wav"):
        raise ValueError("unsupported modem operation")
    env = {k: v for k, v in os.environ.items() if not k.startswith("LINKWISE_")}
    return subprocess.run([str(binary.resolve()), *args], input=data, check=True,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          env=env, timeout=90).stdout


def pcm(samples):
    out = io.BytesIO()
    wavfile.write(out, RATE, np.rint(samples * 32767).astype("<i2"))
    return out.getvalue()


def read_audio(data, reference=False, *, headroom=False):
    with warnings.catch_warnings():
        warnings.simplefilter("error", wavfile.WavFileWarning)
        rate, raw = wavfile.read(io.BytesIO(data))
    if (rate not in (12000, 24000, RATE) or raw.ndim != 1 or
            raw.dtype not in (np.dtype("int16"), np.dtype("float32")) or
            not 0 < len(raw) <= rate * (20 if reference else 121)):
        raise ValueError("unsupported mono WAV format, rate or duration")
    if reference and rate != RATE:
        raise ValueError("reference rate")
    x = raw.astype(np.float32)
    if raw.dtype == np.int16:
        x /= 32768
    if not np.isfinite(x).all() or np.max(np.abs(x)) >= 32767 / 32768:
        raise ValueError("nonfinite or full-scale audio")
    if headroom:
        # Reserve one bit on a derived copy, only after validating the raw input.
        if reference or rate != 12000 or raw.dtype != np.int16:
            raise ValueError("expected 12 kHz PCM16 WWVB visit")
        x *= 0.5
    if rate != RATE:
        x = signal.resample_poly(x, RATE // rate, 1)
        if np.max(np.abs(x)) >= 1:
            raise ValueError("conversion overload")
    return rate, x


def decode(binary, data, count):
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "input.wav"
        path.write_bytes(data)
        r = json.loads(invoke(binary, "decode-wav", "--bandwidth", "500", str(path)))
    if (r["sample_rate_hz"] != RATE or r["sample_count"] != count or
            not isinstance(r["bw500_data_frames"], list)):
        raise ValueError("invalid decoder result")
    for f in r["bw500_data_frames"]:
        if not 0 <= f["samples"]["start"] < f["samples"]["end"] <= count:
            raise ValueError("invalid decoded sample range")
    return r


def match(frames, expected, start, end):
    matches = []
    for f in frames:
        if not (start <= f["samples"]["start"] and f["samples"]["end"] <= end):
            matches.append("outside_window")
        elif f["level"] != expected["level"]:
            matches.append("wrong_level")
        elif f["control"] != expected["control"]:
            matches.append("wrong_control")
        elif f["payload_hex"] != expected["payload_hex"]:
            matches.append("wrong_payload")
        else:
            matches.append("exact")
    return matches


def generate(binary, token, level):
    if not re.fullmatch("[A-Z0-9]{9}", token) or level not in SIZES:
        raise ValueError("invalid token or level")
    payload = token.encode("ascii").ljust(SIZES[level], b"\0")
    expected = dict(level=level, control=153, payload_hex=payload.hex())
    raw = invoke(binary, "encode-frame", str(level), "153", "-", "-", "wav", data=payload)
    _, x = read_audio(raw, reference=True)
    data = pcm(x)
    report = decode(binary, data, len(x))
    if match(report["bw500_data_frames"], expected, 0, len(x)) != ["exact"]:
        raise ValueError("source failed round trip")
    return data, dict(expected=expected, samples=len(x), sha256=digest(data),
                      binary_sha256=digest(binary.read_bytes()), verification=report)


def baseband(x):
    # 1500 Hz is exactly one cycle per 32 samples at 48 kHz.
    osc = np.exp(-2j * np.pi * np.arange(32) / 32).astype(np.complex64)
    mixed = x * np.tile(osc, (len(x) + 31) // 32)[:len(x)]
    return signal.resample_poly(mixed, 1, RATE // BASE).astype(np.complex64)


class Detector:
    """Incoherent combination of complex, payload-bearing segment matches."""

    def __init__(self, ref):
        # Leave the common start and any trailing partial segment out.
        self.count = (len(ref) - STEP) // STEP
        if self.count < 2:
            raise ValueError("reference too short")
        blocks = ref[STEP:(self.count + 1) * STEP].reshape(-1, STEP)
        self.power = float(np.sum(abs(blocks)**2))
        if self.power <= 0:
            raise ValueError("silent reference")
        rot = np.exp(2j * np.pi * OFFSETS[:, None] * np.arange(STEP) / BASE)
        patterns = blocks[None, :, :] * rot[:, None, :]
        # Circular correlation is valid over the first 501 lags without wrap.
        self.bank = fftpack.fft(patterns.astype(np.complex64), 1024).conj()

    def find(self, capture, start):
        left = start - SEARCH + STEP
        size = self.count * STEP
        part = capture[left:left + size + 2 * SEARCH]
        if left < 0 or len(part) != size + 2 * SEARCH:
            raise ValueError("search window incomplete")
        blocks = np.stack([part[i:i + STEP + 2 * SEARCH] for i in range(0, size, STEP)])
        cc = fftpack.ifft(self.bank * fftpack.fft(blocks, 1024))[:, :, :2 * SEARCH + 1]
        energy = np.r_[0., np.cumsum(abs(part)**2, dtype=np.float64)]
        norm = np.sqrt(self.power * np.maximum(energy[size:] - energy[:-size], 1e-20))
        scores = np.sum(abs(cc), axis=1) / norm
        i, j = np.unravel_index(np.argmax(scores), scores.shape)
        score = float(np.clip(scores[i, j], 0, 1))
        return dict(score=score, detected=score >= THRESHOLD, lag_ms=int(j - SEARCH),
                    offset_hz=int(OFFSETS[i]), threshold=THRESHOLD,
                    segments=(abs(cc[i, :, j]) / norm[j]).tolist())


def estimate(y, start, length, attributable):
    # Exclude filter transients and leave a margin to each guard.
    filtered = signal.fftconvolve(y, signal.firwin(201, 250, fs=BASE), mode="same")

    def power(a):
        return float(np.mean(np.abs(a)**2))

    end = start + length
    pre = power(filtered[start - 29000:start - 1000])
    post = power(filtered[end + 1000:end + 29000])
    total = power(filtered[start + 120:end - 120])
    noise = (pre + post) / 2
    result = dict(snr_db=None, pre_power=pre, post_power=post, on_power=total)
    if not attributable:
        return dict(result, reason="unattributed")
    if min(pre, post) <= 0 or max(pre, post) > 2 * min(pre, post):
        return dict(result, reason="unstable_or_silent_guards")
    if total <= noise:
        return dict(result, reason="unresolved")
    return dict(result, snr_db=10 * math.log10((total - noise) / noise), reason="estimated")


def analyze(binary, ref, oracle, audio, offset_ms, *, headroom=False):
    rate, x = read_audio(audio, headroom=headroom)
    _, template = read_audio(ref, reference=True)
    if len(template) != oracle["samples"] or digest(ref) != oracle["sha256"]:
        raise ValueError("reference mismatch")
    start = offset_ms * (RATE // BASE)
    stop = start + len(template)
    margin = 30 * RATE
    if start < margin or stop + margin > len(x):
        raise ValueError("insufficient recording guards")
    if not np.any(x[start - margin:start]) or not np.any(x[stop:stop + margin]):
        raise ValueError("silent recording guard")
    # Use a fixed window for decoding, regardless of detector results.
    clip = x[start - RATE:stop + RATE]
    derived = pcm(clip)
    report = decode(binary, derived, len(clip))
    guard = SEARCH * RATE // BASE
    decisions = match(report["bw500_data_frames"], oracle["expected"],
                      RATE - guard, RATE + len(template) + guard)
    exact = "exact" in decisions
    y = baseband(x)
    reference = baseband(template)
    detection = Detector(reference).find(y, offset_ms)
    detected = detection["detected"]
    t = offset_ms + (detection["lag_ms"] if detected else 0)
    snr = estimate(y, t, len(reference), detected or exact)
    return dict(outcome="exact" if exact else "detected_only" if detected else "miss",
                decoder=report, frame_checks=decisions, detection=detection, signal=snr,
                original_rate=rate, input_gain=0.5 if headroom else 1.0, derived_sha256=digest(derived),
                derived_start_48k=start - RATE, profile=PROFILE)
