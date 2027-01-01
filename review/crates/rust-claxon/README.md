# Claxon 0.4.3 pre-import proposal

[Orion approved the re-review](https://bugzilla.redhat.com/show_bug.cgi?id=2606770#c6) against the [December 29 recipe](https://github.com/8r4n/linkwise/tree/29fcbe6930a3daae0a15b3e902729b2ca017c9ef/review/crates/rust-claxon). This branch proposes two changes for his review before import.

* Generate the manifest patch and spec together with rust2rpm -p. The editor drops the same five development dependencies and obsolete Travis badge as the previous patch. The prepared Cargo.toml is byte-identical. The spec change is confined to the patch declaration and its generated comment.
* Preserve the reviewed Source0 across Python versions. repack.py normalizes the two device fields and header checksum in the tar archive, then checks the complete compressed archive against the approved SHA-256. It retains 32 files and excludes 34 testsamples/ entries. The original crate must stay in a private cache because redistribution rights for those recordings remain unclear.

The [approved SRPM](https://bugzilla.redhat.com/show_bug.cgi?id=2606770#c3) and this proposal both expand standalone %autorelease to 1.fc46. Use the [checksums](../SHA256SUMS) and commit to distinguish them. The archive inside either SRPM has SHA-256 870bfec662b7030313754479149914b9e0b04d837a9fab4c9619e1ad5b49d28e.

## Reproduce the proposal

Run from review/crates/rust-claxon with a private copy of the [original crate](https://static.crates.io/crates/claxon/claxon-0.4.3.crate). Use Bash, Python 3, GNU gzip, diffutils, rust2rpm 28.3.0, rpm-build, rpmautospec and the Fedora Rust packaging macros.

```bash
set -euo pipefail
src=/private/cache/claxon-0.4.3.crate
top=$(mktemp -d)
mkdir -p "$top"/{SPECS,SOURCES,cache/rust2rpm}
export XDG_CACHE_HOME="$top/cache"
python3 repack.py "$src" "$top/SOURCES"
cp "$src" "$XDG_CACHE_HOME/rust2rpm/"
./regenerate.sh "$top/generated"
cmp rust-claxon.spec "$top/generated/rust-claxon.spec"
cmp claxon-fix-metadata.diff "$top/generated/claxon-fix-metadata.diff"
cp "$top/generated/rust-claxon.spec" "$top/SPECS/"
cp "$top/generated/claxon-fix-metadata.diff" repack.py "$top/SOURCES/"
(cd "$top/SOURCES" && sha256sum -c -) < sources.sha256
rpmbuild --define "_topdir $top" -bs "$top/SPECS/rust-claxon.spec"
```

The two pinned digests in repack.py apply only to this release. The unmodified generated spec and reproducible diff can be compared directly. Source RPM headers can vary by build time and host.

## Verify the package

The [workflow](../../../.github/workflows/fedora-rust-phase4.yml) uses native x86_64 and aarch64 Mock roots and disconnects networking after dependency installation. It checks the source digest, 33 library tests, crate provides and both installed subpackages. It also runs the unmodified roundtrip.sh against the rebuilt devel RPM. For a standalone run use Bash, cpio, rpm2cpio, Cargo, rustc, a linker and flac.

```bash
bash roundtrip.sh /path/to/rust-claxon-devel-0.4.3-1.fc46.noarch.rpm
```

The check encodes and decodes 4,800 generated mono samples in a temporary directory. It requires no sound hardware. The excluded corpus integration tests remain out of scope.
