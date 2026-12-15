# Record the experimental chat build inventory

Run on a trusted native Linux checkout with a clean `rust/` tree, Git,
GNU readelf, Python 3.8+, a working Rust toolchain and the locked Cargo
dependencies already cached. Install the native build prerequisites
described in [the terminal bench](test-pq-chat.md). Use a UTF-8 locale
with English readelf labels, or the C locale below. Do not use custom
targets, wrappers that substitute another compiler or untrusted Cargo
configuration. The script builds code and runs its build scripts.

~~~sh
cargo fetch --locked --manifest-path rust/Cargo.toml
LC_ALL=C python3 -B tools/pq-build-bom.py > /tmp/pq-chat.cdx.json
~~~

Use `--release` to inventory a release build. The default collects the
debug build used on the bench. Only the initial fetch needs network
access. A successful run emits a [CycloneDX 1.6 JSON](https://cyclonedx.org/docs/1.6/json/)
document on stdout. Diagnostics go to stderr. Discard partial output
after a nonzero exit. An uncached dependency, missing experimental
feature, unexpected registry, missing AWS-LC header version, dirty
source tree or failed build stops the capture.

The inventory associates the emitted CLI SHA-256 with its Git Rust
tree, Cargo.lock digest, compiler versions, requested Cargo profile,
selected features, kernel, ELF machine and direct dynamic dependencies.
It uses Cargo's actual artifact messages, including cached inputs,
build scripts and procedural macros. Each registry package appears once.
The AWS-LC source version and header hash come from the selected
`aws-lc-fips-sys` package.

This is a Cargo build inventory. A crate can contribute build-time code
only. It does not enumerate every linked symbol, system package, tool,
vendored native component or runtime library. It cannot prove reproducible
builds, security patch status, module boundaries, approved services or
validation of an installed package. Keep the artifact, build log, advisory
report and platform evidence together. Regenerate the inventory if the
source, lockfile, environment, build profile or compiler changes.
