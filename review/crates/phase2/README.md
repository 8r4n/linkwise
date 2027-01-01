# Fedora review updates for CPAL, mail-parser and rmcp

These candidates use [Phase 1](https://github.com/8r4n/linkwise/actions/runs/53075930597) packages until their prerequisites are available in Fedora. The [native workflow](../../../.github/workflows/fedora-rust-phase2.yml) verifies each artifact digest and compares its source RPM to the Phase 1 submission before installation. The results describe Rawhide plus that one prerequisite. Repeat with Rawhide alone after import.

| Review | Extra package | Test coverage on each architecture |
|---|---|---|
| [cpal 0.15.3](https://bugzilla.redhat.com/show_bug.cgi?id=2606771) | dasp_sample 0.11.0 | Two library tests and ALSA backend selection without opening a device. |
| [mail-parser 0.11.4](https://bugzilla.redhat.com/show_bug.cgi?id=2606773) | hashify 0.2.9 | All features, 25 library tests, one API test, nine corpus exclusions and a generated message check. |
| [rmcp 3.9.0](https://bugzilla.redhat.com/show_bug.cgi?id=2606776) | rmcp-macros 3.9.0 | 283 library tests plus 47 tests across five integration targets and a downstream stdio compilation check. |

CPAL uses automatic platform filtering followed by the ALSA 0.10 adaptation. The JACK backend and example dependencies are omitted. The mail parser preserves the BSD-3-Clause notice for the embedded decoding tables. Its source archive omits resources/ because redistribution rights are unclear. The rmcp profile retains server macros and stdio, drops the workspace hook installer, pins the matching macro version and uses the Rawhide rstest 0.29 series. Client, HTTP, auth, other transports and doctests are outside that profile.

## Reproduce a submission

Use Bash, Python 3, GNU gzip, patch, diffutils, rpm-build, cpio, Fedora Rust packaging macros, rpmautospec-rpm-macros and rust2rpm 28.3.0. Run from review/crates with the selected upstream .crate from https://static.crates.io/crates/NAME/NAME-VERSION.crate in a private cache. Never upload the original mail-parser archive or its resources. Each standalone %autorelease expands to 1.fc46. Identify revisions by commit and checksum.

```bash
set -euo pipefail
crate=cpal # or mail-parser or rmcp
sha256sum -c SHA256SUMS
cd "rust-$crate"
top=$(mktemp -d)
mkdir -p "$top"/{SPECS,SOURCES,cache/rust2rpm}
export XDG_CACHE_HOME="$top/cache"
rpm2cpio ./*.src.rpm | (cd "$top/SOURCES" && cpio --quiet -idm)
mv "$top/SOURCES/rust-$crate.spec" "$top/SPECS/"
(cd "$top/SOURCES" && sha256sum -c -) < sources.sha256
version=$(awk '$1=="Version:" {print $2}' "rust-$crate.spec")
src="/private/cache/$crate-$version.crate"
if [[ $crate == mail-parser ]]; then
    python3 repack.py "$src" "$top/repacked"
    cmp "$top/repacked/"*.tar.gz "$top/SOURCES/"*.tar.gz
else
    cmp "$src" "$top/SOURCES/"*.crate
fi
cp "$src" "$XDG_CACHE_HOME/rust2rpm/"
../phase2/regenerate.sh "$crate" "$top/generated"
for f in "$top/generated/"*; do cmp "$f" "$(basename "$f")"; done
cmp "rust-$crate.spec" "$top/SPECS/rust-$crate.spec"
for f in *.diff; do cmp "$f" "$top/SOURCES/$f"; done
rpmbuild --define "_topdir $top" -bs "$top/SPECS/rust-$crate.spec"
```

The editor replays the reviewed metadata changes inside rust2rpm -p. The CPAL helper normalizes timestamps on the two generated diffs. The generated spec files have no manual edits. Build times and host names can affect RPM headers.

The six jobs install the matching Phase 1 RPMs and all generated BuildRequires, disconnect networking, rebuild the supplied SRPM in Mock and verify tests, crate provides, license flags and lint. The workflow then installs the binaries without optional documentation and tests a downstream crate. The scripts stage.sh, verify.sh and consumer.sh depend on the workflow layout. The Phase 1 artifacts have finite retention. When they expire, rebuild the reviewed Phase 1 inputs, verify their hashes and refresh prerequisites.txt, or remove the staging step once Fedora provides them.
