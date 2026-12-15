# 15 December 2026 UTC · Native ML-DSA chat on the Xavier

[Plan](../docs/architecture/post-quantum-chat-plan.md) ·
[Experimental wire format](../docs/architecture/experimental-pq-chat.md) ·
[Release tracker #136](https://github.com/8r4n/linkwise/issues/136)

## Scope of the trial

Two local Linkwise clients ran on Linux aarch64 with separate disposable
station identities. The only transport was loopback. No station keys,
radio, PTT or audio device participated. We left protected text
compression off and kept the 120-second inactivity and 1,800-second
verification limits. The tests exercised real cryptography. OpenSSL
issued the credentials and independently verified application signatures.
Both TLS endpoints ran the same Rust implementation.

The base was [b3004a3](https://github.com/8r4n/linkwise/tree/b3004a3043c74ca7eabeae0c17448bf3d666edb9).
The trial used the feature branch build of the experimental profile
with rustc 1.100.1, debug information disabled, default optimization,
rustls 0.23.46, aws-lc-rs 1.19.0, aws-lc-fips-sys 0.14.4 and the
OpenSSL 3.5.10 fixture CLI. The TLS library used raw public keys and
ML-DSA-65 CertificateVerify in both directions. The negotiated profile
requires P-256 plus ML-KEM-768, AES-256-GCM with SHA-384 and
`linkwise-chat/3`. This is a hybrid key agreement. The [TLS ML-DSA
draft](https://datatracker.ietf.org/doc/draft-ietf-tls-mldsa/) was at
revision 06 on stream hold at review. The provider mode check passed.
The exact module build, service coverage and platform have not been
matched to a validation. [#135](https://github.com/8r4n/linkwise/issues/135)
remains open.

| Measured artifact | SHA-256 |
| --- | --- |
| Cargo.lock | `eb3e9d4feadb9fa15eb3260452d6d3dc57550061690239c15e6f36522e0af42f` |
| CLI used for paced runs | `dab188d4c7d1e6be8d6ba9fe96c8a06e35ffc3eee1304f6ad42e63b6745c3283` |
| Virtual modem | `8af8afea327a405f468c525abb6ed16964fc956bbaa519d13eeed94643a724d6` |
| AWS-LC FIPS static archive | `53c2021da25e43c977ba2db971a74092e3b26a371510138056fa67375943e0cc` |
| OpenSSL linux-aarch64 conda package | `3777c7dcf266009fb0fec6577aac04d6bda0fe1a69d6daed712815aae7ac4e02` |

## What the terminal bench established

The [two-PTY test](../tools/test-pq-chat.md) passed with each station
calling. Neither supplied `--encrypt`. They produced different session
identifiers and verified a message, a reply with a receipt and an
explicit acknowledgment. Each run moved 13,977 bytes from caller to
responder and 10,383 bytes back. Both captured byte streams contained
only bounded TLS frames. Neither contained the two literal test lines.

The independent verifier reconstructed the signed fields and confirmed
six ML-DSA signatures across the two calls. Thirty alterations to proofs
were rejected. Twenty negative profile cases and three conflicting
command combinations failed. The client rejected unsigned DATA,
unrelated credentials with the same callsign, and an old proof after
revocation. Replacing the live CRL caused the peer to be disconnected.
The client rejects an older CRL within a loaded profile. The test does
not establish rollback protection across a restart.

## Separate wire measurement

We captured the following frame lengths from the loopback host with
the modem benchmark's longer exchange. The last column is a calculation.
It wraps the same TLS fragments in the version 2 Base64 JSON envelope.
It does not measure a version 2 call. Both frame counts include the
decimal length and separator. The 1,024-byte line and the final receipt
for sequence two distinguish this workload from the shorter test above.

| Step | Raw TLS fragment sizes in bytes | Binary frame bytes | Rewrapped bytes |
| --- | --- | ---: | ---: |
| Caller handshake and binding | 1430, 2304, 2304, 940 | 7,013 | 9,452 |
| Responder handshake and binding | 2304, 2304, 2192, 54 | 6,888 | 9,283 |
| 24-byte message | 2304, 1171 | 3,493 | 4,708 |
| 12-byte reply and first receipt | 2304, 1159 | 3,481 | 4,692 |
| 1,024-byte message and reply receipt | 2304, 2193 | 4,515 | 6,068 |
| Standalone receipt | 2304, 1147 | 3,469 | 4,676 |

The 13,832 TLS bytes for mutual verification occupied 13,901 DATA
bytes after framing. Binary framing saved 4,834 bytes against the
18,735-byte wrapping calculation. The [prior control measurements](2026-12-15-post-quantum.md)
used a different signed introduction and workload. A matched control
comparison is still needed.

## Failures and the half-duplex correction

The initial unpaced trials stalled at all three widths. The BW2300
trace showed both stations requesting a transmit turn while the server
was still sending its authentication flight. The caller had emitted a
compatibility control record after processing ServerHello. We ended
the stalled harnesses. The correction holds that write for the caller
flight and holds the responder binding until the caller binding arrives.
A regression test checks for interleaved writes after each fragment.
A separate harness error waited for a receipt after consuming it during
proof export. We fixed the observation order and repeated the test.
Neither fix changed a timer or enabled a weaker profile.

## Paced clean cable

We ran [the virtual benchmark](../tools/test-pq-bw.md) once in each
direction at each width with `--tone` and `--paced`, no injected losses
and fresh credentials per call. The six runs shared the Xavier while
builds and other tests were running. The two wide modes reached level
14 in each direction. BW500 reached level 13. These are peak logged
levels. They do not describe every frame.

The numbers below are cumulative seconds from the connect command.
Verification ends when both terminals report the strict profile.
Completion ends at the caller's validated receipt for message two.
Waveform columns sum the transmitted samples at 48 kHz. Elapsed time
includes processing and delays. RSS is the largest individual child
peak in KiB. The [event records](evidence/2026-12-15-pq-chat/paced.json)
retain sample counts, intermediate deliveries, fixture hashes and final
outcomes. Repeated progress and teardown events are omitted.

| Hz | Caller | Verify elapsed | Verify waveform | Complete elapsed | Complete waveform | Bursts | RSS |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 500 | AA1AA | 188.964 | 159.369 | 356.416 | 291.474 | 170 | 17256 |
| 500 | BB2BB | 192.266 | 159.369 | 359.837 | 288.271 | 166 | 17244 |
| 2300 | AA1AA | 126.14 | 112.471 | 210.704 | 185.447 | 118 | 24792 |
| 2300 | BB2BB | 124.816 | 112.471 | 207.119 | 185.447 | 118 | 23724 |
| 2750 | AA1AA | 128.518 | 112.796 | 212.729 | 185.772 | 118 | 26356 |
| 2750 | BB2BB | 128.764 | 112.796 | 213.024 | 185.772 | 118 | 26900 |

**Decision.** Continue testing with the current limits on negotiated
clean links. All six calls completed. Both wide modes used about 36%
less waveform time than BW500 for this workload. Their difference is
too small to rank them from this sample. The same wide virtual modems
without the negotiated rate option required 446 bursts and 890.897
seconds of waveform for authentication alone in separate unpaced
controls. That measurement excludes gaps and does not test the timer.
Bandwidth alone does not explain the result.

The interrupted-send test withheld the last fragment of a signed line.
Delivery stayed unconfirmed. No proof could be saved at the receiver.
Reconnection did not resend the line. A fresh line started at sequence
one. A rejected handshake retained the unsent draft with no responder
DATA. Padding a valid proof with JSON whitespace passed at 8,192 bytes
and failed at 8,193. The Rust CLI test suites passed 59 tests with the
feature and 28 with default features.

## Open qualification work

These runs cover one clean link per caller per width. The [timing
gate](https://github.com/8r4n/linkwise/issues/137) still needs repeated,
isolated runs with matched controls and predeclared impairment profiles.
A standalone signature costs 3,309 bytes. The current test makes no
claim about signed batches. [Enrollment and recovery](https://github.com/8r4n/linkwise/issues/138)
need authenticated installation and durable rollback state.
[Session](https://github.com/8r4n/linkwise/issues/139) and
[proof](https://github.com/8r4n/linkwise/issues/140) work still needs
interoperability, historical trust evidence and further negative tests.
[Release readiness](https://github.com/8r4n/linkwise/issues/141) also
requires independent review, vectors, installed package tests and
evidence for a named assurance target. [Other applications](https://github.com/8r4n/linkwise/issues/142)
are outside this native chat experiment.

## Follow-up controls and provider checks

The basic BW500 unpaced control completed in 845 bursts and 1,749.610
seconds of waveform before processing and gaps. That leaves just 50.4
seconds of the verification cap. Treat this configuration as unqualified.
A separate negotiated BW500 control with version 1 P-256 credentials
and encryption used the same messages. Its single paced call verified
at 104.203 seconds and completed at 159.707 seconds, with 143.313 seconds
of waveform in 86 bursts. Both control measurements were made on the
same experimental CLI binary as the six paced calls. The two wide
results above apply to the experimental profile only.

We repeated the two-terminal strict exchange with explicit `--encrypt`
in each direction. Both passed. All four pairings of strict chat with
classical signed or encrypted clients failed closed in either role.
A build with only `secure-transfer` refused the new profile. Its 46 CLI
tests passed. The virtual legacy receipt bench passed with the
experimental binary, including signed and encrypted disconnects.

Standalone probes used the locked Rust library and [NIST ACVP sample
files](https://github.com/usnistgov/ACVP-Server/tree/c719d09ba78c58c8a2083f0967c23fafb2e088bc/gen-val/json-files).
ML-KEM-768 matched 35 decapsulation outputs including five implicit
rejections and all 20 key decisions. Invalid keys were rejected at use.
Deterministic encapsulation and key generation were outside this probe.
ML-DSA-65 matched 25 key-generation cases and six pure, empty-context
signature verification cases across six sample revisions. Forty-five
local mutations and 15 mismatched contexts were rejected. These are
sample checks outside the application. They provide no certification.

The provider accepted trailing zero bytes after valid DER keys in 25
private and 25 public key tests. The strict application extracts canonical
public keys from validated certificates. We added a complete DER check
for the private key at profile load and at TLS reload, with two more
negative fixtures for a trailing byte and duplicate PKCS#8 blocks.
The timed data above predates this parser hardening. It remains a record
of the specified binary.
