# Receive-only Linkwise audio loopback

Use this check to isolate digital sample problems from changes to the
IC-7200 USB playback mixer. The collector has no PTT, CAT, tuner or gain
control. The [MCP reader](../../rust/docs/mcp-usage.md#read-a-loopback-report)
serves a single local report. It cannot run the collector.

## What traverses the loop

1. The native Linkwise encoder generates a fixed BW500 level 1 data
   fixture in memory. The supervisor's `waveform` function scales and
   checks the four modulated inputs. The control input is all zeros.
2. The collector compiles [a separate player](loopback_player.c) from
   [the station playback code](player.c). Its open call uses an isolated
   ALSA configuration containing only the file and null plugins. The
   test never opens the physical codec for playback. There is no
   fallback to a desktop audio server. No kernel module is required.
3. The real write loop submits 256-sample blocks at a configured
   48 kHz, mono signed 16-bit little-endian. The collector checks
   progress records and drain, reads back the returned PCM, compares
   every sample, and verifies the returned frame ID, level and control
   with the Linkwise decoder. Temporary PCM files are removed on normal
   exit. The null plugin does not model real-time USB pacing.
4. An optional passive watch **after** the trials samples the playback
   switch and gain from ALSA. It reads the playback owner from procfs
   and does not use `pactl`. It cannot tell which process wrote a control.

## Run from the repository root

Use a little-endian Linux host with Python 3.8+, Rust 1.88+ and Cargo,
the locked Rust dependencies, a native linker, `/usr/bin/cc` and ALSA
development headers and library. Use a trusted source checkout and
binary. Run as an ordinary user. Keep the output in a private local
directory. The following commands need no radio.

```sh
cargo build --locked --manifest-path rust/Cargo.toml --bin linkwise
bin="${CARGO_TARGET_DIR:-rust/target}/debug/linkwise"
work=$(mktemp -d) || exit 1
python3 -B -E -s tools/attended-ptt/loopback.py \
    --modem "$bin" --out "$work/offline.json"
python3 -m json.tool "$work/offline.json"
```

To include the hardware watch, leave the radio idle in receive with
VOX off. Keep the station out of an attended attempt. The watch needs
one TI USB CODEC `08bb:2901`, procfs, `/usr/bin/amixer` and permission
to read ALSA controls. It checks the Jetson's control IDs 3 and 4,
joined switch and −128 to 0 dB scale. An absent, ambiguous or
incompatible device produces missing readings. No setup, service
restart or mixer write is part of this procedure.

```sh
python3 -B -E -s tools/attended-ptt/loopback.py \
    --modem "$bin" --out "$work/watched.json" --watch-seconds 60
```

Choose a new output file for every run. Zero seconds is the offline
default. A watch may run for 1–300 seconds. The first snapshot appears
after the digital trials. The collector atomically replaces it about
once per second during the watch. A final snapshot sets `complete` to
true. Interruption may leave a partial or absent report. A nonzero
exit indicates a failed operation. Inspect stderr and any available
report. The collector returns 1 for sample, clipping or decode failure
and 2 for missing mixer observations after otherwise successful trials.
A gain change alone is an observation and does not fail the digital test.

## Read the results

Use the [MCP reader](../../rust/docs/mcp-usage.md#read-a-loopback-report)
with either file. The report contains five ordered trials at 0, 5,
10, 20 and 40 percent digital amplitude. Expect 258,048 samples per
trial. `mismatches` includes extra or missing samples. The first
mismatch index is zero-based. `correlation` is the normalized dot
product at zero lag with unmatched tails treated as zeros. Exact
agreement requires the sample counts and mismatches too. Levels use
32768 counts as full scale. `clips` counts samples at or beyond
±32767. For silence, both dBFS values, correlation and decode are null.
For the four nonzero inputs expect correlation 1 and `decoded: true`.

Without the watch, `mixer` is null. With it, `events` retains the
baseline and the most recent 31 transitions. `dropped_events` counts
discarded entries. The last observation is always in `latest`.
Times are milliseconds since the watch began. Both channels at 0 dB
increment `zero_db_polls`, even when muted. Missing readings break
continuity and are never counted as a level change. Sampling intervals
include a 200 ms sleep plus control reads. The gain, switch and owner
are sequential observations. Brief changes can be missed.

A successful loop verifies the digital player path. It cannot measure
the codec DAC, modulator, keyed ALC, RF power or release, or establish
that the channel is clear. The [station observation](../../lab-notes/2026-12-24-audio-loopback.md)
shows why the desktop volume can disagree with the physical control.
Use the direct hardware readback before any separately approved bench
work. Preserve all existing interlocks.

## Replay a saved 5% attempt

Use [drive_replay.py](drive_replay.py) to compare a private journal with
the exact BW500 reference from that attempt. Use the same build, trusted
modem and Linux dependencies as above. No radio, mixer or credentials
are needed. Set `result` to the private `result-<session>` file and
`reference` to the matching original WAV, before gain scaling. Keep
both inputs private. Use the private work directory created above.

```sh
python3 -B -E -s tools/attended-ptt/drive_replay.py \
    --modem "$bin" "$result" "$reference" > "$work/drive.json"
```

The tool requires a recorded 5% `dummy-sweep` or `dummy-alc-one`
attempt with a matching reference hash and an ALSA acceptance event.
It reports each positive ALC code relative to the first accepted frames
and the preceding and following forward reports in the same phase.
Offsets are milliseconds from the ALC observation. Negative values
precede it. A missing neighbor is null. The code never interpolates
between polls. A zero count of ALC polls means no ALC evidence.

The `virtual_only` array compares the entire reference at 5% and 10%
through the isolated file and null path, even when the recorded attempt
ended early. Both returned files should decode to the original ID with
zero mismatches and clips. A nonzero exit signals an invalid input,
failed digital check or execution error. This report is for offline
analysis only. It does not change a session, authorize a gain step,
or predict RF power, analog clipping or ALC.

## Offline regression tests

```sh
LOOPBACK_TEST_BINARY="$bin" python3 -B -m unittest discover \
    -s tools/attended-ptt -p test_loopback.py -v
```

The binary enables a full encode, virtual playback, decode and MCP
stdio test. Without it the five synthetic tests run and the integration
test is skipped. The tests never enable physical mixer sampling.

## Isolate the IC-7200 from desktop audio

Use this procedure on the station's Jetson with systemd, udev and
PulseAudio's [udev discovery module](https://wiki.freedesktop.org/Software/PulseAudio/Documentation/User/Modules/).
The local exclusion keeps direct ALSA control, capture and playback
available to Linkwise. It applies to PulseAudio discovery across users.
It cannot block direct ALSA clients or a manually loaded audio module.
It does not set gain. A hardware reset can still change mixer state.

### Install a port-specific rule

Keep the radio in receive with VOX off, audio clients idle and the
operator panel closed. The utility needs Python 3.8+, `udevadm`,
`systemctl --user`, `pactl`, `amixer` and the [collector prerequisites](#run-from-the-repository-root)
for mixer reads. No compilation is needed for this check. Run the
following in Bash from the checkout root as the station user. Use
administrator access only for installing the rule and notifying udev.

The [helper](pulse_isolation.py) uses the station device check to locate
the IC-7200 serial adapter and PCM2901 on the same USB hub. It emits a
rule matching the local sound card's port path and USB vendor and
product. Review that path against the actual wiring. The codec lacks a
unique audio serial number. An identical codec on that port would also
match. If the radio moves, remove the old rule and repeat discovery.

```sh
set -e
helper=tools/attended-ptt/pulse_isolation.py
work=$(mktemp -d)
rule=/etc/udev/rules.d/99-linkwise-ic7200.rules
python3 -B -E -s "$helper" rule > "$work/radio.rules"
cat "$work/radio.rules"
card=$(basename "$(readlink -f /proc/asound/CODEC)")
test "$(cat "/proc/asound/$card/usbid")" = 08bb:2901
test "$(systemctl --user is-active pulseaudio.service)" = inactive
test ! -e "$rule" && test ! -L "$rule" || exit 1
sudo install -o root -g root -m 0644 "$work/radio.rules" "$rule"
sudo udevadm control --reload-rules
sudo udevadm trigger --settle --action=change --subsystem-match=sound --sysname-match="$card"
udevadm info -q property -p "/sys/class/sound/$card" | grep -x PULSE_IGNORE=1
amixer -c CODEC sget PCM
```

### Verify two independent starts

Wait for normal idle exit. The user socket must be listening and the
service inactive. Confirm both channels unmuted at −20 dB and the
codec idle. **Verification wakes PulseAudio.** Run only in receive.
Do not run it alongside the phone supervisor. Use the same shell.

```sh
python3 -B -E -s "$helper" verify > "$work/first.json"
python3 -B -E -s "$helper" verify > "$work/second.json"
cat "$work/first.json" "$work/second.json"
```

Each invocation checks the tag and pairing, observes five seconds of
idle baseline, queries PulseAudio sinks, cards and sources, and watches
through idle exit. Expect `passed: true`, distinct `desktop.activation`
values and a desktop ALSA output. The check rejects a visible radio,
an open endpoint, a missing observation or any gain or mute departure.
Its 25-second observation after the trigger assumes the Jetson's
20-second service timeout. A different timeout or another desktop
client may prevent a pass. Sampling can miss brief changes. The helper
never restores a setting, stops a service, opens CAT or operates PTT.
After failure leave the radio in receive and check the hardware directly.

For synthetic tests without cold starts, run
`python3 -B -m unittest discover -s tools/attended-ptt -p test_pulse_isolation.py -v`.

### Roll back

With the same device and port still connected, leave the station in
receive, close audio clients and wait for PulseAudio to exit. Compare
the installed file with the saved rule before removing it. Keep the
saved copy for reinstallation. Use the same shell variables as above.

```sh
test "$(systemctl --user is-active pulseaudio.service)" = inactive
cmp "$work/radio.rules" "$rule"
sudo rm -- "$rule"
sudo udevadm control --reload-rules
sudo udevadm trigger --settle --action=change --subsystem-match=sound --sysname-match="$card"
udevadm info -q property -p "/sys/class/sound/$card"
```

Confirm that `PULSE_IGNORE=1` has cleared before relying on desktop
discovery. If still present, check for other rules and verify again
after a planned reconnect with the station safely shut down. A later
PulseAudio start may return the hardware to 0 dB. Recheck both channels
directly before resuming any station work.
