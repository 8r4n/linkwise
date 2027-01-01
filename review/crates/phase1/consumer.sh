#!/usr/bin/env bash
# Check an exact-version dependency against the installed registry, offline.
set -euo pipefail
case "$1" in
    hashify) version=0.2.9; feature=force-32bit ;;
    dasp_sample) version=0.11.0; feature=std ;;
    rmcp-macros) version=3.9.0; feature=local ;;
    *) exit 1 ;;
esac
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
cd "$tmp"
export CARGO_HOME="$tmp/cargo"
mkdir src "$CARGO_HOME"
cat > "$CARGO_HOME/config.toml" <<'END'
[source.crates-io]
replace-with = "fedora"
[source.fedora]
directory = "/tmp/phase1-registry"
END
cat > Cargo.toml <<END
[package]
name = "review-check"
version = "0.1.0"
edition = "2021"
[dependencies]
$1 = { version = "=$version", features = ["$feature"] }
END
echo "pub extern crate ${1//-/_};" > src/lib.rs
cargo check --offline -j 2
echo "Installed RPM consumer passed for $1 $version with $feature"
