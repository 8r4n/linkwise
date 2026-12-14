# Virtual BW500 host regression

[The test](test-varac-backend.py) runs two Linkwise modem processes on one
computer. A synthetic client opens command and DATA sockets and relays the
virtual 48 kHz waveforms over loopback. The default tests need no physical
devices or third-party clients. An optional handoff test adds Pat for the
mail exchange. Results qualify only the tested Linkwise
interfaces. See the [application compatibility proposal](../docs/architecture/application-compatibility.md)
for the independent client and decoder checks.

## Requirements and commands

Use a trusted, isolated Linux or macOS environment with an available loopback
interface, Python 3.8 or later with assertions enabled, and the repository's
Rust toolchain. Use the default Cargo features. The test imports helpers
from [test-virtual-bw500.py](test-virtual-bw500.py) in this directory.
Cargo and the initial [profile fetch](fetch-modem-profile.py) need network
access unless the dependencies and pinned inputs are already cached.
The regression itself only needs local sockets and the prepared fixture.

Run from the repository root.

~~~sh
cargo build --locked --manifest-path rust/Cargo.toml --bin linkwise-modemd
profile=$(python3 tools/fetch-modem-profile.py)
modem=rust/target/debug/linkwise-modemd
python3 tools/test-varac-backend.py "$modem" "$profile" --baseline-only
python3 tools/test-varac-backend.py "$modem" "$profile" --cycles 3
~~~

The baseline also works with a pre-profile executable that supports the
same virtual BW500 API. Pass its path in place of the current daemon.
The default is one complete call per role. A cycle includes both directions.
The CI profile run repeats them three times on the same daemons.

## Checks and interpretation

- Record SHA-256 digests of the executable and profile. A deliberate one-byte
  mismatch must fail the same check used to verify DATA.
- Check startup responses to split, combined, malformed and oversized
  input. Confirm the default interface still rejects profile extensions.
  Exercise the opt-in single profile and reject an unknown profile.
  Verify that selecting the VarAC endpoint on a new attachment always
  requires acceptance of the configured callsign before enabling calls.
- Check the default profile and capability flags. In managed mode reject
  a socket with the wrong proof, then present the child-specific secret on
  all three channels. Check each profile's identity requirements and confirm
  that control socket loss also closes DATA and ends the child.
- With two endpoints on each daemon, switch one daemon from the VarAC
  profile to the default and back. Its peer switches in reverse. Check
  the version and accepted commands on every new attachment. Competing
  command or DATA sockets on either endpoint must close.
- Withhold an outstanding transfer from the waveform relay. Lose a command
  socket on one daemon and a DATA socket on the other. Check that each
  attachment ends and the next one starts cleanly, without restarting
  either modem. The test reopens the virtual cable after each interruption.
- Exchange a short greeting, a sign-on and a second reply after idle with
  no intervening caller text. Send two application records together, with
  the first body covering all 256 byte values including KISS delimiters.
  Check exact bytes, decreasing buffer notices, no duplicate DATA, both
  disconnect indications and reconnect with the opposite caller.

Success prints a line for each completed exchange and a final summary.
A missing feature, unexpected response, timeout or payload difference
exits nonzero. No unavailable case is silently skipped. The dual layout
uses two explicit secondary ports chosen from available loopback ports.
Run in an isolated namespace if competing local processes may race for
those ports. Endpoint selection is separate from authentication.

The synthetic test never interprets chat records at the modem, opens a
KISS endpoint or exercises PTT. Three repetitions show local reproducibility
only. The standalone Pat test, native terminal,
mail bridge, passive decoder and impairment tests run separately in
[mobile modem CI](../.github/workflows/mobile-modem.yml). On Linux the
native terminal test also requires Unix PTYs. A connected peer test with
an approved unmodified application remains separate release evidence.

## Optional direct Pat handoff

Use Linux, Docker, a Go toolchain that can build Pat v1.0.1 and the Rust
toolchain above. Build both executables for Linux on the same architecture
as the container. Run from the repository root with Cargo's default target
directory. The build and fixture preparation can use the network. Run the
test in the isolated container with the checkout and Pat mounted read-only.

~~~sh
cargo build --locked --manifest-path rust/Cargo.toml --bin linkwise --bin linkwise-modemd
python3 tools/fetch-modem-profile.py
docker build --tag linkwise-hf-bench containers/hf-bench
patdir=$(mktemp -d)
GOBIN="$patdir" go install github.com/la5nta/pat@v1.0.1
docker run --rm --network none --volume "$PWD:/work:ro" --workdir /work \
  --volume "$patdir:/pat:ro" linkwise-hf-bench \
  /usr/bin/python3 tools/test-winlink-modem.py \
  rust/target/debug/linkwise rust/target/debug/linkwise-modemd \
  reference/vara/fixtures/level4/bw500-level4.json --pat /pat/pat --varac-handoff
~~~

The [mail fixture](test-winlink-modem.py) starts with a synthetic chat
on the VarAC profile and releases both host pairs and waveform sockets.
Pat then connects directly to the first daemon's adjacent default ports.
It exchanges peer-to-peer B2F mail with the Linkwise CLI on the second
daemon. The test verifies both 1,400-byte attachments by SHA-256, checks
mailbox confirmation and waits for waveform closure. It then reopens
chat with fresh identity checks and the opposite caller. Success shows
the same two running modem process IDs at all three checkpoints.

The fixture uses temporary mailboxes and a disposable Pat configuration.
No callsign account, CMS connection, RF equipment or VarAC application
is needed. This checks real Pat delivery and synthetic chat handoff.
It does not establish compatibility with stock VarAC. Omitting
`--varac-handoff` preserves the standalone Pat test and its local port proxy.
