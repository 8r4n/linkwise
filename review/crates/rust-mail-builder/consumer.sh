#!/usr/bin/env bash
# Exercise the installed package against the selected parser without sending mail.
set -euo pipefail
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
cd "$tmp"
export CARGO_HOME="$tmp/cargo"
mkdir src "$CARGO_HOME"
cat > "$CARGO_HOME/config.toml" <<'END'
[source.crates-io]
replace-with = "fedora"
[source.fedora]
directory = "/tmp/phase3-registry"
END
cat > Cargo.toml <<'END'
[package]
name = "mail-review-check"
version = "0.1.0"
edition = "2021"
[dependencies]
mail-builder = "=0.4.4"
mail-parser = "=0.11.4"
END
cat > src/main.rs <<'RS'
use mail_builder::MessageBuilder;
use mail_parser::MessageParser;

fn main() {
    let raw = MessageBuilder::new()
        .from(("Sender", "sender@example.invalid"))
        .to(("Recipient", "recipient@example.invalid"))
        .subject("Linkwise MIME check")
        .text_body("Plain body")
        .html_body("<p>HTML body</p>")
        .write_to_vec().unwrap();
    let msg = MessageParser::default().parse(raw.as_slice()).unwrap();
    assert_eq!(msg.subject(), Some("Linkwise MIME check"));
    assert_eq!(msg.body_text(0).unwrap().trim(), "Plain body");
    assert_eq!(msg.body_html(0).unwrap().trim(), "<p>HTML body</p>");
    let id = msg.message_id().expect("missing Message-ID");
    let (local, host) = id.rsplit_once('@').expect("invalid Message-ID");
    assert!(!local.is_empty());
    let expected = std::env::args().nth(1).unwrap();
    assert_eq!(host, expected);
}
RS
hostname=$(cat /proc/sys/kernel/hostname)
test -n "$hostname" && test "$hostname" != localhost || exit 1
cargo run --offline -j 2 -- "$hostname"
echo 'MIME round trip and default hostname passed'
sed -i 's/^mail-builder = "=0.4.4"$/mail-builder = { version = "=0.4.4", default-features = false }/' Cargo.toml
cargo run --offline -j 2 -- localhost
echo 'MIME round trip and localhost fallback passed'
echo 'Installed RPM consumer passed for mail-builder 0.4.4'
