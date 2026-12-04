# Fedora source RPM

This candidate builds the standard Linkwise ALSA modem and command-line tools for Fedora. The source RPM contains the application and the source for its Rust dependencies. The binary RPMs install the programs, man pages, system and user units, and a separate targeted SELinux policy. Fedora's default presets leave both service units disabled. Administrators can configure a station and explicitly enable its service.

## Reproduce the sources

The upstream Cargo project declares version `0.1.0`. The spec identifies the untagged preview by commit and sorts below a future stable `0.1.0`. Run these commands from the upstream checkout, with Python 3.11 or newer, Git, Cargo and `cargo-vendor-filterer` 0.5.18 available. Generating the vendor archive needs a populated Cargo cache or access to the crate registry.

```sh
repo=$(pwd)
topdir=$(mktemp -d)
mkdir -p "$topdir"/{SOURCES,SPECS}
python3 tools/distro-source.py \
    --revision fdccaf5b60ba63fe309f88affc2f3a7b366a0d3d \
    --output-dir "$topdir/SOURCES"
packaging/fedora/make-vendor.sh "$topdir/SOURCES/linkwise-0.1.0.tar.gz" "$topdir/SOURCES"
cp tools/distro-source.py packaging/fedora/{make-vendor.sh,vendor-notices.py,Nick-Galbreath-BSD-3-Clause.txt} "$topdir/SOURCES/"
cp packaging/fedora/linkwise-modem.spec "$topdir/SPECS/"
(cd "$topdir/SOURCES" && sha256sum -c "$repo/packaging/fedora/sources.sha256")
```

The filtered registry covers x86_64, aarch64, ppc64le and s390x Linux GNU targets with `audio-device` enabled. It retains 121 dependency source trees and 175 manifest stubs used for Cargo resolution. The generator strips the mail-parser sample corpus, the claxon and hound recordings, and an embedded PDF from zlib-rs. Rawhide lacked providers for several direct crates including cpal, hound, mail-builder, mail-parser and rmcp at the time of the inventory. Recheck the archive before submitting or updating the package. Fedora prefers separately packaged dependencies. [Dependency inventory](../distribution-dependencies.tsv) · [Fedora Rust packaging guidelines](https://docs.fedoraproject.org/en-US/packaging-guidelines/Rust/) · [Debian mail-parser exclusion](https://sources.debian.org/data/main/r/rust-mail-parser/0.11.9%2Bds-1/debian/copyright) · [Fedora hound review](https://bugzilla.redhat.com/show_bug.cgi?id=2447797)

Fedora's Cargo macros generate the bundled-crate provides and log license information across all targets. The installed `LICENSE.dependencies` records the crates linked on the build target. A separate check verifies their license expressions against the spec and adds notices for embedded code. The base64 tables in mail-builder and mail-parser preserve Nick Galbreath's original three-clause redistribution terms. [Original base64 implementation and notice](https://github.com/client9/stringencoders/blob/c4e70dc701cdda72add8e8369ba453ab1d69f784/src/modp_b64.c)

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

Source0 and Source1 use local filenames until upstream publishes stable, byte-identical download URLs. The spec includes both source generation scripts. Attach the spec and SRPM to the Fedora review through public download links when the maintainer is ready to file. [Submission plan](../distribution-submission.md) · [Fedora package review process](https://docs.fedoraproject.org/en-US/package-maintainers/Package_Review_Process/)

On December 4, 2026, a network-disconnected Rawhide aarch64 rebuild from the SRPM passed 178 Rust tests, the CLI checks, and the daemon simulation. Cargo marked 21 optional tests ignored. A second, booted Rawhide aarch64 system with SELinux enforcing installed the RPMs, started the configured service, decoded two generated BW500 level-2 frames through the kernel ALSA loopback device, then removed both packages and retained the operator configuration. The four Linux targets passed dependency and license resolution. The local executable tests ran on aarch64.

Fedora rpmlint 2.10.0 checked the SRPM and all four binary RPMs. It reported zero errors and eight warnings. Two identify the unpublished source URLs. Four flag commands expanded by Fedora's SELinux scriptlet macros. The other two flag the spelling of “loopback” and the policy subpackage's lack of separate documentation. The main package contains the three operator man pages.
