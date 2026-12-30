# Shared modem runtime

Start with the [station setup guide](modem-setup.md) for device names,
receive-only diagnostics, JSON examples and service paths. This guide
covers the local host protocol, software benches and supervisor interface.

## Choose a runtime path

| Operation | What it exercises | What you need |
| --- | --- | --- |
| `--simulate` | Establishment, binary DATA and a missing answer | No hardware or fixture |
| `--simulate-audio PROFILE` | Waveform synthesis and decoding inside the process | Measured BW500 grid |
| `--serve-bench CALL` | A simulated peer that echoes binary DATA | One local client with two sockets |
| `--serve-virtual-bw500 CALL PROFILE` | BW500 waveform exchange | A host pair, grid and waveform peer |
| `--serve-virtual-wide CALL WIDTH` | Fixed-width waveform exchange | A host pair, 2300 or 2750 Hz and a waveform peer |
| `--serve-managed-virtual-bw500 CALL PROFILE` | One capability-bound virtual attachment | A supervisor, grid and three authenticated sockets |
| `--serve-station FILE` | Receive diagnostics or native two-way audio | Audio-enabled build and station file |
| `--serve-managed-station FILE` | A single supervised native attachment with accounting | Audio-enabled build, two-way file, supervisor and private journal |

The portable `modem::runtime::Runtime<D>` consumes validated protocol
events. The foreground simulator and echo bench exercise that layer.
The connected virtual and native stations use a separate waveform
engine. Its modem acknowledgments measure transport progress. Applications
need their own evidence of message delivery.

Run `linkwise-modemd --host-capabilities` to read a static JSON inventory.
The `default` profile is `linkwise-v1` and `receive_only` is
`diagnostic_json`. Check `native_audio_build` before using native audio.
Host profiles select command handling. They do not enable chat encryption,
select an over-the-air application protocol or authorize a station.
The optional encrypted-chat client and its enrollment are separate from
the modem.

On an ordinary loopback interface any local client can attempt to pair
the sockets. Use a trusted, isolated host. For controlled attachment, use
a managed session. Keep all tests below off radio-connected audio routes.

## Run the foreground simulation

Run the simulation from the repository’s `rust/` directory.

```sh
cargo run --locked --bin linkwise-modemd -- --simulate
```

The executable establishes caller and responder sessions, checks a 256-byte
binary DATA intent, deliberately loses its first answer, requests peer state,
and retires the bytes once after a synthetic delivered answer. It reports a
snapshot and exits. The scenario uses simulated protocol and device events.
The runner's timer schedules the state query while the client waits.

## Run the BW500 audio loopback

Fetch the measured grid from `rust/` and use its printed path. The helper
needs Python 3 and network access on the first run.

```sh
profile=$(python3 ../tools/fetch-modem-profile.py)
cargo run --locked --bin linkwise-modemd -- --simulate-audio "$profile"
```

Two runtime instances complete the BW500 establishment handshake through
48 kHz audio. Each takes a turn sending packetized binary data over the
existing level-4 waveform and CRC-protected full frames. The cable model
applies attenuation, sample offset and turnaround and advances a virtual
clock by the sample duration. One direction erases the initial answer and
recovers with a state query. The other erases DATA and retries after a decoded
negative response to its query. The bench replays a decoded frame in each
direction to check receive deduplication and compares the delivered streams
byte for byte.

A successful run reports 79 bytes to the responder, 70 to the caller,
two queries and two suppressed duplicate deliveries.

The bench uses a private fixed-length DATA payload with a record kind,
sequence number and length. Query and answer records use that same test
format. This format is confined to the audio loopback. Production BW500
framing, answer/query handling and turn ownership still need independent
qualification. The pinned [frame notes][frames] describe role-dependent
BW500 replies and the [recovery evidence][recovery] documents the observed
stock BW2300 loss scenarios.

[frames]: https://github.com/sstjohn/hfmodem/blob/952f79245240132f4af209afbad1f4b2ba256613/docs/protocols/vara/04-frame-block-formats.md
[recovery]: https://github.com/sstjohn/hfmodem/blob/952f79245240132f4af209afbad1f4b2ba256613/docs/protocols/vara/21-data-answer-recovery.md

## Run the paired TCP bench

Start the echo peer from `rust/`. Leave the process running while a
client is attached.

```sh
cargo run --locked --bin linkwise-modemd -- --serve-bench W9SSJ
```

The foreground bench listens on loopback ports 8300 (commands) and 8301
(binary DATA). Optional port arguments override the defaults. Port 0 lets
the OS select a free port. A single trusted local client can attach either
socket first. Both sockets must arrive within five seconds of the first.
While a socket waits for its mate, the listener retains up to 8 KiB of early
input. Observed EOF or input beyond that limit retires the waiting socket.
To confirm the pair is ready before a larger write, open both sockets, send
`VERSION` on the command socket and wait for its reply. The paired DATA stream
supports larger writes with backpressure.
An additional connection cannot replace either socket while a pair is active.
A stalled socket write has a five-second deadline. Losing either channel
closes the other and awaits session cleanup.
The paired command socket sends `IAMALIVE` every 60 seconds.

`VERSION` identifies the simulated bench. `CONNECT W9SSJ W1AW` runs a
simulated handshake, and the peer echoes each acknowledged binary block.
`ABORT` and `DISCONNECT` end the simulated session. The callsign supplied on
the command line is the allowed local identity. The two sockets carry no
pairing credential, so deploy this harness only on a trusted loopback host.

`P2P SESSION` is accepted while idle for the simulated peer. The bench
returns `WRONG` for gateway sessions, incoming listen requests, public
mode and CWID settings, enabled compression, and wider bandwidths.

## Exchange commands and DATA

Commands use printable ASCII, including spaces, with a maximum of 512
bytes before a single carriage return (CR, `0x0d`). Send CR alone.
A trailing LF becomes invalid input for the next command. Commands can
span writes or share a write. Parse responses and asynchronous events by
CR, independent of TCP packet boundaries. Use the separate DATA socket
for raw bytes. A half-closed socket can terminate the attachment.

For a simulated peer started with `--serve-bench W9SSJ`, use the following
sequence. A native modem can produce transmit audio on a connection
request. Keep this example on the simulated bench.

| Step | Client action | Expected result |
| --- | --- | --- |
| 1 | Open command and DATA sockets on 127.0.0.1. | Both sockets belong to one attachment. |
| 2 | Send `VERSION` on the command socket. | `VERSION LINKWISE SIMULATED BENCH` |
| 3 | Send `MYCALL W9SSJ`, `BW500`, `COMPRESSION OFF` and `P2P SESSION` separately. | `OK` for each request |
| 4 | Send `CONNECT W9SSJ W1AW`. | Wait for `OK` and `CONNECTED W9SSJ W1AW 500`. |
| 5 | Write `hello` as five bytes on DATA. | The peer echoes those bytes on DATA. The command stream reports queue counts and `BUFFER 0`. |
| 6 | Send `DISCONNECT` and read until `DISCONNECTED` and `OK`. | Close both sockets. |

Check for `WRONG` at every step. A heartbeat or an event can appear
between replies. On a connected waveform host, use `DISCONNECT` to
request a drain and `ABORT` to cancel. Keep reading DATA as the session
ends. Treat any uncertain delivery as unresolved.

### Select a host dialect

The default `linkwise-v1` accepts the station’s width command. A command
for another width fails. Choose the width before starting the modem.
The experimental `varac-v1` host is available only for BW500. It requires
a matching `MYCALL` before initiating or answering calls, accepts an
optional companion such as `MYCALL AA1AA AA1AA-T` and maps `CHAT ON`
and `CHAT OFF` to the listener controls. Automatic answers can generate
audio. Stock VarAC qualification remains open. The profile lacks a live KISS
endpoint and `LISTEN CQ`. See the
[VarAC backend contract](varac-backend.md) for response details.

For an unmanaged BW500 cable, choose either `--host-profile varac-v1`
for a single endpoint or `--varac-ports 8400 8401` for a second pair
alongside the default host. Put that option before the rate option and
port triple. Use distinct nonzero alternate ports. A command socket on one
pair cannot claim the DATA socket on the other. The first complete pair
wins. Close all channels and reconnect the waveform peer for a handoff.

## Serve a radio-free BW500 session

`--serve-virtual-bw500` connects the paired host sockets to Linkwise's BW500
handshake, transmit-turn control, and uncompressed DATA waveforms. It uses
the same measured level-4 profile as the audio bench. From `rust/`,
start the software-only listener with the measured grid.

```sh
profile=$(python3 ../tools/fetch-modem-profile.py)
cargo run --locked --bin linkwise-modemd -- \
  --serve-virtual-bw500 W1AW "$profile" 8300 8301 8302
```

For two-way rate negotiation at 500 Hz, fetch the tone profile with
`tone=$(python3 ../tools/fetch-modem-profile.py --bw500-tone)` and insert
`--through-level 13 "$tone"` before the ports. The older
`--rx-through-7 TONE_PROFILE` is an alias for `--through-level 7 TONE_PROFILE`
in both directions. The allowed BW500 ceiling is 4 through 13. For either
wide mode the range is 4 through 14. Use a tone profile up to 128 KiB.
The ceiling bounds the requested rates. Actual levels depend on the peer
and the negotiated session.

For a wide channel, select its bandwidth in hertz on the wide host.
This example starts a 2300 Hz station with a ceiling of 14. Use 2750
in the same position for the other wide channel.

```sh
tone=$(python3 ../tools/fetch-modem-profile.py --bw500-tone)
cargo run --locked --bin linkwise-modemd -- \
  --serve-virtual-wide W1AW 2300 --through-level 14 "$tone" 8300 8301 8302
```

[Worked transfer and retry](modem.md#connected-bw500-rate-change-bench)

The command, DATA and audio sockets bind to IPv4 loopback. The optional
port triple defaults to 8300, 8301 and 8302. Supply all three values or
omit them all. Use `0 0 0` to have the OS choose free ports. Read the
actual addresses from the startup line. Attach the waveform peer first,
then both host sockets before calling or enabling `LISTEN ON`.
Only one host pair and one cable connection are served at a time.
The audio socket carries one burst per record. Each record is a four-byte
big-endian sample count followed by that many little-endian 32-bit IEEE
floating-point samples at 48 kHz mono. The limit is 384,000 samples per
record, including capture margins around a two-block BW500 level-13 burst.
Route each burst to the peer before returning its response. Use a trusted
isolated test environment for the unauthenticated sockets.

With the audio feature, a second process can attach the cable to a pair of
named virtual audio devices. Run it in a separate terminal.

```sh
linkwise-modemd --virtual-audio-device 8302 'Virtual input' 'Virtual output'
```

Use dedicated loopback devices with the input and output on independent
paths. The bridge plays and captures channel 0. The service does not
manage radio PTT.

The basic BW500 path queues up to 4,096 unacknowledged bytes.
The sender normally batches writes with a 100 ms idle window and splits
the stream into uncompressed deliveries of up to 203 bytes using the
measured BW500 frame layouts. The receiver
releases a delivery to its host after the closing frame. The stations
can hand over the transmit turn within one connection.

A virtual session that negotiates the high-speed path can queue up to
16,384 unacknowledged bytes. Keep reading both sockets and use `BUFFER`
to regulate writes. An over-capacity write can close the session.
The rate options apply to unmanaged virtual stations. Native stations
and managed BW500 cables use the basic path.

A repeated closing frame is acknowledged again without redelivering its
bytes. The caller can send bounded keyed state queries after a missing
intermediate or closing acknowledgment. A negative response can trigger
a level-3 retry of the outstanding DATA in the basic BW500 mode. The
retry preserves any acknowledged prefix. Ambiguous replies and exhausted
query budgets can end the connection with delivery unconfirmed.
`DISCONNECT` waits for queued DATA to drain before sending the disconnect
waveform. `ABORT` resets the session immediately.

On a negotiated virtual link a valid query for an accepted full over
allows one extra 3.2-second interval in the receiver’s 12-second wait.
The allowance lets the next complete waveform arrive after the short
and long query round trips. A repeated query cannot keep extending
the deadline. See the [query loss tests](../../tools/test-bw500-query.md)
for paced recovery and ambiguous-answer refusal cases.

After building the modem and obtaining the BW500 grid, run the socket
and waveform regression from the repository root.

```sh
python3 tools/test-virtual-bw500.py rust/target/debug/linkwise-modemd \
  reference/vara/fixtures/level4/bw500-level4.json
```

Pat 1.0.1 completed a Winlink B2F peer-to-peer message transfer between
two Linkwise daemons over both the socket cable and Ubuntu's native ALSA
loopback. Stock VARA HF 4.9.1 transferred 200-byte test streams in both
connection roles in separate sessions. A shorter test exchanged 13 bytes
from Linkwise and nine from VARA within a single connection.
Mixed BW500 Pat and Winlink Express 1.8.6.0 peer-to-peer transfers verified
the attachment SHA-256 in both recipient mailboxes. The Pat-to-Express
sender-side close remains unverified. See the
[interoperability bench](../../docs/testing/vara-interoperability.md) for
build-specific results and ACK-loss repeats.

## Serve a wide-mode bench session

Use one fixed bandwidth at each end of the isolated audio cable. This
example starts the first station at 2300 Hz.

```sh
linkwise-modemd --serve-virtual-wide W1AW 2300 8300 8301 8302
```

Use `2300` or `2750`. The same command, DATA, and audio socket protocol
applies. The wide modes use level-4 setup. A level-4 DATA delivery can
carry two 89-byte full frames and an uncompressed closing frame of up to
86 bytes. Longer writes are split across deliveries. The bench supports
level-3 and level-2 retries for measured layouts. Stock VARA HF 4.9.1 passed
multi-frame DATA and guarded recovery runs at both bandwidths, with
intermittent retry failures on repeat. Add `--wide` to the socket regression
command to exercise both wide modes between Linkwise peers.

## Run one managed virtual session

A supervisor starts a child with `--serve-managed-virtual-bw500 CALL PROFILE`.
The optional `--host-profile NAME` fixes its dialect. The grid file has
a 128 KiB limit. Port arguments, alternate endpoints and rate options
are unavailable in this mode.

1. Generate a fresh random 32-byte secret. Write its 64 hexadecimal
   digits and a single LF to the private stdin pipe. This mode reads the
   token directly. The native mode below expects a JSON admission.
2. Read the stdout JSON line containing `control_port`, `data_port` and
   `audio_port`. All three use ephemeral IPv4 loopback ports.
3. Open each socket and send the identical 64 hexadecimal digits in
   the same case, followed by LF, before the first protocol bytes.
   Each proof has one second to arrive after acceptance. All three share
   a five-second deadline from readiness.
4. Attach one client and one waveform relay. The ordinary audio-device
   bridge cannot supply this proof. The admission covers a single call.
   Closing an attachment ends the child. Use a fresh secret for the next
   child. Keep secrets off command lines and out of diagnostics.

The [backend test](../../tools/test-varac-backend.py) includes both
managed dialects, socket handoff and negative checks. From the repository
root with the grid available, run this check.

```sh
python3 -B tools/test-varac-backend.py rust/target/debug/linkwise-modemd \
  reference/vara/fixtures/level4/bw500-level4.json
```

## Native station lifecycle

`--serve-station FILE` loads a configuration once. Omit `bandwidth` for
capture and a single JSON status socket. For explicit two-way modes,
the daemon locks the named devices, binds the host sockets and tries to
open audio. Bound ports alone cannot establish audio readiness. Failed
opens are retried with delays up to 30 seconds. A fault reporting
unconfirmed playback closes the host listeners and requires an operator
restart after checking the route.

The device locks are per name under `$HOME/.linkwise/audio-leases` on
Unix or `%LOCALAPPDATA%\.linkwise\audio-leases` on Windows. The current
Linux system unit sets `HOME=/run/linkwise-modem`. Systemd creates
this private directory at startup and removes it when the unit stops.
On older installations with `HOME=/nonexistent`, use a per-user service
or foreground account with writable storage for two-way operation.
The locks protect processes sharing that directory. A separate account
cannot rely on them to detect hardware use elsewhere.

Use `DISCONNECT` and wait for `DISCONNECTED` before normal station
shutdown. Foreground station mode accepts SIGINT and SIGTERM on Unix
and Ctrl-C and Ctrl-Break on Windows. The Windows service accepts Stop
and Shutdown. Stopping a two-way station cancels local work and allows
up to three seconds for shutdown. This can interrupt playback without a
disconnect waveform. Receive diagnostics wait up to eight seconds for
the worker to stop. Restart to reload the configuration.

Set `LINKWISE_LOG_LEVEL=error` to suppress informational station logs.
Some direct diagnostics still reach stderr. Linux service status uses
`NOTIFY_SOCKET`. On macOS, setting `LINKWISE_UNIFIED_LOG` also routes
station log and status messages to syslog.

## Run one managed native session

Build `linkwise-modemd` with `audio-device`, then run
`linkwise-modemd --serve-managed-station station.json` from a supervisor that
owns its stdin and stdout pipes. Use the same station configuration as
`--serve-station`, including a native `bandwidth` and named input/output devices.
Use an absolute journal path in a private directory writable only by
the supervisor’s service account. A relative journal path starts in the
process working directory. Keep the journal and its sibling `.lock`
file in place. The process holds an exclusive journal lock until
its attachment and audio work have stopped. A separate service-account lock
reserves the named input and output devices before readiness, including when
another process uses a different station configuration or journal.

Write one JSON object with exactly the five fields below to the private
stdin pipe. Replace the placeholders. The complete line including LF
is limited to 4096 bytes. Keep the pipe open and silent. Extra input,
a pipe error or EOF revokes admission.

```json
{"owner":"OWNER_UUID","epoch":"NEW_EPOCH_UUID","capability":"64_RANDOM_HEX_DIGITS","journal":"/private/station/session.json","max_duration_ms":60000}
```

Use non-nil owner and epoch UUIDs and a fresh epoch for each child.
Generate a new 32-byte random capability and encode it as 64 hexadecimal
digits. Set `max_duration_ms` to a positive integer in milliseconds.
The duration budget starts after admission and includes attachment time.
The capability travels through the private pipe and socket prefixes. Readiness
on stdout reports `owner`, `epoch`, `control_port`, `data_port`, and
`physical_release_qualified: false`. Both ephemeral ports bind to IPv4 loopback.
Connect each socket and write the same capability plus LF before protocol bytes.
Each proof has a one-second read timeout. The command and DATA sockets
share one five-second attachment deadline bounded by `max_duration_ms`.
Once both prove possession, the process opens native audio and serves
that single attachment. Closing either socket or the supervisor pipe,
reaching the budget, or receiving a stop signal cancels the attachment.

After admission, inspect both the final `session_receipt` line when
available and the process exit status. A receipt can accompany a failed
audio open. The journal records the owner, epoch and byte counts without
payload. Opening an interrupted journal moves queued bytes to unresolved.
The accounting totals satisfy the following equality.

```text
accepted = queued + acknowledged + discarded + unresolved
```

Any unresolved balance blocks a new admission against the same journal.
Check the peer application’s evidence before assigning outcomes. To record
the confirmed counts, stop the session and replace the path, both UUIDs
and the two counts in this command.

```sh
linkwise-modemd --reconcile-session /private/station/session.json \
  OWNER_UUID EPOCH_UUID ACKNOWLEDGED_BYTES DISCARDED_BYTES
```

Supply the UUIDs recorded in the inactive receipt and nonnegative
**increments** whose sum fits within the unresolved count. A partial
reconciliation leaves the balance unresolved. The command updates the
receipt atomically and prints it. Review those counts before making
another change.
Use zero for an outcome without new evidence. Reconciliation never resends
payload. Native audio presentation remains an estimate. Actual radio release
and timing require the separate conducted commissioning gate.

Run one of the reusable client probes from the repository root.
Only the first needs a configured audio device.

```sh
python3 tools/test-managed-station.py rust/target/debug/linkwise-modemd station.json
python3 tools/test-managed-station.py rust/target/debug/linkwise-modemd --expect-audio-error
python3 tools/test-managed-station.py rust/target/debug/linkwise-modemd --cancel-before-attach
```

The first command authenticates both sockets, checks `VERSION`, and closes the
supervisor pipe. It requires the configured audio input to provide samples.
The second creates a configuration with unique nonexistent audio devices and
verifies that authenticated admission ends with a balanced, inactive receipt
when audio fails to open. It needs no audio hardware or waveform profile.
The third closes the supervisor pipe before attaching any socket and verifies
that the reservation terminates without opening audio. Every probe also checks
that another process with a different receipt path cannot claim the same native
devices. They use temporary receipt files and emit the verified receipt on
stdout. They send no modem connection request. The script's `--help` lists
prerequisites, cleanup behavior and qualification limits.

## Native output primitive

With the `audio-device` feature, `linkwise audio-outputs` lists output
devices. `audio::playback::Playback` submits one bounded 48 kHz mono burst
to an explicitly named output device and channel. The callback emits silence
on other channels and reports a completion estimate based on CPAL's
presentation timestamp. The runtime still needs hardware evidence before
it can use this estimate for radio turnaround or PTT release.

## Ownership and lifecycle

`runner::spawn` owns one `Runtime` in a Tokio task and exposes a cloneable
command handle. It drives device polling and protocol deadlines from a
monotonic clock at 5 ms intervals. The normal command queue returns
`RequestError::Busy` at capacity. Device observations and abort use a separate
bounded priority queue. Replies use one-shot channels so the runner can
continue even if the caller stops consuming them. Device methods must return
promptly.

Use `Handle::now` to set a lease expiry relative to the runner's epoch.
Dropping all handles faults a live session and requests release while
preserving retained bytes. The join handle returns the runtime after release
evidence or one transmit timeout. Inspect `release_pending` before reusing
the device. Direct `Runtime` callers can still supply virtual time explicitly
for deterministic tests.

`begin` accepts an owner ID, operation ID, local/optional remote callsign and
lease expiry. It generates a fresh session ID. Omitting the remote
callsign selects the listening role. The caller of `begin` must validate
station authority and the lease separately. The internal `Admission`
record supplies no permission to key a radio.

States are idle, establishing, connected, faulted and aborted. Connection
occurs only after the existing handshake has completed its confirm exchange.
Snapshots then report the actual peer. The connected waveform engine
implements its own wire controls and session states.

`enqueue` accepts nonempty, already packetized blocks only while connected.
It validates owner/session, applies a finite byte limit and refuses atomically,
returning the original bytes. The caller handles stream packetization.
A second admission cannot replace a live session, unconfirmed transmission,
unconsumed events, or retained unacknowledged bytes.

## Device execution and timing

`ExecutionDevice` accepts one owned transmission intent and a release deadline.
Intents are establishment bursts, DATA blocks or state queries.
The device adapter translates between validated protocol events and
waveforms. The runtime relies on the adapter for reply recognition.

Each transmission carries session identity and a monotonically increasing
local sequence. Presentation requests release. Only matching presentation
followed by observed release/turnaround is passed to handshake/ARQ as successful
transmission. Stale, duplicate, wrong-session and post-abort callbacks cannot
advance the protocol. The runtime checks deadlines before accepting
late completion. An observed device failure or watchdog release takes
priority over a protocol timeout.

`SimulatedDevice` has a single owned intent slot and an independent virtual-time
watchdog. Its watchdog can be polled and release simulated keying without
running the session owner. This does not implement a real-time thread or a
physical PTT watchdog. A future native adapter must enforce release independently
of the runner, even if it stops polling.

`capture_range` checks half-open absolute sample ranges within one capture
epoch. Gaps, overlaps, malformed ranges or changed epochs fault the
session. Use `capture_discontinuity` to report capture failure directly.
These checks concern timing and continuity. Stream restart requires a
new session.

Lease, total-session, handshake, transmit and answer deadlines use the same
monotonic epoch. Backward time is rejected. A missing answer triggers
a query for peer state. Only a validated negative answer permits a DATA
retry. Retries and queries are bounded.

## Accounting, pressure and cleanup

The portable runtime tracks pending and outstanding bytes separately.
Its snapshots preserve the following accounting identity.

```text
accepted = pending + outstanding + acknowledged + unresolved + discarded
```

Retry attempts are separate from unique accepted/acknowledged bytes. A fault
moves the outstanding block to unresolved and leaves untouched queued
blocks pending. Payload remains in bounded ARQ memory, accessible only through the
owner/session-checked `retained_blocks` inspection API. Metadata events contain
no payload. Retention is not crash durability or permission to replay.

The finite event queue is drained with `pop_event`. Overflow faults the live
session and requests device release before event publication. The authoritative
snapshot retains the terminal reason even when the queue has no room for a
fault event. Abort and release bypass that queue. Repeated abort is
idempotent. An explicit `abort` accounts for discarded blocks and
requests release. On host channel loss the echo bench calls `detach`
to interrupt the session and preserve uncertainty about undelivered
bytes.
An uncertain release keeps admission blocked until matching release/watchdog
evidence arrives. A new session never adopts old retained payload.

## Stock VARA BW500 delivery tests

The Windows VARA HF 4.9.1 bench uses a virtual cable and native Linkwise
waveform peers. It exercises separate sessions with each modem as caller.
The multi-frame fixtures cover level-4 DATA, a level-3 closing frame on
the Linkwise transmit path, and stock VARA's level fallback after a
negative acknowledgment. The DATA parser accepts the observed
`0x42` and `0x82` short closing fields and the observed BW500 level-4
`0x02` form after CRC and trailer validation.

With the local capture fixtures available, replay them from `rust/`.

```sh
LINKWISE_STOCK_BW500_CAPTURE_DIR=../reference/vara/fixtures/stock-multi-2026-11-11 \
cargo test --locked --release --test bw500_replay \
  decodes_stock_bw500_delivery_and_level_fallback -- --ignored
```

The [native audio loopback test](../../docs/testing/utm-test-environments.md#verify-playback-through-a-native-loopback)
covers 48 kHz playback and capture on the Linux guest audio backends.
The audio bridge and the native-device test exercise separate paths.
The daemon offers a separate radio-free waveform service. The original
paired TCP echo bench continues to use its simulated backend.

## Verification and remaining work

`tests/modem_runtime.rs` covers two-role establishment, binary preservation,
byte conservation, delayed/duplicate callbacks, backpressure, competing owners,
answer loss, negative retries, query exhaustion, capture discontinuity, device
release failure, watchdogs, deadlines, event overflow, abort and new-session
isolation. Run the following checks from `rust/`.

```sh
cargo test --locked --test modem_runtime
cargo clippy --locked --all-targets -- -D warnings
```

The software benches exercise selected layouts, roles and losses.
Require separate evidence for a specific peer build, native device,
turnaround and physical PTT release. The managed journal preserves
counts for the last session. Applications remain responsible for
durable message storage, independent delivery evidence and retry policy.
