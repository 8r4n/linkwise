# Fedora review of rust-mail-builder 0.4.4

[Review 2606774](https://bugzilla.redhat.com/show_bug.cgi?id=2606774) covers the MIME builder used by the pinned Linkwise mail profile. The test suite depends on [mail-parser 0.11.4](https://bugzilla.redhat.com/show_bug.cgi?id=2606773), which depends on [hashify 0.2.9](https://bugzilla.redhat.com/show_bug.cgi?id=2606772).

The generated Cargo patch selects the Rawhide gethostname 0.4.3 API for hostname-based Message-IDs. It also declares BSD-3-Clause for the base64 table in src/encoders/base64.rs. The RPM includes the additional notice with the upstream Apache and MIT license texts. README.md is a required build input via include_str! and stays installed when documentation is disabled.

## Reproduce the submission

Use Fedora with Bash, Python 3, diffutils, cpio, rpm-build, Fedora Rust packaging macros, rpmautospec-rpm-macros and rust2rpm 28.3.0. Start in review/crates/rust-mail-builder. Compare the archived .crate with the [upstream crate](https://static.crates.io/crates/mail-builder/mail-builder-0.4.4.crate) independently if desired.

```bash
set -euo pipefail
(cd .. && sha256sum -c SHA256SUMS)
top=$(mktemp -d)
mkdir -p "$top"/{SPECS,SOURCES,cache/rust2rpm}
export XDG_CACHE_HOME="$top/cache"
rpm2cpio ./*.src.rpm | (cd "$top/SOURCES" && cpio --quiet -idm)
mv "$top/SOURCES/rust-mail-builder.spec" "$top/SPECS/"
(cd "$top/SOURCES" && sha256sum -c -) < sources.sha256
cp "$top/SOURCES/"*.crate "$XDG_CACHE_HOME/rust2rpm/"
./regenerate.sh "$top/generated"
cmp "$top/generated/rust-mail-builder.spec" "$top/SPECS/rust-mail-builder.spec"
cmp "$top/generated/mail-builder-fix-metadata.diff" "$top/SOURCES/mail-builder-fix-metadata.diff"
cmp rust-mail-builder.spec "$top/SPECS/rust-mail-builder.spec"
cmp mail-builder-fix-metadata.diff "$top/SOURCES/mail-builder-fix-metadata.diff"
cmp Nick-Galbreath-BSD-3-Clause.txt "$top/SOURCES/Nick-Galbreath-BSD-3-Clause.txt"
rpmbuild --define "_topdir $top" -bs "$top/SPECS/rust-mail-builder.spec"
```

The editor in regenerate.sh modifies the temporary manifest inside rust2rpm -p and preserves the original timestamp for repeatable patch headers. The generator reads rust2rpm.toml and the cached upstream crate offline. The generated spec is unmodified. The standalone %autorelease value is 1.fc46, replacing the manually numbered -2 package in the review branch. Use the commit and [checksum](../SHA256SUMS) to identify this revision. Rebuilt SRPM headers can vary by time and host.

## Native checks

The [workflow](../../../.github/workflows/fedora-rust-phase3.yml) runs native x86_64 and aarch64 jobs concurrently. The scripts stage.sh, verify.sh and consumer.sh use its directory layout. Each job verifies the matching [Phase 2 archive](https://github.com/8r4n/linkwise/actions/runs/53079124831), checks both prerequisite SRPMs against the branch and installs their binaries alongside the Rawhide build dependencies. It disconnects the network before the Mock rebuild. The prerequisite archives expire. After expiration, refresh prerequisites.txt with verified replacement artifacts or use Rawhide alone once both dependencies are available.

The checks require eight passing upstream tests with none ignored or filtered, matching crate provides and correct license flags. The offline consumer builds against the installed package without optional documentation. It creates and parses a multipart message in memory, checks plain text and HTML, and verifies both the default host and the localhost fallback with default features disabled. No mail is sent. These checks do not exercise a live mail server or the full application.
