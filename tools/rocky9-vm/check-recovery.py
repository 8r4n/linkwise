#!/usr/bin/env python3
"""Compare protected Linkwise state in two private, offline Rocky guest snapshots."""

import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import stat
import sys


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

    raw = path.read_bytes()
    data = json.loads(raw, object_pairs_hook=unique_fields)
    require(isinstance(data, dict) and type(data.get("version")) is int and data["version"] == 1,
            "expected a version 1 record")
    return data, (metadata(path), hashlib.sha256(raw).digest())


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
        require(isinstance(record.get("profile_id"), str) and
                isinstance(record.get("at"), str) and "event" in record,
                "invalid station journal record")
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
