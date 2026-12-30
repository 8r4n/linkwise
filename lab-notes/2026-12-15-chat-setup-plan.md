# First-time encryption setup · 15 December 2026

## Verified baseline

The [released Ubuntu ARM64 client](2026-12-15-command-reference.md)
reported support for experimental strict native chat with encryption
off by default. This test used that 0.1.1 preview executable in both
terminals, a private Ubuntu runtime and OpenSSL 3.5.10 for the fixtures.
The executable SHA-256 was
`255a1c2470bbced7898dc3776e95aec107b3fa17ca188be2d360b9925a5237a9`.

The [separate provisioning test](../tools/test-pq-separated.md) used two
disposable station directories on one host. Its independent public
manifest checks passed. The clients refused a swapped approval and a
wrong trust store. Each client then initiated a separate session.

| Caller | Receiver | Verified messages | Signed receipt | DATA bytes reported |
| --- | --- | ---: | --- | --- |
| AA1AA | BB2BB | 2 | Verified | 13972 / 10377 |
| BB2BB | AA1AA | 2 | Verified | 13972 / 10377 |

The session identifiers differed. The test used local software peers
and simulated approval. It exercised no audio device, modem or radio.
The fixture software prepared the credentials and public approvals.
A second human operator and an independent issuer did not participate.

## Gap identified by source inspection

The [CLI](../rust/src/main.rs) exposes capability reporting, manifest
inspection, enrollment, rotation and checking. The
[trust implementation](../rust/src/pki/trust.rs) expects a prepared
profile, local key, public material and separately selected state.
A fresh operator has no built-in path to generate a request or assemble
a first profile. A read-only preview must avoid the active check that
can persist a newer revocation list number.

## Proposed work and open questions

[The implementation plan](../docs/architecture/chat-setup-plan.md) and
[its five tasks](https://github.com/8r4n/linkwise/issues/171) cover setup
and documentation. No setup command or new key storage format was
implemented in this planning change.

The provider still needs a tested request and key serialization path.
Issuer procedures, recovery after partial writes, demo isolation and
eight-platform usability remain unverified for the proposed command.
The bench result gives no independent assurance, production approval
or RF evidence.
