# IC-7200 receive-only qualification

See [the bench procedure](bench.md) for the offline fault trial, attended CAT brackets, blind scoring and private evidence sheet for issues #48, #49 and #73.

`occupancy.py` evaluates bounded WAV recordings and an independently labeled
manifest. It uses Python 3.8+ and only the standard library. It does not open a
radio, serial port or sound device, start services, tune, play audio or key PTT.
The runtime build procedure is documented separately in `docs/runtime-build.md`.

This is a **bench audio-energy prototype**, not a production channel-clear or
transmit authorization service. It measures the tuned, demodulated audio
channel, not calibrated RF power or occupancy elsewhere in the band. The
[dated physical characterization report](../../docs/testing/ic7200-receive-qualification.md)
records the limited physical captures and labels separately from synthetic
fixtures; it does not establish a qualified physical clear detector.

## Input-only capture and labeling bridge

`capture.py` requires Linux, Python 3.8+, ALSA `arecord` and permission to use
the selected input. Run as the intended account with the receive-only operating
boundary already established:

```sh
python3 tools/ic7200-qualification/capture.py \
  --device hw:CARD=CODEC,DEV=0 --seconds 4 --clips 3 \
  --interval-seconds 0.25 --output PRIVATE_NEW_CAPTURE_DIRECTORY
```

The utility opens the selected audio **input** through arecord: PCM16LE,
48 kHz, two channels. It does not open CAT serial, play output, tune, request
PTT or change services. Duration is bounded to 1-30 seconds per clip, count to
1-12 and inter-clip release interval to 0-5 seconds (default 0.25 seconds).
Its per-clip subprocess deadline is the duration plus eight seconds. Existing
outputs are refused; the new directory and recordings are private.

`capture-index.json` records the capture script hash and each attempted clip's
exit/timeout status, bounded recorder diagnostics, timing, WAV format/frame
count, validated PCM payload length and file hash. The series stops after a
failed/incomplete clip. `completed` requires command success, the expected
format and complete bounded payload, and no recognized gap messages. It does
not prove end-to-end radio continuity. The occupancy evaluator also checks
hashes and sample validity. Timeout results retain available partial stderr
and an explicit timeout reason. Earlier physical receipts predate these
additional checks; the occupancy replay validated their available WAV payloads.

`--context RECEIVER_CONTEXT_JSON` copies supplied provenance without certifying
it. Preserve contemporaneous readbacks and operator observations; never turn
unverified context into a verified one by copying the example manifest. The
capture utility creates no labels or predictions. Independently review the
recording, freeze a label/basis for its exact hash and scope, then construct the
separate occupancy manifest below. Keep failed attempts and unlabeled clips in
the record. Quiet/muted audio is not RF-clear ground truth. Review/redact private
paths, network/device identities and raw recordings before publishing evidence.

## Public CAT extraction

`summarize-observations.py` uses Python 3.8 standard library only and performs
no network/device access. Pass the reviewed steady-read and actual backend
process-disconnect observer JSON receipts:

```sh
python3 tools/ic7200-qualification/summarize-observations.py \
  --valid PRIVATE_VALID_OBSERVATIONS_JSON \
  --disconnect PRIVATE_DISCONNECT_OBSERVATIONS_JSON \
  --final PRIVATE_FINAL_OBSERVATIONS_JSON \
  --output NEW_PUBLIC_CAT_SUMMARY_JSON
```

It refuses overwrite, retains exact source-byte hashes and allowlisted CAT
inventory, samples, response ages, latencies and public-safe field/API errors.
Raw RPC IDs, arbitrary metadata, endpoints, device/binary paths and stderr are
excluded; potentially private diagnostics are explicitly omitted. Review the
JSON before public release. Successful extraction is not radio or RF
qualification, and response ages are not independent hardware freshness.
`--final` is optional. Earlier observer receipts lacking a tool self-hash remain
explicitly unpinned for that field; the current parser-dependency hash is not
retroactively assigned as the historical observer's identity.

## Run and reproduce

From the repository root:

```sh
python3 -m unittest discover -s tools/ic7200-qualification -p 'test_occupancy.py' -v
python3 tools/ic7200-qualification/occupancy.py capture-manifest.json \
  --at 2026-12-13T23:00:00Z --output occupancy-report.json
```

The output path must not exist. Omit `--output` to print JSON. `--at` is an
explicit evaluation time: observation age and `channel_clear` are historical
as of that time, not a live authorization or an assertion that an old capture
is fresh now. Preserve the manifest, WAV bytes, report, evaluation time and
tested repository revision together. Exit 0 means a report was generated;
inspect rejected captures, unknown results, labels and errors before declaring
any acceptance criterion passed. Invalid manifest/profile or I/O errors exit 2.

## Manifest contract

The following is a template, not a measured or calibrated profile. Replace
all contextual values, capture timestamps, hash and labeling evidence with
actual observations. Freeze estimator thresholds and limits **before scoring**
held-out labeled captures; retain the selection/calibration record. Do not
choose labels or tune thresholds to make predictions agree.

```json
{
  "schema_version": 1,
  "profile": {
    "profile_id": "ic7200-input-prototype-v1",
    "estimator": "ic7200-audio-energy-v1",
    "sample_rate_hz": 48000,
    "channels": 2,
    "channel": 0,
    "silence_floor_dbfs": -100,
    "clear_below_dbfs": -50,
    "busy_above_dbfs": -30,
    "min_duration_ms": 1000,
    "max_age_ms": 5000,
    "duration_tolerance_ms": 250,
    "clear_assessment_supported": false,
    "clear_support_basis": null,
    "expected_context": {
      "receiver_id": "qualification-receiver",
      "route_id": "named-verified-input-route",
      "frequency_hz": 7100000,
      "mode": "USB",
      "passband_hz": 2400,
      "gain_profile": "recorded-fixed-gain-and-agc-profile"
    }
  },
  "captures": [{
    "capture_id": "receive-001",
    "evidence_kind": "physical_receive",
    "wav": "receive-001.wav",
    "sha256": "REPLACE_WITH_SHA256_OF_EXACT_WAV_BYTES",
    "capture": {
      "started_at_utc": "2026-12-13T22:59:57Z",
      "ended_at_utc": "2026-12-13T22:59:59Z",
      "continuous": true,
      "receive_path_verified": true,
      "gain_verified": true,
      "squelch_open": true,
      "muted": false,
      "source_status": "connected",
      "context_status": "verified",
      "context": {
        "receiver_id": "qualification-receiver",
        "route_id": "named-verified-input-route",
        "frequency_hz": 7100000,
        "mode": "USB",
        "passband_hz": 2400,
        "gain_profile": "recorded-fixed-gain-and-agc-profile"
      }
    },
    "label": {
      "value": "unknown",
      "independent_of_estimator": true,
      "method": "independent_receive_review",
      "basis": "reference to separately retained review and its evidence"
    }
  }]
}
```

All health/context assertions require evidence; unknown values must remain
null, false or absent, rather than copying the template's `true` values.
The context must match all six frozen fields exactly. Unsupported, stale or
unavailable frequency/mode/passband context is not `verified`. Irrelevant
unsupported telemetry, such as an unavailable power readback, is recorded in
the radio characterization rather than silently invented as a context value.

WAVs must be uncompressed little-endian 16-bit PCM, mono or stereo, matching
the profile rate/channel count. `channel` is zero-based. Paths must remain
inside the manifest directory, including after resolving symlinks. Captures
are limited to 120 seconds and WAV files to 64 MiB. A hash mismatch, truncated
file, empty/short input, clipping, flatline, DC domination or below-floor
signal rejects the capture. An input gap, disconnected source, unverified
receive path/gain/squelch, muted input, wrong context, stale/future timestamp
or duration disagreement also rejects it. Rejected captures yield unknown
and `channel_clear=false`; they remain in the attempted-capture denominator.

## Independent labels and conservative interpretation

Label physical recordings by a separate receive review, supported by retained
audio, independent observations and an explicit scope. Keep the review blind
to estimator output where practical. Record `busy`, `clear` or `unknown` and
the basis. A threshold result is not an independent label. Quiet, disconnected,
muted or squelched audio does **not** establish RF-clear ground truth. If the
available receiver cannot establish a clear assessment, leave
`clear_assessment_supported=false`: low energy returns unknown. Busy still
means only observed audio-domain activity, including possible local noise.

Enabling clear requires an external qualification reference in
`clear_support_basis`, a verified receive path and fresh matching context.
The tool checks those declarations, not their physical truth. Review the
actual evidence before enabling this profile field. Even an enabled `clear`
result is scoped to the bench audio proxy and interval; it does not satisfy
independent hardware inhibit, licensed operation or transmitter arbitration.
Every report fixes `transmit_authorized=false` and `production_integration=false`.

The estimator uses selected-channel RMS dBFS: at/above `busy_above_dbfs` is
busy; at/below `clear_below_dbfs` may be clear only with the explicit support
gate; the band between is unknown. The signal floor excludes silence and
quantization-only inputs. Any selected sample with absolute PCM magnitude at
least 32760 rejects the clip; a DC energy fraction of 0.95 or more also rejects
it. These are prototype validity checks, not RF calibration.

Use `evidence_kind=synthetic_fixture` and
`label.method=controlled_fixture_oracle` for generated inputs. Unit tests
generate every WAV locally; even tests of the physical-record schema are
synthetic contract tests, not physical evidence. Reports keep physical and
synthetic matrices and denominators separate and never pool their accuracy.

## Report and issue #48 acceptance

The retained generated corpus is in
[`docs/testing/data/ic7200-receive-2026-12-13/fixtures`](../../docs/testing/data/ic7200-receive-2026-12-13/fixtures).
It includes exact WAV inputs, independent known-stimulus labels, frozen virtual
time, manifest/report, per-case CSV, confusion matrix and file checksums.
Reproduce or verify it from the repository root:

```sh
python3 tools/ic7200-qualification/make-fixtures.py --output-dir /tmp/ic7200-fixtures-new
python3 tools/ic7200-qualification/make-fixtures.py --verify docs/testing/data/ic7200-receive-2026-12-13/fixtures
python3 -m unittest discover -s tools/ic7200-qualification -p 'test_*fixtures.py' -v
```

The generator is Python 3.8 standard library only, uses fixed integer tone
recipes and seeded integer noise, and refuses to overwrite an existing output
directory. All 25 attempts are synthetic. One deliberately weak tone is
independently labeled busy but predicted clear; the retained false-clear count
exposes a limit of the energy prototype. It is not a calibrated physical clear
detector. All 21 unknown predictions withhold channel-clear; physical clear
support remains a separate qualification requirement.

Reports retain profile/manifest hashes, exact WAV hashes, timestamps and ages,
signal metrics, per-capture reasons and labels. Reported RMS is rounded to nine
decimal places for replay stability; classification compares full-precision
RMS before that reporting step. Each evidence kind has its own
busy/clear/unknown confusion matrix, prediction/label counts, rejected capture
and label counts, abstentions, false-clear and false-busy counts. False-clear
includes a clear prediction against either a busy or unknown independent label.
Missing/invalid/non-independent labels are explicitly rejected from the labeled
matrix; they never supply successful ground truth. Labels never affect the
estimator's prediction.

For #48, retain separate physical CAT/capability provenance and actual input
route evidence, independently labeled receive captures, then apply this frozen
evaluator. Include stale-age boundaries, disconnect, unsupported context,
route/gain changes and capture failures, verifying none yields channel-clear.
All synthetic and physical attempts and limitations must remain visible.
Until the physical captures and independent ground truth exist, this harness
alone does not complete #48. Independent inhibit/fault recovery and later
conducted transmit commissioning remain #49 and #59.

## Observe the Jetson watchdog interrupt

Use `watchdog_observe.py` on a Linux AGX Xavier with Python 3.8 or newer,
the Tegra watchdog bound at `30c0000.watchdog`, a live device tree and
readable per-CPU counts in `/proc/interrupts`. Run as an ordinary user.

```sh
python3 tools/ic7200-qualification/watchdog_observe.py --seconds 120
python3 -m unittest discover -s tools/ic7200-qualification -p test_watchdog_observe.py
```

The observer samples the IRQ counter about every 100 ms for 1 to 86400
seconds (default 120). It prints JSON with the device-tree properties,
elapsed time, largest poll gap and each observed change. Subtract the
elapsed times of successive single increments to estimate the interval.
A larger increment covers multiple interrupts. An empty change list only
means no increment was seen during the observation. Unsupported drivers,
missing data or a decreasing count cause an error exit.

The program reads procfs and sysfs. It never opens a watchdog device,
changes a timeout, feeds a timer or resets the host. IRQ spacing alone
cannot identify the programmed reset interval, reset source or the
shortest reliable timeout. The unit tests use synthetic counters.
