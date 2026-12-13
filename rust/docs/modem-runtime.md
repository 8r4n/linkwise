# Shared modem runtime

`modem::runtime::Runtime<D>` is the portable session owner. It integrates the
existing level-4 establishment controller and stop-and-wait ARQ sender at the
**validated protocol-event boundary**. It is the first shared-core milestone,
not an operational VARA or Winlink modem.

Use the [station setup guide](modem-setup.md) to check configuration,
native audio access, and local modem port availability.

## Run the foreground simulation

From `rust/`:

```sh
cargo run --locked --bin linkwise-modemd -- --simulate
```

The executable establishes caller and responder sessions, checks a 256-byte
binary DATA intent, deliberately loses its first answer, requests peer state,
and retires the bytes once after a synthetic delivered answer. It reports a
snapshot and exits. The scenario uses simulated protocol and device events.
The runner's timer schedules the state query while the client waits.

## Run the BW500 audio loopback

From `rust/`:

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

From `rust/`:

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

## Serve a radio-free BW500 session

`--serve-virtual-bw500` connects the paired host sockets to Linkwise's BW500
handshake, transmit-turn control, and uncompressed DATA waveforms. It uses
the same measured level-4 profile as the audio bench. Start it from `rust/`:

```sh
profile=$(python3 ../tools/fetch-modem-profile.py)
cargo run --locked --features audio-device --bin linkwise-modemd -- \
  --serve-virtual-bw500 W1AW "$profile" 8300 8301 8302
```

For two-way rate negotiation at 500 Hz, fetch the tone profile with
`tone=$(python3 ../tools/fetch-modem-profile.py --bw500-tone)` and insert
`--through-level 13 "$tone"` before the ports. The older
`--rx-through-7 TONE_PROFILE` selects the BW500 level-7 fixture.
For a wide channel, select its bandwidth in hertz on the wide host.
This example starts a 2300 Hz station with a ceiling of 14. Use 2750
in the same position for the other wide channel.

```sh
tone=$(python3 ../tools/fetch-modem-profile.py --bw500-tone)
cargo run --locked --bin linkwise-modemd -- \
  --serve-virtual-wide W1AW 2300 --through-level 14 "$tone" 8300 8301 8302
```

[Worked transfer and retry](modem.md#connected-bw500-rate-change-bench)

The command, DATA, and audio sockets bind to IPv4 loopback. Attach an audio
peer and the two host sockets before calling or enabling `LISTEN ON`.
Only one paired host and one cable connection are served at a time. The
audio socket carries one burst per record. Each record is a four-byte
big-endian sample count followed by that many little-endian IEEE float
samples at 48 kHz mono. The limit is 384,000 samples per record, including capture margins around a two-block BW500 level-13 burst. Route each
burst to the peer before returning its response. Use a trusted isolated
test environment for the unauthenticated sockets.

With the audio feature, a second process can attach the cable to a pair of
named virtual audio devices:

```sh
linkwise-modemd --virtual-audio-device 8302 'Virtual input' 'Virtual output'
```

Use dedicated loopback devices with the input and output on independent
paths. The bridge plays and captures channel 0. The service does not
manage radio PTT.

Either station can queue up to 4,096 bytes. The sender coalesces TCP reads
for up to 100 ms and splits the stream into uncompressed deliveries of
up to 203 bytes using the measured BW500 frame layouts. The receiver
releases a delivery to its host after the closing frame. The stations
can hand over the transmit turn within one connection.

A repeated closing frame is acknowledged again without redelivering its
bytes. The caller can send bounded keyed state queries after a missing
intermediate or closing acknowledgment. A negative response can trigger
a level-3 retry of the outstanding DATA using a measured layout. The
retry preserves any acknowledged prefix. Ambiguous replies and exhausted
query budgets can end the connection with delivery unconfirmed.
`DISCONNECT` waits for queued DATA to drain before sending the disconnect
waveform. `ABORT` resets the session immediately.

Run the socket and waveform regression from the repository root:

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

Use one fixed bandwidth at each end of the isolated audio cable:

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

## Run one managed native session

Build `linkwise-modemd` with `audio-device`, then run
`linkwise-modemd --serve-managed-station station.json` from a supervisor that
owns its stdin and stdout pipes. Use the same station configuration as
`--serve-station`, including a native `bandwidth` and named input/output devices.
The journal path identifies one station and must reside in a directory writable
only by its service account. The process holds an exclusive journal lock until
its attachment and audio work have stopped. A separate service-account lock
reserves the named input and output devices before readiness, including when
another process uses a different station configuration or journal.

Write one JSON line to the private stdin pipe and keep that pipe open:

```json
{"owner":"OWNER_UUID","epoch":"NEW_EPOCH_UUID","capability":"64_RANDOM_HEX_DIGITS","journal":"/private/station/session.json","max_duration_ms":60000}
```

Use a fresh epoch and a cryptographically random capability for every child.
The capability travels through the private pipe and socket prefixes. Readiness
on stdout reports `owner`, `epoch`, `control_port`, `data_port`, and
`physical_release_qualified: false`. Both ephemeral ports bind to IPv4 loopback.
Connect each socket and write the same capability plus LF before protocol bytes.
The command and DATA proofs share one five-second attachment deadline, bounded
by `max_duration_ms`. Once both prove possession, the process opens native audio
and serves that single attachment. Closing either socket or the supervisor pipe,
reaching the budget, or receiving a stop signal cancels the attachment.

The final stdout line contains `session_receipt`. Its journal records accepted,
queued, acknowledged, discarded and unresolved byte counts with the owner and
epoch. It contains no payload. Unexpected disconnects and recovery after a
process restart keep uncertain bytes unresolved. A new admission is refused
until those bytes are reconciled. The application must use its own end-to-end
evidence to decide whether they were acknowledged or discarded:

```sh
linkwise-modemd --reconcile-session /private/station/session.json \
  OWNER_UUID EPOCH_UUID ACKNOWLEDGED_BYTES DISCARDED_BYTES
```

Both counts must refer to the recorded owner and epoch and fit within the
unresolved count. This command updates the receipt atomically and prints it.
Use zero for an outcome without new evidence. Reconciliation never resends
payload. Native audio presentation remains an estimate. Actual radio release
and timing require the separate conducted commissioning gate.

Run the reusable client probe from the repository root:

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
lease expiry. It generates a fresh session ID. No remote callsign explicitly
admits a listening/responder session. `Admission` is an internal correlation
record: it does not validate station authority, grant a lease, or authorize
real keying. The future station service must supply those checks.

States are idle, establishing, connected, faulted and aborted. Connection
occurs only after the existing handshake has completed its confirm exchange.
Snapshots then report the actual peer. Normal closing/completed states and
wire disconnect/keepalive behavior belong to the later operational profile.

`enqueue` accepts nonempty, already packetized blocks only while connected.
It validates owner/session, applies a finite byte limit and refuses atomically,
returning the original bytes. It is not yet a raw-host stream packetizer.
A second admission cannot replace a live session, unconfirmed transmission,
unconsumed events, or retained unacknowledged bytes.

## Device execution and timing

`ExecutionDevice` accepts one owned transmission intent and a release deadline.
Intents are establishment bursts, DATA blocks or state queries. A future PHY
adapter must encode/decode the real waveforms and qualify reply/query behavior;
the runtime never fabricates wire fields or ACK recognition.

Each transmission carries session identity and a monotonically increasing
local sequence. Presentation requests release. Only matching presentation
followed by observed release/turnaround is passed to handshake/ARQ as successful
transmission. Stale, duplicate, wrong-session and post-abort callbacks cannot
advance the protocol. Deadline checks precede late presentation/completion;
already observed device failure/watchdog release has priority over protocol
timeouts.

`SimulatedDevice` has a single owned intent slot and an independent virtual-time
watchdog. Its watchdog can be polled and release simulated keying without
running the session owner. This does not implement a real-time thread or a
physical PTT watchdog. A future native adapter must enforce release independently
of the runner, even if it stops polling.

`capture_range` checks half-open absolute sample ranges within one capture
epoch. Gaps, overlaps, malformed ranges or changed epochs fault the session;
`capture_discontinuity` reports device/capture failure directly. Neither method
decodes audio. Stream restart requires a new session.

Lease, total-session, handshake, transmit and answer deadlines use the same
monotonic epoch. Backward time is rejected. Missing answers query peer state;
only validated negative answers retry DATA. Retries and queries are bounded.

## Accounting, pressure and cleanup

Snapshots preserve this invariant:

```text
accepted = pending + outstanding + acknowledged + unresolved + discarded
```

Retry attempts are separate from unique accepted/acknowledged bytes. A fault
moves the outstanding block to unresolved; untouched queued blocks remain
pending. Payload remains in bounded ARQ memory, accessible only through the
owner/session-checked `retained_blocks` inspection API. Metadata events contain
no payload. Retention is not crash durability or permission to replay.

The finite event queue is drained with `pop_event`. Overflow faults the live
session and requests device release before event publication. The authoritative
snapshot retains the terminal reason even when the queue has no room for a
fault event. Abort/release bypass that queue; repeated abort is idempotent.
`abort` discards retained blocks with explicit accounting and requests release.
The paired TCP bench calls it during channel-loss cleanup.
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

Replay the local capture set from `rust/`:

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
isolation. Run:

```sh
cargo test --locked --test modem_runtime
cargo clippy --locked --all-targets -- -D warnings
```

Remaining work includes integrating the bench waveform and host paths with
the operational session owner, qualifying DATA and control behavior across
the repeat matrix, and validating native playback, turnaround, and PTT
release. Station admission, durable operation records, and native platform
qualification also remain open.
