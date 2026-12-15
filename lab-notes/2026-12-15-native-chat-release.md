# Linkwise Modem 0.1.1 · native encrypted chat

[Release and checksums](https://github.com/8r4n/linkwise/releases/tag/v0.1.1-preview) · [Operator guide](../docs/install/encrypted-chat.md) · [Release evidence #141](https://github.com/8r4n/linkwise/issues/141) · [Qualification #136](https://github.com/8r4n/linkwise/issues/136)

## Decision

The preview supports evaluation of **Linkwise native chat on isolated
virtual links with disposable identities**. The standard installers include
the provider. Installation creates no identity, selects no peer and leaves
encryption off. A plain `linkwise chat LOCAL` call in an unconfigured shell
does not protect text. A participant must select an enrolled strict profile.
The normal invocation is `linkwise chat --pki FILE --encrypt LOCAL`.
With that profile selected, omitting `--encrypt` still requires protection.
A failed handshake is a stop condition.

The experimental v3 profile requires TLS 1.3, SecP256r1MLKEM768,
TLS_AES_256_GCM_SHA384, mutually pinned ML-DSA-65 station identities,
an exporter binding in each role and individually signed statements.
Hybrid key agreement meets this experiment’s requirement for an
ML-KEM contribution to each session. It retains P-256. A requirement
to eliminate every classical component remains unmet. The earlier
`pqc-chat` profile with classical identities is a different feature.
These results apply neither to encrypted VarAC nor to Winlink or mail
and file encryption.

The [IANA TLS registry](https://www.iana.org/assignments/tls-parameters/tls-parameters.xhtml#tls-signaturescheme)
assigns 0x0905 to ML-DSA-65. The [IETF specification record](https://datatracker.ietf.org/doc/draft-ietf-tls-mldsa/)
and the [independent peer transcript checks](2026-12-15-pq-provider.md)
document the identifier and what the test actually observed. Keep
wire compatibility experimental pending independent review.

## Platform evidence

The [publication build](https://github.com/8r4n/linkwise/actions/runs/49541118200)
used [908b250](https://github.com/8r4n/linkwise/commit/908b250e99cceac95949fa8ee08c069fba464545).
The only change since the [seven green workflows on the candidate](https://github.com/8r4n/linkwise/pull/162)
was the [publication request](https://github.com/8r4n/linkwise/pull/163).
The [public download receipt](evidence/2026-12-15-pq-preview/public-assets.json)
records the tag, time of publication and all 16 asset hashes. The
[CI archive digests](evidence/2026-12-15-pq-preview/ci-assets.json)
bind each installer and checksum to its build artifact. The
[public download check](../tools/verify-modem-preview.md) matched all
sixteen files to the GitHub metadata and the CI copies. A checksum
detects a mismatch. It cannot authenticate a publisher.

| Native runner and installer | x64 | ARM64 | Configured provider linkage |
| --- | --- | --- | --- |
| Ubuntu 24.04 DEB | [Pass](https://github.com/8r4n/linkwise/actions/runs/49541118200/job/152532953250) | [Pass](https://github.com/8r4n/linkwise/actions/runs/49541118200/job/152532953147) | Vendored, static |
| Fedora 45 RPM | [Pass](https://github.com/8r4n/linkwise/actions/runs/49541118200/job/152532953098) | [Pass](https://github.com/8r4n/linkwise/actions/runs/49541118200/job/152532953131) | Vendored, static |
| macOS 15 PKG | [Pass](https://github.com/8r4n/linkwise/actions/runs/49541118200/job/152532953403) | [Pass](https://github.com/8r4n/linkwise/actions/runs/49541118200/job/152532953258) | Private dylib |
| Windows EXE | [Pass](https://github.com/8r4n/linkwise/actions/runs/49541118200/job/152532953222) | [Pass](https://github.com/8r4n/linkwise/actions/runs/49541118200/job/152532953337) | Private DLL on each architecture |

All eight native jobs tested fresh plaintext by default, both protected
calling roles, receipt and proof checks, and revocation through restart
and CRL rollback. See the [selected installed test output](evidence/2026-12-15-pq-preview/installed-tests.json).
Each Unix job also tested separate provisioning, live revocation, expiry
and failure on interrupted data. The [Windows installation receipts](evidence/2026-12-15-pq-preview/windows-lifecycle.json)
matched the two public EXEs. Both architectures passed fresh default
and silent installs, upgrades from running and stopped service fixtures
and removal preserving user fixtures. The x64 runner used Server 2025
Datacenter build 26100. ARM64 used Windows 11 Enterprise build 26200.
These unattended runners do not establish interactive desktop behavior.

Both public WinGet download and manifest jobs passed on [arm64](https://github.com/8r4n/linkwise/actions/runs/49541118200/job/152545663162) and [x64](https://github.com/8r4n/linkwise/actions/runs/49541118200/job/152545663271). These jobs did not install with WinGet or submit a community manifest.

The hosted Windows installers are unsigned. The macOS preview lacks
Developer ID distribution signing and notarization. The
[Unix object inventory](evidence/2026-12-15-pq-preview/unix-payloads.json)
records fourteen executable or library hashes, CPU types and load
dependencies across the six Unix packages. The
[Windows inventory](evidence/2026-12-15-pq-preview/windows-payloads.json)
covers six PE images. All 17 embedded file hashes per Windows installer
matched the Inno records. Each CLI imported the provider named in its
manifest. Windows recorded the Cargo lock digest using CRLF line endings.
Converting the release lockfile from LF to CRLF reproduces that digest.
The ARM64 provider imports the Microsoft Visual C++ runtime.

For the Unix assessment, stream the trusted DEB payload with
`dpkg-deb --fsys-tarfile` and the RPM or macOS component payload with
`bsdtar`. Hash both installed programs under `/usr/bin` or
`/usr/local/bin` and the private macOS dylib in `/usr/local/lib/linkwise`.
Inspect ELF dependencies with `readelf -dW` and build IDs with
`readelf -nW`. The Mach-O load commands show the CLI’s private search
path and dependency. On Windows, compare the installed CLI and DLL
digests with `chat-provider.json` and inspect imports with
`dumpbin /dependents`. The recorded static checks read packaged images
without executing them. They exclude GUI helpers and system libraries
and do not establish which code ran inside a validated boundary.

The [ARM64 Linux artifact](https://github.com/8r4n/linkwise/actions/runs/49541118200/artifacts/16879769804)
has a different Debian archive hash from the candidate. Both extracted
executables matched the [candidate bytes](evidence/2026-12-15-pq-preview/protocol.md)
exactly. The [release client controls](evidence/2026-12-15-pq-preview/arm64-controls.json)
repeated the two OpenSSL roles, six deliberate signature or binding
failures, seven rejected starts with zero responder DATA, fragmentation,
tampering, truncation, replay, absence of a provider and signing-only
card imports. See [the bench setup](2026-12-15-pq-preview-trials.md).

The [release audit](https://github.com/8r4n/linkwise/actions/runs/49541118200/job/152530262820)
checked 296 project dependencies against 1,650 advisories. Installing
the audit tool reported a withdrawn pin-project-lite 0.2.17 in its
own build. The project locks 0.2.19. The default CLI suite passed 28
tests. Eleven station tests passed and one required a waveform fixture.
The latter passed alongside the other eleven on Linux ARM64 at both
the release and follow-up revisions. To repeat, use the
[verified level 4 grid](../tools/fetch-modem-profile.py), set
`LINKWISE_BW500_PROFILE` to its full path and run
`cargo test --locked --manifest-path rust/Cargo.toml --test olm_station -- --include-ignored`.
These are default-feature source builds. The separate experimental
client and modem suites are recorded in the candidate note.

## Security and protocol evidence

| Question | Verified scope | Remaining limit |
| --- | --- | --- |
| Do both stations control their own signing keys? | [Separate provisioning](2026-12-15-pq-separated.md) generated keys in separate directories, removed the issuer before enrollment and checked public manifests independently. Wrong state and swapped approvals failed. | The bench simulated the approval channel under one account. Multi-user isolation and real-world approval remain open. |
| Can missing protection silently become plaintext? | [Provider-absence trial](2026-12-15-pq-no-provider.md) blocked 24 protected starts before any connection. Six incompatible calls released no drafts. The [negative bench](../tools/test-pq-refusal.md) also checks incomplete and replayed records. | The no-provider build used Linux ARM64. No claim for every missing DLL or loader failure. |
| Do invalid credentials stop traffic? | [Certificate tests](2026-12-15-pq-expiry.md) rejected expired and future leaves. A live expiry disconnected the session. Live revocation and restart with a stale CRL failed closed. | Root expiry, unattended renewal and recovery on each OS need separate trials. |
| Are proofs independent of a modem acknowledgment? | Signed lines commit to the session, roles, sequence and message. The OpenSSL peer verified the signed reply receipt. Linkwise rejected the peer’s incorrect binding, role and commitment values. The [proof guide](../docs/architecture/pq-proof-history.md) describes archival checks. | Receipt proves application acceptance. It cannot prove a person read a message. The independent peer is a test implementation. |
| Do other protocols still work? | [Ubuntu ARM64 baseline](2026-12-15-preview-regressions.md) exercised native v2, VarAC text with a synthetic peer, B2F, signed mail, consent and secure file transfer. | No live third-party deployment was tested. The full CMS postcard test lacked an approved mail provider. |
| What failed earlier? | [The earlier 18/20 series](2026-12-15-pq-cohort.md) missed two modem acknowledgments. The separately reproduced [stale query reply](2026-12-15-bw500-query.md) has a regression test. The next debug series completed 20/20. | The cause of the older two misses is unresolved in [#149](https://github.com/8r4n/linkwise/issues/149). Later passes do not erase them. |

## Measured virtual delivery

The [clean BW500 series](2026-12-15-pq-preview-trials.md)
passed 20 of 20, ten per calling role. All 60 expected deliveries and
modem acknowledgments, 20 signed receipts and proof audits passed. The
median interval from connect to signed receipt was 289.645 seconds.
The 95th percentile was 290.431 seconds. This meets the
[proposed consecutive-call threshold](../docs/architecture/post-quantum-chat-plan.md)
for this virtual ARM64 configuration only. Keep the 120-second
inactivity limit and 1,800-second total verification cap.

| Trial set on the Ubuntu ARM64 candidate | Passed | Scope |
| --- | ---: | --- |
| [Clean wide calls](2026-12-15-pq-late-loss.md) | 4 of 4 | One call per direction per wide mode |
| [Early erasures](2026-12-15-pq-candidate-impairments.md) | 12 of 12 | Two schedules, two directions, three widths |
| [Two-second pause](2026-12-15-pq-late-loss.md) | 6 of 6 | Delay caller burst five |
| [Later reply loss](2026-12-15-pq-late-loss.md) | **0 of 6** | Both roles disconnected before chat at all three widths |
| [Cross-build calls](2026-12-15-pq-build-rollback.md) | 12 of 12 | Earlier and candidate clients across issuer and key changes with trust state intact |

The [earlier package series](2026-12-15-pq-packaged-impairments.md) and
the [previous debug series](2026-12-15-pq-cohort.md) are separate records.
The cross-build test switches between two binaries reporting 0.1.1.
Package manager downgrade, restoration of an entire trust directory,
live update and administrative rollback remain outside this test.

**Known preview limit.** Removing responder bursts eight and nine left
the virtual receiver waiting for the next full waveform. The receiver
timed out before the waveform arrived. The
[modem-only reproduction and change](https://github.com/8r4n/linkwise/pull/164)
are separate from the release. With the same preview client and a
development modem, the [six retests](evidence/2026-12-15-pq-preview/query-retest.csv)
passed in both directions. The [registered inputs](evidence/2026-12-15-pq-preview/query-retest.json)
identify that test. All 19 modem unit tests and 18 targeted query cases
passed. The change allows one 3.2-second extension on a matching query
per accepted full DATA burst, only in the negotiated virtual modem.
No preview installer contains this follow-up.

A second retest used the actual [Ubuntu ARM64 CI installer from #164](https://github.com/8r4n/linkwise/actions/runs/49541928815/artifacts/16880898352).
Its client hash is identical to the preview. Its modem hash is
`e44ec7102fa8545e265e19bdb56f1a7ca3833ac1d3d5f24abb3aeb07d1e4f367`.
The [packaged pair completed all 18 calls](evidence/2026-12-15-pq-preview/query-package-replies.csv)
across the three erasure schedules, two calling roles and three widths.
All 54 messages, 54 modem acknowledgments and 18 signed receipts passed
their checks. Both BW500 late reply cases reached a signed receipt in
under 298 seconds. All final DATA gaps were zero.

The [plan](evidence/2026-12-15-pq-preview/query-package-plan.json)
records the private loader wrapper hashes, waveform inputs and test order.
Run the [virtual bench](../tools/test-pq-bw.md) with the same grid,
tone profile and pacing as the preview, using the packaged pair from
the follow-up. The series ran from 12:51:39 to 13:10:20 UTC with up
to four concurrent pairs. Input hashes matched again at the end. This
retest covers the specified erasures on one operating system and CPU.

## Provider and assurance boundary

The [inventory procedure](../tools/pq-release-inventory.md) checked 208
[locked crate archives](evidence/2026-12-15-pq-preview/source-inventory.json) for six target triples. It covered the
separate Windows ARM64 dependency. The shipped
client enables `audio-device,experimental-pq-chat`. The locked
`aws-lc-fips-sys` 0.14.4 archive reports AWS-LC 4.2.0 in its header.
Windows ARM64 uses a [separately pinned 5.17.0 DLL](../packaging/windows/chat-provider.md).
The OpenSSL 3.5.10 fixture and comparison peer are test tools. They
are outside the shipped strict session provider.

[CMVP certificate 5596](https://csrc.nist.gov/projects/cryptographic-module-validation-program/certificate/5596)
describes a static module. Its [security policy, section 2.2](https://csrc.nist.gov/CSRC/media/projects/cryptographic-module-validation-program/documents/security-policies/140sp5596.pdf)
identifies 4.0.0 test artifacts. This record does not establish coverage
for either of the above source versions, the packaged shared libraries,
their deployed operating environments or their approved services.
**FIPS validation of these packages is unverified.** An algorithm test,
module self-test or provider flag alone cannot establish it.

The [November AWS-LC advisory](https://github.com/aws/aws-lc/security/advisories/GHSA-h63c-583w-4qfw)
concerns padded CBC and ECB processing. The strict TLS suite uses GCM.
The published patches include 4.2.0 and 5.7.0. This comparison covers
that advisory only. The [dependency audit](2026-12-15-preview-audit.md)
records the Rust changes. The remaining chrono maintenance warning
is tracked in [#161](https://github.com/8r4n/linkwise/issues/161).

## Stop, update and recover

Disconnect both terminals on a trust failure. Keep the protected profile,
trust state and revocation floor intact. Preserve the operator’s unsent
draft privately. Do not retry as a plain call, clear the trust directory,
return to a revoked generation or forward an uncertain line automatically.
Verify the clock, installed provider, current CRL and independently
authenticated enrollment record before any recovery. Follow the
[enrollment and rotation guide](../docs/architecture/pq-enrollment.md).
A code rollback to a client unable to enforce this policy requires stopping
protected service. A previous release cannot authorize weaker operation.

Release readiness for operational use still requires independent protocol
and implementation review, resolved findings and appropriate approval of
the support matrix. Code signing, desktop installation qualification,
platform-specific binary inventories, offline rollback and the remaining
cross-provider cases remain open under [#141](https://github.com/8r4n/linkwise/issues/141)
and [#148](https://github.com/8r4n/linkwise/issues/148). No production,
whole-product or formal compliance claim is made.
