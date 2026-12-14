# Read-only MCP observation client

`observe.py` characterizes the supplied Linkwise candidate through its MCP
stdio contract. It needs Python 3.8+ and the standard library on Linux/macOS,
an executable Linkwise candidate with an independently recorded SHA-256, and
an already configured loopback rigctld endpoint. It does not install or start
rigctld, open serial/audio devices, tune, key PTT, or perform audio playback.

## Boundary and provenance

Each run explicitly chooses `fixture` or `hardware` evidence. The JSON metadata
file must contain matching `evidence_kind`. Hardware metadata must also record
`transceiver`, `firmware`, `hamlib_version`, `audio_path`, and
`hardware_transmit_inhibit`. Unknown firmware or an unestablished physical
inhibit must be recorded honestly; this client does not establish an interlock
or make those limitations disappear. Establish the authorized hardware test
boundary before using hardware mode.

Example metadata (replace values with actual recorded evidence):

```json
{
  "evidence_kind": "hardware",
  "transceiver": "Icom IC-7200",
  "firmware": {"status": "unknown", "reason": "not exposed by inspected backend"},
  "hamlib_version": "ACTUAL_PINNED_VERSION",
  "audio_path": "ACTUAL_CAPTURE_ENDPOINT",
  "hardware_transmit_inhibit": {"status": "not_established"},
  "candidate_commit": "ACTUAL_SOURCE_COMMIT"
}
```

Launch the observer after the separately reviewed backend is ready:

```sh
python3 tools/ic7200-qualification/observe.py \
  --mode hardware \
  --linkwise /absolute/path/to/pinned/linkwise \
  --expected-sha256 PINNED_BINARY_SHA256 \
  --metadata /private/path/hardware-metadata.json \
  --rigctld-address 127.0.0.1:4532 \
  --output /private/new-observation-directory \
  --samples 5 --interval-seconds 1
```

`PINNED_BINARY_SHA256` means the 64-digit value in the reviewed build receipt,
not a substitute provenance claim. Fixture runs use the same invocation with
`--mode fixture` and metadata `{"evidence_kind":"fixture"}`. Only literal
loopback IP addresses are accepted. The output directory must not exist.

The subprocess inherits ordinary environment variables but **all inherited
`LINKWISE_*` variables are removed**. The client then forces backend `rigctld`,
the supplied loopback address, `LINKWISE_RADIO_WRITES=false`, and an empty
`LINKWISE_ENABLED_HAMLIB_CONTROLS`. It records this exact environment subset.
The input candidate hash is checked before any candidate execution.

## Calls and results

The client initializes MCP and discovers tools, capabilities and controls.
Its tool allowlist is only `radio_get_state`, `radio_get_capabilities`,
`radio_get_controls`, `radio_get_control`, and `radio_get_ptt_state`.
It inventories frequency, mode, VFO, RF power fraction and PTT, querying a
control only if the returned catalog says that exact ID is readable. Optional
`--extra-control` IDs have the same catalog check. An advertisement of writable
controls under the forced read-only configuration stops the observation.
There is no generic raw CAT input or write/PTT-request escape hatch.

Add `--all-controls` to the example command for a full sweep. The observer
appends discovered IDs after the defaults and any extra IDs, deduplicates
them and records unreadable entries without querying them. Each readable
ID gets one individual call while transport remains usable. Inspect
`control_inventory` for failed reads and placeholder values even on exit
code zero. Successful envelopes can contain zero Hz or empty split modes.
Hamlib may select a VFO during startup or readback. Use the reviewed
receive profile and allow extra time for the sequential calls.

Missing, stale, unavailable or malformed control discovery yields
`inventory_unknown` with the discovery reason and no control queries. Only a
valid catalog can establish `unsupported_or_unreadable`; failure to obtain a
catalog is not evidence that the radio lacks those capabilities. Valid state
samples can still be retained independently of a catalog discovery failure.

`observations.json` retains the raw MCP replies, API errors, per-request UTC
start/end timestamps, monotonic latency, response age, bounded server stderr,
candidate hash/version and supplied metadata. Transport failure is not retried
or replayed; later work requires a new run. A failed or stale sample clears the
latest usable response instead of falling back to an earlier successful state.
Failure of the final PTT query also clears that state and records a terminal
health error when it reports transport/backend loss, stale or invalid data, or
an unexplained failure. Explicit `unsupported` and `unavailable` with
`error_code=readback_unavailable`, null data and `hamlib_status=-11` retain
other successful fields. Older servers can still report the exact `failed`
error `invalid radio response: t: RPRT -11` (Hamlib RIG_ENAVAIL). The report records that distinction in
`ptt_observation.backend_health_effect`; PTT remains unknown/unusable, never
invented as false. Other protocol errors are not treated as this exception.
Exit status 0 means a report was created, not that the radio passed qualification;
inspect `terminal_error`, each assessment, field errors and the stated limits.
Report directories are private; raw metadata/errors can contain station paths
and device identities and should be reviewed before publication.

New reports include `observer_sha256`, a streaming SHA-256 of this client, and
capture indexes include `capture_tool_sha256`. Earlier retained runs predate
these fields and did not record the raw tool hash; preserve those receipts
unchanged rather than retroactively adding provenance they did not collect.

`response_age_ms` measures the server's response timestamps. It is **not** an
independent hardware freshness measurement: Hamlib may return cached fields;
Linkwise stamps snapshots after its queries. Linkwise `state_revision` is local
to that process and does not detect every external radio change. Inspect
`field_errors` in partial snapshots and retain unsupported/unknown telemetry.
PTT configured as `NONE` cannot be represented as a positively observed
hardware receive state. RFPOWER is a setpoint, not measured RF output in RX;
VFO can be unsupported or cached. No transmit-meter qualification is implied.

RFC3339 parsing accepts explicit `Z` or numeric offsets and validates the date,
time and offset syntax. Rust chrono's fractional seconds can have nine digits;
on Python 3.8 the observer truncates excess digits downward to microseconds,
padding shorter fractions to six digits, before parsing. Original timestamps
and raw responses remain unchanged. No rounding can make an old observation
newer. Unsupported leap-second timestamps, naive dates and malformed values
produce an unknown/unusable assessment. The response-age threshold is inclusive;
the existing future-clock-skew allowance is two seconds, also inclusive. Precision
below a microsecond is not represented by the observer's age calculation.

This observer is not an occupancy classifier. It always withholds
`channel_clear_allowed` and reports occupancy `unknown`, including after a
successful read. Evaluate labeled receive captures separately and combine
them with explicitly validated freshness/availability evidence; a successful
MCP response alone does not authorize a channel-clear decision.

## Bounds and validation

Samples are bounded to 1-100; interval to 0-60 seconds; each RPC timeout to
0.1-60 seconds. Stdout messages are capped at 4 MiB and retained stderr at
32 KiB. Existing outputs are never overwritten. The only writes are new local
reports; the candidate and backend are not modified.

Run the fake-MCP boundary tests without hardware:

```sh
python3 -m unittest discover -s tools/ic7200-qualification -p 'test_observe.py'
```

They cover forced read-only environment and allowed tool calls, unsupported
catalog entries, stale responses, loss of a previously successful backend,
transport disconnect, writable-advertisement rejection and loopback isolation.
They validate this client boundary, not physical radio behavior or the
independent inhibit/fault recovery work.

## Check a full IC-7200 sweep

Use Python 3.8+ with the standard library and this checkout, including the
December 14 baseline CSV. Add `--all-controls` to the observer invocation
above. Use a new output directory on each run, then run

```sh
python3 tools/ic7200-qualification/check_sweep.py /private/run/observations.json
```

The checker reads a trusted local observer report without contacting the
radio. It emits a JSON outcome per ID and exits zero on an explained sweep.
It exits nonzero on missing or extra controls, duplicate IDs, catalog drift
between the two tools, write access, invalid tags, out-of-range values,
unexpected failures, missing samples or incompatible PTT results. Compare
the reported ID differences before revising the baseline. This is a
profile-specific test for the PTT-disabled IC-7200. It accepts explicit
split unavailability and conditional rejections of MON, TONE and TSQL.
It checks recorded response-age assessments, not present-time freshness.
A passing result cannot establish calibration, VFO preservation, physical
PTT release or channel occupancy. Hamlib 4.7.2 opens model 3061 by reading
VFO A and may select it before the first MCP call. Do not use this backend
where preserving the initial VFO is required.

For offline reproduction use a trusted build, stable Rust, a linker and
Python as above. From the repository root run

```sh
cargo +stable build --locked --manifest-path rust/Cargo.toml --bin linkwise
LINKWISE_TEST_BINARY="${CARGO_TARGET_DIR:-rust/target}/debug/linkwise" \
  python3 -m unittest discover -s tools/ic7200-qualification -p 'test_*.py'
```

The integration test starts a loopback TCP fixture and the supplied stdio
binary. It reconstructs extended replies from selected capability lines
in `caps.txt` and the original `controls.csv`. It uses no serial device.
The test checks the command trace and result classifications. It skips
the binary-dependent test if the variable is unset. Replay does not model
driver initialization, RF conditions or hardware timing.
