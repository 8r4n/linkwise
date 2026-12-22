"""Rank receive-only observation opportunities from local, time-stamped evidence."""
import argparse
import csv
from datetime import datetime, timedelta
import io
import os
from pathlib import Path
import statistics
import sys

from sounder import FAULTS, VALID, load_json, require, save, stamp
from watch import CENTERS, UTC


def context(path):
    rows = []
    if path is not None:
        with path.open(newline="") as file:
            for row in csv.DictReader(file, strict=True):
                freq, confidence = float(row["fof2_mhz"]), float(row["confidence"])
                require(0 < freq < 40 and 0 <= confidence <= 1 and row["source"]
                        and row["location"], "invalid foF2 record")
                rows.append((stamp(row["utc"]), row))
    return sorted(rows, key=lambda pair: pair[0])


def latest(rows, when):
    past = [r for t, r in rows if when - timedelta(minutes=30) <= t <= when
            and float(r["confidence"]) >= 0.8]
    return past[-1] if past else None


def rank(report, now, ionosphere, deliveries, previous=None):
    critical = latest(ionosphere, now)
    candidates = []
    for band, center in CENTERS.items():
        data = report["bands"][band]
        require(data["center_hz"] == center, "wrong center")
        visits = [v for v in data["visits"] if v["quality"] == "used" and
                  now - timedelta(minutes=90) <= stamp(v["last_utc"]) <= now]
        recent = [row for row in deliveries if row["kind"] == "field" and
                  row["center_hz"] == center and row["outcome"] in VALID and
                  now - timedelta(hours=6) <= stamp(row["utc"]) <= now]
        exact = sum(row["outcome"] == "exact" for row in recent)
        item = dict(band=band, valid=len(recent), exact=exact,
                    median_dbm=statistics.median(v["median_dbm"] for v in visits)
                    if visits else None, score=None)
        if visits:
            # Idle-channel preference, not a propagation probability.
            score = -item["median_dbm"]
            if recent:
                score += 20 * ((exact + 1) / (len(recent) + 2) - 0.5)
            if critical and center > float(critical["fof2_mhz"]) * 1e6:
                score -= 12
            item["score"] = round(score, 3)
        candidates.append(item)
    usable = [c for c in candidates if c["score"] is not None]
    choice = None
    if usable:
        best = max(usable, key=lambda c: c["score"])
        old = next((c for c in usable if c["band"] == previous), None)
        if old and old["score"] + 3 >= best["score"]:
            best = old
        choice = best["band"]
    return dict(utc=now.strftime(UTC), purpose="receive_priority_only", selected=choice,
                candidates=candidates, ionosphere=critical)


def refresh(source, dest, now, fof2=None, field=None, receiver=None):
    report = load_json(source)
    require(report["kind"] == "linkwise-passive-v1" and report["bandwidth_hz"] == 500,
            "invalid passive input")
    end = stamp(report["closes_utc"])
    weather = context(fof2)
    deliveries = []
    if field:
        supplied = load_json(field)
        require(receiver and supplied["plan"]["kind"] == "field", "need a field path")
        deliveries = [r for r in supplied["observations"] if r["receiver"] == receiver]
    dest.mkdir(parents=True, exist_ok=True)
    log = dest / "priority.json"
    old = None
    if log.exists():
        prior = load_json(log)
        require(prior["schedule"] == report["schedule"], "different campaign")
        if stamp(prior["utc"]) <= now:
            old = prior["selected"]
    decision = rank(report, now, weather, deliveries, old)
    decision.update(schedule=report["schedule"], closed=now >= end, receiver=receiver)
    if now >= end:
        decision["selected"] = None
    output = io.StringIO()
    fields = ["band", "scheduled_utc", "quality", "source_status", "median_dbm",
              "first_utc", "last_utc", "fof2_mhz", "fof2_utc"]
    writer = csv.DictWriter(output, fields, extrasaction="ignore", lineterminator="\n")
    writer.writeheader()
    for band, data in report["bands"].items():
        for visit in data["visits"]:
            at = stamp(visit.get("first_utc", visit["scheduled_utc"]))
            matched = latest(weather, at) if at <= now else None
            writer.writerow(dict(visit, band=band, fof2_mhz=matched and matched["fof2_mhz"],
                                 fof2_utc=matched and matched["utc"]))
    save(dest / "hourly.csv", output.getvalue())
    save(log, decision)
    return end


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("dest", type=Path)
    parser.add_argument("--fof2", type=Path)
    parser.add_argument("--field", type=Path)
    parser.add_argument("--receiver")
    args = parser.parse_args()
    os.umask(0o077)
    try:
        refresh(args.source, args.dest, datetime.utcnow(), args.fof2, args.field, args.receiver)
    except FAULTS + (csv.Error,) as exc:
        sys.exit(f"priority: {exc}")
