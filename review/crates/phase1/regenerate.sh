#!/usr/bin/env bash
# Run from a rust-<crate> review directory with the .crate in rust2rpm's cache.
set -euo pipefail
if [[ -n ${PHASE1_EDIT:-} ]]; then
    # rust2rpm -p invokes this editor on a temporary Cargo.toml.
    python3 - "$PHASE1_EDIT" "$1" <<'PY'
from pathlib import Path
import os
import sys

edits = {
    "hashify": [
        b'[[bench]]\nname = "phf_bench"\npath = "benches/phf_bench.rs"\nharness = false\n\n',
        b'[dev-dependencies.criterion]\nversion = "0.5"\n\n',
    ],
    "dasp_sample": [b'readme = "../README.md"\n'],
}
p = Path(sys.argv[2])
st = p.stat()
data = p.read_bytes()
for section in edits[sys.argv[1]]:
    if data.count(section) != 1:
        raise SystemExit("Unexpected manifest. Review the pinned crate before regenerating.")
    data = data.replace(section, b"", 1)
p.write_bytes(data)
# Keep rust2rpm's diff headers deterministic.
os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns))
PY
    exit
fi
crate=${1:?Supply a crate name}
out=${2:?Supply a new output directory}
opts=()
case "$crate" in
    hashify) version=0.2.9; opts=(-p) ;;
    dasp_sample) version=0.11.0; opts=(-p) ;;
    rmcp-macros) version=3.9.0 ;;
    *) echo "Unknown crate" >&2; exit 1 ;;
esac
mkdir "$out"
export TZ=UTC LC_ALL=C.UTF-8 TERM=dumb
if (( ${#opts[@]} )); then
    export EDITOR="$(realpath "$0")" PHASE1_EDIT="$crate"
fi
rust2rpm "${opts[@]}" -t fedora -a -O -N --no-existence-check -C rust2rpm.toml -o "$out" "$crate@$version"
test -s "$out/rust-$crate.spec"
if (( ${#opts[@]} )); then test -s "$out/$crate-fix-metadata.diff"; fi
