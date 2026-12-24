"""Compare saved IC-7200 meter replies across a keyed lead-in and playback.

Python 3.8+, standard library only. Run with one or more private result files.
No device access, station changes or session identifiers in output. See README.
"""

import argparse
import json
import re
from pathlib import Path


def analyze(record):
    """Use host observation times. No interpolation across missing polls."""
    events = record["events"]
    edges = {}
    for entry in events:
        name = entry["event"]
        if name in ("tx", "play", "alsa_first", "release_requested", "rx_check_complete"):
            if name in edges:
                raise ValueError("ambiguous session boundary")
            edges[name] = entry["monotonic_ns"]
    tx, end = edges["tx"], edges["release_requested"]
    play, accepted = edges.get("play"), edges.get("alsa_first")
    if end < tx or (play is not None and not tx <= play <= end):
        raise ValueError("invalid transmit interval")
    if accepted is not None and (play is None or accepted < play):
        raise ValueError("missing or inconsistent playback request")

    def offset(stamp):
        return None if stamp is None else round((stamp - tx) / 1e6, 3)

    meters = ("alc", "forward", "swr")
    counts = {name: 0 for name in meters}
    samples = []
    for entry in events:
        meter = entry.get("field")
        if entry["event"] != "poll" or meter not in counts:
            continue
        t = entry["monotonic_ns"]
        raw = entry["raw"]
        if not tx <= t <= end or not re.fullmatch("[0-9]{4}", raw) or int(raw) > 255:
            raise ValueError("invalid keyed meter observation")
        phase = "lead_in"
        if play is not None and t >= play:
            phase = "play_requested" if accepted is None or t < accepted else "playback"
        samples.append(dict(ms=offset(t), meter=meter, raw=raw, phase=phase))
        counts[meter] += 1
    check = edges.get("rx_check_complete")
    rx = [e["monotonic_ns"] for e in events if e["event"] == "rx"]
    if check is not None and (len(rx) != 3 or not end <= min(rx) <= max(rx) <= check):
        raise ValueError("inconsistent RX timing")
    # The supervisor starts its timer just before logging the release request
    # and reads it just before logging completion. Preserve its own duration.
    reported = next((e.get("elapsed_ms") for e in events
                     if e["event"] == "rx_check_complete"), None)
    if reported is not None and not (type(reported) in (int, float) and 0 <= reported < float("inf")):
        raise ValueError("invalid release duration")
    return dict(
        purpose=record["status"]["purpose"],
        supervisor_release_ms=reported,
        play_ms=offset(play),
        first_accept_ms=offset(accepted),
        release_request_ms=offset(end),
        rx_replies=len(rx),
        release_to_rx_check_ms=None if check is None else round((check - end) / 1e6, 3),
        counts=counts,
        samples=samples,
    )


def replay_alc(summary):
    """Compare ALC predicates over the observed prefix only. No pass verdict."""
    if summary["purpose"] != "dummy-sweep":
        raise ValueError("ALC replay requires a dummy sweep")
    alc = [s for s in summary["samples"] if s["meter"] == "alc"]
    if not alc or any(a["ms"] >= b["ms"] for a, b in zip(alc, alc[1:])):
        raise ValueError("missing or unordered ALC polls")
    accept = summary["first_accept_ms"]
    trip = next((i for i, s in enumerate(alc) if int(s["raw"])), None)
    first = alc[trip] if trip is not None else None
    after = alc[trip + 1:] if trip is not None else []
    # Keep pre-playback strict. Never infer that another poll would be zero.
    above_one = next((s for s in alc if int(s["raw"]) > (1 if s["phase"] == "playback" else 0)), None)
    once = first
    if first and first["phase"] == "playback" and first["raw"] == "0001":
        once = next((s for s in after if int(s["raw"])), None)
    return dict(
        current_stop=first,
        playback_above_one_stop=above_one,
        playback_one_exception_stop=once,
        first_nonzero_after_accept_ms=(
            round(first["ms"] - accept, 3) if first and first["phase"] == "playback" else None
        ),
        next_observed_alc=after[0] if after else None,
        last_observed_alc_ms=alc[-1]["ms"],
        observed_only=True,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--alc-replay", action="store_true",
                        help="compare ALC stops on recorded dummy-sweep samples only")
    parser.add_argument("results", nargs="+", type=Path)
    args = parser.parse_args()
    for index, path in enumerate(args.results, 1):
        try:
            summary = analyze(json.loads(path.read_text(encoding="utf8")))
            if args.alc_replay:
                summary["alc_replay"] = replay_alc(summary)
        except (ValueError, KeyError, TypeError, OSError):
            parser.error(f"input {index} is unreadable or lacks valid data for this analysis")
        print(json.dumps(summary, allow_nan=False))


if __name__ == "__main__":
    main()
