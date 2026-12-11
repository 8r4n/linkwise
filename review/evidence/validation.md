# Linkwise modem Fedora review candidate

On December 11, 2026, the Linkwise packaging tests exercised the unsigned `0.1.0~preview^20261204.fdccaf5-4.fc46` candidate for Fedora Rawhide. The upstream source is [fdccaf5](https://github.com/8r4n/linkwise/tree/fdccaf5b60ba63fe309f88affc2f3a7b366a0d3d). A Fedora reviewer will decide whether the packaging and bundled sources meet the distribution’s requirements.

## Reproduce the review

Download the [spec](https://raw.githubusercontent.com/8r4n/linkwise/2ad928b2775418c693707cabefdb065e8e6f7598/review/linkwise-modem.spec), [source RPM](https://raw.githubusercontent.com/8r4n/linkwise/2ad928b2775418c693707cabefdb065e8e6f7598/review/linkwise-modem-0.1.0~preview%5E20261204.fdccaf5-4.fc46.src.rpm) and [checksums](review-inputs.sha256) into one directory. The source RPM’s SHA-256 is `5a10713d11b494aedef62969af944a3025eabbefcdccbc704d8b1180f8d3c049`. Its spec and all eight [public source files](https://github.com/8r4n/linkwise/tree/ea67832afe41d72ca8119b1f45a8060bc8c23445) matched the downloaded inputs byte for byte. The [source checksums](source-inputs.sha256) identify each file.

On a configured Rawhide AArch64 Mock host, run the following from that directory.

```sh
sha256sum --check review-inputs.sha256
mock -r fedora-rawhide-aarch64 --rebuild 'linkwise-modem-0.1.0~preview^20261204.fdccaf5-4.fc46.src.rpm'
fedora-review --mock-config fedora-rawhide-aarch64 --name linkwise-modem
```

## Build and installed-package tests

FedoraReview 0.12.0 built the package in a newly created AArch64 Rawhide Mock 6.9 root. All 178 enabled Rust tests passed, 21 optional tests were skipped, and the CLI and modem simulation checks passed. The [output digests](mock-output.sha256) include the four binary RPMs and the source RPM that Mock generated. The rebuilt source RPM has a different file hash. Its spec and eight source members are identical to the public review input.

On an enforcing Fedora 46 Rawhide AArch64 guest, DNF upgraded review release 1 normally. The older standalone `0.1.0-1` sorts above the review snapshot. An ordinary upgrade kept it installed. Giving DNF both local RPMs explicitly downgraded the modem and installed its matching policy package.

The system and user services were initially disabled. Once started, the daemon ran in `linkwise_modem_t` and received two BW500 level-2 frames using the kernel ALSA loopback at 48 kHz. An independent decoder recovered the exact 22-byte payload, control byte and CRC. Both operator guides were installed, and all three manual pages rendered. Erasure removed the units and SELinux policy and [preserved the station configuration byte for byte](station-after-erase.txt). No radio was attached. See [native test excerpts](native-test-results.txt) and [the installed license breakdown](native-license-check.txt).

## Lint and scriptlets

[rpmlint 2.10.0](rpmlint.txt) checked the original SRPM, spec and four binary RPMs. It reported zero errors and six warnings. A second run checked the four installed packages with the same result. All six concern the policy subpackage, covering the spelling of “loopback”, the lack of separate documentation, and four file operations from Fedora’s SELinux macros. The subpackage carries its license.

The [FedoraReview text template](fedora-review-template.txt) and [machine report](fedora-review.xml) record one automated MUST finding. The template preserves the tool output with private work paths replaced. It leaves 23 MUST, 11 SHOULD and one EXTRA checklist items for human review. FedoraReview’s user-unit check expects trailing whitespace at the end of the stored scriptlets. The built RPM contains the full standard install, removal and restart macro bodies. Restoring only trailing whitespace makes the check’s regex match. See the [RPM header comparison](user-unit-macros.txt). To repeat it, run [the check](check-user-unit-macros.py) with Fedora’s system Python from a directory containing the built AArch64 modem RPM.

## Review decisions

The [license triage](license-triage.md) traces scanner findings back to actual source files and distinguishes runtime code from notices, build-only crates and test fixtures. Release 4 attributes the Unicode data used in two compiled lookup tables.

The [Rawhide crate provider report](rawhide-crate-providers.json) records the repository queries for AArch64 and x86_64. Neither architecture provided any version of `cpal`, `dasp_sample`, `hashify`, `hound`, `mail-builder`, `mail-parser`, `rmcp` and `rmcp-macros`. Other crates had a different packaged version. For example, Rawhide provided rustfft 6.4.0 and the candidate locked 6.4.1. The project requests review of the filtered vendor source, and Fedora can require unbundling or further changes. The [Fedora package review process](https://docs.fedoraproject.org/en-US/package-maintainers/Package_Review_Process/) governs downstream acceptance.

## Hosted builds

The [native x86_64 and aarch64 jobs](https://github.com/8r4n/linkwise/actions/runs/48768563772) independently regenerate the input archives, rebuild the source RPM offline in a clean Rawhide Mock root, and run rpmlint. Each job publishes the RPMs and logs. The live station and SELinux results above come from the separate booted Rawhide aarch64 guest.
