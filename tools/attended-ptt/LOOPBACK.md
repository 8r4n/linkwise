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

## Offline regression tests

```sh
LOOPBACK_TEST_BINARY="$bin" python3 -B -m unittest discover \
    -s tools/attended-ptt -p test_loopback.py -v
```

The binary enables a full encode, virtual playback, decode and MCP
stdio test. Without it the five synthetic tests run and the integration
test is skipped. The tests never enable physical mixer sampling.
