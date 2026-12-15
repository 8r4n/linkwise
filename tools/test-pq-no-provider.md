# Native chat without the PKI provider

[The refusal test](test-pq-no-provider.py) compares a default Linkwise
source build with a strict chat build. It starts real terminal clients
on pseudoterminals and connects their command and DATA sockets to an
IPv4 loopback host simulator. It uses disposable certificates, a temporary
home and fresh enrollment records. No physical modem, audio device or
radio is required.

## Requirements

Use Linux or macOS, Python 3.8 or newer with assertions enabled, a
working clock and private temporary storage. Use trusted binaries only.
The [strict terminal bench](test-pq-chat.md) describes the OpenSSL 3.5
fixture tool and Rust build prerequisites. Keep that script and its
sibling terminal and virtual host helpers in the checkout.

The first executable must be built without the `secure-transfer`
feature. The second must report strict profile support. An isolated
test copy of a bundled preview can serve as the second executable.
Build in separate directories to avoid replacing the first client
with the second.

~~~sh
set -eu
umask 077
work=$(mktemp -d)
cargo build --locked --manifest-path rust/Cargo.toml --bin linkwise \
  --target-dir "$work/plain"
cargo build --locked --manifest-path rust/Cargo.toml --bin linkwise \
  --features experimental-pq-chat --target-dir "$work/strict"
python3 -B tools/test-pq-no-provider.py \
  --cli "$work/plain/debug/linkwise" \
  --strict-cli "$work/strict/debug/linkwise" \
  --openssl /absolute/path/to/openssl
~~~

The script removes its own temporary credentials and proofs on a
normal or handled exit. The two build directories remain under
`$work`. Discard the disposable workspace after testing. A forced
interruption can leave test keys behind.

## Reading the results

1. Check the capability reports, then exercise ordinary v2 plaintext
   between two clients with no PKI and encrypted text, signed receipts
   and proofs between two clients with the provider.
2. Check the default executable against both enrolled station profiles.
   It must reject `pki check`, `chat --pki FILE`, `chat --pki FILE --encrypt`
   and `chat --encrypt`. Plain native chat must also fail when a strict
   launcher has set `LINKWISE_PQ_STATE`. Neither listening socket may
   receive a connection during any of the eight chat attempts.
3. Pair a strict station with an ordinary v2 peer, then switch roles.
   Only the ordinary peer runs outside the strict launcher. Hold the
   caller’s first bytes until the strict operator submits a draft.
   The listener must reject the opening record. Both terminals must
   disconnect, and the private draft must remain local. The two
   caller traces must contain only a framed TLS ClientHello or one
   v2 greeting. The responder must send zero DATA bytes in each call.

Expect two mixed-session PASS lines and a zero exit status. A missing
diagnostic, timeout, unexpected connection, incorrect mode or unwanted
DATA fails the test. This test depends on the current English terminal
messages, v2 greeting and single-frame v3 opening flight. It covers a
compile-time omission of PKI. Broken runtime libraries, a provider
self-test failure and an older PKI-enabled client require separate tests.
