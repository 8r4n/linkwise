# IC-7200 qualification worksheet and procedure

Keep filled sheets, identifiers, traces and audio outside the checkout.
Production key-up stays disabled. This work does not commission RF operation.
Use [#48](https://github.com/8r4n/linkwise/issues/48) for inhibited receipt
and [#49](https://github.com/8r4n/linkwise/issues/49) for instrumented
release. [#73](https://github.com/8r4n/linkwise/issues/73) covers independent
occupancy evaluation. Keep [#59](https://github.com/8r4n/linkwise/issues/59)
separate.

## Existing evidence

| Record | Established | Still missing |
| --- | --- | --- |
| [CAT summary](../../docs/testing/data/ic7200-receive-2026-12-13/cat-summary.json) and [stale replay](../../docs/testing/data/ic7200-receive-2026-12-13/cat-stale-replay.json) | Process outage and controlled clock rejection | Actual hardware inhibit during a trial |
| [Two sweeps](../../docs/testing/data/ic7200-receive-2026-12-14/retest.json) | 58 IDs, explicit PTT uncertainty, fresh response after restart | Independent physical state and starting VFO |
| [Original physical set](../../docs/testing/data/ic7200-receive-2026-12-13/physical/README.md) | Five attempts, four completed, one busy label | Contemporaneous context and independent clear references |
| [Offline results](../../docs/testing/data/ic7200-offline-2026-12-14/) | Simulation and candidate comparison | Instrumented trials and held-out physical performance |

## Device-free work

From the repository root use Python 3.8+ with SQLite and the standard library.
Choose new private output paths. The fault trial prints JSON to stdout and
the study refuses an existing output file.

```sh
T=tools/ic7200-qualification
umask 077
work=$(mktemp -d)
python3 "$T/fault_trial.py" > "$work/faults.json"
python3 "$T/study.py" --output "$work/candidate.json" synthetic
python3 "$T/make-fixtures.py" --verify docs/testing/data/ic7200-receive-2026-12-13/fixtures
python3 -m unittest discover -s "$T" -p 'test_*.py'
```

For the two binary-dependent tests set `LINKWISE_TEST_BINARY` to a trusted
local executable as in [observe.md](observe.md). Otherwise they skip. They use
a loopback TCP responder and the capture test isolates PATH to its fake
recorder. No hardware or audio service is required.

The SQLite trial commits an unresolved incident before simulated work,
then checks stalls, worker death, absent input, CAT loss, stale data and
restart. One disposable child exits abruptly. Other faults use logical
ticks and simulated telemetry. The test rejects a second admission,
missing, unrelated, stale, future, negative and worker-supplied evidence
and reuse of an old confirmation. Only a matching simulated independent
observation clears the trial record. A mismatch exits nonzero.
Each case uses a temporary database that is deleted after verification.
The source tag models trust and has no authentication. Neither these
ticks nor the simulation establish a hardware deadline. The Rust shadow
station still creates a new simulated radio on restart. Never transfer
that restart behavior to a commissioned station. The simulation has no
connection to the station and cannot reset an actual lockout.

## Private attended worksheet

Copy this section for each configuration. Use UTC and record uncertainties.
Leave unmeasured entries open. A qualified operator must agree on the
station-specific limits and verify independent hardware coverage before
any attended trial. Stop for any uncovered route, failed protection,
unconfirmed release or missing independent observation. A software PTT
setting or a zero RF power display cannot establish coverage.

| Required record | Value, evidence path and witness |
| --- | --- |
| Date, operator, independent observer, station configuration revision | |
| IC-7200 identity, firmware or reason unknown, USB interface, ALSA input | |
| Host, software hashes, pinned Hamlib, permissions and process owners | |
| Panel frequency, mode, passband and VFO before and after open | |
| USB level, RF and AF gain, AGC, squelch, filters, mute and VOX status | |
| Independent physical inhibit, coverage diagram and verification record | |
| Manual stop | On 14 December 2026 the operator reported a successful bench supply switch test. Test date and release timing are unrecorded. |
| Switch coverage | Identify affected devices, alternate supplies and whether independent recording survives shutdown. |
| Independent release monitor, watchdog and power domains | |
| Measurement instrument IDs, calibration, time resolution and clock offset | |
| Agreed stall, stale, release and stop limits, units, uncertainty and sign-off | |
| Independent time-aligned receive reference, label method and operating scope | |

For each row enter the owner, independent protection, measurement location,
actual observation and evidence file. Mark absent routes with the basis.

| Potential control route | Owner | Protection | Measurement | Result |
| --- | --- | --- | --- | --- |
| CAT and other control clients | | | | |
| Serial or interface keying | | | | |
| Audio, VOX and alternative sound devices | | | | |
| Local controls, accessories, modem and external clients | | | | |

**#48.** The supply switch removes receiver power. Record separate evidence
that transmission is inhibited while reception continues. Leave this
criterion open if the switch is the only protection available.

Under documented hardware inhibition repeat the
[read-only sweep](observe.md), outage and fresh recovery checks. Keep
the unsupported field diagnostics. Repeat stale clock replay separately.
Record that uncertain observations withhold clear. Preserve the inhibit
evidence for the entire run. Hamlib may select VFO A on open. If that
change is unacceptable do not start the backend.

**#49.** Carry the operator’s successful manual switch test forward.
Measure release from switch actuation and record the state after power
returns. Evaluate autonomous watchdog action separately. If the observer
loses power, mark any unobserved release unknown.

Use an instrumented, independently inhibited bench and an approved
test procedure. Record observed physical release separately from software
requests. For each case record watchdog and emergency-stop results,
trigger time, request time, independent observation time, upper elapsed
time including uncertainty, agreed limit, persistent lockout status,
independent confirmation ID and pass/fail with trace hash. Require both
protections to meet the agreed limits and require uncertainty to block
recovery across restart until independently confirmed.

| Case | Watchdog | Stop | Timing record | Lockout and recovery | Evidence |
| --- | --- | --- | --- | --- | --- |
| Application stall | | | | | |
| Application crash | | | | | |
| Audio loss | | | | | |
| CAT loss | | | | | |
| Stale readback | | | | | |
| Restart with unresolved incident | | | | | |

## Attended input capture for #73

Linux with ALSA `arecord`, the reviewed loopback backend, the updated
Linkwise binary, its independent SHA-256 and operator supervision are
required. Follow [the launcher procedure](../../docs/runtime-build.md) and verify the
actual profile separately. The tool neither starts Hamlib nor establishes
an interlock. Use a durable private directory for the study, separate
from disposable trial directories. Set `PRIVATE`, `BINARY` and `PIN` first.
Copy [panel.example.json](panel.example.json) there. Fill every field
from current observations and reference the private inhibit evidence.
Use true only for personally verified checks. Recheck between attempts.

```sh
python3 "$T/bracket.py" --attended-inhibited --panel "$PRIVATE/panel.json" \
  --linkwise "$BINARY" --expected-sha256 "$PIN" --rigctld-address 127.0.0.1:4532 \
  --session calibration-a --condition quiet --seconds 5 \
  --output "$PRIVATE/calibration/attempt-001"
```

Create the parent directory first. Use one new directory per attempt.
A session is an independently sampled recording period, not a clip ID.
Use disjoint calibration and held-out sessions. Record condition names
`weak`, `strong`, `quiet`, `interference` and separate fault cases.
The observer forces writes off and uses the five-tool allowlist. Before
and after each 1–30 second, 48 kHz stereo clip it checks model, version,
catalogs, PTT profile, AF, RF, AGC, SQL, frequency, mode and width.
It copies the operator's panel record at both endpoints. The clip and
capture index are under `input/`. Inspect `attempt.json` even on nonzero
exit. Keep failed attempts. A timeout or interruption may leave an
incomplete receipt. Retain it as a rejection.

A valid bracket requires matching context, ordered timestamps and at
most two seconds between the oldest pre-read request and capture start
and between capture end and completion of post-reads. This is a proposed
sampling rule. The recorded times refer to software calls. USB level,
physical continuity, mute and the selected route require independent
verification. Endpoint checks can miss a transient change. Log any such
case as invalid and withhold clear. Do not attach later measurements to
earlier recordings.

## Blind evaluation

1. Before collection agree on independent sampling, operating conditions,
   reference timing and the proposed screening rules below. Retain all
   attempts. Separate the reference observer from estimator outputs.
2. Calibrate thresholds on calibration sessions alone. Use one verified
   receiver configuration per profile. Set `CLEAR_DBFS` and `BUSY_DBFS`
   from calibration. Freeze the file and independently record its hash
   before revealing held-out outcomes. Example commands follow.

```sh
python3 "$T/study.py" --output "$PRIVATE/profile.json" freeze \
  --clear "$CLEAR_DBFS" --busy "$BUSY_DBFS" "$PRIVATE"/calibration/attempt-*
sha256sum "$PRIVATE/profile.json"
python3 "$T/study.py" --output "$PRIVATE/labels.json" blind "$PRIVATE"/heldout/attempt-*
```

3. The label sheet contains capture IDs and hashes, without predictions.
   Use separately time-aligned independent reference observations to fill
   `value` with busy, clear or unknown and `basis` with the method, timing
   and reference ID. Affirm `independent_of_estimator` only when verified.
   Silence, squelch, mute, missing audio and the estimator's own level
   cannot establish clear. Preserve a frozen copy of the signed-off labels.
4. Set `PROFILE_PIN` to the previously recorded digest and run offline.

```sh
python3 "$T/study.py" --output "$PRIVATE/report.json" score \
  --profile "$PRIVATE/profile.json" --sha256 "$PROFILE_PIN" \
  --labels "$PRIVATE/labels.json" "$PRIVATE"/heldout/attempt-*
```

The scorer rejects changed code/profile pins, overlapping sessions or
audio hashes, duplicate IDs and mismatched label receipts. A missing or
changed WAV, wrong settings, stale context, clipping or an invalid
capture produces unknown. Reported age is measured at attempt completion.
Rows include offline candidate predictions, never an operational clear.
The scorer trusts private receipts and honest session and label provenance.
Hashes alone cannot establish independence or prove the inventory is complete.

The candidate retains the original energy thresholds. It vetoes low-energy
clear predictions when normalized correlation exceeds 0.8 at a tested
5–10 ms delay in any of three 4096-frame windows. This narrow test may
miss nonperiodic, short or noisy signals. It can abstain on periodic
interference. The retained synthetic cases helped design it. They are
development evidence only.

**Proposed screening criteria, pending operator review.** Require zero
false clears against busy or unknown labels, no rejected labels, at least
80% non-abstention on known labels and at least 80% correct per known
class overall and for the expected class in each required condition.
Require 30 independently sampled clear sessions and a one-sided 95%
upper bound of at most 1% on false clears for independent busy sessions.
With zero events this bound is `1 - 0.05^(1/n)`, requiring at least 299
such sessions. Multiple clips from a session count once for the bound.
Invalid-only sessions contribute no sample to it. With any false clear
the screen fails and the zero-event bound is omitted. Per-condition
tables give counts, errors, abstentions and bounds. Report sparse or
dependent strata explicitly. Never count synthetic observations toward
these thresholds. These numbers are proposed study targets, not an
established station limit. Changing them requires a new frozen profile.

Even a passing screen only prompts manual review of independence,
reference quality, fault cases, uncertainty and coverage. Keep physical
clear disabled until separately reviewed and explicitly qualified.
Publish only sanitized summaries, hashes and limitations.
