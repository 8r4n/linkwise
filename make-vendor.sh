#!/usr/bin/env bash
# Rebuild Fedora Source1 from the curated Source0 and its Cargo.lock.
set -euo pipefail
if [ "$#" -ne 2 ]; then
    echo "usage: $0 linkwise-VERSION.tar.gz OUTPUT-DIRECTORY" >&2
    exit 2
fi
source0=$(realpath "$1")
mkdir -p "$2"
output=$(realpath "$2")
name=$(basename "$source0" .tar.gz)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
tar -xzf "$source0" -C "$work"
cd "$work/$name/rust"
cp Cargo.lock "$work/expected.lock"
export SOURCE_DATE_EPOCH=1
cargo vendor-filterer --features audio-device \
    --platform x86_64-unknown-linux-gnu --platform aarch64-unknown-linux-gnu \
    --platform powerpc64le-unknown-linux-gnu --platform s390x-unknown-linux-gnu \
    --exclude-crate-path 'mail-parser#resources' \
    --exclude-crate-path 'zlib-rs#src/deflate/test-data/paper-100k.pdf' \
    --exclude-crate-path 'claxon#testsamples' \
    --exclude-crate-path 'hound#testsamples' \
    --format tar.gz --prefix vendor "$work/$name-vendor.tar.gz"
cmp "$work/expected.lock" Cargo.lock
mv "$work/$name-vendor.tar.gz" "$output/"
