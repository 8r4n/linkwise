# Native chat after key loss or revocation

15 December 2026 UTC · [#136](https://github.com/8r4n/linkwise/issues/136) ·
[#138](https://github.com/8r4n/linkwise/issues/138) ·
[#140](https://github.com/8r4n/linkwise/issues/140)

## What changed

The first experimental client remembered a CRL only in the running
process. A new process could accept an older signed list that was
still within its validity interval. A private station record now
commits the station to its approved generation and pinned certificates.
Opening a profile or refreshing a session also checks the saved CRL
version. A newer authenticated list is recorded before checking whether
it revoked the station or its peer.

The [enrollment procedure](../docs/architecture/pq-enrollment.md)
separates inspection from installation. [Detached verification](../docs/architecture/pq-proof-history.md)
separates an archived signature from current authorization. Users of
earlier experimental profiles must enroll explicitly.

## Observed on the Xavier

The bench ran on AArch64 Linux 5.10.216-tegra with Rust 1.100.1, the
locked `experimental-pq-chat` debug build, Python 3.8.10 and OpenSSL
3.5.10. The CLI SHA-256 was
`33d460d476abd079a210186656da9fc5ec379866d213c6f3ca36774dc418fdbe`.
Run [the terminal bench](../tools/test-pq-chat.md) with `--live-revocation`.
Only temporary credentials, local pseudo-terminals and loopback sockets
participated. The harness supplied the fingerprint of its own fixture.

| Test | Observed result |
| --- | --- |
| Fresh installation | Unenrolled load, wrong digest, repeated enrollment and rotation with no predecessor failed. |
| State storage | Symlink, truncated file, edited generation, relative directory and exposed directory failed. The original private file still worked. |
| Mandatory policy | Both call directions negotiated the required suite without `--encrypt`. The launcher refused plain native chat. |
| Text and receipt | Each direction used 13,977 caller and 10,383 responder DATA bytes. OpenSSL checked the signatures. |
| Interrupted line | The receiver could not export the partial line. Reconnection started a fresh sequence with no replay. |
| Renewed station | Both profiles advanced by one generation. The old profiles, a skipped generation and the retired key under a newer generation failed. |
| Lost private key | Removing the renewed signing key blocked that client. Both profiles could move to a fresh issuer and keys without the lost secret. |
| Old message and receipt | Current verification rejected the old signature. The separately pinned archive verified both signatures with historical trust, time and revocation unknown. |
| Peer revocation | The receiving terminal rejected the peer at live refresh and ended the session. New processes rejected both affected profiles, even after the old still-valid CRL was restored. |

A separate OpenSSL-signed message verified after the fixture keys and
state were removed. The CLI accepted an archive padded to 65,536 bytes
and proof padded to 8,192 bytes. One extra byte failed in both cases.
Changed session, record, certificate signatures, duplicate fields and
unknown fields failed. The certificate tests recomputed the archive
digest after mutation.

See the [published vector checks](2026-12-15-pq-vectors.md) and the
[virtual loss screen](2026-12-15-pq-impairment.md) for separate
provider and link evidence.

## Remaining questions

This test cannot validate the independent approval channel, defeat an
attacker who restores the whole station disk, prove the time of a past
signature or qualify a production key store. No platform or provider
pair beyond the tested build is inferred. [#135](https://github.com/8r4n/linkwise/issues/135)
still needs module provenance and mixed-provider evidence. The
[ML-DSA TLS specification](https://datatracker.ietf.org/doc/draft-ietf-tls-mldsa/06/)
used by this build remains a draft. The repeated paced matrix and
independent review in [#141](https://github.com/8r4n/linkwise/issues/141)
are release conditions. There is no approval for production or formal
validation claim.

## Review follow-up

A review of the initial change found that a replacement leaf with a new
serial could retain the old key if the operator approved its fingerprint.
Rotation now requires fresh key material for any changed certificate.
The approval manifest shows station public key identifiers in addition
to certificate digests. The regression stages a new issuer-signed leaf
with the original key, first at the station and then at its peer. It
also attempts to rotate with a rolled-back CRL and corrupts just the
saved checksum. The measurements above describe the first build.
