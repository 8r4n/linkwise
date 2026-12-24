# Linkwise Rust scaffold

This crate contains the initial Linkwise MCP radio-control service and remains
the starting point for the independently implemented cross-platform modem.
The native modem synthesizes and acquires DATA through level 13 at 500 Hz
and level 14 at 2300 or 2750 Hz. The 48 kHz WAV decoder uses externally
measured pulse shapes for the differential tone levels. The virtual host
bench connects a caller and responder over PCM and tests rate changes,
retries and exact byte delivery in both directions. High-speed operation
is opt-in pending commercial stock-peer qualification.
[Modem status and validation](docs/modem.md)

The source modules mark the intended boundaries:

- `api`: application-facing command and status interface
- `audio`: platform audio-device integration
- `modem`: portable modem and link behavior
- `platform`: operating-system integration
- `radio` provides the typed control port, simulator, virtual bench,
  `rigctld` adapter and optional attended IC-7200 connection
- `mcp`: MCP stdio server mapped to the radio-control port

Keep protocol and signal-processing code independent of operating-system
audio and device APIs. Record evidence and compatibility decisions before
turning the module boundaries into protocol assumptions.

## Shared runtime simulation

The portable session owner integrates establishment and ARQ with bounded
queues, explicit byte accounting, capture continuity and token-bound simulated
device execution. From this directory:

```sh
cargo run --locked --bin linkwise-modemd -- --simulate
```

This foreground scenario drives simulated protocol and device events with a
monotonic clock. See the
[runtime guide](docs/modem-runtime.md) for ownership, deadlines, cleanup,
verification and the remaining operational integration.

The [BW500 audio loopback](docs/modem-runtime.md#run-the-bw500-audio-loopback)
exercises two-way audio transfer and loss recovery using a verified level-4
profile and bench-only framing.

## Direct terminal chat

Use the [chat guide](docs/chat.md) for the BW500 client, terminal controls,
and a radio-free two-station walkthrough. The [station PKI guide](docs/pki.md)
covers signed chat and radio mail, optional encryption, message proofs,
and printable QSL cards for exchanging public certificates.

The [experimental VarAC backend guide](docs/varac-backend.md) covers
the opt-in BW500 endpoint, virtual handoff tests, station constraints
and open client qualification. See also [passive replay comparison](docs/varac-compare.md)
and the separate [KISS data transport](docs/kiss.md).

## Development

Install the stable Rust toolchain, then run:

```sh
cargo fmt --check
cargo clippy --all-targets -- -D warnings
cargo test
```

The MCP server uses the official Rust `rmcp` SDK. The simulated radio is the
default: frequency, mode, and power changes are held in memory for the life of
the MCP process, and it cannot access hardware or assert PTT. The Hamlib
adapter connects to the private `rigctld` service configured by
`LINKWISE_RIGCTLD_ADDR`. Physical CAT writes remain disabled unless explicitly
enabled with configured station limits. Additional VFO, passband, split,
antenna, memory-channel, level, and function writes also require explicit
`LINKWISE_ENABLED_HAMLIB_CONTROLS` entries. The Hamlib catalog is discovered
from the selected backend; unsupported controls are reported rather than
emulated. Use `radio_get_rx_telemetry` to sample available receiver
settings. Hamlib denies physical key-up.

The [simulated bench](docs/mcp-usage.md#simulated-bench-ptt) models a
single PTT permit without hardware. The optional Linux `attended-ptt`
feature connects the [IC-7200 supervisor](../tools/attended-ptt/README.md)
to one operator-approved session. It can key the transmitter and report
cached TX, RX and audio observations. The supervisor owns the radio,
waveform and release checks. The [station inventory and shadow tools](docs/mcp-usage.md#station-inventory-and-shadow-operation)
use a separate workflow for radio-free session tests.

Launch the MCP server through the containerized development profile from the
repository root with `docker compose --profile dev run --build --rm -i linkwise`.
VS Code also has a `linkwise-simulated-radio` stdio MCP entry in
`.vscode/mcp.json`; reload the MCP servers after changing that file.

For AI/client usage, tool workflows, control value examples, result statuses,
and current policy limits, see [the MCP usage guide](docs/mcp-usage.md). The
runtime tool schemas and `radio_get_controls` response remain authoritative
for the backend and station profile currently selected.

Rust contributors should start with [the implementation guide](docs/developer-guide.md)
for module boundaries, backend contracts, concurrency and safety invariants,
and the checklist for adding a radio control. Public radio API contracts are
also documented in Rustdoc; generate them with `cargo doc --no-deps --locked`.

## Cross-platform targets

The initial build targets are macOS ARM64/x86_64, Windows ARM64/x86_64,
and Linux ARM64/x86_64. Rust standard libraries for these targets can be
installed with:

```sh
rustup target add \
  aarch64-apple-darwin x86_64-apple-darwin \
  aarch64-pc-windows-msvc x86_64-pc-windows-msvc \
  aarch64-unknown-linux-gnu x86_64-unknown-linux-gnu
```

Cross-target compilation checks do not replace native builds, installer
validation, or audio-device testing on each operating system.
