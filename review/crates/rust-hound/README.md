# Fedora re-review of rust-hound 3.5.1

[Review 2606769](https://bugzilla.redhat.com/show_bug.cgi?id=2606769) covers the unretirement of this crate. The release in this standalone source RPM is 1.fc46 because the generated spec uses %autorelease outside Fedora dist-git. Identify the candidate by the [checksums](../SHA256SUMS) and commit.

## Reproduce the spec and patch

Run in this directory with Bash, Python 3, GNU gzip, rust2rpm 28.3.0, diffutils and Fedora's Rust RPM tooling. Place the original [crate](https://static.crates.io/crates/hound/hound-3.5.1.crate) in a private cache. Keep that directory outside the source tree and the RPM build directory.

```sh
set -eu
top=$(mktemp -d)
mkdir -p "$top"/{SOURCES,SPECS}
export XDG_CACHE_HOME="$top/cache"
mkdir -p "$XDG_CACHE_HOME/rust2rpm"
src=/private/cache/hound-3.5.1.crate
python3 repack.py "$src" "$top/SOURCES"
cp "$src" "$XDG_CACHE_HOME/rust2rpm/"
./regenerate.sh "$top/generated"
cmp rust-hound.spec "$top/generated/rust-hound.spec"
cmp hound-fix-metadata.diff "$top/generated/hound-fix-metadata.diff"
cp "$top/generated/rust-hound.spec" "$top/SPECS/"
cp "$top/generated/hound-fix-metadata.diff" repack.py "$top/SOURCES/"
(cd "$top/SOURCES" && sha256sum -c -) < sources.sha256
rpmbuild --define "_topdir $top" -bs "$top/SPECS/rust-hound.spec"
```

The helper runs rust2rpm -p offline. Its editor removes only the CPAL 0.2 development dependency from the temporary manifest and preserves the upstream timestamp for a repeatable diff. The generator produces both the patch and spec. The checked-in spec has no edits after generation. The source RPM contains the checksum-verified, repacked archive, the repacker, the generated patch and the spec. RPM headers can vary with build time and environment.

## Test the binary package

The workflow builds the supplied SRPM on native x86_64 and aarch64 Rawhide runners with Mock networking disconnected after build dependencies are installed. The library suite runs 17 tests and filters 24 that require excluded audio fixtures. To exercise the resulting decoder and encoder independently, run the following with Bash, rpm2cpio, cpio, rustc, Cargo and a linker installed.

```sh
bash roundtrip.sh /path/to/rust-hound-devel-3.5.1-1.fc46.noarch.rpm
```

The check extracts the crate into a temporary directory and compares every generated sample after a 16-bit mono and a 24-bit stereo WAV round trip. It needs no network or audio hardware. It does not cover all the malformed or unusual inputs in the upstream corpus.
