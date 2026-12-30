#!/usr/bin/env bash
# Build a test-only, native OpenSSL executable. See packaging/README.md.
set -euo pipefail

if [[ $# -ne 1 || $1 != /* ]]; then
  echo "Usage: bash tools/build-pq-fixture.sh /absolute/new/build-directory" >&2
  exit 2
fi
case "$(uname -s)-$(uname -m)" in
  Linux-x86_64) target=linux-x86_64 ;;
  Linux-aarch64) target=linux-aarch64 ;;
  Darwin-x86_64) target=darwin64-x86_64-cc ;;
  Darwin-arm64) target=darwin64-arm64-cc ;;
  *) echo "Unsupported native OpenSSL target" >&2; exit 2 ;;
esac

# Keep this pin aligned with the independent peer in secure-transfer.yml.
release=openssl-3.5.10
sha256=809c73022dfbda5dc7c6c6908cb838d59cbbace61c02f4e6b5cbf0b3c456ca03
umask 022
mkdir "$1"
cd "$1"
curl --fail --silent --show-error --location --proto '=https' --retry 3 \
  --output source.tar.gz "https://github.com/openssl/openssl/releases/download/$release/$release.tar.gz"
python3 - "$sha256" <<'PY'
import hashlib
from pathlib import Path
import sys

if hashlib.sha256(Path("source.tar.gz").read_bytes()).hexdigest() != sys.argv[1]:
    sys.exit("OpenSSL fixture archive SHA-256 mismatch")
PY
tar -xzf source.tar.gz --strip-components=1
./Configure "$target" no-shared no-tests
jobs=$(python3 -c 'import os; print(min(os.cpu_count() or 1, 8))')
make -s -j"$jobs" build_sw
./apps/openssl version
