#!/usr/bin/env bash
# From rust-mail-builder, pass the path of a new output directory.
set -euo pipefail
if [[ ${MAIL_BUILDER_EDIT:-} == 1 ]]; then
    # rust2rpm -p invokes this editor on its temporary copy of Cargo.toml.
    python3 - "$1" <<'PY'
from pathlib import Path
import os
import sys

path = Path(sys.argv[1])
stat = path.stat()
data = path.read_bytes()
changes = (
    (b'license = "Apache-2.0 OR MIT"', b'license = "(Apache-2.0 OR MIT) AND BSD-3-Clause"'),
    (b'[dependencies.gethostname]\nversion = "1.0.0"', b'[dependencies.gethostname]\nversion = "0.4.3"'),
)
for before, after in changes:
    if data.count(before) != 1:
        raise SystemExit("Unexpected mail-builder manifest. Review the version and license.")
    data = data.replace(before, after)
path.write_bytes(data)
# Make timestamps in the generated patch reproducible.
os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
PY
    exit
fi
out=${1:?Supply a new output directory}
mkdir "$out"
export EDITOR="$(realpath "$0")" MAIL_BUILDER_EDIT=1 TERM=dumb TZ=UTC LC_ALL=C.UTF-8
rust2rpm -p -t fedora -a -O -N --no-existence-check -C rust2rpm.toml -o "$out" mail-builder@0.4.4
test -s "$out/mail-builder-fix-metadata.diff"
test -s "$out/rust-mail-builder.spec"
