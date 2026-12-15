# Source inventory for native chat previews

Use [pq-release-inventory.py](pq-release-inventory.py) to identify the
locked Cargo source dependencies of the Linkwise chat CLI for eight
standard modem packages. Six native Rust target triples cover both
CPU architectures on Windows and macOS and the two Linux architectures
shared by Ubuntu and Fedora. Rocky, mobile and custom builds are outside
this inventory.

## Prepare the inputs

Use Python 3.8 or newer, Git and the candidate’s Rust toolchain. Run
from a trusted Git checkout. The Rust tree and the three packaging
scripts listed in the report must match the recorded commit. Use a
normal crates.io Cargo registry cache with the original `.crate`
archives. Omit local source replacements, compiler wrappers, extra
build flags and custom target specifications. The script runs the
checkout’s `tools/modem_licenses.py` to read the packaging feature policy.

Prime the cache before going offline. The following preparation step
can download missing crates. It uses Cargo metadata only and does not
compile a client or require the foreign operating systems.

~~~sh
for cpu in aarch64 x86_64
do
  for platform in unknown-linux-gnu apple-darwin pc-windows-msvc
  do
    cargo metadata --locked --format-version 1 \
      --filter-platform "$cpu-$platform" --manifest-path rust/Cargo.toml \
      --features audio-device,experimental-pq-chat >/dev/null || exit 1
  done
done
~~~

Obtain the exact AWS-LC source tarball identified by `$uri` in the
[Windows ARM64 builder](build-windows-arm64-provider.ps1). Keep it
outside the checkout. The pinned size, archive SHA-256, Git revision
and header version must match. Renaming a different archive cannot
satisfy these checks. Use the same Cargo cache and toolchain for the
offline step.

## Generate the report

~~~sh
python3 -B tools/pq-release-inventory.py \
  --windows-arm64-archive /path/to/v5.17.0.tar.gz \
  > /tmp/preview-sources.json
~~~

The default input is the checkout containing the script. Add
`--root /path/to/release-checkout` to inspect another trusted local
checkout. The generator’s SHA-256 and the candidate’s Git revision,
Rust tree and selected input digests are recorded separately. Match
the revision to the intended preview before attaching the report.
The inventory sets Cargo offline, disables automatic Rust toolchain
installation and uses `cargo metadata --locked --offline`. It reads
local archives and can populate Cargo’s local source cache. It sends
JSON to standard output only after every target succeeds. Discard
redirected output on any nonzero exit. A cache miss, mismatched
checksum, unsupported lockfile or registry, dirty input or inconsistent
provider pins stops the run.

## Read the evidence

- Look up each filename in `expected_assets`, then use its triple in
  `targets`. The filenames and `expected_packager_settings` describe
  the standard [packager](package-modem.py) recipe. Confirm them against
  the actual candidate and build logs. The service has an audio-only
  feature request on macOS and Windows. This inventory follows the CLI.
- The dependency lists follow the [notices collector](modem_licenses.py)
  from the application root over normal and build edges, skipping
  development-only edges. Each `name@version` resolves to a shared
  `components` entry with its declared license and verified crates.io
  archive SHA-256. The script checks the generated v4 Cargo.lock
  registry headers. Cargo validates the lockfile. License strings
  alone cannot establish distribution rights.
- `provider_features` records Cargo’s reported feature sets. For seven
  assets the AWS-LC source version comes from the vendored header in
  the locked FIPS crate. The [Windows ARM64 build](../packaging/windows/chat-provider.md)
  uses a separate, pinned upstream archive and generated bindings.
  `aws_lc_sources` records the header digests and the extra archive’s
  size, digest, version, Git revision and requested bindgen-cli version.
  The bindgen installation and its own dependencies are outside the
  Cargo graph of the application.

## Limits

Cargo metadata can unify optional features differently from a native
build. Target filtering also differs from the selection of dependencies
for the build host. For example, a dependency listed in the metadata
may be absent from the actual compiler inputs. A package or feature
name cannot establish the cryptographic implementation used at runtime.

The checks cover archived sources. They omit integrity checks on unpacked
caches, system packages, linked symbols, delivered files and installed
providers. Collect [compiler evidence](pq-build-bom.md), native package
hashes, linkage reports, security advisories and runtime checks separately.
Module status, approved services, official certification and independent
release approval remain separate decisions.
