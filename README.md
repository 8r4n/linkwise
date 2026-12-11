# Linkwise Fedora review artifacts

The current review uses the [Fedora spec](review/linkwise-modem.spec) and its [source RPM](review/linkwise-modem-0.1.0~preview%5E20261211.9e46508-5.fc46.src.rpm). The [package checksums](review/SHA256SUMS) identify both files. The original source and filtered Rust vendor archive have [separate checksums](sources.sha256).

The upstream source is Linkwise commit `9e465083587438769bcff8cfcbe9a1b6475849c8`. [Pull request 39](https://github.com/8r4n/linkwise/pull/39) tracks packaging and review evidence. The source RPM is an unsigned Fedora review candidate.

The [Fedora reviewer report](review/evidence/validation.md) includes the native runtime checks, license findings and security audit. The [native x86_64 and aarch64 build jobs](https://github.com/8r4n/linkwise/actions/runs/48773060799) publish independent Rawhide build logs. Superseded source packages are retained in the Git history.
