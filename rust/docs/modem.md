# Native modem implementation and validation

The native 48 kHz receiver and transmitter cover levels 1–13 at 500 Hz
and 1–14 at 2300 and 2750 Hz. The high-speed virtual host can call or
answer and pass binary DATA in both directions. Operational stock-peer
qualification above level 4 remains open.

## Implemented boundaries

| Module | Implemented behavior | Validation |
| --- | --- | --- |
| `modem::bw500` | Level 1–3 DATA waveform synthesis, acquisition, soft decisions, turbo decoding and CRC validation | Synthetic audio round trips at all three levels; five published level 1/2 reference recordings |
| `modem::coding` | CRC, whitening, interleaving and turbo FEC at rates 1/3, 1/2, 2/3, 4/5 and 5/6 | Fixed bit vectors, forced bit errors and post-tail padding tests |
| `modem::bw500_level4` / `bw500_waveform` | Level-4 channel coding, two-band DBPSK synthesis, pilot-based timing lock and CRC-checked reception | Setup and DATA audio round trips, streaming reception and corruption rejection; uses external measured phases/pulse |
| `modem::bw500_tone` | Differential tone synthesis and scattered-pilot acquisition at BW500 L5–6, BW2300 L5–9 and BW2750 L5–10 | Independent Kestrel transmit/receive comparisons at both levels, adjacent detuned bursts and the full VA2OPS level-6 recording |
| `modem::bw500_connected` | Caller lead generation, acknowledgment-driven frame sizing and retry from the unacknowledged byte offset | 631-byte delivery into the virtual responder's DATA socket, including a rejected level-7 frame |
| `modem::setup` | Caller identity frame encode/decode | Published setup vectors, SSID preservation |
| `modem::bw500_ofdm` | Level-7 DATA waveform synthesis, timing acquisition, tuning-offset estimation and CRC-checked reception | Frequency-bin and taper checks, shifted synthetic bursts and a published transmit-monitor recording |
| `modem::ofdm` | Differential PSK on 11, 49 or 59 carriers, and pilot-equalized 16-QAM and cross-32-QAM on the 500 Hz channel | Independent waveform and byte comparisons, detuned recordings, adjacent bursts and damaged second blocks |
| `modem::multirate` | Prepared waveforms and burst decoding for negotiated DATA | Two virtual daemons exchange binary DATA at each bandwidth ceiling |
| `modem::control` | Callsign-keyed request/response/confirm tones, connected-ack synthesis | Published call and ACK vectors, callsign discrimination |
| `modem::handshake` / `audio_handshake` | Establishment state machine and audio codec boundary; phase-specific peer-keyed matching | Two-role event tests and complete local synthesized-audio handshake through confirm; playback completion is supplied by the device owner |
| `modem::arq` | Bounded stop-and-wait sender, missing-answer queries, decoded-NAK retries, watchdogs and retained unresolved bytes | Event-level tests; not bound to a live PHY/session |
| `modem::data` | Uncompressed full/short DATA containers, caller-keyed trailers and CRC | Documented 200-byte delivery reconstruction, corruption/wrong-session rejection; changing full-frame fields remain caller-supplied |
| `modem::runtime` / `runtime::device` | Single-owner establishment/ARQ runtime, bounded bytes/events, token-bound presentation/release, capture continuity, expiry and simulated watchdog | Deterministic integration tests at the validated-event boundary; foreground `linkwise-modemd --simulate`; no operational PHY or TCP listeners |
| `api::CommandDecoder` / `host` | Bounded BW500/OFF command codec, command/notification stream transport, raw bidirectional DATA transport and channel-loss callbacks | Fragment/coalescing, resynchronization, binary byte preservation and EOF cleanup over duplex streams; operational modem backend not yet connected |
| `modem::receiver` | Streaming 48 kHz mono DATA reception with absolute sample positions and bounded history | Chunk invariance, history wrap, EOF, overflow, non-finite input and recorded-audio replay |
| `audio::device` | Optional CPAL input, explicit device/channel, f32/i16/u16 conversion, bounded queue | Channel/conversion/overflow tests; built and enumerated input devices on macOS |

Receiver events contain burst candidates and CRC-valid DATA frames. They do not
indicate peer identity, connection establishment, payload delivery, or Winlink
message acceptance. DATA fields retain protocol padding and control bytes;
application-message reassembly is not implemented.

The WAV and device receive commands use a rolling pilot search for BW500
levels 1–3. It checks every 128 samples, normalizes pilot scores against
energy in the occupied band and guard bins, and tries frequency offsets of
0 and ±12 Hz. Because the search spans the expected frame length, a short
drop in energy does not split acquisition. CRC validation gates output and
overlap suppression prevents the same frame from being emitted again as the
search advances. The library opts in through
`Receiver::with_pilot_acquisition()`.

For Level 1 the fast path still starts at 0.65. A weaker peak can
trigger a finer search when its mean in-band pilot fraction
reaches 0.14 and at least 12 of the 24 pilot fractions reach 0.10.
The scanner waits one symbol (42.7 ms) after the last improvement or
flushes the pending peak at end of input. It searches ±8 Hz in 2 Hz
steps around the strongest coarse offset, checks timing within ±256
samples in steps of 16 and refines frequency within ±1.5 Hz in 0.25 Hz
steps. A mean pilot fraction of at least 0.03 across the **full audio
passband** is required before error correction and CRC validation.
These two power normalizations differ. Neither is a calibrated SNR.

If ordinary decoding of a weak Level 1 candidate fails, the receiver
makes at most one [phase-tracked retry](../src/modem/bw500/scan/weak/tracking.rs).
It searches ±3 Hz around the energy estimate in 0.02 Hz steps for the
largest coherent sum of the 24 complex pilot measurements. The sum must
reach half the sum of the individual magnitudes. After removing the
carrier rotation, a Gaussian average of nearby pilots (six-symbol
standard deviation) estimates the local phase and amplitude. The
receiver adds the projection onto this estimate to half the normalized
tone power. If pilots fade or disagree, the projection contributes less.
The same soft decoder and CRC check apply. No extra audio is buffered.
This assumes a common phase at tone boundaries and sufficiently slow
channel changes between pilots. Rapid phase changes can defeat tracking.

The [offline comparison](../../tools/test-bw500-weak.md) measures exact
frames, unexpected outputs and CPU cost against the earlier receiver.

To replay continuous audio with the same search, pipe mono 48 kHz
signed little-endian 16-bit PCM to `linkwise receive-pcm`. For example,
with FFmpeg and a locally recorded WAV, run

```sh
ffmpeg -loglevel error -i recording.wav -ac 1 -ar 48000 -f s16le - | linkwise receive-pcm
```

Look for a nonempty `bw500_data_frames` array. The sample range covers
the DATA field at 48 kHz and excludes the two Level 1 lead symbols.
Acquisition uses no expected payload or transmission time. Compare the
decoded bytes with the sent bytes separately. A CRC match alone cannot
establish the sender or propagation path.

Levels 5 and 6 reserve 36 known phase changes at scattered positions in
each burst. The receiver tries a start every 32 samples and looks for
those changes across the carriers. It uses the measured pulse shapes to
read the symbols at the strongest candidate timings and checks the CRC.
Set `LINKWISE_TONE_PROFILE` to enable this in `decode-wav`, `receive-pcm`
or `receive-audio`. The CLI also accepts the earlier name
`LINKWISE_BW500_TONE_PROFILE`. The library entry point is
`Receiver::with_tone_acquisition(profile_json)`.

For level 7 the receiver looks for a reference symbol that every burst sends
on the same 11 carriers. That gives it a timing estimate. It compares the
repeated samples in the cyclic prefixes to estimate tuning error, corrects
that error and checks the frame CRC before reporting the burst. Native
`decode-wav`, `receive-pcm` and `receive-audio` use this search. Library
callers enable it with `Receiver::with_ofdm_acquisition()`.
In a synthetic check with constant tuning offsets from −20 to +20 Hz, the
receiver recovered the original frame at all seven tested offsets. On the
published 48 kHz monitor recording, the WAV and PCM commands both locate
the frame at sample 14,048, within 24 samples (0.5 ms) of the aligned
reference. These sample ranges estimate timing on a 32-sample search grid.

Level 4 still uses the fixed 1% RMS energy gate and decodes one frame per
burst when its measurement profile is available. The audio history is
bounded to 30 seconds. The WAV report counts overlong energy candidates in
`truncated_energy_candidates` while retaining the independent pilot results.
Sample-clock drift tracking remains open. A capture gap or device failure
ends the stream.


## Planned remote RF observation

The [KiwiSDR modem test plan](kiwisdr-test-plan.md) defines proposed capture,
conversion, frame-scoring, and regression experiments using cooperating remote
receivers. It is a draft plan, not evidence of RF tests or live interoperability.

## Reproduce reference validation

From the repository root:

```sh
python3 tools/test-modem.py
python3 tools/test-modem.py --audio-device
```

The runner downloads five WAV excerpts and their provenance from Saul St John's
[hfmodem repository](https://github.com/sstjohn/hfmodem/tree/952f79245240132f4af209afbad1f4b2ba256613/packages/hfmodem/hfmodem/tests/kestrel/fixtures/bw500-low-levels),
pinned to commit `952f79245240132f4af209afbad1f4b2ba256613`. It verifies each
SHA-256 before use and caches them under the ignored
`reference/vara/fixtures/bw500/` directory. No upstream implementation code or
recordings are redistributed by this change. The upstream provenance names
the stock-peer cable captures, expected bytes, and source hashes.

The runner also invokes `fetch-modem-profile.py` to cache checksum-pinned public
phase and pulse measurements. It extracts numeric literals with Python AST parsing
without executing downloaded source. The upstream data and generated profile are
kept in the ignored `reference/vara/fixtures/level4/` directory with attribution;
no measurement tables are embedded in the Rust source. The measured-data source
identifies its license as AGPL-3.0-only.

The command runs all tests, including the otherwise ignored external-audio
replay and level-4/audio-handshake tests. A missing or changed fixture fails the run. A normal `cargo test`
continues to work offline and explicitly reports the external replay test as
ignored. Cached, verified fixtures require no network access.

The five low-rate WAVs cover levels 1 and 2, including two frames in one burst.
The runner also fetches W9SSJ's 4.4-second BW500 level-7 transmit-monitor
recording. A streaming test starts at the beginning of the entire recording
and finds the burst. An aligned replay also verifies the full 197-byte frame
containing the Winlink close request `FQ\r`, with CRC `4875` and the published
frame SHA-256. For transmission, the test renders that frame using the
recovered lead state. It compares the phase of 44 lead cells after calibrating
each carrier on the reference, then checks all 1,584 data phase changes and
44 repeats. Each difference is below 5°. This checks the waveform at the
transmitter's monitor. Peer reception requires separate evidence. [Recording manifest](https://github.com/sstjohn/hfmodem/blob/f6b6cf4e07eac6f5d33b631b94b048847bac3658/site/recordings/vara-ofdm-k5dat-0930.json)

An independent offline check exchanged full level-7 frames between Linkwise
and Kestrel at revision `f6b6cf4e`. Both receivers recovered the original
bytes. The Rust suite also checks encoder output against Kestrel vectors for
all 16 OFDM coding records in the table below. [Reference modem](https://github.com/sstjohn/hfmodem/tree/f6b6cf4e07eac6f5d33b631b94b048847bac3658)

## Work with a BW500 level-7 frame

One burst carries 194 payload-field bytes, a control byte and a two-byte CRC.
The encoder pads the frame to 1,578 information bits, whitens it and adds
error correction to make 3,168 coded bits. Each of 11 simultaneous carriers
sends 144 pairs of bits through changes of phase, plus four repeated phases.
The four lead symbols, one reference and 148 differential symbols occupy
176,256 samples at 48 kHz, or 3.672 seconds. [Saul St John's physical-layer measurements](https://github.com/sstjohn/hfmodem/blob/f6b6cf4e07eac6f5d33b631b94b048847bac3658/docs/protocols/vara/01-physical-layer.md) · [BW500 frame evidence](https://github.com/sstjohn/hfmodem/blob/f6b6cf4e07eac6f5d33b631b94b048847bac3658/docs/protocols/vara/evidence/TABLE-bw500-const.md)

To reproduce the published full counter-frame example, run the following
from `rust/`. The decimal number is the transmitter's 24-bit generator state
before the first lead symbol. The zero in the decode command is the sample
index of the first cyclic prefix. For a longer WAV, supply the burst's start
index in that file. The returned binary contains all wire bytes, including
control and CRC.

```sh
python3 -c 'from pathlib import Path; Path("counter.bin").write_bytes(bytes(range(35, 229)) + bytes.fromhex("99 94 ca"))'
cargo run --locked --example bw500_ofdm -- encode 9942433 counter.bin counter.wav
cargo run --locked --example bw500_ofdm -- decode 0 counter.wav received.bin
cmp counter.bin received.bin
cargo run --locked -- decode-wav counter.wav
```

## Replay BW500 levels 5 and 6

Level 5 sends 93 wire bytes on two tones at 1,350 and 1,650 Hz. Level 6
sends 135 bytes on three tones at 1,320, 1,500 and 1,680 Hz. Each carrier
sends two coded bits by changing phase every 512 samples. The carriers
use staggered timing and a different pulse shape at each level. The bench
loads measured pulse taps from a local profile. [Tone-family measurements](https://github.com/sstjohn/hfmodem/blob/f6b6cf4e07eac6f5d33b631b94b048847bac3658/docs/protocols/vara/01-physical-layer.md)

Run `python3 tools/test-modem.py` at the repository root to prepare the
recording and profile. The following example runs from `rust/` and reads
the complete 135-byte wire frame from the VA2OPS recording, beginning
at sample 3,048. Its payload is `5 <AWQ>`, its closing field is `0x42`
and its CRC is `0x18af`. The separate `encode` operation takes the 24-bit
lead-generator state for the burst. [Capture provenance](https://github.com/sstjohn/hfmodem/blob/f6b6cf4e07eac6f5d33b631b94b048847bac3658/packages/hfmodem/hfmodem/tests/kestrel/fixtures/va2ops-retries-1108/provenance.json)

```sh
tone=../reference/vara/fixtures/tone
LINKWISE_TONE_PROFILE="$tone/bw500-tone.json" cargo run --locked -- decode-wav "$tone/level6.wav"
cargo run --locked --example bw500_tone -- 6 "$tone/bw500-tone.json" decode 3048 "$tone/level6.wav" received-l6.bin
cargo run --locked --example bw500_tone -- 6 "$tone/bw500-tone.json" encode 7 received-l6.bin generated-l6.wav
```

Starting at the beginning of the 273,600-sample VA2OPS file, `decode-wav`
reports one level-6 frame at sample 3,040. That is eight samples (0.17 ms)
from the independently measured start. The decoded bytes match the
aligned replay.

Both Linkwise and Kestrel decoded the other encoder's complete frame at
levels 5 and 6 on the file bench. The checked-in tests also compare sampled
transmit audio against independent Kestrel vectors at both levels and
replay the level-6 station recording. To prepare just the level-5/6 pulse
profile, run `python3 tools/fetch-modem-profile.py --bw500-tone`.

The uncompressed DATA parser recognizes full and closing frames at levels
5–7. For example, in the level-6 capture it recovers the seven payload
bytes and the sender's advertised receive level of 5. That advertisement
applies to the peer's next delivery. Within a delivery, the receiver can
request a speed change through its acknowledgment.
[Measured rate changes](https://github.com/sstjohn/hfmodem/blob/f6b6cf4e07eac6f5d33b631b94b048847bac3658/docs/protocols/vara/06-speed-gearshift.md)

## Connected BW500 rate-change bench

A high-speed Linkwise caller establishes a level-4 session, obtains the
transmit turn and sends binary DATA to a `linkwise-modemd` subprocess.
The subprocess reads every frame from its loopback audio socket. With
`--rx-through-7 TONE_PROFILE` and a high-speed-capable caller, the virtual
responder requests one level up after each accepted full frame through
level 6 and holds at level 7. The caller reads each reply from audio.
The table shows the 631-byte regression in `tools/test-modem.py`.

| DATA attempt | Level | Payload offset | Bytes accepted | Receiver's reply |
| --- | ---: | ---: | ---: | --- |
| First frame | 4 | 0 | 43 | Up to 5 |
| Second frame | 5 | 43 | 90 | Up to 6 |
| Third frame | 6 | 133 | 132 | Up to 7 |
| Fourth frame | 7 | 265 | 194 | Hold at 7 |
| Damaged closing frame | 7 | 459 | 0 | Negative acknowledgment |
| Retry | 6 | 459 | 132 | Up to 7 |
| Closing frame | 7 | 591 | 40 | Final acknowledgment |

The test replaces most of the fifth transmission with a 1,500 Hz carrier.
The caller retains the 459 acknowledged bytes and retries the suffix one
level lower. The responder's host DATA socket returns the original 631
bytes once, including when the caller repeats the closing frame.

The caller's training sequence starts from its callsign, advances through
each level-4 setup attempt and continues across rate changes and retries.
Narrow levels 1–3 use fixed in-band training tones. The station-specific
lead sequence for those low rates awaits separate measurement.

The original 631-byte fixture supplies the intermediate fields. The
virtual host also derives full-frame control fields from how many bytes
remain, interprets peer-requested steps, and uses the preceding closing
frame to choose the reverse transmit rate. [Session lead measurements](https://github.com/sstjohn/hfmodem/blob/f6b6cf4e07eac6f5d33b631b94b048847bac3658/docs/protocols/vara/evidence/LEAD-GENERATORS.md)

## Route to level 14

| Bandwidth | Index modulation | Differential tone | Differential OFDM | Coherent OFDM |
| --- | --- | --- | --- | --- |
| 500 Hz | 1–3 | 4–6 | 7–11 on 11 carriers | 12–13 |
| 2300 Hz | 1–4 | 5–9 | 10–14 on 49 carriers | Outside the requested range |
| 2750 Hz | 1–4 | 5–10 | 11–14 on 59 carriers | Outside the requested range |

At wide level 14 each carrier conveys three coded bits through an 8-PSK
phase change. The 2300 Hz channel holds 2,156 user bytes per full block,
the 2750 Hz channel 2,164. Narrow level 13 estimates the channel from
known pilots and reads a cross-shaped 32-QAM constellation. Each narrow
block holds 710 user bytes. Two such blocks can share one 7.512-second
burst. The receiver releases a detected pair only after both CRCs pass.
[Measured speed and frame tables](https://github.com/sstjohn/hfmodem/blob/f6b6cf4e07eac6f5d33b631b94b048847bac3658/docs/protocols/vara/06-speed-gearshift.md)

In two-Linkwise tests each station transmitted and received at the top
of all three ranges. Corrupting only the second half of a paired level-13
transmission triggered a retry from the first unacknowledged byte at
level 12. The sender returned to level 13. The test passed with corruption
in each direction, verified 12,288-byte deliveries, disconnected, and
exchanged a fresh probe after reconnect. Independent Kestrel sessions
reached all three ceilings with both caller roles. Offline replays of
recorded stock Windows output also passed at these three maxima. The Windows VARA HF 4.9.3 trial on the bench
advertises a speed-limited setup on the wire. Direct high-speed acceptance
with commercial VARA needs a registered peer. [Reproduce the bench](../../docs/testing/vara-interoperability.md#bidirectional-high-speed-data)

## Receive from an audio device

From `rust/`:

```sh
cargo run --locked --features audio-device -- audio-inputs
LINKWISE_AUDIO_INPUT='Exact device name' LINKWISE_AUDIO_CHANNEL=0 \
  cargo run --locked --features audio-device -- receive-audio 60
```

The duration is 1–3600 seconds. Input must support native 48 kHz with the selected
zero-based channel. An omitted name selects the system default input.
The device receiver uses BW500. Set `LINKWISE_BW500_PROFILE` for level 4
and `LINKWISE_TONE_PROFILE` for levels 5 and 6. Levels 1–3 and 7–13 use
built-in waveform parameters. The CLI
emits JSON lines after each completed burst, containing sample ranges, the
truncation flag, level, control byte and payload hex. It captures input only.
It does not key PTT, play audio, or establish a link. Microphone permission may
be required by the operating system. Linux device builds require ALSA development
headers; the optional feature keeps those dependencies out of the default build.

Offline replay uses the same streaming receive worker. For a wide-channel
recording, pass `--bandwidth 2300` or `--bandwidth 2750` before the WAV
path. The report lists wide frames in `wide_data_frames`.

```sh
cargo run --locked -- decode-wav ../reference/vara/fixtures/bw500/bw500-level1-arm1.wav
```

## File-only handshake stimuli

`render-wav` produces bench files without playing them or keying PTT:

```sh
# request.json contains: {"kind":"request","called":"W1AW"}
cargo run --locked -- render-wav request.json request.wav
```

Supported kinds are `request` / `confirm` with `called`, and `setup` / `ack`
with `caller`. Setup requires `LINKWISE_BW500_PROFILE`. Output is 48 kHz mono
float WAV. The setup waveform has no synthesized random acquisition lead.

## Stage status and remaining integration

| Stage | Status | Remaining gate |
| --- | --- | --- |
| Level-4 waveform | Native single-frame codec and callsign-keyed high-speed caller lead | Stock setup and DATA replay across lead states and multi-frame behavior |
| Audio handshake | Linkwise and stock VARA HF 4.9.1 have established radio-free sessions at BW500, BW2300, and BW2750 | Setup repeatability, device playback, turnaround, and PTT ownership |
| DATA / ARQ | The virtual host supports measured frame layouts, keyed ACK-loss recovery, selected rate changes, turn handoff, and disconnect | Repeat qualification for recovery and integration with the native station runtime |
| Host interface | The radio-free bench exposes paired command and DATA sockets and a separate PCM connection | Managed station admission, device ownership, and operational session integration |
| Qualification | Exact mixed stock DATA transfers and bidirectional P2P mailbox delivery passed in the [interop bench](../../docs/testing/vara-interoperability.md) | Three consecutive passes per required case on one build and native OS, device, and RF qualification |

These stages are not all complete. In particular, parsing host commands or
returning a synthesized waveform must not produce an operational-modem claim.
The published layout notes explicitly leave the full DATA field's sequencing
and some recovery behavior unfixed; the current DATA codec therefore takes that
field as an input instead of inventing a rule.

## TCP bench and native playback

`linkwise-modemd --serve-bench W9SSJ` exercises the paired loopback TCP
listener with an explicitly simulated peer. The optional CPAL output
primitive provides timestamp estimates for a prepared burst on a named
device and channel. See the [runtime guide](modem-runtime.md) for entry
points and hardware qualification limits.

`control::Bw500IntermediateReply` generates and matches the called-keyed
eight-symbol reply family. Independent stock-derived vectors cover
same-level answers from both roles and a caller-issued decrease-one
answer. The NAK and other rate steps follow the published generator and
still need independent vectors. These codecs are available for future
session integration. The published frame notes are linked in the runtime
guide.

## Shared-core implementation plan (proposed)

The first milestone is now implemented at the validated-event boundary:
one serialized session owner, explicitly advanced monotonic time, bounded
byte/event queues, and simulated device execution. Run `cargo run --locked
--bin linkwise-modemd -- --simulate` from `rust/`. See the
[runtime guide](modem-runtime.md) for APIs, evidence, and remaining work.
The foreground simulation uses the clock-driven runner with simulated devices.

The authoritative proposed contracts and exit criteria are in the
[white paper modem chapter](../../docs/whitepaper/modem-software-architecture.tex)
and [software design, section 3.6](../../docs/architecture/software-design.md).
The dependency order is:

1. Session states, typed events, operation/session/transmission tokens,
   idempotent cleanup, finite budgets, and byte-accounting invariants.
2. Simulated capture continuity, playback presentation/cancellation, PTT
   assertion/release and turnaround. Inject faults and stale completions.
3. Complete the first BW500, compression-off link profile: wire-qualified
   handshake, packetization, DATA/reply/query, ARQ, duplicate handling,
   turn/rate behavior, keepalive and disconnect. A codec's supported level
   does not automatically become a supported session mode.
4. Add loopback TCP command/data listeners, exclusive pairing in either
   arrival order, attachment/stall timeouts, notifications and backpressure.
   Qualify each target client's initialization and buffer semantics.
5. Route standalone `CONNECT` and managed client reservations through the
   same station admission, lease and authorization path. Managed `CONNECT`
   consumes the reservation within the existing operation, once.
6. Demonstrate bidirectional reference-peer and named Winlink-client transfers;
   preserve command/audio/byte evidence and recovery results.

Independent reference measurements run alongside these stages wherever wire
behavior is unresolved. Socket tests and synthetic two-runtime transfers do
not establish on-air compatibility. Platform-specific audio/PTT adapters,
permissions and startup packaging follow the common contracts. Real device
and inhibited/conducted PTT qualification remain required before RF use.

The shared runtime must keep `host::ModemPort` (inbound client commands/data)
separate from proposed `ModemSessionPort` (backend lifecycle). Client channel
loss cancels the session and requests PTT release; replacement sockets do not
adopt it. No reconnect or process restart automatically replays unresolved
bytes. In-memory retention alone does not provide crash durability.

## Reference setup attempted on this workstation

The user has no configured reference instance. A temporary, isolated Docker
bench was built on the ARM64 Mac using pinned i386 Debian bookworm, Wine 8,
Xvfb and PulseAudio, mounting the already obtained VARA 4.9.0 files read-only.
The Microsoft VB6 SP6 runtime was downloaded through the archive URL used by
Winetricks 20250102 and verified against SHA-256
`467b5a10c369865f2021d379fc0933cb382146b702bbca4bcb703fc86f4322bb`.

Wine initialized, but COM registration repeatedly failed under qemu-i386 with
`Unhandled illegal instruction at address 7BC57F86`, followed by WineDbg error 5.
The error dialog was visually verified. No functioning VARA control endpoint or
audio-loopback reference resulted. This is a failed environment attempt, not a
modem interoperability failure or a qualification result. A functioning reference
host is still required to close the measurement and qualification gates. The
experimental reference container was stopped after diagnosis.

The published [protocol notes](https://github.com/sstjohn/hfmodem/tree/952f79245240132f4af209afbad1f4b2ba256613/docs/protocols/vara)
are the external specification used to identify these boundaries. Event-level
or synthetic self-tests must not be promoted to interoperability claims.
