# Debian and Ubuntu revision 3 verification

The [public source package](https://github.com/8r4n/linkwise/blob/c5941787103c731b49bdd95b9274e24140c3d423/debian/README.md) is unsigned and marked UNRELEASED. Both distributions built the identical .dsc and tarballs. Each requires serde_json 1.0.157 or later in the patched Rust manifest and the Debian package dependencies. [Upstream PR 41](https://github.com/8r4n/linkwise/pull/41) addresses the December 2026 advisories. The application source and checksums, tests and dependency inventory are supplied for technical review.

## Debian unstable

Both architectures passed 178 Rust tests, with 21 optional tests skipped. Both passed the fresh installed-package autopkgtest including the complete Unicode data notice. The [AMD64 receipt](debian-amd64.json) and [ARM64 receipt](debian-arm64.json) include the GitHub artifact identity, binary hashes and source comparisons. Both build records and linked-code notices identify Debian’s serde_json 1.0.157-1. The [build run](https://github.com/8r4n/linkwise/actions/runs/48772530115) used three local Rust package candidates, hound, mail-builder and pin-project-lite 0.2.19.

The original standalone preview declared version 0.1.0, which APT ranks above the pre-release snapshot. In an isolated ARM64 Debian systemd container with network disabled, the [explicit local downgrade](debian-preview-migration.txt) installed revision 3. dpkg verified the full installation. The system and user service defaults remained disabled, and purging the package preserved the operator configuration's contents and 0640 mode. The check exercised no physical radio.

## Ubuntu 27.04 arm64

Two offline builds passed the same 178 enabled tests. The package metadata, build records and linked-crate notice of both binaries identify the fixed library. The [official rmcp build](ubuntu-official-verification.json) used Ubuntu rmcp 3.10.0-2 and rmcp-macros 3.10.0-1 with [30 Rust packages from proposed](ubuntu-proposed-versions.txt) and [selective APT preferences](ubuntu-proposed.pref). In addition to the three local Debian crate candidates, it needed the [fixed Debian serde_json development package](ubuntu-local-serde.txt) as a fourth local prerequisite. The [release-pocket comparison](ubuntu-release-overlay-verification.json) also used two locally built Ubuntu rmcp packages.

Both installed modem packages passed autopkgtest. A separately booted Ubuntu ARM64 VM tested each candidate under systemd. On the [official rmcp build](ubuntu-booted-station.txt) the daemon received two loopback frames, a separate decoder verified all 22 bytes and the CRC, eight repeated station checks passed, and all three manuals rendered. Both packages preserved the operator configuration on purge.

The [dated archive check](dec11-archive-prerequisites.json) documents the original crate gaps. Ubuntu’s 1.0.151-1 release package and 1.0.154-1 proposed package were below the fixed serde_json minimum. This successful local build cannot yet be reproduced from the release pocket alone. The prospective Debian maintainer still needs to file the ITP, coordinate the archive dependencies and arrange a signed upload or sponsor. Ubuntu inclusion on the Debian-first route follows acceptance into Debian. No downstream upload has been made.
