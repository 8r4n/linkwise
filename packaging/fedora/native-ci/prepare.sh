#!/usr/bin/env bash
set -euo pipefail
kit=$1
sha256sum -c inputs.sha256
mkdir -p "$kit"
for archive in candidates.tar.gz srpm.tar.gz checks.tar.gz; do
    tar -C "$kit" -xzf "$archive"
done
cat repodata.tar.gz.* | tar -C "$kit" -xzf -
python3 fetch.py "$kit"
(cd "$kit"; sha256sum --quiet -c SHA256SUMS)
echo "Verified full x86_64 kit"
