"""Replay one saved 5% dummy-load result at 5% and 10% through virtual ALSA only."""

import argparse
import hashlib
import json
from pathlib import Path
import re
import tempfile

from lead_in_audit import analyze
import loopback
from station import ONE, SWEEP


def observations(record, reference):
    status = record["status"]
    events = record["events"]
    if (status["purpose"] not in (SWEEP, ONE)
            or not re.fullmatch("H[A-F0-9]{8}", status["frame_id"])
            or status["sha256"] != hashlib.sha256(reference).hexdigest()):
        raise ValueError("expected matching dummy-load result and reference")
    gains = [e["gain_permille"] for e in events if e["event"] == "mixer_checked"]
    if gains != [50]:
        raise ValueError("expected one recorded 5% step")
    audit = analyze(record)
    origin = audit["first_accept_ms"]
    if origin is None:
        raise ValueError("no accepted playback frames")
    polls = audit["samples"]
    if any(a["ms"] >= b["ms"] for a, b in zip(polls, polls[1:])):
        raise ValueError("unordered meter polls")
    # Preserve acquisition order. Never treat sequential reads as simultaneous.
    positives = []
    for i, sample in enumerate(polls):
        if sample["meter"] != "alc" or not int(sample["raw"]):
            continue

        def neighbor(samples):
            for other in samples:
                if other["meter"] == "forward" and other["phase"] == sample["phase"]:
                    return dict(raw=other["raw"], offset_ms=round(other["ms"] - sample["ms"], 3))
            return None

        positives.append(dict(raw=sample["raw"], phase=sample["phase"],
                              after_accept_ms=round(sample["ms"] - origin, 3),
                              previous_forward=neighbor(reversed(polls[:i])),
                              next_forward=neighbor(polls[i + 1:])))
    return dict(counts=audit["counts"], positive_alc=positives)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--modem", type=Path, required=True)
    parser.add_argument("result", type=Path)
    parser.add_argument("reference", type=Path)
    args = parser.parse_args()
    record = json.loads(args.result.read_text())
    data = args.reference.read_bytes()
    report = observations(record, data)
    with tempfile.TemporaryDirectory() as directory:
        player = loopback.build(Path(directory))
        trials = [loopback.trial(args.modem.resolve(), player, data, gain,
                                 token=record["status"]["frame_id"]) for gain in (5, 10)]
    report["virtual_only"] = trials
    print(json.dumps(report, allow_nan=False, indent=2))
    return int(any(t["mismatches"] or t["clips"] or not t["decoded"] for t in trials))


if __name__ == "__main__":
    raise SystemExit(main())
