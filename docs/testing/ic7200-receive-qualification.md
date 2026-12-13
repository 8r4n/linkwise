# IC-7200 receive-only characterization, 13 December 2026

The native ARM64 candidate read frequency, mode, filter width and several
Hamlib levels from the connected Icom IC-7200. The selected VFO was unreadable,
and the configured PTT-disabled backend did not provide PTT readback. Five
repeated state responses retained these missing fields explicitly. Four
input-only audio recordings were completed across five recording attempts;
only the first clip has an independent listening label.

This report characterizes a particular receive-only configuration. It does
not establish balanced RF occupancy accuracy, calibrated RF meters, an
independent physical transmit interlock, fault-safe release or transmit
qualification. [Issue #48](https://github.com/8r4n/linkwise/issues/48) tracks the
characterization; independent inhibit/fault recovery and conducted commissioning
remain [#49](https://github.com/8r4n/linkwise/issues/49) and
[#59](https://github.com/8r4n/linkwise/issues/59).

**Issue #48 remains open:** the receive readback and occupancy evaluation are
recorded, but its hardware transmit-inhibit requirement is unestablished.
Software-route isolation does not complete that clause.

## Candidate and operating boundary

| Item | Recorded configuration or limit |
| --- | --- |
| Transceiver | Icom IC-7200 |
| Transceiver firmware | **Unknown**: the operator did not know it and the inspected backend did not expose it |
| Host route | Native Linux ARM64 on the Xavier; no guest device passthrough used |
| Linkwise source | `f72f39f2c6b1967efadaed74935472d019b4b66e` |
| Reported CLI version | `linkwise 0.1.0` |
| Installed CLI SHA-256 | `b437db0c3a728998d94cb79d7ca7a2738399ca5d75a7b58bf1c0860ae7c34d01` |
| Hamlib | 4.7.2; IC-7200 backend model 3061 |
| Audio input | Named ALSA USB Audio CODEC input; PCM16LE, 48 kHz, two channels; analysis channel zero |
| Independent physical transmit interlock | **None**, confirmed by the operator |
| Qualification application keying route | Inhibited by the reviewed configuration and read-only tool boundary; no independent fault qualification claimed |

The reviewed profile selects Hamlib PTT/DCD `None`, disables automatic power
actions and serial control-line assertion, and forces Linkwise CAT writes off
with an empty enabled-control list. The observer permits only the five radio
read tools; the audio utility captures input without playback. No radio-control
write, tune, PTT request or audio playback was requested by these qualification
tools. This application boundary is **not** a physical interlock or independent
measurement of actual RF output/PTT. In particular, failed PTT readback cannot
be turned into a positively observed receive state.

See the [runtime build/profile procedure](../runtime-build.md),
[MCP observer boundary](../../tools/ic7200-qualification/observe.md), and
[capture/occupancy utilities](../../tools/ic7200-qualification/README.md).
Private raw receipts retain device/network identities and local deployment
paths; those fields and the raw off-air WAV recordings are not published here.

## CAT capability and readback results

The [public CAT summary](data/ic7200-receive-2026-12-13/cat-summary.json)
retains per-sample timings, response ages, typed values, public-safe raw
field/API errors and SHA-256 hashes of the original private receipts. It
excludes raw RPC identifiers, deployment paths and network/device identities.
The timestamp-valid hardware observer run lasted from **23:25:41.747743 to
23:25:48.610817 UTC**. All inventoried descriptors were non-writable. A readable
catalog entry and an actual successful read are reported separately below.

| Control | Catalog / actual read | Observed value and interpretation |
| --- | --- | --- |
| Frequency | Readable / successful | 15,000,000 Hz |
| Mode | Readable / successful | USB |
| Passband | Present in state / successful | 2,400 Hz |
| VFO | Unsupported or unreadable / not attempted | Unknown; no VFO value inferred from defaults or cached state |
| RFPOWER | Readable / successful | Normalized setpoint 1.0; **not measured RF output** |
| PTT | Advertised readable / read failed | `RPRT -11`; state field null with an error, not false/released |
| `level:AF` | Readable / successful | 0.00392157, backend level units |
| `level:SQL` | Readable / successful | 0.0; this is not independent proof of a clear RF channel |
| `level:RF` | Readable / successful | 1.0, backend level units |
| `level:AGC` | Readable / successful | 2.0, backend level token/value |
| `level:STRENGTH` | Readable / successful | -11.0, Hamlib receiver-level units; no RF calibration established |
| `level:ALC` | Readable / successful | 0.0 in receive; no transmit-meter qualification |
| `level:SWR` | Readable / successful | 1.0 in receive; no loaded/transmit SWR measurement claimed |

The catalog's numeric range metadata did not cover every returned value:
AGC advertised 0..0 while returning 2.0; STRENGTH advertised 0..60 while
returning -11.0. These descriptors are backend metadata, not a qualified
calibration or assurance that all values lie in their stated ranges. The
radio information field contained the literal string `None`; it did not
supply firmware or a reliable identity readback.

Five of five repeated state requests returned timestamp-usable **partial**
snapshots. Each contained frequency 15,000,000 Hz, USB, 2,400 Hz passband,
RFPOWER 1.0 and an unknown PTT field with its error. Request latency ranged
from 156.623 to 162.023 ms; calculated response age ranged from 21.388 to
25.562 ms. These ages use the server's response timestamp and are not
independently verified per-field hardware ages. Linkwise stamps a snapshot
after querying its fields; its process-local revision does not detect every
external controller change. All observer samples withheld channel-clear.

The earlier observer pilot is retained privately rather than counted as a
successful run. Python 3.8 initially rejected the Rust server's nanosecond
RFC3339 timestamps. The parser was corrected to truncate excess fractional
digits downward to microseconds, preserving the raw timestamps; the later
run above provides the valid response-age evidence. No stale/failed result
was promoted to a usable value to repair the pilot.

## Receive audio and independent labels

The recorder used input only. Completed WAVs each contain 192,000 frames:
four seconds of stereo PCM16LE at 48 kHz. Capture-tool timestamps and completed
file headers are retained; the capture tool does not independently verify
the radio's tuned context, gain calibration or continuity beyond its own
recording diagnostics.

| Attempt | UTC start | Outcome | Independent label |
| --- | --- | --- | --- |
| Preflight 01 | 23:10:11.590124 | Complete, four seconds | Busy: audible radio activity |
| Preflight 02 | 23:10:15.706171 | Failed immediate reopen: device/resource busy; no completed WAV | None |
| Spaced 01 | 23:14:50.382486 | Complete, four seconds | None |
| Spaced 02 | 23:14:54.693599 | Complete, four seconds | None |
| Spaced 03 | 23:14:58.990839 | Complete, four seconds | None |

The attempted-capture denominator is **five**, with **four completed** and
**one failed**; the failed attempt is not hidden or relabeled clear. No gap
was reported by the recorder in the four completed files. That diagnostic
does not replace independent end-to-end signal/continuity qualification.

The operator listened to Preflight 01 before seeing an estimator prediction
and identified recognizable radio activity. That supplies one independent
**busy audio-domain** label for that exact four-second WAV. The operator
suggested a possible NIST timing signal; station identity is **unconfirmed**.
This identification is not used as a known transmitter, decoded payload,
propagation result or source of clear-channel ground truth. The label does
not apply to the three later clips.

| Completed clip | Exact WAV SHA-256 |
| --- | --- |
| Preflight 01, independently labeled busy | `309551c9b0f928f4c401a7773b9c6c34c15e42875f26508d73ebcb456e46bed4` |
| Spaced 01, unlabeled | `20b48a8a15b422499e2f036bd8c2928a2759d4f4798b6b43552e61a04d4d4826` |
| Spaced 02, unlabeled | `32d03b7ba7b55da0c6e72d76ed65a58b1c40e8f4b7ad499b9676a7cbefe69f52` |
| Spaced 03, unlabeled | `39780ef9fb72c4527090c778fe749a241e15c0bd3087f6712388951a426ced66` |

The successful CAT observations occurred later than these captures. They
cannot establish contemporaneous frequency/mode/gain context for an earlier
recording retroactively. Unverified context and absent independent labels
must remain explicit in the physical occupancy evaluation.

## Physical occupancy evaluation

The [physical manifests, retained reports and provenance](data/ic7200-receive-2026-12-13/physical/README.md)
keep `clear_assessment_supported=false`. The all-attempt report evaluates the
five attempted captures at the fixed historical time **23:15:04.029821 UTC**,
one second after the final recording. It returns **five unknowns**, all with
`channel_clear=false`; **five captures are rejected** and **four labels are
missing/rejected**. Only the independently reviewed first clip supplies a
busy truth label. Four observations are older than the five-second profile
limit; the last clip is one second old but has unverified capture-time context.
The failed reopen remains in the denominator with no WAV.

The [separate labeled-clip replay](data/ic7200-receive-2026-12-13/physical/labeled-report.json)
evaluates Preflight 01 at one second of age, isolating missing capture-time
gain/squelch/CAT context from staleness. It still returns unknown, not clear,
despite its -28.445789379 dBFS audio RMS and independent busy label. No gain or
context assertion is invented to make this clip eligible. Its labeled matrix
is one busy truth yielding one unknown prediction, with no observed clear
decisions. A zero false-clear **count** here is not an estimated false-clear
rate or evidence that busy activity was successfully classified.

Raw WAV files remain private. Their exact hashes, derived features, timestamps,
ages, failures and independent labeling scope are public. Reproduction of
these physical reports requires authorized access to the matching originals;
the independently reproducible synthetic corpus below is separate. No quiet,
muted or unlabeled audio is promoted to RF-clear ground truth.

## Actual backend process disconnect/recovery

The second hardware observer run lasted **23:30:13.794242 to
23:30:39.931841 UTC**. The foreground Hamlib backend process was deliberately
stopped and restarted under the same reviewed configuration while Linkwise
continued polling. This was a **process interruption**, not physical USB
removal, a frozen radio, or an independent watchdog/interlock trial.

| Sample indices, zero-based | Samples | Observed result |
| --- | ---: | --- |
| 0-2 | 3 | Timestamp-usable partial snapshots before interruption |
| 3-20 | 18 | Unavailable; `RADIO_UNAVAILABLE: no radio state fields could be read` |
| 21-23 | 3 | Fresh partial snapshots after backend restart |

Every unavailable sample had `usable_values=null`; none reused the preceding
success. All **24** samples reported occupancy unknown and withheld
channel-clear. The six usable snapshots before/after interruption retained
15,000,000 Hz, USB and 2,400 Hz passband; PTT remained null with its explicit
error. Their response ages ranged from 14.299 to 26.847 ms. The
[per-sample public receipt](data/ic7200-receive-2026-12-13/cat-summary.json)
retains errors and timing instead of replacing failures with earlier values.

The temporary backend was stopped after the trials, releasing its listener
and serial ownership. Receive capture processes were not left running.

### Final read-only validation

A final observer run from **23:33:48.198939 to 23:33:52.438407 UTC** returned
three of three timestamp-usable partial snapshots: 15,000,000 Hz, USB and
2,400 Hz passband. The expected PTT `RPRT -11` remained explicit; there was
no terminal observer error. Response ages were 14.484-17.487 ms. Occupancy
remained unknown and every channel-clear result was false. Its exact original
receipt SHA-256 is
`6a659172d4171e5aa07d7c93ec49e28db2e3e28ca426a9d8aa15c68c82ad00c5`;
the [public CAT summary](data/ic7200-receive-2026-12-13/cat-summary.json)
retains its three samples alongside the earlier runs.

The original observer receipts did not record an observer-script self-hash.
They remain unchanged; source-receipt and candidate-binary hashes are retained,
and a later tool hash is not assigned to earlier observations. Current observer
versions add their self-hash to future receipts. No per-field hardware health
or physical PTT state is invented from timestamp-valid partial responses.

### Controlled stale-response replay

The [recorded-envelope clock replay](data/ic7200-receive-2026-12-13/cat-stale-replay.json)
uses an actual hardware-response envelope at controlled evaluation times.
It accepts the inclusive 5,000 ms response-age boundary and rejects 5,001 ms,
60,000 ms, and a timestamp 2,001 ms beyond the permitted future-skew window.
Rejected replay cases retain no usable values, and all cases withhold
channel-clear. This validates the observer's timestamp gate; it is **not**
an independently measured hardware freeze or per-field stale-cache trial.

## Retained synthetic fault corpus

The [separate synthetic corpus](data/ic7200-receive-2026-12-13/fixtures/README.md)
contains generated known-stimulus WAVs and metadata faults, frozen at a virtual
evaluation time. It has **25 attempts: one busy, three clear and 21 unknown**;
20 captures are rejected, with no rejected labels. All 21 unknown results
withhold channel-clear. Physical and synthetic denominators are not pooled.

The known weak-tone stimulus deliberately exposes **one false clear** from
the simple energy estimator. This documents a limit rather than qualifying
an operational physical clear detector. Synthetic clear support is explicitly
synthetic-only; every report fixes transmit authorization and production
integration to false. [Generator and evaluation instructions](../../tools/ic7200-qualification/README.md)
retain exact source/profile/manifest/WAV hashes and independent truth labels.

## Acceptance disposition

The final offline suite passed **48 tests** on both the Mac (Python 3.9.6)
and native Xavier (Python 3.8.10). The retained synthetic corpus reproduced on
both hosts. These checks cover malformed/truncated and failed recordings,
changed hashes, stale/future context, independent-label handling, unavailable
catalogs, final-request connection loss, and rejection of unsafe PTT defaults.
They open no hardware. The final live observer check also returned three fresh
partial states and classified the expected PTT `-11` as unavailable telemetry,
without concealing a backend connection failure. Existing raw receipts are
preserved; they predate the new observer/capture self-hash fields.

| Issue #48 requirement | Current evidence / remaining integration |
| --- | --- |
| Radio/firmware/backend/audio provenance and supported/unsupported/stale CAT inventory | **Evidenced within the stated limits.** Hardware readback, supported/unsupported fields and software/audio route recorded; firmware remains explicitly unknown. Actual process interruption/recovery and controlled stale-response replay recorded. Response ages do not establish independent per-field hardware freshness. |
| Occupancy against independently labeled receive captures, with busy/clear/unknown, errors and age | **Evaluated, with a negative physical result.** Five attempts and one busy label retained; all physical predictions are unknown because their context/validity gates are not met. No clear ground truth, balanced RF accuracy or qualified physical clear detector. |
| Disconnect/stale/unsupported behavior; unknown withholds channel-clear; transmit path inhibited | **Partial: hardware transmit inhibit unestablished.** Unsupported VFO/PTT, 18 actual unavailable polls, six before/after partial reads and controlled stale replay retain explicit failures without old-value fallback. All observer/physical evaluations withhold clear. The reviewed application route is inhibited; there is no independent physical interlock or transmit/fault-release qualification. This remaining clause keeps #48 open; #49 tracks the independent inhibit/fault work. |

The reproducible conservative characterization is distinct from qualification
of a useful physical channel-clear decision. That follow-up is tracked in
[#73](https://github.com/8r4n/linkwise/issues/73): qualified contemporaneous
context, independent clear/busy labels and held-out physical evaluation.
The mere creation of a report or a successful command exit does not establish
those gates or authorize transmission.
