# 23 December 2026 · Attended MCP transmit backend

**Receive-only station run.** The antenna remained connected. No live
profile was installed. No RF, key-up, tuning or UPS command was requested.
The operator specified maximums of 25 W and 3:1 SWR. These are limits,
not measurements or permission to transmit. The two automatic returns
during [lamp trials](https://github.com/8r4n/linkwise/pull/197) preclude
relying on the UPS for sustained inhibition.

## Device observations

At 21:27:50 and 21:28:21 UTC the IC-7200 read back receive on
14.105 MHz USB, filter 2. The audio playback device was closed.
Later query-only inspections returned model 76 hex, DATA off, VOX
and compressor off, USB selected for both modulation sources, automatic
tuning off, dial lock off, power code 0076 and USB gain code 0239.
These raw codes give no calibrated power reading. The radio rejected
the split query. The attended procedure therefore requires a local
panel check of split, active VFO and RIT. The current frequency and
dial lock setting also differ from the proposed 40 m profile.

## Engineering results

[The attended build](../tools/attended-ptt/README.md) uses its own
CI-V owner and no rigctld keying route. The operator terminal, durable
lockout and release supervisor are separate from the MCP process.
General CAT writes are unavailable. Each approved attempt requires
fresh local arming. Recovery records the operator review and retains
spent approvals and frame IDs. The automatic physical RF verdict stays
unverified. The local operator must be able to remove power independently
if host, bus, controller or radio communication fails.

| Offline exercise on the Jetson | Result |
| --- | --- |
| Rust radio tests with the attended feature | 21 passed, including cancellation of an in-flight request |
| Station integration | 14 passed plus the separately run managed virtual BW500 transfer |
| Attended tests with the Rust MCP binary | 25 passed, including pseudoterminal CI-V and a virtual playback device |
| Production audio helper | Compiled with ALSA and warnings treated as errors. No hardware playback |
| Level-1 frame | 258,048 mono samples at 48 kHz, 5.376 seconds, exact scaled decode offline |

The first virtual run exposed a missing poll timer initialization. A
later run exposed a socket teardown race in the test harness. Both
were corrected before the final suite. The tests cover uncertain
assertion, late or missing RX replies, stuck PTT, interrupted MCP,
lost heartbeat, stale permit, meter trips, dead player, stalled audio,
competing stop and lockout recovery. The virtual player cannot establish
real ALSA latency or RF delivery. The 300 ms silent and 6.2 s frame
budgets are provisional software settings.

A review found that a failed second release could leave an earlier
successful record available for acceptance. A separate completion
record now requires a clean session finish. The regression test
exercised a first release followed by stuck PTT and confirmed that
the earlier result cannot qualify. Any nonzero forward meter code
sampled in the silent trial now trips release. The final suite passed
on Python 3.8 after correcting two incompatible test context managers.

## UCSD receive-only control

On 23 December one supervised receiver channel stayed connected across
two WWVB references and a 40 m visit. The IC-7200 still reported RX on
14.105 MHz USB, filter 2, at 21:48:37 and 21:51:10 UTC. The station
playback device was closed at both checks. Browser audio went only to
a muted virtual output. Audio, raw traces and private settings remain
local. The default Rust build also passed its offline Cargo check.

| Measurement | Observed |
| --- | --- |
| KiwiSDR dial and passband | 7.098500 MHz USB, 300–2600 Hz, manual gain 50 |
| Interpolated start | 21:47:09.820 UTC |
| Retained 40 m audio | 2,813 blocks, 1,440,256 samples at 12 kHz, 120.021 s |
| Full visit | 7,735 sequential packets, no flagged clips or silent blocks, both retunes confirmed |
| WWVB words and apparent arrival delays | 21:46 UTC at 173.231 ms and 21:50 UTC at 163.491 ms |
| Starlink stratum 1 | Seven checks, offsets +1.142 to +3.796 ms, maximum network delay 9.721 ms |
| Interval check | Delay change −9.740 ms and sample slip −31.333 ms, both within 50 ms |

The observed timing allowance was 80 ms. It excludes the unresolved
absolute offset. The apparent delays include propagation, processing
and network transport. Packet order alone cannot prove UTC at the ADC.

For the first 120 whole seconds, integrate bins 1250 through 1749 of
each one-second Hann-windowed FFT of the original audio. Normalize for
window energy and one-sided power, with 32,768 counts RMS as the
reference. The median 500 Hz band level around 7.100 MHz was −48.81
dBFS, with the 10th and 90th percentiles at −49.38 and −48.10 dBFS.
This includes any channel activity and has no antenna-input calibration.

The longest packet arrival gap was 426 ms. No packet number was
missing. A full offline BW500 decode found zero exact matches to the
unused reference, which was retired after this control. Julian sent no
frame. This control supplies no link SNR, path delay or skip-zone verdict.

The operator reported manual calibration and readiness at the controls.
The last reported load was the antenna. The calibration values and
conducted release records for this new backend were unavailable.

## Remaining evidence

Keep [#189](https://github.com/8r4n/linkwise/issues/189) open for the
attended bench. Record load and meter ratings, calibrated power,
SWR and audio settings, analyzer threshold and approved release time.
The bench needs separate authorization for the silent and frame tests.
Require observed PTT return, independent RF cessation and a deliberate
review before deciding on a field window. Independent timed RF evidence
and the receiver timing bound remain under
[#49](https://github.com/8r4n/linkwise/issues/49),
[#59](https://github.com/8r4n/linkwise/issues/59) and
[#180](https://github.com/8r4n/linkwise/issues/180).
