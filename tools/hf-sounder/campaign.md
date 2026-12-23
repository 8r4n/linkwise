# Autonomous HF Sounder · operator guide

Run from the repository root on Linux or another POSIX host with file locking.
The [passive meter worker](README.md) needs only Python 3.8 or later. The
campaign tools also need NumPy and SciPy. The tested ARM64 environment used
Python 3.8.10, NumPy 1.17.4 and SciPy 1.3.3. Use a trusted local filesystem
and binary. Keep this material private. It can contain raw samples, modem
payloads, receiver details and timing logs.

For packet continuity checks, the recorder bench and independent timing
measurements, see [receiver qualification](qualification.md).

## Try it without radio hardware

Use a Linkwise executable supporting `encode-frame` and `decode-wav`. You can
build one with the repository Rust toolchain and Cargo. Set `DECODER` to the
absolute path of an existing executable to skip the build.

```sh
cargo build --locked --release --manifest-path rust/Cargo.toml --bin linkwise
export DECODER="$PWD/rust/target/release/linkwise"
```

For a fresh Python environment with compatible wheels, install NumPy and
SciPy in a virtual environment. The example uses the activated interpreter.

```sh
python3 -m venv /tmp/linkwise-sounder-env
. /tmp/linkwise-sounder-env/bin/activate
python3 -m pip install numpy scipy
umask 077
tools=tools/hf-sounder
work=$(mktemp -d)
python3 "$tools/demo.py" "$DECODER" "$work/demo"
cat "$work/demo/report.md"
LINKWISE_TEST_BINARY="$DECODER" python3 -m unittest discover -s "$tools" -v
python3 "$tools/validate.py" "$DECODER" > "$work/validation.json"
```

The demo creates a new directory, generates one verified level-1 burst and
scores five synthetic receiver windows. Expect exact delivery, detection
only, a valid miss, a gap exclusion and a missing observation, in that
order. It exits nonzero on a mismatch. Tests skip the full modem case if
`LINKWISE_TEST_BINARY` is unset. The validation utility runs 1,000 negative
and 200 positive digital baseband trials. Use `--seed INTEGER` for another
noise and offset sequence. Exit zero requires at most ten false alarms,
at least 190 detections, at least 190 usable estimates and median absolute
SNR error of at most 1 dB. Timing is randomized at 1 ms resolution. This
is a level-1 synthetic check without skywave fading or real receiver noise.

## Rank observation opportunities

After [creating the passive JSON](README.md), run the following after each
new export, for example with a local timer one minute after the six-minute
visit deadline. Point `PASSIVE` at that JSON. Use one private destination
per campaign and receiver. A service can run the passive snapshot and this
command sequentially after a restart. No process needs to replay a missed
visit.

```sh
python3 "$tools/priority.py" "$PASSIVE" "$work/priority"
cat "$work/priority/priority.json"
```

The worker produces `hourly.csv` including pending, missing and excluded
slots and `priority.json` with both candidates, timestamps, evidence counts
and the selected **receive** band. No eligible data or a closed campaign
yields a null selection. The selection never starts a radio or changes a
predeclared comparison. Both survey bands continue to run.

Optional `--fof2 regional.csv` accepts trusted measurements with header
`utc,fof2_mhz,confidence,source,location`. Choose a regional source in advance.
Use UTC whole seconds ending in Z and confidence from 0 to 1. Join the latest
nonfuture reading within 30 minutes with confidence at least 0.8. Optional
`--field PATH/report.json --receiver R01` supplies delivery history from the
same field path. Synthetic and conducted campaigns are ineligible.

The heuristic starts with the negative median of usable visit medians from
the last 90 minutes. It adds up to ten points in either direction from
six hours of exact delivery using `20 × ((exact + 1)/(valid + 2) − 0.5)`.
It subtracts 12 points above a fresh regional critical frequency and keeps
the previous eligible band within three points of the leader. These weights
are engineering defaults. They do not estimate propagation probability.
Compare priorities against held-out field days before using them for policy.

## Prepare references and a fixed campaign

Use a separate private directory for each evidence class. Suggested files
can be inspected in the generated demo. A nine-character uppercase ASCII
letter/digit token identifies one burst at all receivers. Omit `--token` to
allocate one randomly. A reserved directory prevents reuse, including after
an interrupted preparation. The worker never overwrites it.

```sh
root="$work/campaign"
python3 "$tools/sounder.py" "$root" --binary "$DECODER" prepare --level 1 --token HTEST0001
```

Levels 1–3 encode the ID followed by zero padding to 9, 22 or 34 bytes,
with control byte 153. Supply `--source PATH.wav` in place of `--level` to
import a trusted single-frame source recording of independently authorized
traffic. It must be mono 48 kHz PCM16 or float32, 2 to under 20 seconds,
with no full-scale samples. The token identifies imported evidence and
does not change those bytes. Preserve its independent origin. The decoder's
local verification and the audio and binary digests are stored in
`references/TOKEN/oracle.json` alongside `reference.wav`.

Create `plan.json` in the root. Use `synthetic`, `conducted` or `field`.
The following is a historical example. Each slot specifies expected burst
onset, occupied center frequency and independent receivers. Use one to 432
ordered slots spanning less than 72 hours, up to ten R-numbered receivers
per burst. Supply one distinct reference per slot.

```json
{
  "kind": "synthetic",
  "slots": [
    {"token":"HTEST0001","utc":"2026-01-01T20:00:00Z",
     "band":"40m","center_hz":7100000,"receivers":["R01"]}
  ]
}
```

### Evidence producers

Place a `proof.json` in `visits/TOKEN/`. The demonstration writes a working
synthetic example. Bind the exact source digest and actual times to the
planned burst. Use UTC ending in Z with optional fractional seconds.
Measured onset must be within two seconds of the scheduled time and
duration within 50 ms of the source. The table identifies required evidence and optional metadata.

| Evidence | Fields |
| --- | --- |
| All proof files | `kind`, `token`, `confirmed` true, `center_hz`, `reference_sha256`, `start_utc`, `end_utc` |
| Conducted and field proof | `release_verified`, `armed_monitor`, `continuous`, `monitor_sha256`. All three flags must be true. Supply the independent 48 kHz `monitor.wav` in the same folder. Its decode must contain the expected frame. |
| Optional transmitter metadata | Omit `forward_w` and `reflected_w` or use JSON null for unmeasured values. Use numeric watts only for actual readings. The optional `power_setting` label (for example, “raw 0000”) groups observations separately from measured watts. |
| Each receiver | `visits/TOKEN/R01/audio.wav` and `capture.json` with `kind`, `token`, `receiver`, `sha256`, `start_utc`, `mode` USB, `dial_hz`, `low_hz`, `high_hz`, `continuous`, `overload`, `fixed_gain`, `uncertainty_ms` |

Only publish complete sidecars by atomic rename after the referenced files
are final. Require a verified sample timeline, continuous capture, fixed
gain, no overload and total timing uncertainty at most 250 ms. The USB
dial plus 1,500 Hz must match the center. The passband must cover at least
1,240–1,760 Hz. Use uncompressed 12, 24 or 48 kHz mono PCM16 or float32
WAV up to 121 seconds, including recorder block rounding. Include 30 seconds before and after the reference.
The worker trusts local evidence producers for physical identity, time,
continuity and release. A file digest alone cannot establish those facts.

### Optional receiver acquisition

For **UCSD** select the [WWVB profile](wwvb.md) for Julian soundings.
The [WWV profile](qualification.md#automatic-wwv-calibration-at-ucsd)
remains available for explicit comparison. Reserve the entire session,
including both time words. A separate agreement must cover automated browser operation,
both frequencies and retention. The listener refuses a generic KiwiClient
profile for this host. No RF command is issued.

For **other receivers** the listener uses the repository's
[pinned KiwiClient launcher](../../docs/testing/procedures/capture-audio.sh).
Use the reviewed client checkout and its Python environment, Git, a working
clock, a local filesystem supporting hard links and an existing receiver
agreement explicitly covering recording, storage and client use. Validate
paths locally. Keep the agreement profile separate from remote data.
An example with access disabled follows.

```json
{
  "authorized": false, "agreement_id": "", "receiver": "R01",
  "host": "receiver.example.invalid", "port": 8073, "gain_db": 20,
  "client": "/local/kiwiclient", "python": "/local/venv/bin/python",
  "from_utc": "2026-01-01T19:59:00Z", "until_utc": "2026-01-01T20:02:00Z",
  "centers_hz": [7100000], "max_visits": 1
}
```

For a separately agreed field campaign, run one process per authorized
receiver. A trusted profile must explicitly enable access. Use an independent
host per receiver ID and avoid overlapping campaigns on a single receiver.

```sh
python3 "$tools/listen.py" "$root" /private/receiver.json
```

The generic KiwiClient worker validates the complete window and visit budget, consumes each
slot durably before opening the client, skips late starts and never retries
an uncertain launch. It starts 50 seconds before the planned burst, requests
120 seconds of uncompressed audio at 1,000–2,000 Hz, and bounds the process
group to 155 seconds. Stop with Ctrl-C. Inspect `listening/R01/TOKEN.json`,
the original WAV and receiver log. A successful process preserves the
original with a hard link named `audio.wav`. Before accepting it the listener
checks the logged block sequence, file shape and sample count. This launcher
expects 119–121 seconds at 12 kHz. It still requests only 120 seconds.
The stock client alone cannot
establish sample timing and continuity. A qualified independent metadata
producer must write `capture.json` before scoring. No access agreement is
implied by a public receiver URL.

## Score and audit

```sh
python3 "$tools/sounder.py" "$root" --binary "$DECODER" run --watch
```

Without `--watch`, run once. The watcher samples the evidence directory every
15 seconds, closes each slot six minutes after scheduled onset and finishes
after the last slot. Stop with Ctrl-C. Restart with the same directory and
plan to recheck hashes, use cached analyses and reconcile late corrections.
A lock enforces one scorer. The first run pins the plan. Use a new directory
for schedule changes. Allow enough temporary and recording storage. Preserve
all originals and treat caches as trusted private files.

Read `report.md`, `observations.csv`, `report.json` and the per-window detail
files in `results/`. A successful run can report exclusions. Check the reasons
and denominators. The main report separates exact delivery, detection only,
valid miss, excluded, pending and missing. Wilson 95% intervals in JSON are
descriptive under independent sampling. Correlated fading can make these
intervals too narrow. Never pool receivers as independent transmissions.

The scorer converts to 48 kHz with polyphase resampling. It decodes a fixed
clip with one second on either side, preserving the sample mapping. In a
separate path it mixes to complex baseband, omits the first 500 ms and
combines 500 ms correlations over ±250 ms and ±10 Hz in 1 Hz steps. The
initial threshold is 0.60. Guard subtraction uses linear power and a 500 Hz
nominal FIR passband. Silent or changing guards, no detectable signal or
unresolved excess power can leave SNR unavailable. Traffic can bias it.
The result cannot establish absolute path delay, antenna efficiency or
skip distance. No command in this tool keys a transmitter or starts a tuner.

## Rehearse the station boundary

```sh
python3 "$tools/rehearsal.py" "$work/station.sqlite3"
```

Use a new path on a local filesystem. The command uses Python's SQLite
module for a virtual 72-hour trial, commits an intent before simulated
activation and reopens the database between attempts. Inspect the printed
JSON counts and the database's `attempts` table. The program exits nonzero
on an unexpected decision or reused file. The exercise includes channel
and receiver failures, clock rollback, expired permission, excessive power,
lease and watchdog loss, interruption on both sides of an activation and
uncertain release. Only the fictitious `virtual_load` destination is eligible.
The sample grant is an in-memory test value. No signature, rig, emergency
stop, station service, watchdog hardware or actual PTT line is exercised.
This is a regression model for the proposed station contract. It cannot
issue a live permit.

## Interpreting unmeasured power

The offline scorer accepts independent RF evidence without absolute
power measurements. Empty CSV cells, null JSON values and dashes in
the report denote missing readings. Zero reflected watts is a measurement.
Keep the radio setting in the session log. For automatic grouping, use
a `power_setting` string of up to 48 characters, beginning with an ASCII
letter or digit and containing letters, digits, spaces, periods, underscores,
hyphens or slashes. Do not infer absolute path loss from a nominal setting.
These rules change no transmitter interlocks or operating permissions.
