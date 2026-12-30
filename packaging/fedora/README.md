# Fedora source RPM

This candidate builds the standard Linkwise ALSA modem and command-line tools for Fedora. The source RPM contains the application and the source for its Rust dependencies. The binary RPMs install the programs, man pages, system and user units, and a separate targeted SELinux policy. Fedora's default presets leave both service units disabled. Administrators can configure a station and explicitly enable its service.

## Reproduce the sources

[Fedora review 2604525](https://bugzilla.redhat.com/show_bug.cgi?id=2604525#c6) covers the `0.1.1` preview at `7397860`. [Revision 4](https://github.com/8r4n/linkwise/tree/b260a65b0e009b5ec67f3c7e2fa7aa5700eaea65/review) applies [the runtime patch](linkwise-runtime.patch) to that snapshot. The [service and policy guide](SELinux.md) explains how the daemon stores audio locks and how the RPM handles retained configuration on removal.

Run these commands from the upstream checkout, with Python 3.11 or newer, Git, Cargo and `cargo-vendor-filterer` 0.5.18 available. Generating the vendor archive needs a populated Cargo cache or access to the crate registry.

```sh
repo=$(pwd)
topdir=$(mktemp -d)
mkdir -p "$topdir"/{SOURCES,SPECS}
python3 tools/distro-source.py \
    --revision 7397860c25f155d8bd78f3eb72bc49a360f09408 \
    --output-dir "$topdir/SOURCES"
packaging/fedora/make-vendor.sh "$topdir/SOURCES/linkwise-0.1.1.tar.gz" "$topdir/SOURCES"
cp tools/distro-source.py packaging/fedora/{make-vendor.sh,vendor-notices.py,Nick-Galbreath-BSD-3-Clause.txt,Install.md,Unicode-3.0.txt,SELinux.md,license-map.py,linkwise-runtime.patch} "$topdir/SOURCES/"
cp packaging/fedora/linkwise-modem.spec "$topdir/SPECS/"
(cd "$topdir/SOURCES" && sha256sum -c "$repo/packaging/fedora/sources.sha256")
```

The filtered registry covers x86_64, aarch64, ppc64le and s390x Linux GNU targets with `audio-device` enabled. It retains 124 dependency source trees and 171 manifest stubs used for Cargo resolution. The generator strips the mail-parser sample corpus, the claxon and hound recordings, and an embedded PDF from zlib-rs. Rawhide lacked providers for several direct crates including cpal, hound, mail-builder, mail-parser and rmcp at the time of the inventory. Recheck the archive before submitting or updating the package. Fedora prefers separately packaged dependencies. [Dependency inventory](../distribution-dependencies.tsv) · [Fedora Rust packaging guidelines](https://docs.fedoraproject.org/en-US/packaging-guidelines/Rust/) · [Debian mail-parser exclusion](https://sources.debian.org/data/main/r/rust-mail-parser/0.11.9%2Bds-1/debian/copyright) · [Fedora hound review](https://bugzilla.redhat.com/show_bug.cgi?id=2447797)

Fedora's Cargo macros generate the bundled-crate provides and log license information across all targets. The installed `LICENSE.dependencies` records the crates linked on the build target. A separate check verifies their license expressions against the spec and adds notices for embedded code. The character-property tables in unicode-segmentation and unicode-width use data from the [Unicode 17](https://www.unicode.org/Public/17.0.0/ucd/ReadMe.txt) and [Unicode 18](https://www.unicode.org/Public/18.0.0/ucd/ReadMe.txt) databases. The package includes the [Unicode data license](https://www.unicode.org/license.txt) and identifies these data separately from the Rust implementation. The base64 tables in mail-builder and mail-parser preserve Nick Galbreath's original three-clause redistribution terms. [Original base64 implementation and notice](https://github.com/client9/stringencoders/blob/c4e70dc701cdda72add8e8369ba453ab1d69f784/src/modp_b64.c)

## Build and inspect

In a disposable Fedora Rawhide environment, install the build tools, then ask DNF to resolve the spec. Run the RPM build as an unprivileged user. The spec builds and tests using Cargo's offline mode. The manifest includes unit, CLI and virtual-modem tests that run without radio hardware. Hardware and external recording fixtures have separate test prerequisites.

```sh
sudo dnf install rpm-build redhat-rpm-config dnf5-plugins rpmlint \
    cargo-rpm-macros selinux-policy-devel systemd-rpm-macros
sudo dnf builddep "$topdir/SPECS/linkwise-modem.spec"
rpmbuild --define "_topdir $topdir" -bs "$topdir/SPECS/linkwise-modem.spec"
rpmbuild --define "_topdir $topdir" --rebuild "$topdir"/SRPMS/*.src.rpm
rpmlint "$topdir"/SRPMS/*.src.rpm "$topdir"/RPMS/*/*.rpm
```

## Fedora Rawhide 0.1.1 preview checks

Revision 4 [rebuilt in offline Rawhide Mock roots](https://github.com/8r4n/linkwise/actions/runs/52058851770) on x86_64 and aarch64. Both builds passed 268 Rust tests, the CLI checks and daemon simulation. Each reported 22 ignored tests and no failures. On each architecture, `rpmlint` reported zero errors and four warnings for commands in the SELinux macros.

The [enforcing-mode tests](https://github.com/8r4n/linkwise/tree/9d969442232c5593975288f2049af7d28af951f5/evidence/revision4) on aarch64 covered fresh install, upgrade from revision 3, two-way service startup, denial of an unauthorized port, recovery and removal. The guest used dummy audio and intermittently dropped samples. Physical audio and radio operation remain unverified.

### December 21 baseline

The December 21 [x86_64](https://github.com/8r4n/linkwise/actions/runs/50852382330/job/156952569564) and [aarch64](https://github.com/8r4n/linkwise/actions/runs/50852382330/job/156952570304) jobs rebuilt release 1 in separate clean Mock roots. Each native runner built an SRPM, installed build dependencies and disconnected the network for the rebuild. Both jobs passed 268 Rust tests with zero failures and 22 ignored, the CLI checks and daemon simulation. These runs supersede the earlier resumed aarch64 build.

On each architecture, `rpmlint` reported zero errors and eight warnings across the source, main, SELinux, debuginfo and debugsource RPMs. Two warnings concern local source filenames, four concern commands generated by the SELinux macros, and two concern spelling and documentation in the policy subpackage.

The local aarch64 tests and separate x86_64 tests under QEMU exercised fresh installation, upgrade from the December 11 release 5 and removal of the main RPM. The installed CLI and simulated daemon passed. All six decompressed manuals matched the source. A synthetic operator configuration survived upgrade and removal. We inspected the SELinux policy payload separately. Booted service activation, enforcing SELinux and physical audio remain untested for this snapshot.

The tested x86_64 input SRPM had SHA-256 `a7580c14538466f3f9abdfcc49f3d79ef2208913ad400fac6a4ba0f59a17c91d`. Keep the pinned application and vendor digests in [sources.sha256](sources.sha256) when only packaging changes.

## Published 0.1.0 review history

The December 11 review candidate uses commit-pinned URLs for both source archives, its build helpers and its installation guide. Reviewers can retrieve the exact source package and confirm its SHA-256. [Spec](https://raw.githubusercontent.com/8r4n/linkwise/3ff1bcda18f6ad26ea9f79b08e0c0c61a0417005/review/linkwise-modem.spec) · [Source RPM](https://raw.githubusercontent.com/8r4n/linkwise/3ff1bcda18f6ad26ea9f79b08e0c0c61a0417005/review/linkwise-modem-0.1.0~preview%5E20261211.9e46508-5.fc46.src.rpm) · [Checksums](https://raw.githubusercontent.com/8r4n/linkwise/3ff1bcda18f6ad26ea9f79b08e0c0c61a0417005/review/SHA256SUMS) [Submission plan](../distribution-submission.md) · [Fedora package review process](https://docs.fedoraproject.org/en-US/package-maintainers/Package_Review_Process/)

On December 4, 2026, a network-disconnected Rawhide aarch64 rebuild from the SRPM passed 178 Rust tests, the CLI checks, and the daemon simulation. Cargo marked 21 optional tests ignored. A second, booted Rawhide aarch64 system with SELinux enforcing installed the RPMs, started the configured service, decoded two generated BW500 level-2 frames through the kernel ALSA loopback device, then removed both packages and retained the operator configuration. The four Linux targets passed dependency and license resolution. The local executable tests ran on aarch64.

For release 1, Fedora rpmlint 2.10.0 checked the SRPM and all four binary RPMs. It reported zero errors and eight warnings. Two identify the unpublished source URLs. Four flag commands expanded by Fedora's SELinux scriptlet macros. The other two flag the spelling of “loopback” and the policy subpackage's lack of separate documentation. The main package contains the three operator man pages.

### Migration between the 0.1.0 previews

RPM orders the published standalone `0.1.0-1` above the untagged snapshot. For Fedora hosts with targeted SELinux, download the matching main RPM for the host architecture and the `noarch` policy RPM. Keep only that pair in the download directory. Save a copy of `/etc/linkwise/station.json` or the per-user station configuration, then inspect DNF’s transaction before accepting it.

```sh
sudo dnf5 install ./linkwise-modem-[0-9]*."$(uname -m)".rpm ./linkwise-modem-selinux-*.noarch.rpm
```

On aarch64 this transaction selected the expected downgrade from the original preview and installed the matching policy package. The migrated daemon decoded two frames under enforcing SELinux, the CLI recovered the exact payload, and package removal preserved the station configuration. For Rocky mail and full-server hosts, follow their separate package lifecycle.

For December 11 release 3, all seven published sources matched their SRPM members. A clean Rawhide aarch64 Mock build passed 178 Rust tests, with 21 optional tests skipped. The resulting packages passed rpmlint with zero errors and six warnings. The two source-URL warnings from release 1 are resolved. [Reviewer evidence](https://github.com/8r4n/linkwise/pull/39)

Release 4 added the Unicode data notice and the package revision history. It used the same modem snapshot as release 3. Release 5 supersedes both after updating serde_json to 1.0.157. Build, installed-package and licensing evidence for release 5 is collected in [the packaging pull request](https://github.com/8r4n/linkwise/pull/39).
