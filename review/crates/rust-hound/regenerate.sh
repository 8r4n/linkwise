#!/usr/bin/env bash
# Run from the review directory with the original .crate in rust2rpm's cache.
set -euo pipefail
if [[ ${HOUND_MANIFEST_EDIT:-} == 1 ]]; then
    # Invoked by rust2rpm -p on its temporary copy of Cargo.toml.
    python3 - "$1" <<'PY'
import os
from pathlib import Path
import sys

manifest = Path(sys.argv[1])
st = manifest.stat()
data = manifest.read_bytes()
suffix = b'[dev-dependencies.cpal]\nversion = "0.2.12"\n'
if not data.endswith(suffix) or data.count(b'[dev-dependencies.cpal]') != 1:
    raise SystemExit("Unexpected hound 3.5.1 manifest. Review the CPAL dependency.")
manifest.write_bytes(data[:-len(suffix)])
os.utime(manifest, ns=(st.st_atime_ns, st.st_mtime_ns))
PY
    exit
fi
out=${1:?Supply a new output directory}
mkdir "$out"
export EDITOR="$(realpath "$0")" HOUND_MANIFEST_EDIT=1 TZ=UTC LC_ALL=C.UTF-8 TERM=dumb
rust2rpm -p -t fedora -a -O -N --no-existence-check -C rust2rpm.toml -o "$out" hound@3.5.1
test -s "$out/hound-fix-metadata.diff"
test -s "$out/rust-hound.spec"
