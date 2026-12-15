# Linkwise command reference and operator checks · 15 December 2026

## Scope

The [command reference](../README.md#command-reference) covers the two
programs shipped with the modem preview. Chat, PKI and QSL, and mail each
have their own section 1 page. The CLI, station file and daemon retain
their original names and sections. The CLI help now distinguishes the
certificate-only call from strict bandwidth selection. The only Rust
changes are help text. No station state or radio settings were changed.

The [published preview](2026-12-15-native-chat-release.md) predates this
split. The new Unix package manifests include six English pages. Website
editions offer rendered HTML and downloadable roff. Earlier installers and
Windows users can use the [online manuals](https://8r4n.github.io/linkwise/docs/#manuals).
The station and daemon translations predate the current English reference.
The English pages linked from each edition describe the latest options.

## Reproduced locally

The packaged client came from the Ubuntu ARM64 installer in
[release run 49541118200](https://github.com/8r4n/linkwise/actions/runs/49541118200).
The installed executable's SHA-256 was
`255a1c2470bbced7898dc3776e95aec107b3fa17ca188be2d360b9925a5237a9`.
The host used a private Ubuntu runtime. Tests used temporary files,
disposable identities, local software peers and simulations.

| Check | Observed result |
| --- | --- |
| [Frame examples](../docs/man/linkwise.1) | Both the file and pipe round trips recovered all nine bytes, including the leading NUL. Decoding the WAV reported level 1 and control 165. The PCM reader and 16-bit and float WAV cases also passed at levels 1–3. |
| [Mail](../docs/man/linkwise-mail.1) | The example MIME message created one outbox envelope. Queuing preserved 168 bytes of a separate B2F fixture. Export from a staged inbox retained the text and binary attachment. Duplicate ID, invalid address, Cc, Bcc and unnamed attachment cases failed. Signed import and export and tamper checks passed. |
| [Chat](../docs/man/linkwise-chat.1) and [PKI](../docs/man/linkwise-pki.1) | Native and VarAC help were checked against the released binary. Ten invalid or noninteractive invocations gave the documented exit status. Strict chat, proof verification, enrollment and recovery, and a signing-only QSL test used disposable credentials. The capability report showed the feature present, encryption off by default and encryption required for strict profiles. |
| [Station file](../docs/man/linkwise-station.5) and [daemon](../docs/man/linkwise-modemd.8) | The manual covers all 20 long options advertised by the package. Six station configurations or variations passed `--check-config` with local fixtures. `--simulate` and `--simulate-audio` passed. The latter reported 79 and 70 bytes, two queries and two suppressed duplicates. |
| [Manual checks](../docs/testing/manuals.md) | The coverage, staging and rendering suite passed with both groff and mandoc. Both plain and compressed copies matched the six sources. Local links resolved in staged guides for all four systems. All 78 Python tests discovered under `tools` and 28 default-feature Rust client tests passed. |

## Source packaging correction

The first CI run tried to read the three new manuals from the independent
0.1.0 Debian and Fedora source snapshots. Both exports failed. The
[exporter](../tools/distro-source.py) now selects the manual set from the
requested commit. Rebuilding the two archives locally reproduced both
pinned SHA-256 digests exactly, with three manuals in each. The same
exporter included six pages from the new documentation revision. The
local check used Python 3.8 with the Tomli 2.2.1 parser supplied in place
of the standard library module. The normal exporter requires Python 3.11
or later. The pinned recipes and checksum files remain unchanged.

## Limits and open questions

These results do not establish over-the-air delivery, interoperability
with a remote gateway, a working hardware audio path or encrypted CMS mail.
The [strict chat qualification](https://github.com/8r4n/linkwise/issues/136)
remains open. The [system service audio lock](https://github.com/8r4n/linkwise/issues/166)
limits Linux two-way service startup. The installation guides describe a
user service and foreground alternative. The configuration check alone
cannot demonstrate access to the audio lock.

## Debian dependency check

After the export correction, the [amd64](https://github.com/8r4n/linkwise/actions/runs/49552697656/job/152570919211)
and [arm64](https://github.com/8r4n/linkwise/actions/runs/49552697656/job/152570919992)
jobs both reached the application build dependencies. Neither could
resolve the base64 0.22 default feature. Debian unstable now ships
[0.23.1](https://packages.debian.org/sid/librust-base64-dev) while the
review snapshot and MCP stack still use 0.22. The compatibility recipe
under [#169](https://github.com/8r4n/linkwise/issues/169) supplies the
older API in a separately named package alongside the distribution library.
The project installers use their existing Cargo lockfile.

Local checks matched the 0.22.1 crate and Debian 0.22.1-3 packaging
digests in the [preparation script](../packaging/debian-deps/prepare.sh).
The four Debian test patches applied without fuzz. These checks do not
establish package coinstallation, the isolated source build or the
installed tests. The Debian CI jobs test those steps on both architectures.
