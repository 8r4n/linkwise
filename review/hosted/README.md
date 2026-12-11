# Fedora revision 5 hosted verification

Both [GitHub Actions workers](https://github.com/8r4n/linkwise/actions/runs/48773060799) rebuilt Fedora revision 5 in separate clean Rawhide Mock environments on December 11, 2026. The workflow tested [the packaging commit](https://github.com/8r4n/linkwise/commit/db729debdd808c0b1de20c8e847c2b8897007616) against [the upstream modem revision](https://github.com/8r4n/linkwise/commit/9e465083587438769bcff8cfcbe9a1b6475849c8).

| Native architecture | Rust tests | RPMs verified | Build receipt |
| --- | --- | --- | --- |
| x86_64 | 178 passed, 0 failed, 21 ignored | Modem, policy, debuginfo, debugsource | [x86_64 receipt](hosted-mock-48773060799-x86_64-packages.json) |
| AArch64 | 178 passed, 0 failed, 21 ignored | Modem, policy, debuginfo, debugsource | [AArch64 receipt](hosted-mock-48773060799-aarch64-packages.json) |

Each downloaded ZIP matched the SHA-256 digest reported by GitHub and its internal CRCs. Each worker's source RPM contained the exact [public spec](https://raw.githubusercontent.com/8r4n/linkwise/3ff1bcda18f6ad26ea9f79b08e0c0c61a0417005/review/linkwise-modem.spec) and eight inputs from the [public review source RPM](https://raw.githubusercontent.com/8r4n/linkwise/3ff1bcda18f6ad26ea9f79b08e0c0c61a0417005/review/linkwise-modem-0.1.0~preview%5E20261211.9e46508-5.fc46.src.rpm). Source RPM headers record their individual builders, so the receipts record the complete package digests and the checksums of every member separately.

Both build logs confirm compilation of `serde_json` 1.0.157. We checked the upstream Cargo lock checksum, every file listed in the vendored crate's checksum manifest, the modem RPM's bundled crate declaration, three installed dependency or attribution records, the complete Unicode notice and the architecture of both installed ELF binaries. Each build passed the CLI and modem simulation checks as part of the RPM spec's test section. The included RPM lint logs record the warnings.

The x86_64 modem and architecture-independent policy RPMs are the two installable artifacts exported to the review kit. These are unsigned review binaries. Fedora has not accepted this package into its repository.
