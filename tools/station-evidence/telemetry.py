"""Bounded, redacted, offline projection of one Linkwise journal. See README.md."""
import argparse
from collections import Counter
from datetime import datetime, timedelta
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
import sys
from uuid import UUID

NAME = "linkwise-telemetry-v1.json"
PENDING = re.compile(r"\." + re.escape(NAME) + r"\.[0-9a-f]{64}\.pending")
SCHEMA = "linkwise/attempt-telemetry/v1"
MAX_RECORDS = 100_000
MAX_RECORD_BYTES = 16 * 1024 * 1024
STAGES = ("modem_connected", "client_transfer", "cms_accepted",
          "recipient_delivered", "release_confirmed")
OUTCOMES = ("completed", "failed", "timed_out", "aborted", "interrupted",
            "release_unconfirmed")
EVENTS = ("inventory", "collection", "ranking", "preparing", "prepared",
          "authorized", "started", "attempt", "released_on_restart")


def check(condition):
    if not condition:
        raise ValueError("invalid or inconsistent station evidence")


def time_utc(value):
    # Match the RFC3339 UTC form emitted by the station (including nanoseconds).
    check(isinstance(value, str) and re.fullmatch(
        r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,9})?Z", value))
    date, _, fraction = value[:-1].partition(".")
    return datetime.fromisoformat(date + "." + (fraction + "000000")[:6] + "+00:00")


def unique(pairs):
    result = {}
    for key, value in pairs:
        check(key not in result)
        result[key] = value
    return result


def load(path):
    check(not path.is_symlink() and path.is_file())
    with path.open("rb") as stream:
        raw = stream.read(MAX_RECORD_BYTES + 1)
    check(len(raw) <= MAX_RECORD_BYTES)
    return json.loads(raw, object_pairs_hook=unique), sha256(raw).hexdigest()


def files(root):
    check(root.is_dir())
    records = []
    for path in root.iterdir():
        if path.suffix == ".json":
            check(re.fullmatch(r"[0-9]{20}", path.stem) and len(records) < MAX_RECORDS)
            records.append(path)
    check(records)
    return sorted(records)


def check_terminal(data):
    # OLM v1 writes interrupted attempts from the active restart record.
    # Failed cleanup can supersede a successful local transfer.
    outcome = data["outcome"]
    check(outcome in OUTCOMES)
    check(all(type(data[k]) is bool or data[k] is None for k in STAGES))
    if outcome == "interrupted":
        check(all(data[k] is None for k in STAGES))
        return
    expected_release = outcome != "release_unconfirmed"
    check(data["release_confirmed"] is expected_release)
    if outcome == "completed":
        check(data["client_transfer"] is True)
    if data["client_transfer"] is True:
        check(data["modem_connected"] is True and outcome in ("completed", "release_unconfirmed"))


def project(root, as_of, keep_seconds, max_rows):
    check(1 <= max_rows <= 25000 and 1 <= keep_seconds <= 366 * 86400)
    at = time_utc(as_of)
    cutoff = at - timedelta(seconds=keep_seconds)
    paths = files(root)
    starts, finals = {}, {}
    profile = None
    for index, path in enumerate(paths, 1):
        check(int(path.stem) == index)
        record, digest = load(path)
        check(type(record["version"]) is int and record["version"] == 1)
        check(isinstance(record["profile_id"], str) and record["profile_id"])
        if profile is None:
            profile = record["profile_id"]
        check(profile == record["profile_id"])
        when = time_utc(record["at"])
        check(when <= at)
        event = record["event"]
        kind = event["type"]
        check(kind in EVENTS)
        if kind not in ("started", "attempt"):
            continue
        data = event["data"]["attempt"] if kind == "started" else event["data"]
        key = UUID(data["attempt_id"])
        check(key.int != 0)
        started = time_utc(data["started_at"])
        check(started <= when and type(data["simulated"]) is bool)
        identity = (started, data["simulated"])
        if kind == "started":
            check(key not in starts and data["outcome"] == "active")
            check(data.get("ended_at") is None and all(data.get(k) is None for k in STAGES))
            starts[key] = identity
            continue
        check(starts.get(key) == identity and key not in finals)
        ended = time_utc(data["ended_at"])
        check(started <= ended <= when)
        check_terminal(data)
        # Allowlist only. No arbitrary labels, addresses, credentials, payload or diagnostics.
        row = {k: data[k] for k in STAGES}
        row.update(simulated=data["simulated"], outcome=data["outcome"],
                   ended_at=data["ended_at"], record_sha256=digest)
        finals[key] = (ended, index, row)
    check(files(root) == paths)
    fresh = sorted((end, i, row) for end, i, row in finals.values() if cutoff < end <= at)
    retained = [row for _, _, row in fresh[-max_rows:]]
    groups = {}
    for simulated in (True, False):
        subset = [r for r in retained if r["simulated"] == simulated]
        counts = {}
        for field in STAGES:
            known = Counter(r[field] for r in subset)
            counts[field] = {"yes": known[True], "no": known[False], "unknown": known[None]}
        groups["simulation" if simulated else "non_simulated"] = {
            "total": len(subset), "stages": counts}
    return dict(schema=SCHEMA, as_of=as_of, keep_seconds=keep_seconds, max_rows=max_rows,
                expired=len(finals) - len(fresh), capped=len(fresh) - len(retained),
                unresolved_starts=len(starts) - len(finals), groups=groups, rows=retained)


def pending_name(digest):
    return f".{NAME}.{digest}.pending"


def inspect_cache(directory, report):
    # A dedicated single-writer directory holds one snapshot and at most
    # one complete interrupted write. Never guess ownership of partial files.
    check(os.name == "posix" and not directory.is_symlink())
    info = directory.stat()
    check(info.st_uid == os.getuid() and not info.st_mode & 0o077)
    pending = None
    for path in directory.iterdir():
        if path.name != NAME:
            check(pending is None and PENDING.fullmatch(path.name))
        info = path.lstat()
        check(stat.S_ISREG(info.st_mode) and info.st_nlink == 1
              and info.st_uid == os.getuid() and stat.S_IMODE(info.st_mode) == 0o600)
        old, digest = load(path)
        check(isinstance(old, dict) and old.keys() == report.keys() and old["schema"] == SCHEMA
              and time_utc(old["as_of"]) <= time_utc(report["as_of"]))
        if path.name != NAME:
            check(path.name == pending_name(digest))
            pending = path
    return pending


def publish(directory, report):
    check(os.name == "posix" and not directory.is_symlink())
    directory.mkdir(mode=0o700, exist_ok=True)
    blob = (json.dumps(report, sort_keys=True, separators=(",", ":")) + "\n").encode()
    check(len(blob) <= MAX_RECORD_BYTES)
    pending = inspect_cache(directory, report)
    if pending is not None:
        pending.unlink()
    path = directory / pending_name(sha256(blob).hexdigest())
    out = path.open("xb")
    try:
        with out:
            os.fchmod(out.fileno(), 0o600)
            out.write(blob)
            out.flush()
            os.fsync(out.fileno())
        os.replace(path, directory / NAME)
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    fd = os.open(directory, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("journal", type=Path)
    cli.add_argument("--as-of", required=True, help="UTC cutoff, e.g. 2026-12-14T00:00:00Z")
    cli.add_argument("--keep-seconds", type=int, required=True)
    cli.add_argument("--max-rows", type=int, required=True)
    mode = cli.add_mutually_exclusive_group()
    mode.add_argument("--cache", type=Path, help="refresh only the private derived snapshot")
    mode.add_argument("--verify", type=Path, help="compare an existing snapshot without writing")
    args = cli.parse_args()
    try:
        if args.cache:
            check(args.journal.resolve() not in [args.cache.resolve(), *args.cache.resolve().parents])
        report = project(args.journal, args.as_of, args.keep_seconds, args.max_rows)
        if args.verify:
            check(inspect_cache(args.verify, report) is None)
            check(json.dumps(load(args.verify / NAME)[0], sort_keys=True) ==
                  json.dumps(report, sort_keys=True))
        if args.cache:
            publish(args.cache, report)
        print(json.dumps({k: v for k, v in report.items() if k != "rows"}, sort_keys=True))
    except (ValueError, OSError, OverflowError, KeyError, TypeError, AttributeError, RecursionError):
        print("Evidence unavailable or invalid. Do not use a previous snapshot as current.",
              file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
