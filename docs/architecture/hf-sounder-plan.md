# Linkwise HF Sounder implementation plan

**Autonomous campaign design · 22 December 2026** · [Software backlog #182](https://github.com/8r4n/linkwise/issues/182) · [Field campaign #180](https://github.com/8r4n/linkwise/issues/180)

For each known BW500 burst from Julian, can the UCSD receiver detect the
waveform, recover the exact frame, or provide a valid observation of neither?
Once configured, the sounder should schedule observations, collect evidence,
handle failures, score results and close the campaign without routine
operator prompts. Use the records to show which band and hour support
useful one-way delivery over the roughly 65 km path.

**Implemented.** The [campaign tools](../../tools/hf-sounder/campaign.md)
generate and verify native frames, schedule explicitly permitted receive
sessions, rank passive opportunities and score recordings against independent
evidence. The [passive worker](../../tools/hf-sounder/README.md) follows
both hourly meter exports. See the [lab results](../../lab-notes/2026-12-22-hf-sounder.md)
for synthetic detector and virtual station checks.

**Remaining boundaries.** The physical station adapter is uncommissioned.
The worker exposes no PTT or CAT control. A Kiwi recording needs independent
timing, continuity and settings evidence. Regional foF2 and local RF logs
come from external evidence producers. The following design describes
the intended field system, including these open qualification steps.

## Design decision

**Use the actual native DATA waveform as the first probe.** Save its exact
samples and expected frame before each trial. A correlator can look for the
known waveform even if the modem fails to decode it. An independent decoder
can then measure useful reception. This keeps the first trial compatible with
the [KiwiSDR test plan](../../rust/docs/kiwisdr-test-plan.md) and avoids
spending extra airtime on a second signal before measuring its benefit.

## Operating modes

Use the Python worker for campaign planning and analysis and the existing
Rust station service for radio ownership and enforcement. Select the most
capable mode permitted for each slot. A failed prerequisite narrows that
slot to observation or an explicit skip, with a recorded reason.

| Mode | Autonomous work | Authority |
| --- | --- | --- |
| Passive | Schedule permitted receiver visits, ingest noise and foF2, validate capture quality and close reports | Read-only, no Julian radio changes |
| Existing traffic | Match a separately authorized Linkwise transmission to consented receiver recordings using the actual local reference and RF log | Observation only, no extra traffic, rerouting or changes to transmission timing |
| Active | Prepare the unique probe, request a bounded station session, coordinate recording, verify release and score the result | Only a commissioned profile explicitly eligible for the jurisdiction, purpose, band, emission and control mode |
| Replay | Exercise all decisions with a virtual clock and synthetic radio or replay saved evidence | No physical outputs |

### Julian station policy

The US definition of a [beacon](https://www.law.cornell.edu/cfr/text/47/97.3)
covers propagation and reception experiments. Treat scheduled one-way
probes for this campaign as beacon activity. [Automatic control](https://www.law.cornell.edu/cfr/text/47/97.109)
requires a specific authorization. [Section 97.203(d)](https://www.law.cornell.edu/cfr/text/47/97.203)
omits 80, 40 and 20 m from the automatic beacon segments.
[Section 97.221(a)](https://www.law.cornell.edu/cfr/text/47/97.221)
excludes beacons from its digital-station provisions.

**Default Julian to autonomous passive and existing-traffic observation.**
Block unattended propagation probes on all three bands, even if a data
channel is quiet. Tuning permission for a 20/40 m change cannot grant beacon
authority. Passive receiver changes require no Julian tuner cycle. Preserve
the [separate controlled field trial](https://github.com/8r4n/linkwise/issues/180)
as a source of observations. An operator controlling an independent trial
locally or remotely must remain at the control point.

For an unattended US beacon pilot, evaluate a distinct 10 m profile within
28.20–28.30 MHz. Require separate review of the entire occupied emission,
operator privileges, site, power, [identification](https://www.law.cornell.edu/cfr/text/47/97.119)
and coordination before commissioning. This would test a different band.
No live beacon profile is installed by this change.

## Autonomous campaign loop

1. **Load once.** Pin the campaign ID, UTC start and end, receiver access
   terms, cadence, priorities, primary and comparison channels, resource
   limits, retention and analysis versions. Validate the signed station
   profile independently for any active work. Start with a bounded 24-hour
   passive campaign. Support up to 72 hours for the comparison study.
2. **Plan and claim.** Preallocate slots. Claim each receiver visit once
   with a persistent unique key. Use UTC for scheduling and monotonic time
   for in-process deadlines. Reject clock jumps or stale control evidence
   for active work. Never catch up a missed transmission. Serialize use of
   shared receivers and radio hardware. Leave existing recordings undisturbed.
3. **Observe.** Acquire an allowed receiver slot, verify settings, settle,
   record the primary and offsets and release on every exit. For a busy
   receiver, allow at most two retries one minute apart within a six-minute
   visit. Respect stricter access limits and stop immediately on denial.
   Quality-check files and join fresh regional data. Keep fixed comparison
   windows independent of forecasts to avoid selecting only favorable hours.
4. **Decide.** In adaptive campaigns rank eligible windows by recent exact
   delivery, background, foF2 age, dwell and switching cost. Log alternatives
   and exclusions. Missing context reduces confidence. Receiver noise alone
   cannot authorize transmission. A busy channel, lost capture or expired
   grant cancels the active opportunity without power escalation.
5. **Execute once.** Require continuous pre-roll before committing a probe.
   Bind one transmitted burst to all observing receivers. Persist the intent
   before requesting station action. After restart reconcile the attempt ID
   with the station journal and independent monitor. An uncertain result
   blocks resubmission. Resume file processing and future eligible slots.
6. **Score and close.** Process immutable recordings independently of the
   controller. Refresh reports after each visit. At expiry cancel outstanding
   work, release resources, verify receiver state, account for every slot
   and publish a final private report. Alert on persistent faults and
   uncertain release. No routine approval queue or silent campaign renewal.

## Delivery sequence

Develop S1 alongside the remaining S2 acquisition work. S3 uses S1 fixtures.
Rehearse S4 after S1–S3 pass. Build S5 against synthetic outcomes early and
verify it again on permitted field evidence. Each change includes fixtures,
tests, prerequisites, usage, expected output and limitations.

### S1 · Reproduce a known burst offline

1. Use the modem's existing file-only `encode-frame` operation. Reserve
   a unique nine-character token in the campaign directory and pad the
   payload for levels 2 and 3. The independent [30-burst bench](../../tools/kiwisdr-bench.py)
   remains unchanged. No HTTP demo service is required.
2. Verify exactly one frame locally and freeze the level, control, padded
   bytes, sample count, WAV hash and executable hash. Accept a verified
   existing source through the same single-frame check.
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

### S2 · Automate passive acquisition and qualify recordings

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
- For UCSD use the [paired WWV procedure](../../tools/hf-sounder/qualification.md#automatic-wwv-calibration-at-ucsd).
  Schedule both reference minutes and the target in a single connection.
  Interpolate the sample timeline from the two markers, monitor arrival
  delay against Julian’s Starlink clock and reject broken or inconsistent
  sessions. Require an independently documented residual timing budget.
  Never reuse a previous visit's measured delay.

**Acceptance.** Import both survey formats. Retain pending, busy and missing
visits and reject duplicate keys. A meter-only visit can never create a frame
attempt. Round-trip clean levels 1–3 through the supported conversion.
Detect a dropped block, wrong sideband, insufficient passband, overload and
unknown timing from the recording and its logs. Exclude any affected burst
whose validity cannot be established.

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

### S4 · Qualify autonomous station control

Apply the [station safety design](safety-security-reliability.md) and
[UC-03, UC-04 and UC-09](requirements-and-use-cases.md) to a dedicated
sounder session type. A Winlink grant cannot authorize a probe. No direct
CAT, audio keying or PTT interface belongs in the campaign worker.

- **Prepare.** Require an exclusive station lease, fresh local channel-clear
  assessment and verified rig, antenna, frequency, occupied bandwidth and
  power readbacks. A radiating tuner operation needs its own eligible
  procedure, permit, airtime charge and release evidence. Recheck the
  channel and configuration after any match.
- **Authorize.** The station independently validates purpose, current rules,
  installed bounds and hardware readiness. Bind the grant to campaign, burst,
  waveform hash, station configuration, channel, power ceiling and expiry.
  Reserve airtime including identification and tuning against per-key,
  session and rolling budgets. Only the arbiter may consume a one-use permit.
- **Protect.** Verify independent stop and watchdog action under process
  stalls. Loss of monitoring, control, lease or policy validity, abnormal
  reflected power or a stop command preempts keying. Request release and
  verify physical return to receive. Latch inhibit on uncertainty, including
  across reboot. Resume only under the commissioned recovery policy.
  Continue passive processing independently.
- **Prove.** Run a virtual 72-hour campaign, then conduct isolated hardware
  tests per [station qualification](station-integration-status.md). Inject
  duplicate starts, stale grants, busy channels, no receiver, power loss
  before and after keying, clock rollback and stuck PTT. Require zero
  duplicate or out-of-policy key-ups, verified release within the commissioned
  bound or a latched fault, and complete reconciliation. Assert zero RF
  requests for every unattended Julian 20, 40 and 80 m probe case.

#### Field comparison

Retain the [Julian–UCSD procedure](https://github.com/8r4n/linkwise/pull/181)
and K0–K5 evidence gates. After K0, observe one separately controlled K1
level-1 frame under 20 seconds with 30 seconds of recording on both sides.
Log actual RF timing, forward and reflected power, match and configuration.
A failed decode can be a valid observation. Prefer midday 40 m when feasible.
Pair 40 m and 20 m across two days in reverse order, at fixed power, with
optional 80 m after dusk. Seek independent simultaneous San Diego and KFS
recordings. Repeated short-path misses with a distant success and low foF2
support a skip hypothesis. Examine local noise, terrain and antenna pattern.
Keep the registered K2 block, K3 repetitions and K5 power comparisons
separate. A schedule, tuner cycle or generated WAV cannot confirm a burst.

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
