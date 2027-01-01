#!/usr/bin/env bash
# The pinned Phase 2 artifact contains both the parser and its hashify input.
set -euo pipefail
arch=$1
work=$2
here=$(cd "$(dirname "$0")" && pwd)
read -r id digest < <(awk -v a="$arch" '$1==a {print $2,$3}' "$here/prerequisites.txt")
[[ $id =~ ^[0-9]+$ && $digest =~ ^[a-f0-9]{64}$ ]]
mkdir -p "$work/prereq"
cd "$work"
echo "Using rust-mail-parser and rust-hashify from Phase 2 artifact $id ($arch)"
gh api "repos/8r4n/linkwise/actions/artifacts/$id/zip" > phase2.zip
echo "$digest  phase2.zip" | sha256sum -c -
unzip -qj phase2.zip 'mock-results/rust-mail-parser*.noarch.rpm' \
    'SRPMS/rust-mail-parser*.src.rpm' 'prereq/rust-hashify*.rpm' -d prereq
for dep in mail-parser hashify; do
    cmp prereq/rust-"$dep"-*.src.rpm "$here/../rust-$dep/"*.src.rpm
done
parser=(prereq/rust-mail-parser*.noarch.rpm)
hashify=(prereq/rust-hashify*.noarch.rpm)
(( ${#parser[@]} == 6 && ${#hashify[@]} == 3 ))
sha256sum prereq/*.rpm > logs/phase2.sha256
cat logs/phase2.sha256
