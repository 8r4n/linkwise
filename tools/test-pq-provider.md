# Cross-provider test for experimental native chat

The [Python driver](test-pq-provider.py) connects the Linkwise CLI in a
real pseudo-terminal to a [one-call OpenSSL peer](test-pq-provider.c).
The peer independently implements the TLS and exporter exchange using
memory BIOs. Linkwise uses rustls and AWS-LC. Both sides use only
disposable test credentials. The [local host simulator](test-pq-chat.py)
provides command notices and relays the DATA bytes over IPv4 loopback.
No modem, audio device, station account or RF path is involved.

## Requirements

Use a trusted Linux test host with an accurate clock, a C11 compiler,
Python 3.8 or later with assertions enabled, a private temporary area,
loopback sockets, Unix socket pairs and pseudo-terminals. Keep the
test scripts and their sibling helpers together in the checkout. The
[Rust build prerequisites](../rust/docs/secure-transfer.md) and
[fixture prerequisites](test-pq-chat.md) apply. No Python packages
outside the standard library are required.

The C program needs matching OpenSSL headers and libraries. Use a
build with ML-DSA-65, SecP256r1MLKEM768 and support for [raw public
keys](https://docs.openssl.org/3.5/man3/SSL_set1_server_cert_type/).
The test uses the OpenSSL DANE API for an explicit local key pin. It
does not perform DNS lookups. Use the matching OpenSSL command for
certificate generation and detached signatures. OpenSSL 3.5.10 was
tested. Run only with trusted binaries and a trusted library search path.

## Build and run

From the repository root, set `prefix` to the configured and built
OpenSSL source directory. The [secure transfer workflow](../.github/workflows/secure-transfer.yml)
shows the pinned source archive, checksum and static build. This example
assumes that build layout and uses a private directory for the executable.

~~~sh
set -eu
umask 077
prefix=/absolute/path/to/openssl-3.5.10
work=$(mktemp -d)
cargo build --locked --manifest-path rust/Cargo.toml \
    --bin linkwise --features experimental-pq-chat
cc -std=c11 -Wall -Wextra -Werror -I"$prefix/include" \
    tools/test-pq-provider.c "$prefix/libssl.a" "$prefix/libcrypto.a" \
    -ldl -pthread -o "$work/pq-peer"
python3 -B tools/test-pq-provider.py \
    --cli rust/target/debug/linkwise --openssl "$prefix/apps/openssl" \
    --peer "$work/pq-peer"
~~~

For a shared build, replace the archive arguments with the matching
`libssl.so.3` and `libcrypto.so.3` paths and use an appropriate runtime
library path. Check the loaded libraries with `ldd` on the trusted
binary. Provide absolute or checkout-relative executable paths for
all three arguments.

Run the Python driver, which creates and enrolls fresh test profiles
under a temporary root for this invocation. Its test manifest hashes
stand in for out-of-band provisioning. It removes the profiles, signing
inputs, proofs and test state on normal exit or handled failure. The C
executable remains in the build directory. It expects a local control
socket supplied by the driver and the fixed AA1AA and BB2BB fixtures.
It has a 60-second alarm per call. Never point it at an operational
profile or install it as a station service.

## Expected results

A successful run reports eight `PASS OpenSSL` lines with DATA byte
counts in caller and responder order, then exits zero. Check for each
case with the OpenSSL endpoint acting as caller and responder. A failed
check, missing file, timeout or unexpected application output exits
nonzero. Run without `-O` or `PYTHONOPTIMIZE`.

| Case | Required observation |
| --- | --- |
| Positive | Full TLS 1.3, both raw public keys and ML-DSA-65 signatures, exact group, cipher and ALPN, both exporter bindings, independently verified signed text, reply with receipt and explicit receipt |
| Wrong binding | Opposite role's exporter is rejected before a peer is verified. The pending local draft survives. |
| Wrong role | A reply signed for the opposite role fails verification. No reply, acknowledgment credit or proof is available. |
| Wrong acknowledgment | A valid signature covering a false message commitment cannot advance delivery or produce a visible reply or proof. |

The driver exchanges synthetic application statements with the C
process over an inherited local socket. It receives only the hash of the
session exporter. The raw bindings stay inside the encrypted exchange.
It checks both recorded DATA streams for bounded binary framing and
the absence of literal test lines. The positive case verifies the
reply proof independently with OpenSSL and tests altered copies.

## Scope

The pair tests a single strict profile with encryption enforced by
policy in either role. The external peer understands a fixed test
conversation. It relies on the fixture generator's certificate and
revocation checks. It has no operator trust store, long-running
revocation service, retry policy or UI. It sends no production traffic
and does not test the older ECDSA profile, an in-call upgrade, RF
timing, channel loss or a validated cryptographic module. See the
[measured results](../lab-notes/2026-12-15-pq-provider.md) and
[virtual modem bench](test-pq-bw.md).
