# Linkwise HF Sounder implementation plan

**Proposed · 22 December 2026** · [Software backlog #182](https://github.com/8r4n/linkwise/issues/182) · [Field campaign #180](https://github.com/8r4n/linkwise/issues/180)

For each known BW500 burst from Julian, can the UCSD receiver detect the
waveform, recover the exact frame, or provide a valid observation of neither?
The first release should answer that question from saved files. Over multiple
days, the same records should show which band and hour support useful one-way
delivery over the roughly 65 km path.

## Design decision

**Use the actual native DATA waveform as the first probe.** Save its exact
samples and expected frame before each trial. A correlator can look for the
known waveform even if the modem fails to decode it. An independent decoder
can then measure useful reception. This keeps the first trial compatible with
the [KiwiSDR test plan](../../rust/docs/kiwisdr-test-plan.md) and avoids
spending extra airtime on a second signal before measuring its benefit.

Build a Python research tool under `tools/hf-sounder/` around the existing
Rust modem. Keep signal processing dependencies isolated from the shipping
modem. The proposed modes share one evidence package and build on
the [verified baseline replay](../../lab-notes/2026-12-22-hf-sounder.md).

| Mode | Proposed operations | Output |
| --- | --- | --- |
| Passive | Import meter summaries, settings and regional foF2. Validate supplied receiver recordings. | Coverage, quality and background by frequency and hour |
| Active trial preparation | Prepare a source WAV, expected bytes, recording windows and run sheet for operator review. | Immutable reference and planned receiver list |
| Operational replay | Validate the local RF log and receiver files, correlate, decode and summarize. | One result per planned receiver and burst, with reasons and evidence |

Keep CAT, tuner control, audio playback and PTT outside this tool. File imports
and the local demo generator are needed for the first release. Any future
live receiver adapter must honor its access window and release the slot on
error. Keep station operation under the existing
[station qualification process](station-integration-status.md).

## Delivery sequence

Ship S1 first. S2 and S3 can proceed independently against its files.
Rehearse S4 once both pass. Build S5 against synthetic outcomes early and
verify it again on permitted field evidence. Each change includes fixtures,
tests, prerequisites, usage, expected output and limitations.

### S1 · Reproduce a known burst offline

1. Factor the native source and verification helpers out of
   [kiwisdr-bench.py](../../tools/kiwisdr-bench.py). Preserve its existing
   30-burst pilot. Add a one-frame profile with a unique nine-character
   ASCII token allocated from a persistent campaign registry. Reject reused
   tokens, oversized frames and occupied output directories.
2. Use the loopback demo, verify one frame locally and freeze level, control,
   padded payload bytes, sample count, WAV hash and generator/decoder versions.
   Start with level 1. Retain the existing multi-frame fixtures as regressions.
3. Replay an untouched recording with `linkwise decode-wav --bandwidth 500`.
   Read [frame sample ranges](../../rust/src/wav_analysis.rs) and require
   exact level, control and bytes in the predetermined window. Keep all
   unexpected frames for review. Never use knowledge of the answer to repair
   a frame or retune the primary decoder.

**Acceptance.** Two runs of the same input produce identical scored records.
The four [demo WAVs](../media/modem/README.md) yield six expected frames.
A new single-frame fixture yields one exact match. Seed a wrong token, altered
control, stale frame outside the window, duplicate observation, damaged hash
and missing file. Each must have its own diagnostic and zero extra successes.

### S2 · Import passive data and qualify recordings

- Accept the 40 m hourly and 20 m three-channel formats from the
  [UCSD survey work](https://github.com/8r4n/linkwise/pull/181). Use pinned
  sample exports for tests while that work is separate. Preserve primary
  versus offset channels, actual UTC, scheduled UTC where supplied, quality,
  sample counts and percentiles. Do not invent hourly rows for a spot check.
- Store regional F2 critical frequency (foF2) with its source, location,
  observation time, confidence and age. Freeze a maximum age and time-join
  rule before analysis. Leave missing or stale context blank with a reason.
  Keep forecasts, receiver-indicated dBm and audio estimates in separate fields.
- Start with consented lossless mono audio and an accompanying settings and
  continuity log. Verify USB dial plus audio offset against actual RF coverage.
  For example, 14.105 MHz USB plus 1,500 Hz centers the survey at 14.1065 MHz.
  Allow enough capture bandwidth for the waveform and tuning uncertainty.
  Preserve the original and derive 48 kHz mono PCM16 with a pinned conversion
  recipe, sample mapping, clock uncertainty and gap log.

**Acceptance.** Import both survey formats. Retain pending, busy and missing
visits and reject duplicate keys. A meter-only visit can never create a frame
attempt. Round-trip clean levels 1–3 through the supported conversion.
Detect a dropped block, wrong sideband, insufficient passband, overload and
unknown timing from the recording and its logs. Exclude any affected burst whose validity cannot be established.

### S3 · Measure detection independently of decoding

Use normalized complex correlation against the reference over a bounded grid
of time and frequency offsets. Combine short segment scores to tolerate fading.
Exclude silent guards and check that payload-bearing samples distinguish
another burst with the same preamble. Save peak score, lag, frequency offset,
segment scores and threshold version. Run the stock decoder independently.
Treat lag as a recording alignment measurement. A 500 Hz recording and
uncertain receiver latency cannot establish an absolute propagation delay.

Estimate SNR in a documented 500 Hz filter at fixed gain. Compare mean
in-burst power with the background immediately before and after the burst.
Use linear power for subtraction and report
`10 log10((P_on − P_noise) / P_noise)` in dB only when the excess is
resolvable and attributable. Flag interference, unstable gain, inconsistent
guards and below-limit values. Preserve the decode outcome even when SNR is
unavailable. Absolute received power requires separate receiver calibration.

**Proposed bench targets.** Tune on development data, freeze the search
bounds and thresholds, then score held-out windows including the entire
search. Start with 1,000 independent negative windows across noise, tones
and unrelated BW500 bursts, and 200 independent injections at +6 dB in
500 Hz with randomized start and offsets up to ±10 Hz in white noise.
Require at most 10 false detections, at least 190 true detections and
median absolute SNR error at most 1 dB on those injections. Report missing
estimates and require at least 190 usable estimates. Publish counts and
uncertainty by interference type. These are initial engineering targets.
Measure the sensitivity curve separately under weaker signals, timing drift,
[simulated fading](../../tools/hf-live/watterson.py) and held-out receiver
backgrounds. Recompute in-band power after filtering. The simulator uses a
different reference bandwidth.

Compare a dedicated pseudorandom sequence plus DATA against native DATA
alone offline. Match total energy, occupied bandwidth and time budget, and
charge the added airtime against useful payload. Advance a separate probe
only if it improves held-out detection at the same false-alarm rate and
warrants a new waveform review. Keep this experiment out of the first pilot.

### S4 · Rehearse one attended observation

Use the [Julian–UCSD procedure](https://github.com/8r4n/linkwise/pull/181)
and the parent plan's K0–K5 gates. A run sheet records planned actions.
It cannot authorize or initiate a transmission.

1. **K0.** Complete the parent offline regressions and the operator's
   conducted checks. Require independent RF monitoring, verified stop and
   release, receiver permission and a bounded capture slot. Rehearse a lost
   monitor, an aborted burst and a failed return to receive. Record a stop,
   prevent automatic retry and require review before another trial.
2. **K1.** Prefer a midday 40 m opportunity if conditions and operator checks
   allow. Use one unique level-1 burst under 20 seconds, with at least
   30 seconds of recording on each side. Record actual RF start and end,
   measured forward and reflected power, match and station configuration.
   Review the entire capture before continuing. A valid capture can contain
   a decode failure.
3. **Compare paths.** Repeat on another day. Pair 40 m with 20 m where
   feasible, holding power and antenna configuration fixed and reversing band
   order on day two. Record tuning changes. Add 80 m after dusk as a separate
   comparison if available. Seek simultaneous independent San Diego and KFS
   recordings. A distant success with repeated short-path misses and low foF2
   supports a skip hypothesis. Check local noise, antenna pattern and terrain
   before attributing a cause.
4. **Expand only after review.** Keep the registered 30-burst K2 block and
   K3 repetitions distinct from exploratory comparisons. Reserve power changes
   for separate K5 blocks. A proposed 72-hour study can schedule hourly
   passive observations and attended opportunities. It implies no automatic
   transmissions or power increases.

**Acceptance.** A dry run must reconcile the schedule with independent RF
and receiver evidence, including every stop and missing observation. A timer,
tuner cycle or generated WAV alone cannot confirm a transmitted burst.

### S5 · Publish an auditable report

Extend the [parent evidence package](../../rust/docs/kiwisdr-test-plan.md#10-evidence-package-and-report)
with a schema version and a stable key of campaign, session, burst and
receiver. Link each observation to source and capture hashes, settings, clock
mapping, RF evidence, detector settings and the unmodified decoder report.
Keep originals, station coordinates and identifying logs private. Export only
reviewed aggregates and permitted fixtures.

| Outcome | Rule |
| --- | --- |
| Exact | Valid RF and capture, expected frame recovered within its window, regardless of correlation score |
| Detected only | Valid pair, above-threshold reference match, no exact decode |
| Valid miss | Valid pair, completed analyses, neither result |
| Excluded | Evidence invalid or analysis failed, with a reason |
| Missing or aborted | Capture unavailable or attempt stopped before completion |

Label every run as synthetic, conducted or over the air. Apply the table to
field observations only. Exercise the same branches with simulated evidence
in tests and exclude those records from field totals.

Apply evidence checks first. Retain separate detection, decoding and SNR
fields. A decoder crash is an analysis fault. Preserve the affected raw
evidence for replay. Keep passive visits in their own table.

**Acceptance example.** For six planned receiver observations, two exact,
one detected only, one valid miss, one gap and one unavailable slot produce
**2/4 exact delivery**, one exclusion and one missing observation. Replaying
a file twice must leave the counts unchanged. Report detector hit rate from
its own flag. An exact decode may occur below the correlation threshold.

Produce CSV, JSON and a readable band-by-hour table with valid counts,
measured power, level, SNR coverage and exclusion reasons by receiver.
Leave empty hours unknown. Show daily results separately and cluster
uncertainty by session when enough independent sessions exist. Three
receivers hearing one burst share one transmission. A short pilot supports
descriptive results only. Evaluate any later band recommendation on held-out
days against a band-and-hour baseline before integrating it into station policy.
