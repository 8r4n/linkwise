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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("results", nargs="+", type=Path)
    args = parser.parse_args()
    for index, path in enumerate(args.results, 1):
        try:
            summary = analyze(json.loads(path.read_text(encoding="utf8")))
        except (ValueError, KeyError, TypeError, OSError):
            parser.error(f"input {index} is unreadable or lacks unambiguous TX and release data")
        print(json.dumps(summary, allow_nan=False))


if __name__ == "__main__":
    main()
