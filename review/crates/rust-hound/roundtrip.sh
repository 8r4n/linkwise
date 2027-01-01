#!/usr/bin/env bash
# Test the crate in the rebuilt -devel RPM offline without hardware or fixtures.
set -euo pipefail
rpm_file=$(realpath "$1")
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
cd "$tmp"
rpm2cpio "$rpm_file" > crate.cpio
cpio --quiet -idm < crate.cpio
crate=usr/share/cargo/registry/hound-3.5.1
test -f "$crate/license"
test -f "$crate/readme.md"
test ! -e "$crate/testsamples"
test ! -e "$crate/examples"
if grep -qi 'cpal' "$crate/Cargo.toml"; then exit 1; fi
mkdir src
cat > Cargo.toml <<'TOML'
[package]
name = "hound-roundtrip"
version = "0.1.0"
edition = "2021"

[dependencies]
hound = { path = "usr/share/cargo/registry/hound-3.5.1" }
TOML
cat > src/main.rs <<'RS'
fn main() -> Result<(), Box<dyn std::error::Error>> {
    for (bits, channels) in [(16, 1), (24, 2)] {
        let spec = hound::WavSpec {
            channels, sample_rate: 48_000, bits_per_sample: bits,
            sample_format: hound::SampleFormat::Int,
        };
        let limit = 1i32 << (bits - 1);
        let mut samples: Vec<i32> = (0..4800 * i32::from(channels))
            .map(|i| (i * 31337) % (2 * limit) - limit).collect();
        samples[1] = limit - 1;
        let mut writer = hound::WavWriter::create("generated.wav", spec)?;
        for &sample in &samples { writer.write_sample(sample)?; }
        writer.finalize()?;
        let mut reader = hound::WavReader::open("generated.wav")?;
        assert_eq!(reader.spec(), spec);
        assert_eq!(reader.duration(), 4800);
        assert_eq!(reader.samples::<i32>().collect::<Result<Vec<_>, _>>()?, samples);
        println!("WAV round trip passed: {bits}-bit, {channels} channel(s), {} samples", samples.len());
    }
    Ok(())
}
RS
CARGO_HOME="$tmp/cargo" cargo run --quiet --offline
