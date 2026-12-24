# Attended IC-7200 backend

**Engineering build for one locally supervised attempt. Physical operation
is unqualified.** No live station profile, calibration, permit or boot
service ships here. The default build excludes the attended transport.
The simulator and Hamlib paths still deny physical assertion. The UPS
can restore power without operator input and is outside this release path.

Start with the [MCP operation guide](../../rust/docs/mcp-usage.md#choose-an-attended-operation)
to select a profile and [interpret meter results](../../rust/docs/mcp-usage.md#interpret-a-silent-result).
The [phone interface](PHONE.md) supports bench commissioning and is
required for the unscored antenna check, gain sweep and silent ALC
diagnostics. The console supports commissioning and the field stage.

See [signed BW500 fragments](FRAGMENTS.md) for offline planning, recovery
and the one-slot extension to attended reception checks.

## What the operator controls

A person at the station owns the antenna or load selection, independent
manual power stop, meter and analyzer, authorization, band privileges,
channel clearance, match, power and station identification. The BW500
frame ID carries no station identification. Keep the operator at the
controls for the entire session. Never change loads under RF.

If the radio stays keyed, the display and analyzer disagree, or control
is lost, use the independent local stop immediately. Treat the station
as potentially transmitting until independently checked. Enter at the
supervisor terminal requests software stop. Host, kernel, serial bus or
supervisor loss can defeat software release. A host reboot and automatic
UPS return cannot verify RF cessation.

This experiment implements [issue 189](https://github.com/8r4n/linkwise/issues/189).
It has a local arm before each attempt and differs from the autonomous
[station safety design](../../docs/architecture/safety-security-reliability.md).
Do not use it for autonomous operation or a scored path measurement.
[Independent guard work](https://github.com/8r4n/linkwise/pull/188) is separate.

## Build and test without hardware

Use Linux, Rust 1.88 or later with Cargo, Python 3.8+ on a little-endian
host, a C compiler and ALSA development headers and library. The Rust
workspace must have its locked dependencies available. From the checkout
root run the following with the default Cargo target directory.

```sh
cargo build --locked --manifest-path rust/Cargo.toml --features attended-ptt --bin linkwise
cargo test --locked --manifest-path rust/Cargo.toml --features attended-ptt --lib radio::
cargo test --locked --manifest-path rust/Cargo.toml --features attended-ptt --test olm_station
cc -std=gnu11 -O2 -Wall -Wextra -Werror tools/attended-ptt/player.c -lasound -o /tmp/linkwise-attended-player
ATTENDED_TEST_BINARY="$PWD/rust/target/debug/linkwise" \
  python3 -B -m unittest discover -s tools/attended-ptt -v
```

If using `CARGO_TARGET_DIR`, point the test variable at that build's
absolute debug binary path. The tests use temporary Unix sockets, an
in-memory transceiver, a pseudoterminal and a player linked exclusively
against [virtual PCM functions](virtual_pcm.c). The player test generates
a fresh in-memory waveform with a fixture ID, scales and decodes it,
then exercises the playback protocol in real time. Without the binary
the Rust integration tests are skipped. Fault cases deliberately print
the local power-stop warning. No test opens a physical audio or CAT device.
Never deploy the virtual player.

The player submits 256 mono samples at a time. Positive short writes
advance the sample pointer by the accepted count. On EAGAIN it waits
up to 40 ms for space at most three times per block. Zero progress,
an underrun or a failed wait ends playback. The supervisor still
checks progress every 250 ms or less and retains the original hard
deadline. The virtual device exercises a partial eighth write followed
by EAGAIN and verifies the exact unsent suffix before proceeding.

### Player and journal compatibility

Deploy `telemetry.py`, the supervisor, the MCP binary and the ALSA
player from one revision. Older byte-progress players are incompatible.
After readiness, each successful write reports two native-endian unsigned
64-bit values over the private pipe, a monotonic timestamp in nanoseconds
and the cumulative accepted frame count. A final count of zero indicates
successful drain and close. The player exits on the first underrun.
An interrupted submission may leave only a lower bound on frames.

The supervisor saves `telemetry.tx`, `telemetry.rx` and `telemetry.audio`
alongside the original events after requesting release and checking RX.
See the [MCP field guide](../../rust/docs/mcp-usage.md#reading-radio-and-audio-snapshots).
To replay a private result offline, pass the session ID, matching profile,
event list and snapshot clocks in nanoseconds to `telemetry.snapshot`.
Supply both clocks from the same observation. With no matching UTC
anchor use only relative intervals. Keep identifiers and journals private.
The tests in `test_telemetry.py` use synthetic clocks and require no radio.

## Check digital audio before a bench trial

Run the [receive-only loopback](LOOPBACK.md) in a separate process to
check the actual playback loop against a virtual ALSA target. A passive
mixer watch can track gain, mute and playback ownership. On this Jetson
a status query could wake PulseAudio and reset both hardware gains.
The [port-specific exclusion and two-start verification](LOOPBACK.md#isolate-the-ic-7200-from-desktop-audio)
keep the radio available to direct ALSA. Check with `amixer -c CODEC sget PCM` while idle.
The loopback MCP reader cannot request a permit or arm an attempt.

## Audit saved audio without opening the radio

Run [drive_audit.py](drive_audit.py) from the checkout root on a
little-endian Linux host with Python 3.8+ and a trusted Linkwise binary
supporting BW500 decode. Use the original private profile and its matching
5.376 s, mono, 48 kHz PCM16 WAV. The example assumes a recorded hardware
gain of −10 dB on **both** unmuted playback channels. Substitute the
actual gain if known. The default modem is the installed attended modem.
No running supervisor, active permit, hardware or elevated privileges
are needed.

```sh
python3 -B tools/attended-ptt/drive_audit.py profile.json reference.wav \
  --mixer-db -10 --modem "$PWD/rust/target/debug/linkwise"
```

The tool runs the same hash, sample scaling and decode checks as the
player preparation step. JSON reports the source peak, scaled peak and
RMS relative to 32768 counts, and estimated level after mixer attenuation.
For a source peak of 16384 and a multiplier of 50 thousandths, the
scaled peak is 819 counts (−32.043 dBFS). A −10 dB mixer setting gives
an estimated −42.043 dBFS. This calculation excludes radio gain, mute,
DAC behavior and RF conversion. It cannot establish watts, RF release
or permission to transmit.

Optionally pass `--submitted playback.pcm` with an already isolated
stream of ordered mono signed 16-bit little-endian USB OUT payloads at
48 kHz. Exclude transfer headers, descriptors and other endpoints. Keep
captures private. The tool aligns the first nonzero sample, compares the
prefix exactly, and reports missing tail samples separately from leading
and trailing silence. A short matching prefix still produces a report.
Check the matching count against 258048. Corruption, extra audio, silent
input or invalid decode cause a nonzero exit. Submission alone cannot
confirm transfer completion or analog output.

Check the **hardware** control with `amixer -c CODEC sget PCM` after
the desktop audio service has relinquished the device. The direct ALSA
player bypasses desktop software volume. A subsequent desktop service
restart can change the hardware control. Preserve the readback alongside
the run record and treat inconsistent levels as unknown.

## Read-only station inspection

With the transceiver already in receive and other serial owners stopped,
run `python3 -B tools/attended-ptt/ic7200.py` as the station account.
Requires dialout access, a single matching IC-7200 serial device, CI-V
address 76 hex at 19,200 baud, and the paired USB codec on the same hub.
The first JSON line contains a private device fingerprint and ALSA card.
The second contains raw hexadecimal replies or errors. This operation
opens the port exclusively, clears DTR/RTS and sends queries only. It
cannot prove a TX-to-RX transition.

The [IC-7200 command table](https://icomuk.co.uk/files/icom/PDF/productManual/IC-7200%20instruction%20manual.pdf#page=94)
describes the controls. Commissioning requires 7.098500 MHz USB, filter 2,
DATA off, dial lock on, USB modulation for both DATA settings, compressor,
VOX and automatic tuning off, tuner idle, exact approved USB gain and
power codes. Verify active VFO, split off and RIT off at the panel.
The tested unit explicitly rejects split query 0F. Only that specific
negative reply permits the panel check to supply split state. An active
split indication, timeout, malformed reply or other mismatch blocks keying.
No frequency, mode, tuner, power or modulation setting is changed here.

## Local installation boundary

Use a protected station account with exclusive device access and no
untrusted shell or concurrent audio clients. Keep other processes,
including the receiving browser, off the CODEC playback device. The
supervisor owns CI-V and its child reserves the hardware PCM directly.
A local process with the same privileges could manipulate evidence or
devices outside this design. MCP is not an operating-system sandbox.

For a reviewed installation the following are the fixed paths.

| Path | Role |
| --- | --- |
| `/usr/local/libexec/linkwise-attended-modem` | Reviewed Rust binary with the attended feature, also used for offline decode |
| `/usr/local/libexec/linkwise-attended-player` | Production ALSA build of player.c |
| `/etc/linkwise/attended.json` | Selected short-lived profile |
| `/etc/linkwise/attended.wav` | Exact private mono PCM16 reference |
| `/var/lib/linkwise/attended` | Persistent private directory, station account only, mode 0700 |

Keep the Python tools together in a trusted installation. The binaries,
profile, WAV and their ancestors must be root-owned without group or
other write access or symlinks. The supervisor accepts one local socket
client from the same UID running the installed modem executable.
Protect the state directory across reboots. Do not delete lockouts.
Only the station authority supplies reviewed measurements and approvals.

## Profile and acceptance

These fields apply to the three qualification stages below. Use the
separate profiles for the [unscored reception check](PHONE.md#separate-unscored-antenna-check),
[gain sweep](PHONE.md#dummy-load-audio-sweep) or [silent ALC diagnostics](PHONE.md#silent-dummy-load-alc-diagnostic).
The ALC diagnostics use a zero-only reference with playback disabled.
None of these unscored operations can qualify a stage.
The [40% RF and 80% audio comparison](PHONE.md#nominal-40-rf-with-80-audio)
and the 60% audio checks at [7.098000 MHz](PHONE.md#reduced-drive-at-7098000-mhz)
and [14.115000 MHz](PHONE.md#reduced-drive-at-14115000-mhz)
require an attended reception check authorized by control setting alone.
Only these comparisons replace `max_watts` with `power_basis` set to
`setting-only`. The qualification limits below remain in effect.

[station.py](station.py) checks exactly these JSON fields. There are no
operational defaults. Numeric fields are integers. Strings are nonempty
identifiers using letters, digits and `._/+:-`. Keep all evidence private.

| Fields | Meaning |
| --- | --- |
| `approval`, `calibration`, `power_calibration`, `analyzer_floor` | Unique local approval ID, meter and CAT mapping references, analyzer threshold with units or record ID |
| `device_sha256`, `frame_id`, `sha256` | Private inspected device digest, H followed by eight uppercase hex digits, lowercase SHA-256 of WAV |
| `purpose`, `rehearsal` | Stage and previous approved session as below |
| `from_s`, `until_s` | UTC epoch seconds defining one 10–60 second window |
| `max_watts`, `swr_hundredths` | At most 25 W and 300 (3.00 to 1). Use lower equipment and operator limits where applicable |
| `load_watts`, `meter_watts` | Verified ratings sufficient at the chosen duty cycle |
| `power_code`, `usb_gain` | Calibrated required radio codes, decimal 1–255, compared as packed BCD. Power code 0 selects minimum on the bench only |
| `max_forward_code`, `max_swr_code` | Calibrated stop thresholds, decimal 1–254. A value above either trips release |
| `gain_permille` | Verified linear sample multiplier in thousandths, 1–1000 |
| `lead_ms`, `release_ms` | Measured lead and agreed command-to-RX readback limit, accepted ranges 10–300 and 100–800 ms |

The watt and SWR limits constrain the profile and the operator's review.
The live software compares raw meter codes. It cannot convert them to
physical units or check the correctness of the calibration. Polling can
miss peaks. Require a live wattmeter, reflected power observation and
independent manual stop. Never infer watts from a percentage setting.

The WAV must be a single level-1 BW500 DATA frame with control 153 and
the nine ASCII ID bytes, 258,048 mono samples at 48 kHz. The
[attended 40 m text option](PHONE.md#optional-text-on-the-40-m-comparison)
uses nine padded payload bytes and a separate one-use ID. Verify the
source hash and exact scaled decode before opening the player. Use a
new file, frame ID and approval for each attempt. Even the silent trial
checks the reference and holds the audio device exclusively.

1. For `dummy-silent`, set `rehearsal` to `none`. On a properly rated
   conducted setup with the amplifier bypassed, independently check
   silence while keyed and the subsequent transition to receive. During
   this stage any nonzero forward meter code requests immediate release.
2. For `dummy-frame`, cite the accepted silent session's 32-hex ID.
   Record forward and reflected power, analyzer response, actual timing,
   PTT and return to quiet. Follow the [bench worksheet](../ic7200-qualification/bench.md).
3. For `field-frame`, cite the accepted conducted frame session. The
   supervisor requires matching device, limits, calibration and audio
   settings across stages. Obtain fresh field clearance separately.
   Confirm match, safe antenna area, station ID plan and live receiver
   recording. A missed slot expires. No automatic retry or rescheduling.

## Operation and recovery

These terminal instructions apply to console operation. The
[phone workflow](PHONE.md#choose-a-phone-action) starts its own
MCP client. Never connect a second client to the supervisor.

`supervisor.py serve` on a local terminal checks the profile and radio,
displays the selected profile and requires a typed arm phrase with
the exact purpose and frame ID. The window must already be open with
more than eight seconds left. The supervisor creates `operator.sock`.
Start `client.py` from another local terminal with `--one-burst FRAME_ID`,
`--purpose PURPOSE` and `--sha256 WAV_DIGEST` matching the approval.
**This can transmit RF.** The client launches the installed MCP binary.
There is no unattended loop, direct CAT command argument or power cycle.

The [MCP contract](../../rust/docs/mcp-usage.md#attended-ic-7200) separates
initial assertion from final release. Before issuing the five-second
one-use permit, the supervisor persists a lockout and spent IDs. It
checks the radio again before keying. The provisional software budgets
are 300 ms for silent PTT and 6.2 s for a frame, including a 100 ms
allowance for a pending CI-V transaction before initiating release.
These values need bench validation. Neither scheduling nor I/O latency
is guaranteed. Heartbeats cannot extend the deadline. Loss of MCP,
missing heartbeat, configuration drift, meter trip or audio failure
requests immediate abort. Only a successful release command and three
fresh RX replies inside the approved interval establish CI-V release.

After each attempt inspect the panel, wattmeter, analyzer and playback
state locally. If uncertain, remove power using the independent stop.
Review the lockout and result files. `supervisor.py recover` is a local
release-only action. It requests RX again, checks three replies, asks for
a local review, checks RX once more and records the review before clearing
the latch. Only a clean, operator-accepted result can support the next
stage. A separate completion record after the connection closes prevents
an interrupted session or a later failed release from qualifying. Enter
measured readings when prompted. An incomplete record may require
manual incident review. No automatic rearm occurs.

Results include monotonic event timestamps, raw readings, release state,
audio completion and faults. The machine verdict `rf_verified` remains
false. Operator observations cannot establish a timed RF trace. Keep
[#49](https://github.com/8r4n/linkwise/issues/49), [#59](https://github.com/8r4n/linkwise/issues/59)
and the separate [receiver timing issue](https://github.com/8r4n/linkwise/issues/180)
open for those measurements.

## Compare saved ALC and forward readings

Use [lead_in_audit.py](lead_in_audit.py) on private supervisor
`result-*` JSON files. Python 3.8 or newer with the standard library
is sufficient. Run from the repository root on an account with access
to the saved records. This offline command opens no radio or socket.

```sh
python3 -B tools/attended-ptt/lead_in_audit.py /path/to/first/result-* /path/to/repeat/result-*
```

Each line contains one JSON object in input order. Times in milliseconds
start at the first confirmed TX reply except `release_to_rx_check_ms`,
which starts at the logged release request, and `supervisor_release_ms`,
the supervisor's elapsed reading for the release limit. The two durations
can differ slightly because logging and timer reads occur separately. Inspect `samples` for the original
four-digit meter codes. A zero in `counts` means no observation of that
meter. An absent playback request, first ALSA acceptance or completed RX
check gives a null time. Older journals can lack ALSA observations.

A reply before the host playback request has phase `lead_in`. Later
replies stay in `play_requested` until the first recorded ALSA acceptance.
Neither boundary establishes actual modulation or the instant the radio
sampled its meter. No reading establishes calibrated watts or RF release.
Use one attempt per input. Files without TX and release boundaries,
malformed BCD and inconsistent timing stop the command with an error.

### Compare digital silence with playback

Use the same offline requirements as above. Supply one reviewed
`dummy-pair-zero` result first, then one or more distinct reviewed 5%
`dummy-pair-five`, `dummy-sweep` or `dummy-alc-one` results. Retain
each original `result-<session>` filename and its adjacent private
`review-<session>` file. Set the shell variables to those result paths.

```sh
python3 -B tools/attended-ptt/lead_in_audit.py --compare-playback \
    "$zero_result" "$five_result" "$other_five_result"
```

The utility checks the device, radio configuration, recorded profiles,
mixer observations, PCM peaks and operator release reviews. It accepts
reviewed endpoint stops for analysis only. It rejects mismatches,
missing ALSA acceptance and unordered playback polls. All times in
the JSON are milliseconds relative to each run's first observed ALSA
acceptance. `common_ms` ends at the earliest relative release request.
Each run's `samples` contains only actual polls in that common interval.
The separately reported `first_positive_alc_ms` uses all available
playback polls and can fall beyond the shared interval. Null means no
positive reading observed. The utility never fills in missing polls.

Compare the stop policies as well as the displayed results. The
ordinary sweep stops at the first positive ALC. The single-count and
[matched observations](PHONE.md#matched-playback-comparison) permit
one 0001 under specific conditions. Earlier records may have a
different hard forward limit. Matching recorded settings cannot verify
physical load wiring, RF output or uninterrupted hardware state.
This analysis does not authorize another hold or mark a control clean.

### Replay the ALC stop offline

Pass only saved `dummy-sweep` results to this optional comparison. It
uses the same inputs and prerequisites as the audit above.

```sh
python3 -B tools/attended-ptt/lead_in_audit.py --alc-replay /private/path/result-SWEEP
```

The extra `alc_replay` object reports the first recorded ALC sample
that would stop each rule. Before the first ALSA acceptance all three
rules stop on any nonzero code. During playback they differ as follows.

| Field | Stop condition during recorded playback |
| --- | --- |
| `current_stop` | Any positive code |
| `playback_above_one_stop` | Any code above 1 |
| `playback_one_exception_stop` | Any code above 1 or a second positive sample, even after intervening zeros |

`first_nonzero_after_accept_ms` is the interval from first acceptance
to the current stop if it occurred during playback. `next_observed_alc`
is the next recorded ALC reply after that stop, if present. Times on
the sample objects remain relative to confirmed TX. Missing or unordered
ALC polls invalidate the comparison. Null means no matching observation
in the available record. In particular, if a trip ended collection,
the replay cannot recover the remaining waveform or predict completion.
This compares only ALC. It never adjusts station settings, grants a
permit, evaluates RF safety or approves a higher step. See the
[one-count investigation](../../lab-notes/2026-12-24-audio-loopback.md#assessment-of-raw-alc-0001).

### Replay the forward stop offline

Use a private `reception-check` result from the attended supervisor.
Run from the checkout root with Python 3.8+ on Linux. The offline
conversion imports [telemetry.py](telemetry.py) and the Linux transport
definitions. It opens no device or network connection and needs no
Hamlib installation.

```sh
python3 -B tools/attended-ptt/lead_in_audit.py --forward-replay /private/path/result-SESSION
```

Each JSON line includes `forward_replay`. Its `samples` contain raw
CI-V 15 11 codes and nominal Hamlib 4.7.2 watts. Codes 0 and 1 have
no resolved estimate. The maximum interval between forward replies
is null with one sample. Missing or unordered forward polls are rejected.
`first_above` gives the first observed sample strictly above each
ceiling, 83 and 95, including the lead-in. A null entry means the
recorded polls never exceeded that ceiling. A trip truncates the record.
The tool cannot predict the rest of playback, measure peak RF, authorize
an attempt or modify settings. Only the [80%](PHONE.md#nominal-40-rf-with-80-audio) and
60% ([40 m](PHONE.md#reduced-drive-at-7098000-mhz) or
[20 m](PHONE.md#reduced-drive-at-14115000-mhz)) setting-only comparisons
permit the 95 option among reception checks.

## Recheck archived UCSD audio

[receiver_replay.py](receiver_replay.py) is a supplemental offline check
for visits on 7.096500, 14.105000 or 14.113500 MHz USB. Use controls from the same
center frequency as the candidate. The check rejects mixed bands.
It compares a known local Linkwise reference against independent UCSD
audio and compares the best candidate with equally searched control
windows. It never starts an SDR, plays audio, requests PTT, changes
a station profile or qualifies a session.

Use Python 3.8 or newer with NumPy and SciPy. The station check used
NumPy 1.17.4 and SciPy 1.3.3. Work in a trusted, private directory.
Keep the original recordings, profiles and IDs private. The directory
supplied as `run` must contain these files.

| Relative path | Contents |
| --- | --- |
| `profile.json` | Original `dial_hz` (7096500, 14105000 or 14113500) and reference `sha256` |
| `reference/reference.wav` | Unscaled 258,048-sample 48 kHz mono PCM16 source |
| `window.json` | Integer `estimated_offset_ms` from capture start to expected playback |
| `ucsd/request.json` | Recorded `center_hz` equal to dial plus 1500 (7098000, 14106500 or 14115000) |
| `ucsd/result.json` | Original `audio_sha256` |
| `ucsd/target.wav` | Original 12 kHz mono PCM16 capture |

Supply separate control directories containing the last three files
directly. Verify the controls were recorded with the same receiver
settings and no station transmission. Verify metadata, clock alignment,
sample continuity and absence of clipping separately. The program checks
hashes, center, dial, audio format, available interval and duplicate
recordings. It cannot verify provenance, receiver settings or silence.

```sh
python3 -B tools/attended-ptt/receiver_replay.py \
    "$run" "$control_one/ucsd" "$control_two/ucsd"
python3 -B -m unittest discover -s tools/attended-ptt -p test_receiver_replay.py -v
```

The search translates the 1500 Hz center to complex baseband and
resamples to 1 kHz. Each 9.376 s window covers a 5.376 s reference
with 2 s of start uncertainty on each side. The score is the largest
magnitude of the complex inner product divided by both vector norms
over all full overlaps. Search spacing is 1 ms and 0.1 Hz over
±20 Hz. Positive lag means later than expected and positive offset
means a higher received audio frequency. Lag and frequency of a noise
peak have no physical interpretation.

Each control contributes whole, nonoverlapping windows. The JSON
reports the candidate, control median, maximum and number of control
maxima meeting or exceeding the candidate. These descriptive ranks
are not a statistical detection threshold. A separate in-memory copy
of the first control receives the exact reference at one tenth of the
local baseband RMS, +137 ms and +3.2 Hz. Exit zero means this synthetic
check recovered both offsets within one search step and exceeded all
control peaks. It says nothing by itself about physical reception.
Invalid inputs or a failed check produce a nonzero exit. The comparison
assumes a constant frequency offset and coherent waveform. Fading,
drift, multipath and sample-rate error can hide a real signal. Never
substitute a correlation peak for a verified frame ID or RF release.
