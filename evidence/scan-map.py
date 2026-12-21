# SPDX-License-Identifier: Apache-2.0
"""Join Copr 11573056 licensecheck output to the unchanged Fedora source archives.

Run with Python 3.11+ from the review branch. See LICENSING.md for inputs.
This is a provenance map. It does not infer file-specific grants.
"""
import csv
import hashlib
import json
from pathlib import Path
import sys
import tarfile
import tomllib
from collections import Counter

def sha(data):
    return hashlib.sha256(data).hexdigest()

def check(ok, detail):
    if not ok:
        raise ValueError(detail)

def archive(path, root):
    files = {}
    with tarfile.open(path) as tar:
        for member in tar:
            if member.isfile():
                key = member.name.removeprefix("./").removeprefix(root)
                check(key not in files, key)
                files[key] = tar.extractfile(member).read()
    return files

if len(sys.argv) != 4:
    sys.exit("usage: python3 evidence/scan-map.py licensecheck.txt LICENSE.sources.tsv output.tsv")
scan, inventory, output = map(Path, sys.argv[1:])
check(sha(scan.read_bytes()) == "17ba84a78b4e268b8e0afb5b6d7e11ce943ad0196b80f349ebcd84a5b1ba2f37",
      "Expected the unmodified revision 2 Copr scan")
src = Path("sources")
for entry in (src / "SHA256SUMS").read_text().splitlines():
    digest, name = entry.split(maxsplit=1)
    check(sha((src / name).read_bytes()) == digest, name)
app = archive(src / "linkwise-0.1.1.tar.gz", "linkwise-0.1.1/")
vendor = archive(src / "linkwise-0.1.1-vendor.tar.gz", "")
lock = {(p["name"], p["version"]): p.get("checksum")
        for p in tomllib.loads(app["rust/Cargo.lock"].decode())["package"]}
with inventory.open() as f:
    crates = {row["source_dir"]: row for row in csv.DictReader(f, delimiter="\t")}
check(len(crates) == 295, "Unexpected number of vendor entries")
verified = set()
for directory, row in crates.items():
    prefix = directory + "/"
    key = (row["crate"], row["version"])
    pkg = tomllib.loads(vendor[prefix+"Cargo.toml"].decode())["package"]
    check(key == (pkg["name"], pkg["version"]) and pkg["license"] == row["manifest_license"], key)
    data = json.loads(vendor[prefix+".cargo-checksum.json"])
    check(data["package"] and lock[key] == data["package"], key)
    verified.add(prefix+".cargo-checksum.json")
    for name, digest in data["files"].items():
        check(sha(vendor[prefix+name]) == digest, prefix+name)
        verified.add(prefix+name)
    if row["empty_stub"] == "1":
        check(set(data["files"]) == {"src/lib.rs", "Cargo.toml"} and
              not vendor[prefix+"src/lib.rs"] and row["target_dependency"] == "0", key)
    else:
        check(row["notice_files"], key)
        for f in row["notice_files"].split(","):
            check(vendor[f] if f.startswith("vendor/") else app[f.removeprefix("../")], f)
check(set(vendor) == verified, "Unindexed vendor members")
print("Verified Cargo.lock, package declarations, vendor checksums and notice paths")
prefix = "linkwise-modem-0.1.1_preview_20261215.7397860-build/"
counts = Counter()
seen = set()
with output.open("w", newline="") as f:
    out = csv.writer(f, delimiter="\t", lineterminator="\n")
    out.writerow(["scan_path", "scope", "evidence", "enclosing_declaration", "copr_scan"])
    for line in scan.read_text().splitlines():
        if not line or line.startswith("---"):
            continue
        if not line.startswith(prefix):
            finding = line
            continue
        path = line.removeprefix(prefix).removeprefix("linkwise-0.1.1/")
        check(path not in seen, path)
        seen.add(path)
        if path.startswith("rust/vendor/"):
            directory = "/".join(path.split("/")[1:3])
            row = crates[directory]
            check(path[5:] in vendor, path)
            scope = ("stub" if row["empty_stub"] == "1" else
                     "target-crate" if row["target_dependency"] == "1" else "other-crate")
            ref = "rust/" + directory + "/Cargo.toml"
            grant = row["manifest_license"]
        elif path == "rpmbuild.env":
            scope, ref, grant = "build-environment", "rpmbuild", ""
        elif path in ("Install.md", "Station-setup.md"):
            scope, ref, grant = "prepared-doc", ("Source6" if path == "Install.md"
                else "rust/docs/modem-setup.md"), "Apache-2.0"
        else:
            check(path in app, path)
            scope, ref, grant = "project", "LICENSE", "Apache-2.0"
        out.writerow([path, scope, ref, grant, finding])
        if finding == "Unknown or generated":
            counts[scope] += 1
check(sum(counts.values()) == 6236, counts)
print("All scan entries:", len(seen))
print("Unknown or generated:", dict(sorted(counts.items())))
