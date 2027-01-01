# Fedora review revisions for three Linkwise dependencies

| Crate | Manifest changes via rust2rpm -p | Test baseline for each native build |
|---|---|---|
| [hashify 0.2.9](https://bugzilla.redhat.com/show_bug.cgi?id=2606772) | Remove the PHF benchmark declaration and Criterion dependency. | Two PHF comparisons, one with defaults and one with force-32bit. |
| [dasp_sample 0.11.0](https://bugzilla.redhat.com/show_bug.cgi?id=2606768) | Remove the invalid parent README reference. | 205 tests including doctests. |
| [rmcp-macros 3.9.0](https://bugzilla.redhat.com/show_bug.cgi?id=2606775) | No manifest changes. Generate without -p. | 20 library tests each with defaults and with local enabled. |

The submitted versions preserve the pinned Linkwise dependency graph. Keep rmcp-macros paired with the same rmcp release. All three specs use %autorelease, which evaluates to 1.fc46 in the standalone review builds. Identify each submission by its commit and [SHA-256](../SHA256SUMS).

## Reproduce the packaging

Run from review/crates on Fedora with Bash, Python 3, rust2rpm 28.3.0, cargo-rpm-macros, rpm-build, rpmautospec-rpm-macros, cpio and diffutils. Select any crate in the table. Use an empty working directory for each run.

```bash
set -euo pipefail
crate=hashify
sha256sum -c SHA256SUMS
cd "rust-$crate"
top=$(mktemp -d)
mkdir -p "$top"/{SPECS,SOURCES,cache/rust2rpm}
export XDG_CACHE_HOME="$top/cache"
rpm2cpio ./*.src.rpm | (cd "$top/SOURCES" && cpio --quiet -idm)
mv "$top/SOURCES/rust-$crate.spec" "$top/SPECS/"
(cd "$top/SOURCES" && sha256sum -c -) < sources.sha256
cp "$top/SOURCES/"*.crate "$XDG_CACHE_HOME/rust2rpm/"
../phase1/regenerate.sh "$crate" "$top/generated"
for file in "$top/generated/"*; do cmp "$file" "$(basename "$file")"; done
cmp "rust-$crate.spec" "$top/SPECS/rust-$crate.spec"
if [[ $crate != rmcp-macros ]]; then
    cmp "$crate-fix-metadata.diff" "$top/SOURCES/$crate-fix-metadata.diff"
fi
rpmbuild --define "_topdir $top" -bs "$top/SPECS/rust-$crate.spec"
```

The generator reads each rust2rpm.toml and the cached upstream crate offline. Its temporary edits preserve upstream timestamps so the diff headers are repeatable. The specs are unchanged after generation. SRPM headers may vary by build time and host. Check the .crate independently against https://static.crates.io/crates/CRATE/CRATE-VERSION.crate with the selected name and version. The dasp_sample spec lists its four supplemental license and documentation URLs. Both macro crates need README.md during compilation even with documentation excluded.

## Native verification

The [workflow](../../../.github/workflows/fedora-rust-phase1.yml) runs one job per crate and architecture on GitHub-hosted x86_64 and aarch64 runners. It checks the SRPM against the published sources, installs Rawhide build requirements into a fresh Mock root and disconnects the network before rebuilding. The scripts verify.sh and consumer.sh use the workflow container layout. The first checks test counts, RPM digests, feature provides and file flags, then runs rpmlint. The second compiles a small dependent crate offline using the installed packages without optional documentation. This checks package usability. The full Linkwise and dependent crate builds are separate work.
