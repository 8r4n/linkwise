# Strict chat policy across Ubuntu ARM64 builds

15 December 2026 UTC · [Release evidence #141](https://github.com/8r4n/linkwise/issues/141) · [Native chat #136](https://github.com/8r4n/linkwise/issues/136)

## Result

The earlier executable honored the generation, retired keys and
revocation state saved by the candidate. Three consecutive trials
completed **12 of 12** encrypted loopback calls across these builds
between 12:23:43 and 12:24:56 UTC. Both clients reported encryption
off by default and mandatory for a selected strict profile.

## Binaries

Both Debian packages identified themselves as `linkwise-modem` 0.1.1
for ARM64. The included checksums passed. The CLI extracted for each
test matched the SHA-256 of `usr/bin/linkwise` read directly from
its package.

| Input | SHA-256 |
| --- | --- |
| [Earlier package](https://github.com/8r4n/linkwise/actions/runs/49528571329) | `1d6feec9e2c636fcdd323862836c9aa562ec3e69f99d57f5f8b32023149d746b` |
| Earlier CLI | `dec120bf135a78da5bba6767b9ae57338559d16e593055229016522d8964a299` |
| [Candidate package](https://github.com/8r4n/linkwise/actions/runs/49532140956) | `06a62c920ec7e55c7c0d5807a5a345d4d509287ec95039529a98fc9b0eee116a` |
| Candidate CLI | `255a1c2470bbced7898dc3776e95aec107b3fa17ca188be2d360b9925a5237a9` |

The ARM64 Linux host used isolated Ubuntu 24.04 runtime libraries,
Python 3.8.10 and OpenSSL 3.5.10. The [build switch test](../tools/test-pq-build-rollback.md)
used the separate station and terminal helpers at [676c633](https://github.com/8r4n/linkwise/commit/676c633dba0dee26deb9caee254a89560c4085ad).
Each trial created new test identities and fresh private directories.
No station services, operating system packages or radio settings changed.

## Verified observations

Each trial enrolled two stations with the earlier client and kept the
same state directories across all executable changes. Each station made
its own signing key. Expected approvals came from the fixture’s public
material. Clients ran in separate pseudoterminals on one host account.

| Stage | AA1AA | BB2BB | Calls completed |
| --- | --- | --- | ---: |
| First generation | Earlier | Candidate | 6 of 6 |
| Replacement issuer and station keys | Candidate | Earlier | 6 of 6 |

Every stage exercised both callers. Each call carried 13,972 caller
and 10,377 responder DATA bytes. Signed text in both directions,
receipt commitments and proof checks passed. Each trial yielded four
distinct session identifiers. Read-only checks and successful calls
preserved the contents of the enrolled records.

Before installing generation two, the candidate rejected a skipped
generation and a wrong manifest digest. Both executables subsequently
refused the old profiles, duplicate enrollment and retired keys
presented as generation three. Both rejected the earlier message and
receipt signatures under the new identities. A pinned public archive
verified those same signatures while reporting historical trust,
signing time and revocation as unknown. The strict launcher also
blocked ordinary native chat on both executables.

A separate fixture retained a disposable issuer to revoke one leaf.
The candidate persisted the newer certificate revocation list number
even though the local and peer certificate checks failed. Restoring
only the older signed list failed on both builds at profile check and
during attempted rotation. The stored records remained unchanged on
those rejected attempts.

## Limits

This was a process-level switch between extracted builds of the same
package version. It did not exercise an operating system installer,
an upgrade during a call, other architectures or rollback of the
entire trust volume. The host simulator used only loopback. No modem,
waveform or RF path participated. Independent security review remains
open.
