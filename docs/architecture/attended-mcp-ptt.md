# Attended IC-7200 transmit control through MCP

**Implementation plan · 22 December 2026 · [Issue 189](https://github.com/8r4n/linkwise/issues/189)**

## Decision and scope

Develop an opt-in attended mode for one locally approved Linkwise burst.
An operator at the radio monitors power and RF and can remove station
power immediately. Use the existing manual switch to select a verified
dummy load for conducted tests. The attended design omits the proposed
external controller. Retain [the hardware guard prototype](https://github.com/8r4n/linkwise/pull/188)
for autonomous work.

This is a proposed change to the [station safety design](safety-security-reliability.md).
Review and document its narrower protection before enabling a physical
backend. Preserve the existing default denial of physical key-up. If the
review finds that the required release time cannot be met with a local
operator and software alone, stop at simulation and retain the hardware
requirement. This plan authorizes no transmission.

## What counts as release

The [IC-7200 manual](https://icomuk.co.uk/files/icom/PDF/productManual/IC-7200%20instruction%20manual.pdf)
describes PTT, modulation input selection and carrier suppression separately.
Stopping USB audio should reduce the intended SSB output. A keyed radio
can remain in transmit through silence and radiate again if audio resumes.
Track three independent facts for every attempt.

| Observation | Evidence | What remains unknown |
| --- | --- | --- |
| Audio stopped | Player ended, queued audio discarded on abort, device closed | PTT and RF state |
| Radio returned to receive | Fresh post-release CI-V RX replies and operator panel check | RF level at the load |
| RF dropped below the observed threshold | Operator observes the analyzer before, during and after the burst, recording settings and floor | Exact release time without a timed trace |

Store the three results separately. Label visual checks as operator
observations. Keep the machine RF verdict unknown without sensor evidence.
A command acknowledgment, an empty audio buffer or a zero meter display
cannot fill any missing result. Missing or conflicting evidence prevents
another burst and requires local review.

## Implementation sequence

### 1. Establish a read-only baseline

- Reproduce the [Hamlib PTT result](../testing/data/ic7200-receive-2026-12-14/controls.csv)
  under inhibition. The prior PTT route was disabled and reported
  `RPRT -11`. A separate receive watch obtained a CI-V RX reply.
  Demonstrate reliable readback on the selected interface, including
  disconnected, delayed, malformed and stale replies. Prove actual
  TX-to-RX transitions later on the conducted bench.
- Choose one station process as exclusive owner of the CI-V device.
  Prevent concurrent Hamlib, watch or terminal writers. Capture radio
  identity, VFO, frequency, USB sideband, DATA setting, modulation source,
  filter, split, offsets and power setting. Verify USB-only modulation,
  VOX off and no other playback streams. Keep receiver browser audio off
  the transmitter codec. Hold if any required state is unavailable.
- For bench review, record load and wattmeter ratings, calibrated power
  ceiling, SWR stop limit, analyzer sensitivity, operator stop coverage
  and maximum release time. The earlier 25 W tune and ambiguous 30 W
  response do not set an operating limit.

**Exit** — repeatable readback and a reviewed station profile. No RF.

### 2. Implement an exclusive attended session

- Add a distinct attended backend to `rust/src/radio/`, selected explicitly
  at startup. Reuse the [one-use permit design](https://github.com/8r4n/linkwise/pull/184)
  in `rust/src/mcp.rs` and the [PTT contract](mcp-interface-design.md).
  Leave raw CAT writes, repeat scheduling and autonomous mode unavailable
  on this route. No direct serial or shell keying by the MCP client.
- The local operator arms one short window. Bind the lease to the radio,
  approved audio device, tested configuration, power cap, fresh payload,
  exact waveform digest and time window. Fail closed on a changed device,
  expired authority, stale heartbeat or audit failure. Consume the permit
  and persist a restart lockout before the first possible assertion.
- A small supervisor separate from MCP owns the serial port, release
  timer and playback process. Use a monotonic deadline that no heartbeat
  can extend. Require fresh heartbeat and audio progress. Allow stop
  without a permit, including during a blocked audit or player operation.
  A crashed client must leave the supervisor able to release the radio.
- Model one pass through idle, locally armed, permitted, keyed, playing,
  releasing and closed. On any uncertainty enter a latched fault state.
  Require a new local arm for every subsequent session. Never queue a
  retry, tune cycle or catch-up transmission.

**Exit** — one request produces at most one simulated burst. Replay and
restart tests cannot create a second assertion.

#### Jetson AGX Xavier watchdog and recovery

Use the onboard Tegra watchdog for host recovery. NVIDIA documents a
[system reset on watchdog expiry](https://docs.nvidia.com/jetson/archives/r35.7.0/DeveloperGuide/SO/JetsonAgxXavierSeries.html).
The [station inspection](../../lab-notes/2026-12-22-attended-mcp-plan.md#jetson-watchdog-inspection)
found a 120 s device-tree timeout. Actual reset timing remains unmeasured.
The kernel can keep servicing the timer while MCP stalls. A host reset
cannot establish that the separately powered IC-7200 released PTT.

- Leave watchdog ownership and configuration with the host. Keep the
  watchdog device out of MCP and the station supervisor. Use passive
  diagnostics only during preflight.
- Keep the supervisor's short release deadline independent of host
  recovery. If control is lost, the operator stops station power
  immediately without waiting for a reboot.
- On restart, inhibit keying and discard pending playback. Treat any
  interrupted session as release unknown. Require fresh RX readback,
  local panel and RF checks, incident review and a new one-use permit
  before another attempt.

### 3. Bound playback and handle faults

For the proposed level-1 frame, verify 258,048 samples at 48 kHz
(5.376 s) and an exact offline decode. Measure PTT lead, playback startup,
drain, postamble and receive recovery on the actual equipment before
allocating deadlines. The 6.2 s hardware prototype limit is provisional
for this design. Reject a waveform that cannot fit with measured margins.

On normal completion, close playback, request unconditional PTT release
and obtain fresh RX observations. On abort, immediately request release
and cancel playback in parallel. Neither action waits for the other or
for a log write. Keep the transmit route locked while the operator
confirms the panel and analyzer results. No confirmed release by the
deadline requires the local emergency stop and incident review.

| Fault to inject | Required response |
| --- | --- |
| Client crash, heartbeat loss, expired lease or stalled playback | Supervisor stops playback and requests release within the agreed bounds |
| Silent audio while PTT remains asserted | Record keyed state, request release and withhold success |
| Wrong output device, competing sound, altered mode or power | Reject before keying or abort and lock out |
| Lost CAT, stale readback or conflicting panel and analyzer evidence | Declare release unknown, alert operator and use the independent manual stop |
| Supervisor crash, host freeze or shared USB loss | Operator removes power if needed. Record the coverage gap and require deliberate recovery |
| Restart, repeated permit, concurrent stop and key-up, failed audit | Stop takes priority. No replay or automatic rearm |

A separate process shares host power, operating system and USB failure
modes. It cannot guarantee release after loss of the entire host. Test
destructive faults first against virtual devices and then with positive
hardware inhibition. Do not provoke uncontrolled RF to test a fault.

Test an MCP stall with the host healthy first. Verify the supervisor
releases the simulated PTT without a reboot. Qualify host recovery
separately in a maintenance window with transmission physically inhibited.
Identify who services the watchdog, measure expiry to reset and recovery
to a locked state, and check the reset cause. Verify that stale permits
and queued audio cannot survive restart. Record host recovery separately
from radio release. Leave recovery unqualified if the test is deferred.

**Exit** — automated fault tests and an inhibited rehearsal pass with
timestamped events, a recorded configuration revision and no unexplained
state transitions. Update operator documentation and audit schemas.

### 4. Qualify on the dummy load

Use the [bench worksheet](../../tools/ic7200-qualification/bench.md)
and obtain a separate conducted authorization. With power off or
confirmed RX, verify the load route, ratings, amplifier bypass, instrument
protection and manual power stop. Never switch the load under RF.

First check quiet with PTT released, then test the keyed, silent state
under a bounded authorization. Verify that silence does not cause the
software to report RX. Under a fresh authorization test one known frame.
Log forward and reflected watts, analyzer settings and detection floor,
panel state, audio events and CI-V replies. A visual observation cannot
establish a millisecond deadline. Mark missing measurements unknown.
Retain independent timed evidence requirements for [#49](https://github.com/8r4n/linkwise/issues/49)
and [#59](https://github.com/8r4n/linkwise/issues/59).

**Exit** — the reviewer either accepts the documented residual risks for
a separate attended reception check or keeps physical field use blocked.
This stage cannot qualify autonomous operation.

### 5. Decide whether to schedule Julian to UCSD

Check MCP readiness before interrupting the 20 m watch. Reserve a fresh
permitted UCSD window only after the bench decision. For the proposed
40 m check use 7.098500 MHz USB with a 7.100000 MHz signal center only
if locally clear and authorized. Confirm the antenna route, match,
approved power, station identification and emergency stop. Use a new
frame ID. Any missed slot expires.

Use [WWVB before and after](https://github.com/8r4n/linkwise/pull/186)
with Starlink as a local clock cross-check. Require live receiver samples,
continuous audio, at least 30 s of background on each side and a full
recording review. No transmission means background only. Keep visual-only
runs [unscored](https://github.com/8r4n/linkwise/pull/187).

A scored K1 run still requires the independent local RF monitor recording,
verified onset and release, two valid WWVB words, interval and arrival
changes each within ±50 ms, and a documented combined uncertainty no
greater than 250 ms. Track the unresolved receiver bound in
[#180](https://github.com/8r4n/linkwise/issues/180). A single missing
decode cannot establish a skip zone. After the window confirm RX, close
the session and restore the prior receive watch only after matching
readback and exclusive device handoff.
