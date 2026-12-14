#!/usr/bin/env python3
"""Offline review of ordered BW500 ACK-loss trials. See the adjacent README."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

CASES = {"stock": "linkwise-caller", "linkwise": "linkwise-responder"}
KINDS = ("intermediate", "final")
SAMPLES = {
    "stock": {"intermediate": (20000, 27000), "final": (27000, 35000)},
    "linkwise": {"intermediate": (16416, 16416), "final": (22560, 22560)},
}
# Default non-random fixture from Trial.exchange_payloads, by receiving role.
PART = bytes(range(200))
STREAMS = (b"F> 79\r", PART + PART[::-1])
HASHES = [sha256(data).hexdigest() for data in STREAMS]


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def unique(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs), "duplicate JSON key")
    return result


def read(path, limit):
    require(path.is_file() and not path.is_symlink(), "missing or linked evidence")
    with path.open("rb") as source:
        data = source.read(limit + 1)
    require(len(data) <= limit, "evidence too large")
    return data


def identify(m):
    require(isinstance(m, dict), "invalid record")
    sides = [side for side in CASES if m["drop_" + side + "_ack"] is not None]
    require(len(sides) == 1, "expected one ACK impairment")
    side = sides[0]
    kind = m["drop_" + side + "_ack"]
    require(m["case"] == CASES[side] and kind in KINDS, "invalid role or ACK")
    require(m["bandwidth"] == 500 and m["payload_length"] == 200 and
            m["reply_length"] == 6 and m["verify_disconnect"] is True and
            m["verify_reconnect"] is False, "unsupported exchange settings")
    for key in ("stock_binary_seed", "late_caller_write_delay", "through_level",
                "hf_snr_db", "stock_awgn_db_3khz", "linkwise_awgn_db_3khz",
                "replacement_pcm_sha256", "rate_reply_pcm_sha256"):
        require(m[key] is None, "unsupported additional impairment or mode")
    require("bw500_tone_profile_sha256" not in m and m["pace_virtual"] is False and
            m["corrupt_double_once"] is None and m["corrupt_stock_first"] is False and
            m["corrupt_stock_after_prefix"] is False and m["drop_reconnect_offer"] is False,
            "unsupported extended receiver or fault")
    require(m["disconnect_from"] in ("caller", "responder") and
            isinstance(m["callsigns"], list) and len(m["callsigns"]) == 2 and
            all(isinstance(v, str) and v for v in m["callsigns"]), "incomplete endpoints")
    for key in ("modem_sha256", "profile_sha256"):
        require(isinstance(m[key], str) and re.fullmatch("[a-f0-9]{64}", m[key]),
                "missing candidate digest")
    return side, kind


def inspect_pass(folder, m, side, kind):
    require(m["phase"] == "disconnect" and m["fault_injected"] is True and
            m["rate_reply_injected"] is False and "reason" not in m, "inconsistent pass")
    require(isinstance(m["disconnect_confirmed"], list) and
            len(m["disconnect_confirmed"]) == 2 and
            all(v is True for v in m["disconnect_confirmed"]), "unconfirmed close")
    require(m["expected_sha256"] == m["received_sha256"] == HASHES and
            m["received_lengths"] == [6, 400], "stream manifest mismatch")
    for role, expected in enumerate(STREAMS):
        require(read(folder / f"received-{role}.bin", 400) == expected, "stream mismatch")
    drop = read(folder / "dropped.f32", 35000 * 4)
    low, high = SAMPLES[side][kind]
    require(len(drop) % 4 == 0 and low <= len(drop) // 4 <= high, "wrong drop length")
    trace = read(folder / "transcript.log", 8 * 1024 * 1024)
    log = trace.decode("utf-8").splitlines()
    messages = [parts[1] for line in log if len(parts := line.split(maxsplit=1)) == 2]
    events = [line for line in messages if line.startswith("FAULT ")]
    peer = "Linkwise" if side == "linkwise" else "stock"
    require(len(events) == 1 and re.fullmatch(
        rf"FAULT withheld {peer} {kind} acknowledgment [0-9]+", events[0]),
        "injection log mismatch")
    index = int(events[0].split()[-1])
    original = read(folder / f"responder-{index:02}.f32", 35000 * 4)
    require(original == drop, "dropped audio differs from logged burst")
    ordered = [f"responder burst {index} {len(drop) // 4}", events[0],
               "PASS 200 + 6 + 200 exact bytes"]
    require([line for line in messages if line in ordered] == ordered and
            not any(line.startswith(("FAIL ", "BLOCKED ", "BENCH FAULT ", "AUDIO FAULT "))
                    for line in messages), "incomplete or conflicting transcript")
    return sha256(trace).hexdigest(), sha256(drop).hexdigest()


def review(folders):
    rows = {f"{side}-{kind}": {"attempts": 0, "current": 0, "longest": 0}
            for side in CASES for kind in KINDS}
    attempts, seen, traces = [], set(), set()
    candidate = None
    for number, folder in enumerate(folders, 1):
        require(not folder.is_symlink() and folder.resolve() not in seen, "repeated or linked trial")
        seen.add(folder.resolve())
        raw = read(folder / "result.json", 1024 * 1024)
        m = json.loads(raw, object_pairs_hook=unique)
        side, kind = identify(m)
        frozen = {k: m[k] for k in ("modem_sha256", "profile_sha256", "callsigns",
                                    "pace_virtual", "disconnect_from", "stock_bridge_base")}
        if candidate is None:
            candidate = frozen
        require(frozen == candidate, "mixed candidate or route")
        result = m["result"]
        require(result in ("pass", "blocked", "fail", "bench fault"), "unknown outcome")
        name = f"{side}-{kind}"
        row = rows[name]
        row["attempts"] += 1
        item = {"number": number, "row": name, "result": result,
                "manifest_sha256": sha256(raw).hexdigest()}
        if result == "pass":
            transcript, drop = inspect_pass(folder, m, side, kind)
            require(transcript not in traces, "repeated pass transcript")
            traces.add(transcript)
            item.update(transcript_sha256=transcript, dropped_sha256=drop)
            row["current"] += 1
            row["longest"] = max(row["longest"], row["current"])
        else:
            row["current"] = 0
        attempts.append(item)
    require(candidate is not None, "empty review")
    return {"scope": "bw500-ack-artifacts-only", "sign_off": False,
            "modem_sha256": candidate["modem_sha256"], "profile_sha256": candidate["profile_sha256"],
            "rows": rows, "attempts": attempts}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trials", nargs="+", type=Path, help="trial folders in acquisition order")
    try:
        print(json.dumps(review(parser.parse_args().trials), indent=2))
    except (KeyError, TypeError, ValueError, OSError, RecursionError, RuntimeError):
        sys.exit("Review incomplete. Check attempt order, candidate, settings and original artifacts.")
