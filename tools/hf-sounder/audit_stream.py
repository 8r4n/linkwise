"""Audit Kiwi SND metadata without collecting audio or inferring sample UTC."""
import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import io
import json
import math
from pathlib import Path
import re
import statistics
import wave
import sys

RATE = 12000
BLOCK = 512
PACKET_BYTES = 10 + 2 * BLOCK
PERIOD_MS = 1000 * BLOCK / RATE
FLAGS = {1: "filter", 2: "overload", 4: "retune", 8: "iq",
         16: "compressed", 32: "restart", 64: "squelch"}


def utc(ms):
    return datetime.fromtimestamp(ms / 1000, timezone.utc).isoformat(timespec="milliseconds")


def inspect(rows, stats, initial, final, minimum=120):
    if not 1 <= minimum <= 120 or len(rows) < 2:
        raise ValueError("need a nonempty window and a 1–120 s target")
    errors = Counter()
    for i, row in enumerate(rows):
        if not isinstance(row, list) or len(row) != 6 or not all(
                type(v) in (int, float) and math.isfinite(v) for v in row):
            raise ValueError(f"malformed row {i + 1}")
        mono, wall, seq, flags, size, rate = row
        if (not all(type(v) is int for v in (seq, flags, size)) or
                not 0 <= seq < 2**32 or not 0 <= flags <= 255):
            raise ValueError(f"invalid packet header at row {i + 1}")
        if rate != RATE:
            errors["rate"] += 1
        if size != PACKET_BYTES:
            errors["length"] += 1
        for mask, reason in FLAGS.items():
            if flags & mask:
                errors[reason] += 1
        if i:
            delta = (seq - rows[i - 1][2]) % 2**32
            if delta == 0:
                errors["duplicate"] += 1
            elif delta >= 2**31:
                errors["reversal"] += 1
            elif delta > 1:
                errors["missing_packets"] += delta - 1
            if mono < rows[i - 1][0]:
                errors["monotonic_reversal"] += 1
    if not isinstance(initial, list) or len(initial) != 8:
        raise ValueError("missing receiver settings")
    tuning, cuts, mode, rate, compression, agc, gain, connected = initial
    if (initial != final or mode != "usb" or rate != RATE or compression is not False
            or agc != 0 or connected != 1 or not math.isfinite(gain)
            or not 0 <= cuts["low"] < cuts["high"] <= 6000
            or tuning["carrier"] + (cuts["low"] + cuts["high"]) / 2 != tuning["passband_center"]):
        errors["settings"] += 1
    if stats["count"] != len(rows):
        errors["incomplete_log"] += 1
    for key in ("clip", "zero"):
        if type(stats[key]) is not int or stats[key] < 0:
            raise ValueError("invalid counter")
        if stats[key]:
            errors[key] += stats[key]
    n = len(rows)
    if n * BLOCK < RATE * minimum:
        errors["short_window"] += 1
    gaps = sorted(b[0] - a[0] for a, b in zip(rows, rows[1:]))
    phase = [r[0] - rows[0][0] - i * PERIOD_MS for i, r in enumerate(rows)]
    offsets = [r[1] - r[0] for r in rows]
    span = rows[-1][0] - rows[0][0]
    return dict(packet_check="fail" if errors else "pass", errors=dict(errors),
                target_seconds=minimum, packets=n, first_sequence=rows[0][2],
                last_sequence=rows[-1][2], payload_bytes=sum(r[4] - 10 for r in rows),
                samples=None if errors else n * BLOCK,
                sample_seconds=None if errors else n * BLOCK / RATE,
                first_arrival_utc=utc(rows[0][1]), last_arrival_utc=utc(rows[-1][1]),
                arrival_span_ms=span, nominal_span_ms=round((n - 1) * PERIOD_MS, 3),
                median_spacing_ms=statistics.median(gaps),
                p99_spacing_ms=gaps[math.ceil(.99 * len(gaps)) - 1],
                max_spacing_ms=gaps[-1],
                relative_arrival_range_ms=round(max(phase) - min(phase), 3),
                wall_minus_monotonic_range_ms=round(max(offsets) - min(offsets), 3),
                sample_origin_utc=None, uncertainty_ms=None,
                timing="unverified", recording_qualified=False)


def audit(directory, seconds):
    if directory.is_file():
        raw = directory.read_bytes()
        record = json.loads(raw)
        result = inspect(record["rows"], record["stats"], record["setup"], record["end"], seconds)
        return dict(result, trace_sha256=hashlib.sha256(raw).hexdigest(),
                    settings=record["setup"])

    def load(name):
        return json.loads((directory / name).read_bytes())

    trace = (directory / "packets.jsonl").read_bytes()
    result = inspect([json.loads(line) for line in trace.splitlines()],
                     load("stats.json"), load("setup.json"), load("end.json"), seconds)
    return dict(result, trace_sha256=hashlib.sha256(trace).hexdigest(),
                settings=load("setup.json"))


def recorded_blocks(audio, log):
    """Reconcile KiwiClient's unsquelched 12 kHz USB block log with a PCM16 WAV."""
    numbers = [int(v, 16) for v in re.findall(rb"Block: ([0-9a-fA-F]{8}), RSSI:", log)]
    if not numbers or len(numbers) != log.count(b"Block: "):
        raise ValueError("missing or malformed KiwiClient block trace")
    for a, b in zip(numbers, numbers[1:]):
        if (b - a) % 2**32 != 1:
            raise ValueError(f"nonconsecutive KiwiClient blocks {a} and {b}")
    frames = len(numbers) * BLOCK
    try:
        with wave.open(io.BytesIO(audio), "rb") as src:
            if (src.getnchannels(), src.getframerate(), src.getsampwidth()) != (1, RATE, 2):
                raise ValueError("expected uncompressed 12 kHz mono PCM16")
            if src.getnframes() != frames or len(src.readframes(frames)) != frames * 2:
                raise ValueError("WAV samples disagree with block trace")
    except (wave.Error, EOFError) as error:
        raise ValueError("invalid KiwiClient WAV") from error
    return dict(packets=len(numbers), samples=frames, first_sequence=numbers[0],
                last_sequence=numbers[-1], log_sha256=hashlib.sha256(log).hexdigest())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trace", type=Path, help="browser JSON or a metadata directory")
    parser.add_argument("--seconds", type=int, default=120)
    args = parser.parse_args()
    try:
        report = audit(args.trace, args.seconds)
    except (OSError, ValueError, KeyError, TypeError, OverflowError) as error:
        sys.exit(f"Invalid stream evidence: {error}")
    print(json.dumps(report, indent=2, allow_nan=False))
    sys.exit(0 if report["packet_check"] == "pass" else 2)
