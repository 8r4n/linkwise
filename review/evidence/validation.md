# Linkwise modem Fedora review candidate

The candidate is `linkwise-modem-0.1.0~preview^20261211.9e46508-5.fc46` from [upstream commit 9e46508](https://github.com/8r4n/linkwise/tree/9e465083587438769bcff8cfcbe9a1b6475849c8). The review concerns unsigned builds for Fedora Rawhide.

## Reproduce the review

Download the [spec](https://raw.githubusercontent.com/8r4n/linkwise/3ff1bcda18f6ad26ea9f79b08e0c0c61a0417005/review/linkwise-modem.spec) and [source RPM](https://raw.githubusercontent.com/8r4n/linkwise/3ff1bcda18f6ad26ea9f79b08e0c0c61a0417005/review/linkwise-modem-0.1.0~preview%5E20261211.9e46508-5.fc46.src.rpm). Compare them with the [review file hashes](review-inputs.sha256). From their directory, run `fedora-review --name linkwise-modem` with a native Rawhide mock profile. The packager downloaded and compared all [eight source inputs](source-inputs.sha256) at the [pinned source revision](https://github.com/8r4n/linkwise/tree/60494b782eb0d86676a8f0a1c3605687bad8da94).

## Dependency update

The upstream manifest now requires serde_json 1.0.157 and the lockfile selects it. These are the only two modified files among the 126 upstream source files. All 15 changed paths in the filtered vendor archive belong to serde_json. [The file comparison](source-delta.txt) records the scope. Generating the archive twice with cargo-vendor-filterer 0.5.18 produced identical bytes. The [upstream audit](upstream-security-check.json) records the before and after advisory checks. The [Fedora source audit](security-audit.txt) also lists any informational warnings that remain.

## Native installation

On December 11, 2026, Fedora Review rebuilt the SRPM in a fresh native Rawhide AArch64 mock root. The build passed 178 enabled Rust tests, the CLI suite and the virtual modem check. There were 21 optional Rust tests skipped. Both the main and policy RPMs were installed in a separate booted Fedora system with SELinux enforcing. The [build output hashes](mock-output.sha256) identify the resulting binaries and the SRPM emitted by mock.

The ordinary Fedora standalone 0.1.0 preview sorts higher than the prerelease. Giving DNF the release 5 modem and its policy as two local files selected a one-time downgrade. Earlier review revisions 1 and 4 upgraded normally. The installed RPM identifies serde_json 1.0.157. The user and system services remained disabled by default. When started deliberately, the daemon ran in the `linkwise_modem_t` domain and received two BW500 level-2 frames at 48 kHz through kernel ALSA loopback. A separate decoder verified the expected 22-byte payload, control 0x99 and CRC. The test checked the installed operator guides, three manuals and the full Unicode notice. Erasing the packages removed both SELinux modules and preserved the operator’s existing configuration. No radio was connected. [Native test excerpts](native-test-results.txt) and the [post-removal checks](station-after-erase.txt) give the details.

## Automated and manual review

The [Fedora Review template](fedora-review-template.txt) and [machine report](fedora-review.xml) record the automated findings. The [rpmlint output](rpmlint.txt) covers the spec and original source RPM plus all four binaries. The [user-unit scriptlet test](user-unit-macros.txt) compares the actual RPM headers with the Fedora macros and reproduces the review tool’s whitespace-sensitive result. Its [script](check-user-unit-macros.py) runs with Fedora’s system Python in a directory containing the main AArch64 RPM. The [license analysis](license-triage.md) distinguishes material present in the runtime package from test, documentation and build-only inputs.

The [Rawhide crate provider report](rawhide-crate-providers.json) compares 119 locked crate and version pairs per target for both x86_64 and AArch64. Both architectures offer serde_json 1.0.157 with the required features. Eight other crate names have no provider at any version, 25 more locked pairs only have providers at different versions, and two additional exact base versions lack a requested feature. The eight absent crates are cpal, dasp_sample, hashify, hound, mail-builder, mail-parser, rmcp and rmcp-macros. The packager requests review of the filtered vendor source. Fedora’s reviewer decides how much must be unbundled and whether the licensing and remaining manual checks are sufficient for acceptance.

The [Fedora review process](https://docs.fedoraproject.org/en-US/package-maintainers/Package_Review_Process/) describes the independent review and sponsorship steps.

The independent [packaged-lock comparison](audit-comparison.txt) returned three known vulnerabilities for release 4 and zero for release 5 using the same RustSec database. Both locks produced the same five informational warnings. Two cover chrono 0.4.45 (unmaintained) and lru 0.16.4 (unsound). The other three concern [yanked registry versions](serde-registry-status.json) of serde, serde_core and serde_derive 1.0.229. None of those three registry records supplies a reason for the yank. The version and checksum of each of those three dependencies was unchanged in this update.

The completed run reported one automated MUST issue. Fedora Review expects trailing whitespace after the final user-service scriptlet command. Restoring just the whitespace reproduced the match against the unmodified RPM headers. The template leaves 23 MUST, 11 SHOULD and 1 EXTRA checklist items for human review. Both independent rpmlint runs returned zero errors and six warnings. All six came from the policy subpackage and concern the spelling of “loopback”, the lack of separate documentation, and four file operations expanded from Fedora SELinux macros.
