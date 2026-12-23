"""Offline BW500 audio audit. Reads saved evidence only. See README.md."""

import argparse
import array
import io
import json
import math
from pathlib import Path
import wave

from station import MODEM, waveform


def levels(samples, mixer_db):
    """All levels use the peak amplitude of signed 16-bit PCM as reference."""
    if not -128 <= mixer_db <= 0:
        raise ValueError("expected a PCM2901 mixer gain between -128 and 0 dB")
    peak = max(map(abs, samples))
    if not peak:
        raise ValueError("scaled PCM is silent")
    peak_db = 20 * math.log10(peak / 32768)
    rms = math.sqrt(sum(x * x for x in samples) / len(samples))
    return {
        "peak_counts": peak,
        "pcm_peak_dbfs": round(peak_db, 3),
        "pcm_rms_dbfs": round(20 * math.log10(rms / 32768), 3),
        "assumed_mixer_db": mixer_db,
        "estimated_peak_after_mixer_dbfs": round(peak_db + mixer_db, 3),
    }


def compare(pcm, submitted):
    """Compare from the first nonzero sample. Accept only silence outside the frame."""
    if len(submitted) % 2 or len(pcm) % 2:
        raise ValueError("partial PCM sample")

    def onset(data):
        for i in range(0, len(data), 2):
            if data[i] or data[i + 1]:
                return i
        raise ValueError("silent PCM stream")

    start = onset(submitted) - onset(pcm)
    if start < 0:
        raise ValueError("missing leading samples")
    stream = submitted[start:]
    common = min(len(pcm), len(stream))
    if stream[:common] != pcm[:common] or any(stream[len(pcm):]):
        raise ValueError("PCM mismatch or extra audio")
    return {
        "leading_silence_samples": start // 2,
        "matching_samples": common // 2,
        "missing_tail_samples": (len(pcm) - common) // 2,
        "trailing_silence_samples": (len(stream) - common) // 2,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile", type=Path)
    parser.add_argument("wav", type=Path)
    parser.add_argument("--mixer-db", required=True, type=float, help="assumed gain on both channels")
    parser.add_argument("--modem", type=Path, default=MODEM, help="trusted local Linkwise binary")
    parser.add_argument("--submitted", type=Path, help="isolated mono S16_LE playback bytes")
    args = parser.parse_args()
    profile = json.loads(args.profile.read_text())
    gain = profile["gain_permille"]
    if type(gain) is not int or not 1 <= gain <= 1000:
        parser.error("gain_permille outside 1 to 1000")
    data = args.wav.read_bytes()
    pcm = waveform(profile, data, args.modem.resolve(strict=True))
    with wave.open(io.BytesIO(data)) as source:
        raw = array.array("h", source.readframes(source.getnframes()))
    report = levels(array.array("h", pcm), args.mixer_db)
    report.update(source_peak_counts=max(map(abs, raw)), gain_permille=gain, scaled_decode=True)
    if args.submitted:
        report["usb_submission"] = compare(pcm, args.submitted.read_bytes())
    print(json.dumps(report, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
