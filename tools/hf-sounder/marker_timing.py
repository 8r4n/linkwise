"""Look for repeated NIST minute markers in 5 ms power bins. No audio needed."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import statistics
import sys

from audit_stream import BLOCK, PERIOD_MS, RATE, audit, utc

BIN_MS = 5
SAMPLES = 60


def measure(packets, levels):
    if len(levels) != len(packets) * BLOCK // SAMPLES:
        raise ValueError("incomplete tone measurements")
    if any(len(row) != 3 or any(not math.isfinite(v) for v in row) for row in levels):
        raise ValueError("bad tone measurements")
    # Packet arrival is an upper bound contaminated by queueing and propagation.
    intercept = statistics.median(p[1] - (i + 1) * PERIOD_MS for i, p in enumerate(packets))
    first = math.ceil((intercept + 500) / 60000) * 60000
    end = int(intercept + BIN_MS * len(levels) - 3500)
    candidates = []
    for minute in range(first, end, 60000):
        base = round((minute - intercept) / BIN_MS)
        for column, hz in enumerate((1000, 1200)):
            values = [bins[column] for bins in levels]
            # Fit an 800 ms box between the expected second and two seconds later.
            def edges(k):
                return (sum(values[k:k+160]) / 160
                        - sum(values[k-40:k] + values[k+160:k+200]) / 80)

            k = max(range(base, base + 401), key=edges)
            inside = values[k+4:k+156]
            outside = max(statistics.median(values[k-90:k-5]),
                          statistics.median(values[k+165:k+260]))
            discrimination = [a - b[1-column] for a, b in zip(inside, levels[k+4:k+156])]
            contrast = statistics.median(inside) - outside
            dominance = statistics.median(discrimination)
            # Require contrast to the guards and the other station, and avoid
            # accepting a peak truncated by the edge of the search interval.
            credible = (base < k < base + 400 and contrast >= 8 and dominance >= 6
                        and sum(d > 3 for d in discrimination) >= 114)
            candidates.append(dict(minute_utc=utc(minute), tone_hz=hz, sample=k * SAMPLES,
                                   contrast_db=contrast, dominance_db=dominance,
                                   apparent_delay_ms=round(intercept + k * BIN_MS - minute, 2),
                                   candidate=credible))
    pairs = []
    for hz in (1000, 1200):
        marks = [c for c in candidates if c["tone_hz"] == hz and c["candidate"]]
        for a, b in zip(marks, marks[1:]):
            distance = b["sample"] - a["sample"]
            error = distance - RATE * 60
            if abs(error) <= RATE * .05:
                # Check short ticks separately, including NIST's two silent slots.
                # Search ±10 ms around each expected second for a 5 ms peak.
                contrast = {}
                column = 0 if hz == 1000 else 1
                for s in range(1, 60):
                    i = round((a["sample"] + distance * s / 60) / SAMPLES)
                    peak = max(row[column] for row in levels[i-2:i+3])
                    floor = statistics.median(row[column] for row in
                                              levels[i-6:i-2] + levels[i+3:i+7])
                    contrast[s] = peak - floor
                ticks = [value for s, value in contrast.items() if s not in (29, 59)]
                pairs.append(dict(tone_hz=hz, separation_samples=distance,
                                  deviation_ms=round(error * 1000 / RATE, 2),
                                  tick_contrast_median_db=statistics.median(ticks),
                                  ticks_over_10_db=sum(v >= 10 for v in ticks),
                                  omitted_tick_contrast_db=[contrast[29], contrast[59]]))
    return dict(candidates=candidates, repeated_markers=pairs,
                absolute_timing_verified=False, bin_ms=BIN_MS)


def evaluate(directory):
    evidence = audit(directory, 120)
    tuning, cuts = evidence["settings"][:2]
    if (evidence["packet_check"] != "pass" or tuning["carrier"] not in
            (2500000, 5000000, 10000000, 15000000, 20000000, 25000000)
            or cuts["low"] > 800 or cuts["high"] < 1400):
        raise ValueError("need a continuous NIST USB window including both tones")
    if directory.is_file():
        raw = directory.read_bytes()
        if hashlib.sha256(raw).hexdigest() != evidence["trace_sha256"]:
            raise ValueError("packet evidence changed")
        data = json.loads(raw)
        return dict(measure(data["rows"], data["levels"]), trace_sha256=evidence["trace_sha256"])
    raw = (directory / "tones.jsonl").read_bytes()
    packets = (directory / "packets.jsonl").read_bytes()
    if hashlib.sha256(packets).hexdigest() != evidence["trace_sha256"]:
        raise ValueError("packet evidence changed")
    results = measure([json.loads(v) for v in packets.splitlines()],
                      [json.loads(v) for v in raw.splitlines()])
    return dict(results, trace_sha256=evidence["trace_sha256"],
                levels_sha256=hashlib.sha256(raw).hexdigest())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    try:
        result = evaluate(args.directory)
    except (OSError, ValueError, KeyError, TypeError, OverflowError) as exc:
        sys.exit(f"Invalid marker evidence: {exc}")
    print(json.dumps(result, indent=2))
    sys.exit(0 if result["repeated_markers"] else 2)
