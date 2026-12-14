#!/usr/bin/env python3
"""Offline consistency checks for the December 2026 roadmap. See docs/roadmap/README.md."""
import argparse
import csv
import gzip
import hashlib
import json
import math
import re
import subprocess
import tarfile
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "docs/testing/data"
RECORDS = ROOT / "lab-notes/evidence"
SOURCES = [
    "docs/testing/data", "docs/media/modem", "tools/soft-metric-study/results",
    "reference/kiwisdr-antenna-study", "rust/tests/fixtures", "lab-notes/evidence",
    "lab-notes/figures", "globe/data", "tools/hf-live/web/training-data",
]


def require(ok, label):
    if not ok:
        raise ValueError(label)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def rows(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def inventory():
    names = subprocess.check_output(["git", "ls-files", "-z", "--", *SOURCES], cwd=ROOT)
    for name in names.decode().split("\0"):
        if not name:
            continue
        data = (ROOT / name).read_bytes()
        if name.endswith((".json", ".geojson")):
            json.loads(data)
        elif name.endswith(".json.gz"):
            json.loads(gzip.decompress(data))
        elif name.endswith(".jsonl"):
            for line in data.splitlines():
                if line.strip():
                    json.loads(line)
        yield name, len(data), digest(data)


def verify_archive(folder, group):
    receipt = read(DATA / group / "archive.json")
    expected = receipt["archive_sha256"]
    path = folder / group / ("raw-" + expected + ".tar.gz")
    with path.open("rb") as f:
        sha = hashlib.sha256()
        for block in iter(lambda: f.read(1024 * 1024), b""):
            sha.update(block)
    require(sha.hexdigest() == expected, group)
    members = {}
    with tarfile.open(path, "r|gz") as tar:
        for entry in tar:
            if entry.isdir():
                continue
            require(entry.isfile() and entry.name not in members, entry.name)
            data = tar.extractfile(entry).read()
            members[entry.name] = (len(data), digest(data))
            if entry.name == "evidence-manifest.json":
                require(digest(data) == receipt["manifest_sha256"], entry.name)
                manifest = json.loads(data)
    members.pop("evidence-manifest.json")
    files = {r["path"]: (r["bytes"], r["sha256"]) for r in manifest["files"]}
    require(files == members and len(files) == len(manifest["files"]), group)
    return len(files)


def network():
    base = DATA / "network-calibration-2026-12-13"
    results = {}
    for path in base.glob("*/result.json"):
        r, p = read(path), path.parent
        require(r["trial_id"] == p.name and r["outcome"] == "pass", p)
        payload = digest((p / "payload.bin").read_bytes())
        receipt = digest((p / "receipt-bundle.cbor").read_bytes())
        require(payload == r["payload_sha256"] and receipt == r["receipt_sha256"], p)
        src, dst = read(p / "source-final.json"), read(p / "destination-final.json")
        require(any(x["id"] == r["bundle_id"] and x["confirmed"] for x in src), p)
        require(any(x["receipt"] and x["ingress"] == receipt and
                    x["state"] == "delivered" for x in src), p)
        require(any(x["id"] == r["bundle_id"] and x["hash"] == payload and
                    x["state"] == "delivered" for x in dst), p)
        results[p.name] = r
    summary = read(base / "analysis/summary.json")
    require(len(results) == summary["trial_count"] == 10, "trial count")
    require(sum(r["contact_attempts"] for r in results.values()) == 12, "attempts")
    held = read(base / "analysis/heldout.json")
    require({r["trial_id"] for r in held} ==
            {k for k in results if k.startswith("heldout-clean-")} and len(held) == 4, "holdout")
    mae = sum(abs(results[r["trial_id"]]["contact_total_s"] -
                  r["predicted_total_s"]) for r in held) / len(held)
    require(math.isclose(mae, summary["heldout_total_mean_absolute_error_s"]), "timing")
    return mae


def verify():
    base = "2026-12-14-vara-40m"
    first = rows(RECORDS / (base + ".csv"))
    all_rows = first + rows(RECORDS / (base + "-supplement.csv"))
    require(len(first) == 91 and len(all_rows) == 94, "field sample sizes")
    require([int(r["record"]) for r in all_rows] == list(range(1, 95)), "sequence")
    require([r["utc"] for r in all_rows] == sorted({r["utc"] for r in all_rows}), "times")
    require(all((r["dial_hz"], r["bandwidth_hz"], r["level"]) == ("7105000", "500", "2")
                for r in all_rows), "field configuration")
    for sample in first, all_rows:
        beacons = [r for r in sample if r["kind"] == "beacon"]
        require(len(beacons) == len(sample) - 8 and
                len({r["sender_id"] for r in beacons}) == 17 and
                len({r["state"] for r in beacons}) == 11, "beacon sample")
        require(Counter(r["pair"] for r in sample if r["kind"] == "notice") ==
                {"A": 6, "B": 2}, "notices")
    radio = read(DATA / "ic7200-receive-2026-12-14/retest.json")
    require(len(radio["runs"]) == 2 and len(radio["outcomes"]) == 58 and
            list(radio["outcomes"].values()).count("returned") == 40, "MCP")
    prbs = ROOT / "docs/media/modem/winlink-prbs9"
    transfers = [a for r in read(prbs / "verified-attachments.json") for a in r["attachments"]]
    require(len(transfers) == 4, "PRBS9 count")
    for t in transfers:
        require(digest((prbs / t["filename"]).read_bytes()) == t["sent"] == t["received"],
                t["filename"])
    srs = (ROOT / "docs/architecture/requirements-and-use-cases.md").read_text()
    ids = re.findall(r"^\| (OVR-[FQ]-\d{3}) \|", srs.split("## 5.")[0], re.M)
    ledger = rows(ROOT / "docs/roadmap/requirements.csv")
    require(len(set(ids)) == len(ids) == len(ledger) == 51 and set(ids) == {r["id"] for r in ledger}, "SRS")
    for r in ledger:
        require((ROOT / r["reference"]).is_file(), r["reference"])
    dsp = read(ROOT / "tools/soft-metric-study/results/sha256.json")
    tracked = subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT)
    hashes = {digest((ROOT / p).read_bytes()) for p in tracked.decode().split("\0") if p}
    print("Historical DSP entries matching tracked bytes",
          sum(v in hashes for v in dsp.values()), "of", len(dsp))
    return network()


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--archives", type=Path, help="optional parent of both archive folders")
    cli.add_argument("--inventory", type=Path, help="new CSV file, never overwritten")
    args = cli.parse_args()
    files = list(inventory())
    print("Tracked files", len(files), "bytes", sum(r[1] for r in files))
    print("Cross-checks passed. Four-case contact MAE (seconds)", round(verify(), 6))
    if args.archives:
        for group in ("station-policy-2026-12-13", "network-calibration-2026-12-13"):
            print(group, verify_archive(args.archives, group), "data files verified")
    if args.inventory:
        with args.inventory.open("x", newline="", encoding="utf-8") as f:
            writer = csv.writer(f, lineterminator="\n")
            writer.writerow(("path", "bytes", "sha256"))
            writer.writerows(files)


if __name__ == "__main__":
    main()
