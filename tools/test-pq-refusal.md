# Strict chat refusal bench

This is a local regression test for two disposable Linkwise clients.
Use a trusted Linux test host, Python 3.8+ with assertions enabled, a
working clock, terminal support, OpenSSL 3.5.10 and a client built with
`experimental-pq-chat`. Follow [the terminal bench](test-pq-chat.md)
for toolchain requirements. Start from the repository root.

~~~sh
cargo build --locked --manifest-path rust/Cargo.toml \
  --features experimental-pq-chat --bin linkwise
python3 -B tools/test-pq-refusal.py --cli rust/target/debug/linkwise \
  --openssl /path/to/openssl
~~~

The script creates a temporary CA, two signing keys, a numbered CRL,
profiles and a private trust directory. Both clients attach to the test
host's own loopback ports. No external endpoint, station account or radio
is required. Successful runs print eleven PASS results for the calls in
addition to fixture setup. A timeout, unexpected rendering, invalid proof
or failed assertion yields a nonzero exit. A handled exit removes the
temporary directory.

## What each test covers

* Seven incompatible or incomplete starts cover application protocol,
  TLS version, group, cipher, record tag, size and an interrupted TLS
  header. The responder attempts a draft before negotiation. Both
  terminals must disconnect without reporting verified encryption. The
  responder must retain its draft and emit no DATA.
* A positive control splits an encrypted message at additional framing
  boundaries. The recipient must accept exactly the expected text as
  sequence one, save a verifiable proof and return a receipt.
* Three calls interrupt a record, alter its ciphertext or reuse an earlier
  call's encrypted record. Require an unconfirmed delivery indication,
  no display of either test line and no exportable proof. After the
  previous-session test the same clients reconnect. They must accept
  only the fresh line under a new session identifier.

The script relies on this build's terminal messages, strict framing and
ClientHello layout. A change to those fixtures requires review of any
failed assertion. These are deterministic client regression cases on a
synthetic host. They do not exercise RF, actual modem loss, all possible
TLS encodings or all orderings of transport events.
