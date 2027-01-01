#!/usr/bin/env bash
# Use an offline copy of the registry after installing the rebuilt RPMs.
set -euo pipefail
case "$1" in
    cpal) version=0.15.3; features='' ;;
    mail-parser) version=0.11.4; features='"full_encoding", "serde", "rkyv"' ;;
    rmcp) version=3.9.0; features='"transport-io"' ;;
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
directory = "/tmp/phase2-registry"
END
cat > Cargo.toml <<END
[package]
name = "review-check"
version = "0.1.0"
edition = "2021"
[dependencies]
$1 = { version = "=$version", features = [$features] }
END
case "$1" in
    cpal)
        cat > src/main.rs <<'RS'
fn main() {
    assert_eq!(cpal::default_host().id(), cpal::HostId::Alsa);
    println!("ALSA backend selected without opening a device");
}
RS
        cargo run --offline -j 2 ;;
    mail-parser)
        cat > src/main.rs <<'RS'
fn main() {
    let raw = b"Subject: Phase two\r\nContent-Type: text/plain\r\n\r\nHello";
    let msg = mail_parser::MessageParser::default().parse(raw.as_slice()).unwrap();
    assert_eq!(msg.subject(), Some("Phase two"));
    assert_eq!(msg.body_text(0).unwrap().trim(), "Hello");
}
RS
        cargo run --offline -j 2 ;;
    rmcp)
        echo 'pub use rmcp::transport::stdio;' > src/lib.rs
        cargo check --offline -j 2 ;;
esac
echo "Installed RPM consumer passed for $1 $version"
