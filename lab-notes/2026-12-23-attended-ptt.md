# 23 December 2026 · Attended MCP transmit backend

**Receive-only station run.** The antenna was connected during the UCSD visit. No live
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
The antenna was still connected at that time. The calibration values and
conducted release records for this new backend were unavailable.

## Attended bench preflight after the receiver visit

The operator subsequently reported disconnecting the antenna, selecting
a rated dummy load, bypassing the amplifier and attending with meters,
an analyzer and manual power stop. This updates the earlier load report.
Neither CAT nor the software can independently identify the connected
load. The operator reported manual calibration. No numeric calibration
record was available to the software at preflight.

The attended binaries and four Python
modules were installed under root ownership on the Jetson. The existing radio server was unchanged.
No boot service, live profile or waveform was installed. File comparisons
and ownership checks passed. Starting the new MCP transport without an
armed supervisor refused the connection and exited with status 2. The
25 attended tests passed again using the installed modules and binary
with virtual devices. This repeats the earlier suite. Three distinct
file-only level-1 references each decoded exactly before gain scaling.

The physical IC-7200 reported RX on 14.105 MHz USB, filter 2, with dial
lock off at 21:53:07 and 21:55:20 UTC. Between these readings, ten groups
of three CI-V PTT queries with 25 ms spacing returned RX throughout.
The elapsed minimum, median and maximum were 109.500, 111.576 and
111.904 ms. This measures the readback portion in steady receive. No
release command or TX transition was involved.

### Receiver configuration

At the operator's request the radio acknowledged split off, a change
to 7.098500 MHz and dial lock on between 21:56:04 and 21:56:06 UTC.
The follow-up readback confirmed USB filter 2, lock on, PTT off, VOX
and automatic tuning off and an idle tuner. USB playback stayed closed.
The split query was rejected again. The operator confirmed the panel
settings but did not identify the active VFO by name. These three settings were applied over CI-V, separately
from the MCP transmit path. No tuner cycle was requested.

The operator clarified that no code-to-meter calibration was recorded.
The local Hamlib 4.7.2 IC-7200 source at rigs/icom/ic7200.c lines 65–95
lists nominal meter codes 95 at 25 W and 120 at 3:1 SWR. The power
control setting is a separate value. A model table cannot establish
the actual forward power or SWR of this unit. Keep the instrument
observations separate from model data.

### MCP readback and qualification hold

At 21:57:55 UTC the installed client made three `radio_get_ptt_state`
calls through the installed MCP binary and a temporary read-only socket
adapter. Each request made a fresh physical CI-V query. The adapter
accepted only PTT reads. All three returned receive, with round trips
of 46.130, 46.547 and 55.934 ms. The watchdog flag was false. The
station remained on the locked 40 m dial with playback closed. This
exercise did not enter the supervisor's armed state.

The operator reported 50 W when asked about both instrument ratings.
Individual ratings, analyzer threshold and an approved release time
remain unresolved. The proposed 500 ms limit was not accepted or
tested. The operator was at the radio without access to the Jetson
terminal required for local arming and review. The station remained
unarmed and the dummy load remained the last confirmed connection.
No PTT request, RF output test, UPS operation or field visit followed.
The operator interface is tracked in
[#201](https://github.com/8r4n/linkwise/issues/201).

### Field readiness check

At 22:00:00 UTC a fresh CI-V query confirmed receive on 7.098500 MHz
USB with filter 2 and dial lock on. Playback was closed. No armed
operator socket or transmit profile was present. The dummy load was
the last reported selection. The manual switch has no remote readback.
At 22:00:15 UTC the UCSD status page reported an active receiver with
its antenna connected and four of four channels occupied, all marked
preemptible. Only the status page was queried. No receiver channel was
reserved, no frame was sent or recorded and no path result was scored.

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
