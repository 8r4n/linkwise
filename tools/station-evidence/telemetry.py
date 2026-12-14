"""Bounded, redacted, offline projection of one Linkwise journal. See README.md."""
import argparse
from collections import Counter
from datetime import datetime, timedelta
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sys
import tempfile
from uuid import UUID

NAME = "linkwise-telemetry-v1.json"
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
            starts[key] = identity
            continue
        check(starts.get(key) == identity and key not in finals)
        ended = time_utc(data["ended_at"])
        check(started <= ended <= when and data["outcome"] in OUTCOMES)
        check(all(type(data[k]) is bool or data[k] is None for k in STAGES))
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


def publish(directory, report):
    check(os.name == "posix" and not directory.is_symlink())
    directory.mkdir(mode=0o700, exist_ok=True)
    info = directory.stat()
    check(info.st_uid == os.getuid() and not info.st_mode & 0o077)
    target = directory / NAME
    check(not target.is_symlink())
    if target.exists():
        old, _ = load(target)
        check(old["schema"] == SCHEMA and time_utc(old["as_of"]) <= time_utc(report["as_of"]))
    blob = (json.dumps(report, sort_keys=True, separators=(",", ":")) + "\n").encode()
    check(len(blob) <= MAX_RECORD_BYTES)
    with tempfile.TemporaryDirectory(dir=directory) as tmp:
        path = Path(tmp) / NAME
        with path.open("xb") as out:
            os.fchmod(out.fileno(), 0o600)
            out.write(blob)
            out.flush()
            os.fsync(out.fileno())
        os.replace(path, target)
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
