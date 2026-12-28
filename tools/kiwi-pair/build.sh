#!/usr/bin/env bash
# Standalone adapter for the checkout's actual private aligned decoder.
set -euo pipefail
cd "$(dirname "$0")"
output=${1:?usage: build.sh /absolute/path/to/libpair.so}
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
mkdir -p "$work"/{bw500,waveform}
cp ../../rust/src/modem/{bw500,coding,waveform}.rs "$work/"
# The lab does its own pilot search. These unrelated sibling modules are unused.
touch "$work/bw500/scan.rs" "$work/waveform/bw500.rs"
printf '\ninclude!("bridge.rs");\n' >> "$work/bw500.rs"
cp bridge.rs "$work/"
printf 'mod waveform; mod coding; mod bw500;\n' > "$work/lib.rs"
rustc --edition=2024 --crate-type=cdylib -A dead_code -C opt-level=3 "$work/lib.rs" -o "$output"
