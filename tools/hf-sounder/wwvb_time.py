"""WWVB phase-code time for one UCSD visit. No CAT, playback or keying."""
import argparse
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import statistics
import sys

import numpy as np

import bracket
from audit_stream import BLOCK, RATE, utc
from bracket import check

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from wwvb import wwvb_decode

CARRIER = 60000
DIAL = CARRIER - 1000  # USB, with signed complex sums at 1 kHz
BIN = RATE // 100


def windows(onset):
    """Leave a complete UTC word on either side and six seconds per retune."""
    pre = (onset - 120) // 60 * 60
    post = (onset + 85 + 59) // 60 * 60
    for minute in (pre, post):
        check(minute // 60 % 30 not in range(10, 16),
              "WWVB extended sequence. Choose another slot")
    return pre, post


def word(trace, phase, expected):
    """Read a time word without supplying a clock or candidate epoch to the decoder."""
    group = [p for p in trace["packets"] if p[6] == phase]
    bins = [x[1:] for x in trace["code"] if x[0] == phase]
    check(group and len(bins) == len(group) * BLOCK // BIN, "incomplete WWVB phasors")
    check(all(len(x) == 2 for x in bins), "invalid WWVB phasor")
    decoded = wwvb_decode.demodulate(np.array([complex(i, q) for i, q in bins]))
    frames = decoded["frames"]
    check(len(frames) == decoded["passed"] == 1, "missing or ambiguous WWVB word")
    frame = frames[0]
    stamp = datetime.strptime(frame["utc"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    check(stamp.timestamp() == expected, "WWVB epoch disagrees with scheduled UTC")
    shift = abs((decoded["phase_ms"] - decoded["check_phase_ms"] + 500) % 1000 - 500)
    check(shift <= 50 and decoded["test_positive"] >= 0.8 * decoded["test_edges"],
          "unstable WWVB second edges")
    sample = group[0][-1] * BLOCK + frame["bin_index"] * BIN
    packet = trace["packets"][sample // BLOCK]
    check(packet[6] == phase, "marker outside reference")
    clock = min(trace["clocks"], key=lambda c: abs(c["utc_ms"] - packet[1]))
    # Arrival includes network jitter. Keep the fit inside the reference phase.
    arrivals = [r[1] + (sample - (r[-1] + 1) * BLOCK) * 1000 / RATE
                for r in group if abs(r[-1] - packet[-1]) <= 703]
    delay = statistics.median(arrivals) + clock["offset_ms"] - expected * 1000
    check(0 <= delay < 1000 and packet[1] + clock["offset_ms"] >= expected * 1000,
          "implausible WWVB arrival")
    return dict(utc=frame["utc"], stream_sample=sample, delay_ms=round(delay, 3),
                edge_shift_ms=shift, decoder=decoded)


def measure(trace):
    """Return diagnostics including failed interval screens. Never certify sample UTC."""
    onset = trace["onset"]
    pre, post = windows(onset)
    check(trace["timing"] == "WWVB" and trace["reference_hz"] == DIAL,
          "wrong WWVB reference")
    rows, target, clock_range = bracket.check_packets(trace, DIAL)
    clocks = trace["clocks"]
    check(len(clocks) >= 2, "missing Starlink cross-check")
    for clock in clocks:
        check(clock["peer"] == bracket.PEER and clock["stratum"] == 1 and
              abs(clock["offset_ms"]) <= 10 and 0 <= clock["delay_ms"] <= 25 and
              all(math.isfinite(clock[k]) for k in ("utc_ms", "monotonic_ms")), "clock quality")
    relative = [c["utc_ms"] - c["monotonic_ms"] for c in clocks]
    check(max(relative) - min(relative) < 25 and
          all(0 < b["utc_ms"] - a["utc_ms"] <= 90000 for a, b in zip(clocks, clocks[1:])),
          "clock discontinuity")
    check((pre - 51) * 1000 <= clocks[0]["utc_ms"] <= rows[0][1] + 2 and
          (pre - 2) * 1000 >= rows[0][1] and rows[-1][1] >= (post + 62) * 1000 and
          rows[-1][1] <= clocks[-1]["utc_ms"] + 2 <= (post + 75) * 1000,
          "WWVB visit outside time window")
    a, b = word(trace, "before", pre), word(trace, "after", post)
    delta = b["delay_ms"] - a["delay_ms"]
    span = b["stream_sample"] - a["stream_sample"]
    slip = (span - (post - pre) * RATE) * 1000 / RATE
    passed = abs(delta) <= 50 and abs(slip) <= 50
    allowance = max(abs(c["offset_ms"]) + c["delay_ms"] / 2 for c in clocks)
    allowance += 10 + abs(delta) + abs(slip) + max(a["edge_shift_ms"], b["edge_shift_ms"])
    result = dict(timing="WWVB", before=a, after=b, interval_ok=passed,
                  sample_slip_ms=round(slip, 3), delay_change_ms=round(delta, 3),
                  packets=len(rows), target_packets=len(target), browser_clock_range_ms=clock_range,
                  observed_allowance_ms=math.ceil(allowance), absolute_timing_verified=False)
    if passed:
        pos = target[0][-1] * BLOCK - a["stream_sample"]
        start = pre + pos * (post - pre) / span
        check(abs(start - onset + 50) < 2, "target start outside guard")
        result["start_utc"] = utc(start * 1000).replace("+00:00", "Z")
    return result


def field_result(trace, onset, center, residual):
    check("reception_only" not in trace, "unscored reception check")
    check(trace["onset"] == onset and trace["center_hz"] == center, "wrong WWVB visit")
    check(type(residual) in (float, int) and 0 < residual < 250, "missing residual bound")
    result = measure(trace)
    check(result["interval_ok"], "WWVB checks disagree")
    uncertainty = result["observed_allowance_ms"] + residual
    check(uncertainty <= 250, "WWVB timing budget exceeded")
    return dict(result, residual_bound_ms=residual, uncertainty_ms=uncertainty)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Replay WWVB diagnostics offline")
    parser.add_argument("trace", type=Path)
    args = parser.parse_args()
    report = measure(json.loads(args.trace.read_text()))
    print(json.dumps(report, indent=2, allow_nan=False))
    sys.exit(0 if report["interval_ok"] else 1)
