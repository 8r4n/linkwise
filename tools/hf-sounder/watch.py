"""Follow the existing 20 m and 40 m hourly Kiwi exports. Files only."""

import argparse
import csv
from datetime import datetime, timedelta
import hashlib
import io
import json
import math
import os
from pathlib import Path
import statistics
import sys
import tempfile
import time

UTC = "%Y-%m-%dT%H:%M:%SZ"
WINDOW = timedelta(minutes=6)
CENTERS = {"20m": 14106500, "40m": 7100000}
FIELDS = ("scheduled_utc status center_hz first_utc last_utc sampled valid "
          "max_gap_s p10_dbm median_dbm p90_dbm").split()


def primary(row, slot, now):
    status = row["status"]
    result = dict(scheduled_utc=row["scheduled_utc"], source_status=status)
    if status == "pending":
        if any(row[k] for k in FIELDS[3:]):
            raise ValueError("pending observation has data")
        return dict(result, quality="missing" if now >= slot + WINDOW else "pending")
    if not row["first_utc"]:
        return dict(result, quality="missing")
    first = datetime.strptime(row["first_utc"], UTC)
    last = datetime.strptime(row["last_utc"], UTC)
    levels = [float(row[k]) for k in FIELDS[-3:]]
    # The primary can be valid even if a subsequent offset check failed.
    good = (status in ("complete", "partial", "tuning-error") or status.startswith("error-"))
    if not (good and slot <= first <= last < slot + WINDOW and last <= now
            and 29 <= (last - first).total_seconds() <= 31
            and 30 <= int(row["valid"]) <= int(row["sampled"])
            and 0 <= float(row["max_gap_s"]) <= 1
            and all(map(math.isfinite, levels)) and levels == sorted(levels)):
        return dict(result, quality="excluded")
    return dict(result, quality="used", first_utc=row["first_utc"], last_utc=row["last_utc"],
                valid=int(row["valid"]), p10_dbm=levels[0], median_dbm=levels[1],
                p90_dbm=levels[2])


def summarize(data, center, now):
    reader = csv.DictReader(io.StringIO(data.decode("utf-8")), strict=True)
    if reader.fieldnames != FIELDS:
        raise ValueError("expected scheduled hourly CSV")
    slots = {}
    for row in reader:
        if None in row or None in row.values() or not row["status"]:
            raise ValueError("incomplete observation")
        slot = datetime.strptime(row["scheduled_utc"], UTC)
        channels = slots.setdefault(slot, {})
        hz = int(row["center_hz"])
        if hz in channels:
            raise ValueError("duplicate slot and center")
        channels[hz] = row
    times = sorted(slots)
    if not 1 <= len(times) <= 72 or any(
            b - a != timedelta(hours=1) for a, b in zip(times, times[1:])):
        raise ValueError("expected 1 to 72 consecutive hourly slots")
    visits = []
    for slot in times:
        channels = slots[slot]
        if (set(channels) != {center, center - 2000, center + 2000}
                or len({r["status"] for r in channels.values()}) != 1):
            raise ValueError("wrong channel set or inconsistent visit status")
        visits.append(primary(channels[center], slot, now))
    levels = [v["median_dbm"] for v in visits if v["quality"] == "used"]
    counts = {k: sum(v["quality"] == k for v in visits)
              for k in ("used", "excluded", "missing", "pending")}
    return dict(input_sha256=hashlib.sha256(data).hexdigest(), center_hz=center,
                counts=counts, median_of_medians_dbm=statistics.median(levels) if levels else None,
                visits=visits)


def refresh(inputs, output, now):
    bands = {band: summarize(path.read_bytes(), CENTERS[band], now)
             for band, path in inputs.items()}
    schedule = {band: [v["scheduled_utc"] for v in data["visits"]]
                for band, data in bands.items()}
    deadline = max(datetime.strptime(times[-1], UTC) for times in schedule.values()) + WINDOW
    report = dict(kind="linkwise-passive-v1", schedule=schedule, bandwidth_hz=500,
                  closes_utc=deadline.strftime(UTC), bands=bands)
    if output.exists():
        previous = json.loads(output.read_text(encoding="utf-8"))
        if (not isinstance(previous, dict) or previous.get("kind") != report["kind"]
                or previous.get("schedule") != schedule):
            raise ValueError("output belongs to a different campaign")
        if previous == report:
            return deadline
    temp = None
    try:
        with tempfile.NamedTemporaryFile(dir=output.parent, delete=False) as stream:
            temp = Path(stream.name)
            stream.write((json.dumps(report, sort_keys=True, indent=2, allow_nan=False)
                          + "\n").encode())
            stream.flush()
            os.fsync(stream.fileno())
        temp.replace(output)
    finally:
        if temp and temp.exists():
            temp.unlink()
    return deadline


def follow(inputs, output, watch, clock=datetime.utcnow, sleep=time.sleep):
    if any(path.resolve() == output.resolve() for path in inputs.values()):
        raise ValueError("report cannot replace a survey")
    failures = 0
    deadline = None
    while True:
        now = clock()
        try:
            deadline = refresh(inputs, output, now)
        except (OSError, ValueError, csv.Error, OverflowError) as error:
            if not watch or failures >= 2 or (deadline and now >= deadline):
                raise
            print(f"sounder: {error}, retrying", file=sys.stderr)
            failures += 1
            sleep(min(10, (deadline - now).total_seconds()) if deadline else 10)
            continue
        failures = 0
        if not watch or now >= deadline:
            return
        sleep(min(30, (deadline - now).total_seconds()))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--20m", dest="twenty", type=Path, required=True)
    parser.add_argument("--40m", dest="forty", type=Path, required=True)
    parser.add_argument("--watch", action="store_true", help="refresh through the last slot")
    parser.add_argument("output", type=Path, help="dedicated campaign JSON file")
    args = parser.parse_args()
    try:
        follow({"20m": args.twenty, "40m": args.forty}, args.output, args.watch)
    except (OSError, ValueError, csv.Error, OverflowError) as error:
        sys.exit(f"sounder: {error}")


if __name__ == "__main__":
    main()
