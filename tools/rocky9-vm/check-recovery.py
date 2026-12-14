#!/usr/bin/env python3
"""Compare protected Linkwise state in two private, offline Rocky guest snapshots."""

import argparse
from datetime import datetime
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import stat
import sys
from uuid import UUID


class Mismatch(Exception):
    """A safe summary, without guest records, account details or private paths."""


def require(ok, message):
    if not ok:
        raise Mismatch(message)


def guest_path(root, guest, directory=False):
    """Resolve absolute guest paths inside an offline tree without following links."""
    require(guest.anchor == "/" and ".." not in guest.parts, "unsafe guest path")
    path = root
    for part in guest.parts[1:]:
        path = path / part
        require(not path.is_symlink(), "unexpected symlink in protected state")
    require(path.is_dir() if directory else path.is_file(), "missing protected file or directory")
    return path


def metadata(path):
    info = path.stat()
    return info.st_uid, info.st_gid, stat.S_IMODE(info.st_mode)


def versioned_json(path):
    def unique_fields(items):
        obj = dict(items)
        require(len(obj) == len(items), "duplicate JSON field")
        return obj

    def invalid_constant(_):
        raise Mismatch("invalid JSON number")

    raw = path.read_bytes()
    data = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_fields,
                      parse_constant=invalid_constant)
    require(isinstance(data, dict) and type(data.get("version")) is int and data["version"] == 1,
            "expected a version 1 record")
    return data, (metadata(path), hashlib.sha256(raw).digest())


def check_timestamp(value):
    # Chrono writes RFC 3339, including nanoseconds. Python 3.8 cannot parse
    # arbitrary fractional precision or Z, so validate those parts separately.
    require(isinstance(value, str) and re.fullmatch(
        r"\d{4}-\d{2}-\d{2}[Tt ]\d{2}:\d{2}:(?:[0-5]\d|60)"
        r"(?:\.\d+)?(?:[Zz]|[+-](?:[01]\d|2[0-3]):[0-5]\d)", value, re.ASCII),
        "invalid journal timestamp")
    datetime.fromisoformat(value[:16])  # Calendar date, hour and minute.


def check_event(event):
    # Match the adjacently tagged Event in rust/src/olm.rs. Only the unit
    # variant can omit data. No journal operation is executed during recovery.
    error = "invalid journal event"
    require(isinstance(event, dict), error)
    tag, data = event.get("type"), event.get("data")
    if tag == "released_on_restart":
        require(data is None, error)
        return
    require(isinstance(data, dict), error)

    def fields(obj, **types):
        require(isinstance(obj, dict), error)
        for key, kind in types.items():
            value = obj.get(key)
            if kind is UUID:
                require(isinstance(value, str), error)
                UUID(value)
            elif kind is datetime:
                check_timestamp(value)
            else:
                require(type(value) is kind, error)
                if kind is int:
                    require(0 <= value < 2**64, error)

    if tag == "collection":
        for key in ("snapshot_id", "error"):
            require(data.get(key) is None or isinstance(data[key], str), error)
    elif tag == "inventory":
        fields(data, id=str, retrieved_at=datetime, data=dict)
        fields(data["data"], version=int, source=str, as_of=datetime, complete=bool, channels=list)
    elif tag == "ranking":
        fields(data, id=UUID, evaluated_at=datetime, method=str, decision=dict, entries=list)
        decision = data["decision"]
        action = decision.get("action")
        if action == "select":
            fields(decision, channel_id=str)
        elif action == "wait":
            fields(decision, reason=str)
        else:
            require(action == "no_route", error)
    elif tag in ("preparing", "prepared"):
        fields(data, id=UUID, ranking_id=UUID, channel_id=str)
        if tag == "prepared":
            fields(data, state_revision=int)
    elif tag == "authorized":
        fields(data, id=UUID, prepared_id=UUID)
    elif tag in ("started", "attempt"):
        if tag == "started":
            fields(data, prepared_id=UUID, grant_id=UUID, attempt=dict)
            data = data["attempt"]
        fields(data, attempt_id=UUID, ranking_id=UUID, channel_id=str, gateway=str,
               inventory_snapshot_id=str, state_revision=int, started_at=datetime,
               outcome=str, simulated=bool, scenario_id=str)
        if data.get("ended_at") is not None:
            check_timestamp(data["ended_at"])
        require(data["outcome"] in ("active", "completed", "failed", "timed_out", "aborted",
                                    "interrupted", "release_unconfirmed"), error)
    else:
        raise Mismatch(error)


def local_identity(root):
    def entry(source, size):
        path = guest_path(root, PurePosixPath("/etc") / source)
        rows = [row.split(":") for row in path.read_text(encoding="utf-8").splitlines()
                if row.startswith("linkwise-mail:")]
        require(len(rows) == 1 and len(rows[0]) == size, "missing or ambiguous local mail identity")
        return rows[0]

    _, _, uid, gid, _, home, shell = entry("passwd", 7)
    _, _, group, members = entry("group", 4)
    require(uid.isascii() and uid.isdecimal() and int(uid) > 0 and
            gid.isascii() and gid.isdecimal() and int(gid) > 0 and gid == group and
            home == "/var/lib/linkwise-mail" and shell in ("/sbin/nologin", "/usr/sbin/nologin"),
            "incompatible local mail identity")
    return uid, gid, home, shell, sorted(members.split(","))


def snapshot(root, profile):
    _, config = versioned_json(guest_path(root, PurePosixPath("/etc/linkwise/station.json")))
    settings, station = versioned_json(guest_path(root, profile))
    require(isinstance(settings.get("journal_dir"), str) and settings["journal_dir"],
            "invalid station manager profile")
    journal_path = profile.parent / settings["journal_dir"]
    journal = guest_path(root, journal_path, directory=True)
    state = {
        "mail identity": local_identity(root),
        "native station configuration": config,
        "station manager profile": station,
        "journal ownership or mode": metadata(journal),
    }
    names = sorted(path.name for path in journal.iterdir() if path.suffix == ".json")
    require(names, "empty station journal")
    records = []
    for index, name in enumerate(names, 1):
        require(name == f"{index:020}.json", "unexpected or missing journal sequence")
        record, digest = versioned_json(guest_path(root, journal_path / name))
        require(isinstance(record.get("profile_id"), str), "invalid station journal record")
        check_timestamp(record.get("at"))
        check_event(record.get("event"))
        records.append(digest)
    return state, records


def compare(before, after, profile):
    require(not before.samefile("/") and not after.samefile("/"), "expected offline snapshots")
    require(not before.samefile(after), "two different snapshot roots are required")
    original, records = snapshot(before, profile)
    restored, current = snapshot(after, profile)
    for key, value in original.items():
        require(value == restored[key], f"changed {key}")
    require(current[:len(records)] == records, "station journal was truncated or rewritten")
    return len(records), len(current) - len(records)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path, help="read-only guest root before the attempted upgrade")
    parser.add_argument("after", type=Path, help="independent guest root after recovery")
    parser.add_argument("--profile", required=True, type=PurePosixPath,
                        help="absolute guest path of the LINKWISE_OLM_CONFIG profile")
    args = parser.parse_args()
    try:
        counts = compare(args.before, args.after, args.profile)
    except Mismatch as error:
        print(f"Recovery check failed: {error}", file=sys.stderr)
        return 1
    except (OSError, ValueError, RecursionError):
        print("Recovery check failed: unreadable or malformed snapshot data", file=sys.stderr)
        return 1
    print(f"Mail identity and station files preserved. Journal records retained {counts[0]}, appended {counts[1]}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
