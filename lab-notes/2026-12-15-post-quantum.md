# 15 December 2026 UTC · Post-quantum chat feasibility

[Implementation plan](../docs/architecture/post-quantum-chat-plan.md) ·
[Qualification tracker](https://github.com/8r4n/linkwise/issues/136)

## What was checked

The review used [main at 7d5bb21](https://github.com/8r4n/linkwise/tree/7d5bb215fcc8b4ae2178b1a078b9648f18985997)
on an ARM64 Xavier. The reviewed code and the private trial base
`c55683e` have the same Git tree, `95b1dd7da04c42de3245944bb7a875a722446935`.
The trial added a temporary provider. No change to the production
client, user profiles or radio was part of this review.

### Existing hybrid evidence

We verified the manifests of the three private test archives and
recomputed the comparison from the saved 48 kHz sample counts.
The original [provider trial](https://github.com/8r4n/linkwise/issues/135)
used rustls 0.23.46, aws-lc-rs 1.19.0 and ECDSA identities.
The private bundle `Linkwise-PQC-bench.zip` had SHA-256
`389d9788811a5aa92018d053a070d588c8e5b12743604ecc0935deea4f518d1d`.

| Actual TLS records, one clean virtual run per group | P-256 | P-256 + ML-KEM-768 |
| --- | ---: | ---: |
| Handshake bytes before application framing | 1,654 | 3,938 |
| Framed handshake bytes | 2,314 | 5,359 |
| Modem bursts during handshake | 144 | 324 |
| Handshake waveform seconds | 297.253 | 673.965 |
| Signed text and receipt waveform seconds | 230.680 | 230.680 |

The 376.712-second difference was in key establishment. These waveform
sums omit gaps and the signed introduction. The isolated harness used a
synthetic transcript. The earlier size-only model used dummy records.
The table above uses the later experiment with real TLS bytes.

In a **separate unpaced client trial**, both clients required encryption
by peer policy, negotiated the hybrid group and verified signed text and
receipts. The modified proof failed verification. A classical-only
listener rejected the group. A signed-only listener rejected the mode
and did not display the attempted line. The sender retained its draft.
The first exit command appended to that draft. Clearing the draft in
the harness let the repeated policy case exit cleanly. That check
observed the terminals. The release test must also inspect both DATA
streams for accidental cleartext.

The [earlier Mac bench](../docs/testing/varac-chat.md#shared-pki-and-qsl-bench)
covered an in-call upgrade using existing credentials. Neither that
result nor the Xavier trial establishes ML-DSA mutual authentication.

### New signature and compression probes

A disposable key signed a 39-byte public fixture with ML-DSA-65.
Verification with the DER public key passed. Independent one-bit
changes to the payload and the signature both failed verification.
The Rust probe measured the following lengths using the locked build.

| Object | Bytes |
| --- | ---: |
| Raw public key | 1,952 |
| DER SubjectPublicKeyInfo | 1,974 |
| Raw signature | 3,309 |
| Standard Base64 signature | 4,412 |

The raw key and signature sizes agree with [FIPS 204, Table 2](https://nvlpubs.nist.gov/nistpubs/FIPS/NIST.FIPS.204.pdf).
A binary representation removes 1,103 bytes per signature before
wrapping. This does not establish certificate or TLS support.

The [compression comparison](evidence/2026-12-15-compression/README.md)
tested each line independently and checked every decompressed byte.
Brotli quality 11 saved 178 bytes over fast DEFLATE for four longer
English lines. Fast DEFLATE saved eight bytes over Brotli 11 on twelve
short lines. Neither reduced the two demo lines. On two sets of eight
raw signatures the largest saving by any one codec was 19 bytes per
26,472-byte set. This is a small synthetic size comparison. It did
not measure processor cost, radio throughput or a general chat workload.

### Limits found by source inspection

| Boundary | Existing behavior | Consequence |
| --- | --- | --- |
| [PKI](../rust/src/pki.rs) | ECDSA keys, EC identifiers, ECDSA chain and signature verification, 100-character signature cap | Introduce algorithm-specific validation and exact lengths. |
| [Signed chat](../rust/src/chat_cli/pki_chat.rs) | Signed hello, challenge and proof precede TLS. The sender limits outer records to 4,096 bytes and queues two. | A Base64 signature by itself exceeds the record limit. Encrypted application records already follow a separate chunked path. |
| [TLS](../rust/src/pki/chat_tls.rs) and [OpenSSL](../rust/src/pki/chat_tls/pqc.rs) | Both select ECDSA authentication. TLS wire chunks are 2,304 bytes with a 32 KiB pending limit. | Exercise actual certificate flights, both signature checks and full queue drains. |
| [Framing](../rust/src/chat_cli/codec.rs) and [proofs](../rust/src/pki.rs) | 1,024-byte text, 65,535-byte generic record, 8,192-byte proof file and 4,096-byte decoded proof payload | Test worst-case escaped text and the complete evidence format at each limit. |
| [QSL](../rust/src/qsl.rs) and [enrollment](../rust/src/pki/enrollment.rs) | One QR permits 2,331 bytes. Expanded offers are limited to 16 KiB and profiles to 64 KiB. | Test independently authenticated fingerprints and offline bundles before accepting larger chains. |
| [File transfer](../rust/src/secure_cli.rs) and [mail](../rust/src/pki_mail.rs) | Separate transfer settings and classical recipient protection | Neither inherits a chat upgrade. |

### Preliminary capacity estimate

Suppose each peer sends one uncompressed ML-DSA-65 leaf signed by an
ML-DSA-65 issuer and one TLS CertificateVerify signature. Public keys
and signatures alone total `2 × (1,952 + 3,309 + 3,309) = 17,140` bytes.
Base64 would use at least 22,856 bytes for those objects. This excludes
certificate metadata, intermediates, key shares and application records.

The earlier hybrid handshake averaged `5,359 / 673.965 = 7.95` framed
bytes per waveform second. At that illustrative rate those objects
alone would take about 36 minutes in binary or 48 minutes in Base64.
A different modem level, encoding, chain, compression policy or burst
schedule can change the rate. The existing verification deadline is
30 minutes of elapsed time. [Issue #137](https://github.com/8r4n/linkwise/issues/137)
therefore starts with a paced feasibility trial. These projections
cannot predict a production call or justify raising the deadline.

## Reproduce the signature check

Use a trusted checkout of this plan, Bash, Git, tar, the repository's
Rust toolchain and the [protected build prerequisites](../rust/docs/secure-transfer.md).
The Xavier used Rust 1.100.1 with the locked dependencies already cached.
From the repository root, use a new private directory. The first build
may require several GiB and a populated Cargo cache. Omit `--offline`
only if dependency downloads are intended.

~~~bash
set -euo pipefail
umask 077
ulimit -c 0
scratch=$(mktemp -d)
git archive HEAD rust | tar -x -C "$scratch"
mkdir -p "$scratch/rust/examples"
cp lab-notes/evidence/2026-12-15-ml-dsa.rs "$scratch/rust/examples/check_mldsa.rs"
export CARGO_TARGET_DIR="$scratch/target"
cargo run --locked --offline --manifest-path "$scratch/rust/Cargo.toml" \
  --features secure-transfer --example check_mldsa
~~~

Expect the four lengths above and a PASS line. The probe generates
one fresh key in memory and prints only version information, counts
and test results. It uses no station credentials or modem. It fails
on an unavailable provider mode, unexpected length or failed check.
The scratch tree contains source and build outputs. Reuse it for the
compression check or remove that temporary tree after recording results.

## Unresolved deployment questions

The provider reported AWS-LC 4.2.0 and its FIPS mode check passed.
The [static module security policy](https://csrc.nist.gov/CSRC/media/projects/cryptographic-module-validation-program/documents/security-policies/140sp5596.pdf)
identifies 4.0.0. The [AWS-LC release history](https://github.com/aws/aws-lc-rs/releases)
identifies the locked aws-lc-fips-sys 0.14.4 source as a 4.2.0 snapshot.
These facts do not establish validation for the Xavier or for these
operations. Check service indicators and the applicable security policy.

The existing hybrid adapter requires OpenSSL 3.5.9 for both the host
library and provider. The Xavier's system OpenSSL reported 1.1.1f.
[OpenSSL 3.5.10](https://www.openssl-library.org/news/openssl-3.5-notes/index.html)
contains security fixes. Assess their applicability and the supported
host and module combinations separately. No OpenSSL hybrid deployment
was qualified here.
