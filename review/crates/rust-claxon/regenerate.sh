#!/usr/bin/env bash
# Run from rust-claxon with the verified .crate in a private rust2rpm cache.
set -euo pipefail
if [[ ${CLAXON_EDIT:-} == 1 ]]; then
    # Only rust2rpm's temporary manifest is modified.
    python3 - "$1" <<'PY'
from pathlib import Path
import os
import sys

path = Path(sys.argv[1])
stat = path.stat()
data = path.read_bytes()
suffix = b'''[dev-dependencies.hound]
version = "3.0"

[dev-dependencies.mp4parse]
version = "0.8"

[dev-dependencies.ogg]
version = "0.5.1"

[dev-dependencies.time]
version = "0.1"

[dev-dependencies.walkdir]
version = "1.0"
[badges.travis-ci]
branch = "v0.4.3"
repository = "ruuda/claxon"
'''
if not data.endswith(suffix):
    raise SystemExit("Unexpected Claxon metadata. Review the pinned development dependencies.")
path.write_bytes(data[:-len(suffix)])
os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
PY
    exit
fi
out=${1:?Supply a fresh output directory}
mkdir "$out"
export EDITOR="$(realpath "$0")" CLAXON_EDIT=1 TERM=dumb TZ=UTC LC_ALL=C.UTF-8
rust2rpm -p -t fedora -a -O -N --no-existence-check -C rust2rpm.toml -o "$out" claxon@0.4.3
test -s "$out/claxon-fix-metadata.diff"
test -s "$out/rust-claxon.spec"
