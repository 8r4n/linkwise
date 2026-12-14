#!/usr/bin/env python3
"""Check the offline inventory described in packaging/platform-evidence.md."""
import ast
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
MATRIX = ROOT / "packaging/platform-evidence.md"
# Pin the kind of evidence as well as the target. In particular the two
# Windows installer hashes share a source file with several unrelated hashes.
SOURCES = {
    "aarch64-unknown-linux-gnu": (
        "ALSA", "docs/architecture/station-integration-status.md", "rocky-server",
        "The unsigned RPM SHA-256"),
    "x86_64-unknown-linux-gnu": (
        "ALSA", ".github/workflows/modem-packages.yml", "ubuntu fedora", None),
    "aarch64-apple-darwin": (
        "CoreAudio", "docs/testing/data/network-calibration-2026-12-13/build-manifest.json",
        "macos", "modem"),
    "x86_64-apple-darwin": (
        "CoreAudio", "lab-notes/lab-notes.tex", "macos", None),
    "aarch64-pc-windows-msvc": (
        "WASAPI", "lab-notes/lab-notes.tex", "windows",
        "and a local manifest. Its SHA-256 was"),
    "x86_64-pc-windows-msvc": (
        "WASAPI", "lab-notes/lab-notes.tex", "windows",
        "The x64 candidate installer SHA-256 was"),
}


# These two targets have a record of packaging only, without a stored digest.
PACKAGING_MARKERS = {
    "x86_64-unknown-linux-gnu": ("os: ubuntu, arch: x64", "platform: linux/amd64"),
    "x86_64-apple-darwin": ("macOS x64 installer job",),
}


def historical_hash(target, path, marker):
    source = path.read_text(encoding="utf-8")
    if marker is None:
        if not all(phrase in source for phrase in PACKAGING_MARKERS[target]):
            raise ValueError(f"missing packaging evidence for {target}")
        return "—"
    if path.suffix == ".json":
        digest = json.loads(source)["artifacts"][marker]["sha256"]
    else:
        after = source.partition(marker)[2]
        if path.suffix == ".tex":
            match = re.match(r"\\\\\s*\\hashtext((?:\{[a-fA-F0-9]{16}\}){4})", after)
        else:
            match = re.match(r"\s+was `([a-f0-9]{64})`", after)
        if not match:
            raise ValueError(f"missing historical hash after {marker!r} in {path}")
        digest = re.sub("[{}]", "", match.group(1)).lower()
    if not re.fullmatch("[a-f0-9]{64}", digest):
        raise ValueError(f"invalid historical hash in {path}")
    return f"`{digest}`"


def check_links(cell, expected):
    paths = re.findall(r"\[([^\]]+)\]\(([^)]+)\)", cell)
    if [link for _, link in paths] != ["../" + filename for filename in expected]:
        raise ValueError(f"expected links to {expected}")
    for filename in expected:
        if not (ROOT / filename).is_file():
            raise ValueError(f"missing file {filename}")


def check(document):
    toolchain = (ROOT / "rust-toolchain.toml").read_text(encoding="utf-8")
    # The repository uses a single array of quoted triples. Restrict parsing
    # to this array so unrelated components do not count as targets.
    targets = re.search(r"(?m)^targets\s*=\s*(\[[^\]]*\])", toolchain)
    triples = ast.literal_eval(targets[1]) if targets else []
    if sorted(triples) != sorted(SOURCES):
        raise ValueError("toolchain targets changed, review platform evidence")
    tables = [{}, {}]
    index = -1
    for line in document.splitlines():
        if line.startswith("| Rust target |"):
            index += 1
            continue
        if not line.startswith("|") or line.startswith("| ---"):
            continue
        cells = [value.strip() for value in line.split("|")[1:-1]]
        if (
            index not in (0, 1)
            or not line.endswith("|")
            or len(cells) != (7, 3)[index]
            or not all(cells)
        ):
            raise ValueError(f"malformed platform row {line}")
        target = cells[0]
        if target not in SOURCES or target in tables[index]:
            raise ValueError(f"unexpected or duplicate target {target}")
        tables[index][target] = cells[1:]
    if index != 1 or any(table.keys() != SOURCES.keys() for table in tables):
        raise ValueError("both tables must list every target exactly once")

    for target, (backend, source, guides, marker) in SOURCES.items():
        _, actual, evidence, gap, operators, status = tables[0][target]
        if actual != backend or status != "unqualified" or gap in ("—", "-"):
            raise ValueError(f"review backend, gap and status for {target}")
        check_links(evidence, [source])
        check_links(operators, [f"docs/install/{name}.md" for name in guides.split()])
        if tables[1][target][1] != historical_hash(target, ROOT / source, marker):
            raise ValueError(f"historical digest mismatch for {target}")


if __name__ == "__main__":
    try:
        check(MATRIX.read_text(encoding="utf-8"))
    except (OSError, KeyError, SyntaxError, TypeError, ValueError) as error:
        sys.exit(f"Platform evidence check failed: {error}")
    print(f"Checked {len(SOURCES)} native targets. All remain unqualified.")
