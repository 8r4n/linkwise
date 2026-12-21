# Native modem source archive

Use this archive as the upstream source for the Fedora and Debian/Ubuntu
modem packages. The source archive contains both native binaries' Rust
sources. Each distribution supplies its build dependencies separately.

## Reproduce an archive

The working Fedora and Debian recipes both select `7397860` for the
0.1.1 preview. Use a fresh output directory for each snapshot. Verify the
original tarball against the recorded digest before applying any patches.

```sh
read -r revision digest < debian/upstream/snapshot
out=$(mktemp -d)
python3 tools/distro-source.py --revision "$revision" --output-dir "$out"
printf '%s  %s\n' "$digest" "$out/linkwise-0.1.1.tar.gz" | sha256sum -c -
```

See the [Fedora instructions](fedora/README.md) for the vendor archive
and [Debian source notes](../debian/README.source) for quilt and Cargo.

### Published 0.1.0 snapshots

The published Fedora review uses the December 11 security update at [9e46508](https://github.com/8r4n/linkwise/commit/9e465083587438769bcff8cfcbe9a1b6475849c8). For Fedora, set `revision=9e465083587438769bcff8cfcbe9a1b6475849c8` and use a separate output directory. Its application tarball SHA-256 is `84138b6fd66e23f4d6b2603068f63b79d0aca82474181f597b4013566a4900af`. Debian pins the original tarball independently in [its snapshot record](../debian/upstream/snapshot) and resolves crates from the distribution archive.

From a Linkwise checkout, use Git and Python 3.11 or later. For the
December 4 Debian source baseline, use the following commands.

```sh
revision=fdccaf5b60ba63fe309f88affc2f3a7b366a0d3d
python3 tools/distro-source.py --revision "$revision" --output-dir dist/source
cd dist/source
sha256sum -c linkwise-0.1.0.tar.gz.sha256
tar -tzf linkwise-0.1.0.tar.gz
```

On macOS, use `shasum -a 256 -c` in place of `sha256sum -c`. The version
comes from the selected commit's manifest. Git supplies the file bytes,
modes and timestamp for the tar stream. The gzip header has no filename
or timestamp. The baseline archive contains 126 files and its SHA-256 is
`37fcdb56731fcefbdb0b68f35e4e6883a7651346579451d8dab8d5fbd825dfd1`.
Record the full Git commit and checksum when preparing another release.

## Review the source inventory

| Included | Review before packaging |
| --- | --- |
| `LICENSE`, project READMEs, `rust/Cargo.toml` and `rust/Cargo.lock` | Linkwise identifies its own code as Apache-2.0. Compare the lock and declared Rust minimum with the target distribution. |
| Rust source, examples and tests | The `audio-device` feature builds `linkwise` and `linkwise-modemd` with native audio. On Linux this build uses ALSA. |
| Six man pages (three in 0.1.0), station and platform setup guides | The upstream Fedora and Ubuntu installation guides describe preview installers. The station guide links to the runtime guide, and the preview guides link to the PKI guide. Map these links if changing installation paths. The project READMEs refer to the full upstream checkout. |
| System and user modem units, disable preset, SELinux policy sources | Install the files appropriate to each target. The native station requires operator configuration before service activation. |
| `tools/test-modem-cli.py`, `tools/modem_licenses.py` and the `dasp_sample` license text | The CLI fixture exercises the actual binary. The license helper reads the resolved crates' local notices, including its fallback text for dasp_sample. Review the source and license expression of the crates actually linked by the distro build. |

The allowlist in [the export tool](../tools/distro-source.py) omits
downloaded measurement profiles, third-party recordings, proprietary
VARA installers, bundled web assets and generated research media. The
upstream profile fetcher identifies its external measurements as
AGPL-3.0-only. The `demo` feature embeds SigPlot browser assets and is
outside this source archive's build scope.

## Verify the extracted sources offline

Supply the distribution's Rust and Cargo packages, native audio
development headers and a complete local crate registry for the
selected build and tests. The following upstream baseline uses the
original lockfile. Run these commands in the extracted `linkwise-0.1.1`
directory on a host that permits loopback sockets:

```sh
export CARGO_NET_OFFLINE=true
cargo build --locked --offline --manifest-path rust/Cargo.toml \
  --features audio-device --bin linkwise --bin linkwise-modemd
cargo test --locked --offline --manifest-path rust/Cargo.toml --features audio-device
python3 tools/test-modem-cli.py rust/target/debug/linkwise
rust/target/debug/linkwise-modemd --simulate
```

If the build sets `CARGO_TARGET_DIR`, use its `debug/` directory for the
last two commands. The default suite uses generated inputs and exercises
local sockets. Tests marked ignored identify their additional requirements,
including measured profiles, recordings and station hardware. Keep these
separate from the offline package checks. Re-run the checks with the
distro dependency set when packaging patches change the manifest or lock.
