#!/usr/bin/env bash
# Run from the individual crate directory with the locked .crate in the cache.
set -euo pipefail
if [[ -n ${REVIEW_PATCH:-} ]]; then
    # Reapply the reviewed changes to rust2rpm's temporary metadata only.
    touch -r "$1" "$1.stamp"
    patch --batch --forward --fuzz=0 "$1" "$REVIEW_PATCH"
    touch -r "$1.stamp" "$1"
    rm "$1.stamp"
    exit
fi
crate=${1:?Supply a crate name}
out=${2:?Supply a fresh directory}
opts=()
case "$crate" in
    cpal) version=0.15.3 ;;
    mail-parser) version=0.11.4 ;;
    # The server profile already selects the Unix and non-Wasm dependencies.
    rmcp) version=3.9.0; opts=(--no-patch-foreign) ;;
    *) exit 1 ;;
esac
mkdir "$out"
export EDITOR="$(realpath "$0")" REVIEW_PATCH="$(realpath "$crate-fix-metadata.diff")"
export TERM=dumb TZ=UTC LC_ALL=C.UTF-8
rust2rpm -p -t fedora -a -O -N --no-existence-check "${opts[@]}" -C rust2rpm.toml -o "$out" "$crate@$version"
test -s "$out/rust-$crate.spec"
test -s "$out/$crate-fix-metadata.diff"
if [[ $crate == cpal ]]; then
    # The automatic foreign-platform edit changes the temporary file's mtime.
    # Use the original timestamp for both paths in the generated diff headers.
    python3 - "$out" <<'PY'
from pathlib import Path
import sys
root = Path(sys.argv[1])
auto = root / "cpal-fix-metadata-auto.diff"
stamp = auto.read_bytes().splitlines(keepends=True)[0].split(b"\t", 1)[1]
for p in (auto, root / "cpal-fix-metadata.diff"):
    lines = p.read_bytes().splitlines(keepends=True)
    for i in (0, 1):
        lines[i] = lines[i].split(b"\t", 1)[0] + b"\t" + stamp
    p.write_bytes(b"".join(lines))
PY
fi
