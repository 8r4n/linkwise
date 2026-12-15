# Debian crate candidates for the Linkwise build

These recipes build four Rust library packages against Debian unstable. The resulting packages can be installed in an isolated build chroot to exercise Linkwise before the crates enter the archive. Each candidate uses a local Debian revision. An eventual official `-1` for the same upstream version takes precedence.

| Source package | Candidate | Changes |
| --- | --- | --- |
| `rust-base64-0.22` | `0.22.1-1~linkwise1` | Retain Debian’s upstream tests and notices. The versioned library can coexist with the archive’s 0.23 API. |
| `rust-hound` | `3.5.1+ds-1~linkwise3` | Repack the crate without upstream WAV fixtures of uncertain provenance and an example that requires obsolete CPAL 0.2. Generate tiny WAVs from the numeric assertions in the Apache-licensed upstream tests. The original fuzz regression corpus stays excluded. Run the file-append test in a writable temporary directory. |
| `rust-mail-builder` | `0.4.4-1~linkwise1` | Keep the hostname feature and the MIME round-trip tests. The machine-readable copyright includes Nick Galbreath's notice for the embedded base64 table. |
| `rust-pin-project-lite` | `0.2.19-1~linkwise1` | Carry forward Debian 0.2.17's copyright notices and changelog, then package upstream's maintained fix. Exclude two nightly-only test drivers whose upstream Git-only test dependencies are absent from the published crate. The stable tests still run. |

The [review snapshot](../../debian/upstream/snapshot) and the packaged
MCP stack require base64 0.22. Other packages in unstable already require
0.23. The compatibility build installs a separate Cargo source directory
and supplies both the 0.22 default feature and a versioned provider of
`librust-base64+default-dev` for clients with an upper bound. Keep the
distribution’s current library installed alongside it as needed. Check
[issue #169](https://github.com/8r4n/linkwise/issues/169) before changing
the compatibility package.

## Prepare the sources

Use Debian unstable with `debcargo`, `dpkg-dev`, `curl`, `ca-certificates`, Git and Python 3. The helper uses crates.io and the Debian archive during preparation. It checks the upstream crate downloads and the Debian metadata archives against their SHA-256 digests. The source trees and original tarballs go in the output directory.

```sh
work=$(mktemp -d)
packaging/debian-deps/prepare.sh "$work"
```

## Build the packages

Install the build requirements from unstable, then run the builds as an ordinary user. These steps run with archive-provided Rust sources. Building on another supported Debian architecture produces library packages for that architecture.

```sh
cd "$work"
sudo apt-get build-dep ./rust-base64-0.22.1 ./rust-hound-3.5.1 ./rust-mail-builder-0.4.4 ./rust-pin-project-lite-0.2.19
for crate in rust-base64-0.22.1 rust-hound-3.5.1 rust-mail-builder-0.4.4 rust-pin-project-lite-0.2.19; do
    (cd "$crate" && dpkg-buildpackage -us -uc)
done
lintian --pedantic ./*.changes
```

Each build produces an unsigned `.dsc`, original tarball, Debian packaging tarball, `.changes`, `.buildinfo` and `librust-…-dev` binary package. Keep the four candidate `.deb` files together in the local APT repository used for the Linkwise tests. The signed source upload and review of each crate are separate archive steps.

## Test the installed crates

Install the candidates and the distro test dependencies in a disposable Debian unstable environment; the package manager may replace its existing pin-project-lite package. Run the generated test commands as an ordinary user.

```sh
sudo apt-get install ./*.deb dh-cargo rustc librust-tempfile-dev \
    librust-mail-parser-dev librust-serde+derive-dev librust-serde-yaml-dev \
    librust-serde-json-dev librust-static-assertions-dev
for crate in rust-base64-0.22.1 rust-hound-3.5.1 rust-mail-builder-0.4.4 rust-pin-project-lite-0.2.19; do
    sed -n 's/^Test-Command: //p' "$crate/debian/tests/control" | sh -e
done
```

The arm64 check ran 40 Hound tests with its historical fuzz-corpus test marked ignored, eight mail-builder tests under each of four feature selections, and 22 stable pin-project-lite tests. The patched pin-project-lite also rejected upstream's three pinned-drop compile-fail regression examples using Debian's stable compiler. Coordinate new Hound and mail-builder packages with Debian Rust, and propose the pin-project-lite update to the existing Debian maintainer.

[Debian Rust packaging policy](https://rust-team.pages.debian.net/book/policy.html) · [Hound fixture review](https://bugzilla.redhat.com/show_bug.cgi?id=2447797) · [Existing pin-project-lite package](https://tracker.debian.org/pkg/rust-pin-project-lite) · [Upstream fix](https://github.com/taiki-e/pin-project-lite/blob/v0.2.19/CHANGELOG.md)
