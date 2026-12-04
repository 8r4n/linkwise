#!/usr/bin/env python3
"""Cache pinned BW500 waveform measurements without executing downloaded source."""
import argparse
import ast
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import urllib.request

REVISION = "952f79245240132f4af209afbad1f4b2ba256613"
TONE_REVISION = "f6b6cf4e07eac6f5d33b631b94b048847bac3658"
FIXTURES = Path(__file__).resolve().parent.parent / "reference/vara/fixtures"
RAW = "https://raw.githubusercontent.com/sstjohn/hfmodem"


def store(path, data):
    with tempfile.TemporaryDirectory(dir=path.parent) as staging:
        temporary = Path(staging) / path.name
        temporary.write_bytes(data)
        temporary.replace(path)


def fetch_verified(path, url, expected):
    if path.exists():
        data = path.read_bytes()
    else:
        print(f"Downloading {path.name}", file=sys.stderr, flush=True)
        with urllib.request.urlopen(url, timeout=60) as response:
            data = response.read()
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError(f"SHA-256 mismatch: {path}; refusing unverified fixture")
    if not path.exists():
        store(path, data)
    return path


def literal(source, name):
    for node in ast.parse(source).body:
        if isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == name for target in node.targets
        ):
            return ast.literal_eval(node.value)
    raise ValueError(f"missing measurement {name}")


def fetch_profile():
    root = FIXTURES / "level4"
    root.mkdir(parents=True, exist_ok=True)
    sources = {}
    for name, remote in {
        "tables.py": "packages/hfmodem/hfmodem/kestrel/rx/tablegen.py",
        "pulse.py": "packages/hfmodem/hfmodem/kestrel/tx/bw500_pulse.py",
    }.items():
        path = fetch_verified(root / name, f"{RAW}/{REVISION}/{remote}", HASHES[name])
        sources[name] = path.read_text(encoding="utf-8")
    profile = {
        "source": "Saul St John (W9SSJ), hfmodem published measurements",
        "revision": REVISION,
        "license": "AGPL-3.0-only; downloaded data, not redistributed by Linkwise",
        "grid": literal(sources["tables.py"], "_GRID480_CELLS"),
        "pulse": literal(sources["pulse.py"], "PULSE"),
    }
    path = root / "bw500-level4.json"
    store(path, (json.dumps(profile, indent=2) + "\n").encode())
    return path


def fetch_tone_profile():
    root = FIXTURES / "tone"
    root.mkdir(parents=True, exist_ok=True)
    profile = {
        "source": "Saul St John (W9SSJ), hfmodem published pulse measurements",
        "revision": TONE_REVISION,
        "license": "AGPL-3.0-only; downloaded data, not redistributed by Linkwise",
    }
    for key, name, variable, sha in [
        ("p500", "bw500_pulse.py", "PULSE", "0185765205a68e007143859a2d29a8b9cb0e3e215c9bda1db30d061d49822aab"),
        ("p8", "tone_pulse.py", "P8", "d03bfc69b139ebc7f9ea7e9800eaa476026b129c0944378efdede29bd861f35f"),
    ]:
        remote = f"packages/hfmodem/hfmodem/kestrel/tx/{name}"
        path = fetch_verified(root / name, f"{RAW}/{TONE_REVISION}/{remote}", sha)
        source = path.read_text(encoding="utf-8")
        profile[key] = literal(source, variable)
        if key == "p8":
            profile["p9"] = literal(source, "P9")
    path = root / "bw500-tone.json"
    store(path, (json.dumps(profile, indent=2) + "\n").encode())
    return path


HASHES = {
    "tables.py": "5560ea3bc3794c9864aa11a97513e0231e642856f9b0009d0f4080c556d30bf3",
    "pulse.py": "e85f421ec075cba7c5fcb820e9ba79318f699af4a85cb67961305aecfb09c042",
}

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bw500-tone", action="store_true", help="prepare the shared narrow and wide tone pulse profile")
    print(fetch_tone_profile() if parser.parse_args().bw500_tone else fetch_profile())
