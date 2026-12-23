"""Prepare or score a one-way BW500 campaign. No radio or playback commands."""
import argparse
import csv
from datetime import datetime, timedelta
import fcntl
import io
import json
import math
import os
from pathlib import Path
import re
import secrets
import statistics
import struct
import subprocess
import sys
import tempfile
import time

import bracket
import wwvb_time
from analysis import PROFILE, RATE, SIZES, analyze, decode, digest, generate, read_audio
from watch import UTC

BANDS = {"80m": (3500000, 4000000), "40m": (7000000, 7300000),
         "20m": (14000000, 14350000), "10m": (28000000, 29700000)}
VALID = ("exact", "detected_only", "miss")
FAULTS = (OSError, ValueError, KeyError, TypeError, OverflowError, EOFError,
          subprocess.SubprocessError, Warning, AttributeError, IndexError, struct.error)


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def power_observations(proof):
    """Keep missing watts distinct from zero and radio control settings."""
    forward, reflected = proof.get("forward_w"), proof.get("reflected_w")
    for value in (forward, reflected):
        if value is not None:
            require(type(value) in (int, float) and math.isfinite(value) and value >= 0,
                    "invalid power readings")
    if forward is not None:
        require(forward > 0 and (reflected is None or reflected <= forward),
                "invalid power readings")
    values = dict(forward_w=forward, reflected_w=reflected)
    setting = proof.get("power_setting")
    if setting is not None:
        require(isinstance(setting, str) and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9 ._/-]{0,47}", setting),
                "invalid power setting label")
        values["power_setting"] = setting
    return values


def save(path, data):
    """Replace a derived file atomically in a private campaign directory."""
    if not isinstance(data, str):
        data = json.dumps(data, sort_keys=True, indent=2, allow_nan=False) + "\n"
    fd, tmp = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def stamp(text):
    return datetime.strptime(text, UTC)


def instant(text):
    require(text.endswith("Z"), "UTC time required")
    value = datetime.fromisoformat(text[:-1])
    require(value.tzinfo is None, "invalid UTC")
    return value


def prepare(root, binary, token=None, level=1, source=None):
    token = token or "H" + secrets.token_hex(4).upper()
    require(re.fullmatch("[A-Z0-9]{9}", token), "invalid reference ID")
    directory = root / "references" / token
    directory.mkdir(parents=True, exist_ok=False)
    if source:
        data = source.read_bytes()
        _, x = read_audio(data, reference=True)
        report = decode(binary, data, len(x))
        frames = report["bw500_data_frames"]
        require(len(frames) == 1, "need one complete native frame")
        frame = frames[0]
        require(frame["level"] in SIZES and
                len(bytes.fromhex(frame["payload_hex"])) == SIZES[frame["level"]],
                "unexpected source payload")
        oracle = dict(expected={k: frame[k] for k in ("level", "payload_hex", "control")},
                      samples=len(x), sha256=digest(data), binary_sha256=digest(binary.read_bytes()),
                      verification=report)
    else:
        data, oracle = generate(binary, token, level)
    require(2 * RATE <= oracle["samples"] < 20 * RATE, "invalid burst duration")
    (directory / "reference.wav").write_bytes(data)
    save(directory / "oracle.json", oracle)
    return token


def schedule(plan):
    require(plan["kind"] in ("synthetic", "conducted", "field"), "invalid evidence class")
    slots = plan["slots"]
    require(isinstance(slots, list) and 1 <= len(slots) <= 432, "invalid slot count")
    seen = set()
    times = []
    for slot in slots:
        token = slot["token"]
        require(re.fullmatch("[A-Z0-9]{9}", token) and token not in seen, "invalid or duplicate token")
        seen.add(token)
        times.append(stamp(slot["utc"]))
        low, high = BANDS[slot["band"]]
        center = slot["center_hz"]
        require(type(center) is int and low + 250 <= center <= high - 250, "band mismatch")
        nodes = slot["receivers"]
        require(isinstance(nodes, list) and 1 <= len(nodes) <= 10 and
                len(nodes) == len(set(nodes)) and all(re.fullmatch("R[0-9]{2}", n)
                                                      for n in nodes), "invalid or duplicate receiver")
    require(times == sorted(times) and times[-1] - times[0] < timedelta(hours=72),
            "slots must be ordered within 72 hours")
    return slots


def load_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def verify_timing(base, receipt, meta, slot):
    timing = receipt.get("timing", "WWV-Starlink")
    require(timing in ("WWVB", "WWV-Starlink") and meta.get("timing") == timing and
            receipt["slot"] == slot and receipt["receiver"] == meta["receiver"] and
            bracket.ucsd(receipt["host"]) and meta["kind"] == "field", "missing timing session")
    raw = (base / "trace.json").read_bytes()
    summary = (base / "calibration.json").read_bytes()
    require(digest(raw) == receipt["trace_sha256"] and
            digest(summary) == receipt["calibration_sha256"], "timing evidence changed")
    calibrate = wwvb_time.field_result if timing == "WWVB" else bracket.field_result
    fit = calibrate(json.loads(raw), bracket.epoch_seconds(stamp(slot["utc"])),
                    slot["center_hz"], receipt["residual_bound_ms"])
    require(fit == json.loads(summary) and meta["start_utc"] == fit["start_utc"] and
            meta["uncertainty_ms"] == fit["uncertainty_ms"] and meta["low_hz"] == 300 and
            meta["high_hz"] == 2600, "timing calibration mismatch")
    if timing == "WWVB":
        return dict(timing=timing, wwvb_before_utc=fit["before"]["utc"],
                    wwvb_after_utc=fit["after"]["utc"], wwvb_slip_ms=fit["sample_slip_ms"],
                    calibration_sha256=receipt["calibration_sha256"], trace_sha256=receipt["trace_sha256"])
    return dict(wwv_before_ms=fit["before"]["delay_ms"], wwv_after_ms=fit["after"]["delay_ms"],
                wwv_effective_ms=fit["effective_delay_ms"], wwv_slip_ms=fit["sample_slip_ms"],
                calibration_sha256=receipt["calibration_sha256"], trace_sha256=receipt["trace_sha256"])


def observation(root, slot, node, kind, binary, binary_hash, now):
    token = slot["token"]
    ref_dir = root / "references" / token
    visit = root / "visits" / token
    base = visit / node
    row = dict(token=token, utc=slot["utc"], receiver=node, band=slot["band"],
               center_hz=slot["center_hz"], kind=kind)
    deadline = stamp(slot["utc"]) + timedelta(minutes=6)
    if now < stamp(slot["utc"]):
        return dict(row, outcome="pending")
    # Only a completed sidecar commits a capture. Never score partial writes.
    try:
        oracle = load_json(ref_dir / "oracle.json")
        frames = oracle["verification"]["bw500_data_frames"]
        require(len(frames) == 1 and all(
            frames[0][key] == oracle["expected"][key]
            for key in ("level", "payload_hex", "control")), "oracle mismatch")
        reference = (ref_dir / "reference.wav").read_bytes()
        require(oracle["sha256"] == digest(reference), "reference hash mismatch")
        row.update(level=oracle["expected"]["level"], reference_sha256=oracle["sha256"])
        marker = root / "listening" / node / (token + ".json")
        receipt = load_json(marker) if marker.exists() else None
        if receipt and receipt["state"] == "failed" and bracket.ucsd(receipt["host"]):
            return dict(row, outcome="excluded", reason=receipt["reason"])
        if not (visit / "proof.json").is_file() or not (base / "capture.json").is_file():
            return dict(row, outcome="missing" if now >= deadline else "pending",
                        reason="missing proof or capture")
        proof_bytes = (visit / "proof.json").read_bytes()
        meta_bytes = (base / "capture.json").read_bytes()
        proof, meta = json.loads(proof_bytes), json.loads(meta_bytes)
        require(proof["kind"] == meta["kind"] == kind and
                proof["token"] == meta["token"] == token and meta["receiver"] == node,
                "wrong evidence identity")
        require(proof["confirmed"] is True and proof["reference_sha256"] == oracle["sha256"]
                and proof["center_hz"] == slot["center_hz"], "unconfirmed or mismatched source")
        start = instant(proof["start_utc"])
        stop = instant(proof["end_utc"])
        require(abs((start - stamp(slot["utc"])).total_seconds()) <= 2 and
                abs((stop - start).total_seconds() - oracle["samples"] / RATE) <= 0.05
                and stop <= now, "RF timing mismatch")
        if kind != "synthetic":
            monitor = (visit / "monitor.wav").read_bytes()
            require(proof["release_verified"] is True and
                    proof["armed_monitor"] is True and proof["continuous"] is True and
                    digest(monitor) == proof["monitor_sha256"] != oracle["sha256"],
                    "invalid local monitor or release evidence")
            row.update(power_observations(proof), monitor_sha256=proof["monitor_sha256"])
        require(meta["mode"] == "USB" and meta["dial_hz"] + 1500 == slot["center_hz"]
                and 0 <= meta["low_hz"] <= 1240 and 1760 <= meta["high_hz"] <= 6000,
                "passband or tuning mismatch")
        require(meta["continuous"] is True and meta["overload"] is False and
                meta["fixed_gain"] is True and 0 <= meta["uncertainty_ms"] <= 250,
                "gap, overload, variable gain or uncertain time")
        origin = instant(meta["start_utc"])
        offset = round((start - origin).total_seconds() * 1000)
        audio = (base / "audio.wav").read_bytes()
        require(meta["sha256"] == digest(audio), "capture hash mismatch")
        require(meta["sha256"] != row.get("monitor_sha256"), "reused local monitor")
        if receipt is not None:
            require(receipt["state"] == "recorded" and receipt["sha256"] == meta["sha256"],
                    "incomplete or unconfirmed receiver session")
        if (meta.get("timing") in ("WWVB", "WWV-Starlink") or
                receipt and bracket.ucsd(receipt["host"]) or (base / "calibration.json").exists()):
            require(receipt is not None, "timing receipt missing")
            row.update(verify_timing(base, receipt, meta, slot))
        row.update(capture_sha256=meta["sha256"], offset_ms=offset,
                   proof_sha256=digest(proof_bytes),
                   metadata_sha256=digest(meta_bytes))
        key = digest(json.dumps([row, binary_hash, PROFILE, oracle], sort_keys=True).encode())
        cache = root / "results" / (key + ".json")
        if not cache.exists():
            # Evidence may arrive before a recording window has closed.
            if now < stop + timedelta(seconds=30):
                return dict(row, outcome="pending")
            if kind != "synthetic":
                # The monitor is a dedicated, independently recorded 48 kHz clip.
                _, samples = read_audio(monitor, reference=True)
                local = decode(binary, monitor, len(samples))
                require(any(all(f[k] == oracle["expected"][k] for k in
                                ("level", "control", "payload_hex"))
                            for f in local["bw500_data_frames"]), "local RF decode mismatch")
            result = analyze(binary, reference, oracle, audio, offset,
                             headroom=row.get("timing") == "WWVB")
            if kind != "synthetic":
                result["monitor_decoder"] = local
            save(cache, result)
        result = load_json(cache)
        require(result["outcome"] in VALID and result["profile"] == PROFILE,
                "invalid cached analysis")
        return dict(row, clock_uncertainty_ms=meta["uncertainty_ms"], outcome=result["outcome"], detected=result["detection"]["detected"],
                    score=result["detection"]["score"], offset_hz=result["detection"]["offset_hz"],
                    snr_db=result["signal"]["snr_db"], details=cache.name)
    except FAULTS as exc:
        return dict(row, outcome="excluded", reason=f"{type(exc).__name__}: {exc}")


def wilson(hits, total):
    """95% reference interval under a binomial model, undefined with no trials."""
    if not total:
        return None
    z = 1.95996398454
    center = hits + z * z / 2
    half = z * math.sqrt(hits * (1 - hits / total) + z * z / 4)
    return [max(0., (center - half) / (total + z * z)),
            min(1., (center + half) / (total + z * z))]


def aggregate(rows):
    groups = {}
    for row in rows:
        key = (row["receiver"], row["band"], row["utc"][:13], row.get("level"),
               row.get("forward_w"), row.get("power_setting"))
        groups.setdefault(key, []).append(row)
    for (receiver, band, hour, level, power, setting), group in groups.items():
        counts = {k: sum(r["outcome"] == k for r in group)
                  for k in (*VALID, "excluded", "missing", "pending")}
        total = sum(counts[k] for k in VALID)
        snrs = [r["snr_db"] for r in group if r.get("snr_db") is not None]
        yield dict(receiver=receiver, band=band, utc_hour=hour, level=level,
                   forward_w=power, power_setting=setting, valid=total, counts=counts, snr_count=len(snrs),
                   median_snr_db=statistics.median(snrs) if snrs else None,
                   detector_hits=sum(r.get("detected", False) for r in group),
                   wilson95_independent=wilson(counts["exact"], total),
                   delivery=counts["exact"] / total if total else None)


def publish(root, plan, rows, binary_hash):
    groups = list(aggregate(rows))
    data = io.StringIO()
    fields = sorted(set().union(*(r.keys() for r in rows)))
    writer = csv.DictWriter(data, fields, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    save(root / "observations.csv", data.getvalue())
    lines = [f"# BW500 campaign · {plan['kind']}", "",
             "| UTC hour | Receiver | Band | Level | Setting | Forward W | Exact / valid | Detected only | Miss | Excluded | Missing | Pending | Median SNR (dB) |",
             "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for g in groups:
        c = g["counts"]
        snr = g["median_snr_db"]
        lines.append("| " + " | ".join(map(str, [
            g["utc_hour"], g["receiver"], g["band"], g["level"] or "—",
            g["power_setting"] or "—", g["forward_w"] or "—", f"{c['exact']} / {g['valid']}", c["detected_only"],
            c["miss"], c["excluded"], c["missing"], c["pending"],
            "—" if snr is None else round(snr, 2)])) + " |")
    lines.extend(["", "A zero denominator means no valid observation. "
                  "SNR is estimated in 500 Hz. Reported Wilson intervals in JSON assume "
                  "independent trials. Shared fading may make those intervals too narrow."])
    save(root / "report.md", "\n".join(lines) + "\n")
    save(root / "report.json", dict(plan=plan, decoder_sha256=binary_hash,
                                     profile=PROFILE, observations=rows, hourly=groups))


def run(root, binary, watch=False, clock=datetime.utcnow, sleep=time.sleep):
    plan = load_json(root / "plan.json")
    slots = schedule(plan)
    binary_hash = digest(binary.read_bytes())
    seen = set()
    for slot in slots:
        reference = root / "references" / slot["token"] / "oracle.json"
        if reference.exists():
            try:
                identity = load_json(reference)["sha256"]
                require(isinstance(identity, str), "invalid digest")
            except FAULTS:
                continue  # observation() records the exclusion per receiver
            require(identity not in seen, "duplicate reference in campaign")
            seen.add(identity)
    (root / "results").mkdir(exist_ok=True)
    with (root / "worker.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        pinned = root / "results" / "plan.json"
        if pinned.exists():
            require(load_json(pinned) == plan, "campaign changed, use a new directory")
        else:
            save(pinned, plan)
        previous = None
        closed = {}
        started = time.monotonic()
        end = stamp(slots[-1]["utc"]) + timedelta(minutes=6)
        while True:
            now = clock()
            require(time.monotonic() - started < 73 * 3600, "clock stalled")
            require(load_json(root / "plan.json") == plan, "campaign changed")
            rows = []
            for slot in slots:
                deadline = stamp(slot["utc"]) + timedelta(minutes=6)
                for node in slot["receivers"]:
                    key = slot["token"], node
                    if key in closed:
                        rows.append(closed[key])
                        continue
                    row = observation(root, slot, node, plan["kind"], binary, binary_hash, now)
                    if now >= deadline:
                        closed[key] = row
                    rows.append(row)
            if rows != previous:
                publish(root, plan, rows, binary_hash)
                previous = rows
            if not watch or now >= end:
                return rows
            sleep(min(15, (end - now).total_seconds()))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--binary", type=Path, required=True)
    sub = parser.add_subparsers(dest="command", required=True)
    make = sub.add_parser("prepare")
    make.add_argument("--token")
    options = make.add_mutually_exclusive_group()
    options.add_argument("--level", type=int, choices=SIZES, default=1)
    options.add_argument("--source", type=Path, help="existing single-frame reference WAV")
    worker = sub.add_parser("run")
    worker.add_argument("--watch", action="store_true")
    args = parser.parse_args()
    os.umask(0o077)
    try:
        if args.command == "prepare":
            print(prepare(args.root, args.binary, args.token, args.level, args.source))
        else:
            rows = run(args.root, args.binary, args.watch)
            print(len(rows), "receiver observations")
    except FAULTS as exc:
        sys.exit(f"sounder: {exc}")


if __name__ == "__main__":
    main()
