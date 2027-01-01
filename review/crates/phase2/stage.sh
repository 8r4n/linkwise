#!/usr/bin/env bash
# Fetch one pinned Phase 1 artifact using the job's read-only token.
set -euo pipefail
crate=$1
arch=$2
work=$3
here=$(cd "$(dirname "$0")" && pwd)
read -r dep id digest < <(awk -v c="$crate" -v a="$arch" '$1==c && $2==a {print $3,$4,$5}' "$here/prerequisites.txt")
[[ $id =~ ^[0-9]+$ && $digest =~ ^[a-f0-9]{64}$ ]]
mkdir -p "$work/prereq"
cd "$work"
echo "Using rust-$dep from Phase 1 artifact $id ($arch)"
gh api "repos/8r4n/linkwise/actions/artifacts/$id/zip" > phase1.zip
echo "$digest  phase1.zip" | sha256sum -c -
unzip -qj phase1.zip "mock-results/rust-$dep*.noarch.rpm" "SRPMS/rust-$dep*.src.rpm" -d prereq
cmp prereq/*.src.rpm "$here/../rust-$dep/"*.src.rpm
rpms=(prereq/*.noarch.rpm)
(( ${#rpms[@]} == 3 ))
sha256sum prereq/*.rpm > logs/phase1.sha256
cat logs/phase1.sha256
