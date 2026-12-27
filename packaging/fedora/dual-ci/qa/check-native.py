#!/usr/bin/env python3
"""Compare uncolored rpmbuild logs and audit the installed native source index."""
import argparse
from collections import Counter
import csv
from pathlib import Path
import re
import subprocess


def suite(path):
    text = path.read_text(errors="replace")
    outcomes = Counter(re.findall(r"^test (.+?) \.\.\. (ok|ignored|FAILED)\b", text, re.M))
    rows = re.findall(r"^test result: \S+ (\d+) passed; (\d+) failed; (\d+) ignored; "
                      r"\d+ measured; (\d+) filtered out;", text, re.M)
    totals = tuple(sum(map(int, col)) for col in zip(*rows))
    if not rows or not totals[0] or totals[1] or totals[3] or sum(outcomes.values()) != sum(totals):
        raise ValueError(f"Incomplete, failed or filtered test run in {path}: {totals}")
    print(f"{path.name} has {totals[0]} passing and {totals[2]} ignored tests")
    return outcomes


def compare(old, new):
    before, after = suite(old), suite(new)
    if before != after:
        raise ValueError(f"Missing or changed {before-after}, added or changed {after-before}")
    print("Test names, multiplicities and outcomes agree")


def audit(index, transactions):
    query = ["rpm", "-qa", "--qf", r"[%{FILENAMES} %{=NAME} %{=VERSION}-%{=RELEASE}\n]"]
    owners = {}
    for row in subprocess.check_output(query, text=True).splitlines():
        if row.startswith("/usr/share/cargo/registry/") and "/Cargo.toml " in row:
            path, name, version = row.rsplit(" ", 2)
            if "+" not in name and name.endswith("-devel"):
                owners[path] = (name, version)

    with index.open() as stream:
        crates = list(csv.DictReader(stream, delimiter="\t"))
    if not crates:
        raise ValueError("Empty source index")
    for log in transactions:
        text = log.read_text()
        if "Transaction Summary:" not in text or "Operation aborted by the user." not in text:
            raise ValueError(f"Missing DNF dry run in {log}")
        selected = {}
        for line in text.splitlines():
            fields = line.split()
            if len(fields) >= 4 and fields[0].startswith("rust-") and fields[3] in ("rawhide", "candidates"):
                selected[fields[0]] = (fields[2].split(":")[-1], fields[3])
        counts = Counter()
        for row in crates:
            path = row["manifest"]
            if not Path(path).resolve(strict=True).is_relative_to("/usr/share/cargo/registry"):
                raise ValueError(f"Unexpected path {path}")
            name, installed = owners[path]
            version, source = selected[name]
            if version != installed:
                raise ValueError(f"{log.name} resolved {name} {version}, installed {installed}")
            counts[source] += 1
        print(f"{log.name} covers {len(crates)} registry manifests, "
              f"{counts['rawhide']} Rawhide and {counts['candidates']} local")
    print(f"{sum(int(c['linked']) for c in crates)} linked dependencies in the license index")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    tests = actions.add_parser("tests")
    tests.add_argument("baseline", type=Path)
    tests.add_argument("native", type=Path)
    manifests = actions.add_parser("registry")
    manifests.add_argument("index", type=Path)
    manifests.add_argument("transactions", type=Path, nargs="+")
    args = parser.parse_args()
    if args.action == "tests":
        compare(args.baseline, args.native)
    else:
        audit(args.index, args.transactions)
