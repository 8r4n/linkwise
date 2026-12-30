# OpenSSL and Linkwise strict chat interoperability

15 December 2026 UTC · [#135](https://github.com/8r4n/linkwise/issues/135)
· [#139](https://github.com/8r4n/linkwise/issues/139)
· [#140](https://github.com/8r4n/linkwise/issues/140)

## Verified on the ARM64 bench

At 04:45 UTC the [cross-provider test](../tools/test-pq-provider.md)
completed eight fresh handshakes on Linux 5.10.216-tegra, aarch64.
One real Linkwise CLI used the experimental profile, rustls 0.23.46,
aws-lc-rs 1.19.0 and aws-lc-fips-sys 0.14.4. A separate C process used
OpenSSL 3.5.10 with memory BIOs. Python 3.8.10 drove a local PTY and
the two-port simulator. The initial run used the #146 test binary
identified below and the fixture helpers at
[cdc837c](https://github.com/8r4n/linkwise/tree/cdc837cf29cbe8eca70142a3bf9e1eb0f0c9e6eb).
The test required neither a radio nor recorded traffic.

The peer checked TLS 1.3, SecP256r1MLKEM768, TLS_AES_256_GCM_SHA384,
ALPN `linkwise-chat/3`, both raw certificate types, no resumption
and no early data. An OpenSSL handshake callback compared SHA-256
of each observed DER SubjectPublicKeyInfo to the corresponding
fixture key. It inspected both CertificateVerify messages for scheme
0x0905 and 3,309 signature bytes. OpenSSL also enforced the expected
Linkwise public key and verified its possession.

Each positive run used a 30-byte Linkwise line and a 24-byte OpenSSL
reply. The peer verified the Linkwise line, signed a reply acknowledging
that exact line and verified the separate receipt for its reply.
Linkwise accepted the reply, showed delivery through message one
and exported a proof with the same hashed session ID as the peer.
The two directions had different session IDs. Both roles completed
without the CLI's optional encryption flag.

One trial ran per cell. Each pair of byte counts is caller DATA followed
by responder DATA, including wire framing. The wrong-binding control
ends at exporter verification. The other negative cases reach the
application signature or receipt checks after successful TLS and
role binding.

| Case | Linkwise caller | OpenSSL caller | Result |
| --- | ---: | ---: | --- |
| Positive | 13,981 / 10,288 | 10,406 / 13,860 | Both signed exchanges completed |
| Opposite role's binding | 7,013 / 6,861 | 6,979 / 6,831 | No verified peer, draft retained |
| Reply signed for wrong role | 10,512 / 10,288 | 10,406 / 10,391 | Verification failed, delivery unconfirmed |
| Signed wrong commitment | 10,512 / 10,288 | 10,406 / 10,391 | Receipt rejected, delivery unconfirmed |

Both applications of each incorrect reply produced no displayed reply
or acknowledgment credit. Message and receipt export attempts failed.
Both recorded directions passed framing checks and contained no literal
test line. This is a check for those known strings. The independent
signature and exporter checks establish the positive protocol result.

## Build evidence

The C peer used GCC 9.4.0 and the headers and shared libraries from the
[conda-forge ARM64 package](https://conda.anaconda.org/conda-forge/linux-aarch64/openssl-3.5.10-he6ad1d5_0.conda).
The fixture process used an empty OpenSSL configuration.

| Artifact | SHA-256 |
| --- | --- |
| Linkwise CLI | `33d460d476abd079a210186656da9fc5ec379866d213c6f3ca36774dc418fdbe` |
| C peer | `e7840c789cc2b2c9f290f72d318e05e8269567a6e20c5c2594e3d020f9db49bc` |
| OpenSSL package | `3777c7dcf266009fb0fec6577aac04d6bda0fe1a69d6daed712815aae7ac4e02` |
| OpenSSL CLI | `de549676692349bd3fd319eaae4654494523c2c540a45d5b07ed6247781cd08c` |
| libssl.so.3 | `b3ad028a8207030c727c21e158de5e5207b21223534e5c48ee086cf4a4aaaff8` |
| libcrypto.so.3 | `2623a91f923b8fb032717ec3660efd026a7db7645bd6a6a96b5f2b2e5c2d0e47` |

## Pilot failures and open questions

An early positive run closed the simulated command socket with unread
status notices. That reset the receiver during teardown. The driver
now drains through the disconnect notice. An early refusal test waited
for a generic disconnect message after a previously verified call.
The UI reports unconfirmed delivery in that case. The final check
requires the specific rejection, the unconfirmed delivery notice and
the absence of both proofs. Both pilot failures are excluded from the
eight final trials.

The simulator supplies modem notices and has no channel model. These
counts cannot predict elapsed time, airtime or completion rates.
OpenSSL ran as an independent test peer with prevalidated synthetic
keys. This does not qualify a second full station implementation, the
older ECDSA path, any OpenSSL deployment configuration or a FIPS claim.
Independent review, wider platform tests and module qualification
remain open under [#136](https://github.com/8r4n/linkwise/issues/136).
