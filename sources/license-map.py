# SPDX-License-Identifier: Apache-2.0
"""Index source declarations, target dependencies and notice paths for reviewers."""
from pathlib import Path
import csv
import tomllib

vendor = Path("vendor")
linked = set(Path("LICENSE.dependencies").read_text().split("\n\n", 1)[0].splitlines())
linked = {line.split(": ", 1)[0] for line in linked}
project = tomllib.loads(Path("Cargo.toml").read_text())["package"]
linked.remove(f"{project['name']} v{project['version']}")
notices = Path("THIRD-PARTY-NOTICES.txt").read_text()
seen = set()
with Path("LICENSE.sources.tsv").open("w", encoding="utf-8", newline="") as out:
    writer = csv.writer(out, delimiter="\t", lineterminator="\n")
    writer.writerow(("source_dir", "crate", "version", "manifest_license",
                     "target_dependency", "empty_stub", "notice_files"))
    for manifest in sorted(vendor.glob("*/Cargo.toml")):
        directory = manifest.parent
        info = tomllib.loads(manifest.read_text())["package"]
        name, version = info["name"], info["version"]
        key = f"{name} v{version}"
        if key in seen or not info.get("license"):
            raise ValueError(f"Check crate identity and license for {manifest}")
        seen.add(key)
        files = sorted(p for p in directory.iterdir() if p.is_file() and
                       p.name.lower().startswith(("license", "notice", "copying",
                                                  "copyright", "unlicense")))
        files.extend(sorted(p for p in (directory / "LICENSES").glob("*") if p.is_file()))
        if info.get("license-file"):
            files.append(directory / info["license-file"])
        fallback = Path("../packaging/licenses") / f"{name}-{version}.txt"
        if not files and fallback.is_file():
            files.append(fallback)
        stub = (directory / "src/lib.rs").is_file() and not (directory / "src/lib.rs").stat().st_size
        if key in linked:
            if stub or not files or f"\n{name}-{version} (" not in notices:
                raise ValueError(f"Missing target attribution for {key}")
        writer.writerow((directory, name, version, info["license"], int(key in linked),
                         int(stub), ",".join(str(f) for f in files)))
if linked - seen:
    raise ValueError(f"Missing target manifests: {sorted(linked - seen)}")
print(f"Indexed {len(seen)} source manifests, including {len(linked)} target dependencies")
