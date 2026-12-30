#!/bin/sh
# Prepare Debian source trees and orig tarballs. Binary builds run offline.
set -eu
if [ "$#" -ne 1 ]; then
    echo "usage: $0 EMPTY_OUTPUT_DIRECTORY" >&2
    exit 2
fi
recipes=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
mkdir -p "$1"
out=$(CDPATH= cd -- "$1" && pwd)
overlay=$(mktemp -d)
trap 'rm -rf "$overlay"' EXIT
# debcargo creates its extraction directory under the working directory.
cd "$out"
for crate in base64 hound mail-builder pin-project-lite; do
    case "$crate" in
        base64) version=0.22.1; checksum=72b3254f16251a8381aa12e40e3c4d2f0199f8c6508fbecb9d91f575e0fbb8c6 ;;
        hound) version=3.5.1; checksum=62adaabb884c94955b19907d60019f4e145d091c75345379e70d1ee696f7854f ;;
        mail-builder) version=0.4.4; checksum=900998f307338c4013a28ab14d760b784067324b164448c6d98a89e44810473b ;;
        pin-project-lite) version=0.2.19; checksum=f120c8d5021b34abd2f2ffd7ee96687cbcd6c54a3e68d86b6169f4a5cd480ffe ;;
    esac
    target="$out/rust-$crate-$version"
    test ! -e "$target" || { echo "$target already exists" >&2; exit 1; }
    cp -R "$recipes/$crate" "$overlay/"
    if [ "$crate" = base64 ]; then
        # Retain the Debian test patches and notices, but give the old API a distinct name.
        tarball="$overlay/base64.debian.tar.xz"
        curl -fsSL https://deb.debian.org/debian/pool/main/r/rust-base64/rust-base64_0.22.1-3.debian.tar.xz -o "$tarball"
        printf '%s  %s\n' 239dedf6f6a6988e12712d876d5be5389aac499fdfdf8f4955a6670fc1fabfe0 "$tarball" | sha256sum -c -
        tar -C "$overlay/$crate" --strip-components=1 -xf "$tarball" debian/patches debian/copyright
    fi
    if [ "$crate" = pin-project-lite ]; then
        # Carry the reviewed copyright notices and Debian changelog history forward.
        tarball="$overlay/previous.debian.tar.xz"
        curl -fsSL https://deb.debian.org/debian/pool/main/r/rust-pin-project-lite/rust-pin-project-lite_0.2.17-1.debian.tar.xz -o "$tarball"
        printf '%s  %s\n' 7d153d52d1f65802ee6a99f7b735d25bc0dd9928d58d24905a04c3afff60d69f "$tarball" | sha256sum -c -
        tar -xOf "$tarball" debian/changelog >> "$overlay/$crate/changelog"
        tar -xOf "$tarball" debian/copyright > "$overlay/$crate/copyright"
        sed -i '/^ 2020 Fabian Grünbichler/a\ 2026 Linkwise contributors' "$overlay/$crate/copyright"
    fi
    debcargo package --config "$overlay/$crate/debcargo.toml" --directory "$target" \
       --changelog-ready --no-overlay-write-back "$crate" "$version"
    # Check the actual registry download. A repacked original tarball has a new hash.
    python3 - "${CARGO_HOME:-$HOME/.cargo}" "$crate-$version.crate" "$checksum" <<'PYTHON'
from pathlib import Path
import hashlib
import sys
cache, archive, digest = sys.argv[1:]
files = list((Path(cache) / "registry" / "cache").glob("*/" + archive))
if not files or any(hashlib.sha256(file.read_bytes()).hexdigest() != digest for file in files):
    raise SystemExit("unexpected source for " + archive)
PYTHON
done
