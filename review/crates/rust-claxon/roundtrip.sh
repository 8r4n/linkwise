#!/usr/bin/env bash
# Test the crate shipped by the rebuilt -devel RPM, without audio hardware.
set -euo pipefail
rpm_file=$(realpath "$1")
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
cd "$tmp"
rpm2cpio "$rpm_file" > crate.cpio
cpio --quiet -idm < crate.cpio
crate=usr/share/cargo/registry/claxon-0.4.3
test -f "$crate/license"
test -f "$crate/docs/background.md"
test ! -e "$crate/testsamples"
test ! -e "$crate/tests"
mkdir src
cat > Cargo.toml <<'TOML'
[package]
name = "roundtrip"
version = "0.1.0"
edition = "2021"

[dependencies]
claxon = { path = "usr/share/cargo/registry/claxon-0.4.3" }
TOML
cat > src/main.rs <<'RS'
use std::{fs, process::Command};
fn main() -> Result<(), Box<dyn std::error::Error>> {
    let samples: Vec<i16> = (0..4800).map(|i| (i * 31337) as i16).collect();
    fs::write("test.raw", samples.iter().flat_map(|s| s.to_le_bytes()).collect::<Vec<_>>())?;
    let status = Command::new("flac")
        .args(["--silent", "--force-raw-format", "--endian=little", "--sign=signed",
               "--channels=1", "--bps=16", "--sample-rate=48000", "-o", "test.flac", "test.raw"])
        .status()?;
    assert!(status.success());
    let mut reader = claxon::FlacReader::open("test.flac")?;
    let decoded = reader.samples().collect::<Result<Vec<_>, _>>()?;
    assert_eq!(decoded, samples.into_iter().map(i32::from).collect::<Vec<_>>());
    println!("FLAC round trip passed for all {} generated samples", decoded.len());
    Ok(())
}
RS
CARGO_HOME="$tmp/cargo" cargo run --quiet --offline
