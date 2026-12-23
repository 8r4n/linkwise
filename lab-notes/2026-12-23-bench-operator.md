# 23 December 2026 · Phone control of the attended bench

## Scope and limits

The operator reported the antenna disconnected, dummy load selected,
amplifier bypassed, instruments connected, panel settings checked and
a manual power stop available. Both the dummy load and meter were
reported rated at 50 W. The operator specified −70 dBm as the analyzer
quiet threshold and approved minimum radio power and a 500 ms limit
from the release request to three RX confirmations. These are inputs
to the trial. No analyzer trace is available to the software.

The operator ceiling remains 25 W and 3:1 SWR. For commissioning I
selected conservative raw trip thresholds of 83 for the forward meter
and 80 for SWR, corresponding to nominal 20 W and 2:1 in the Hamlib
4.7.2 model table. They are not calibrated observations of this device.
Any nonzero forward reading trips the silent trial. Review also
requires the operator's meter and analyzer observations.

## Measured and tested

- At 22:03:57 UTC the IC-7200 acknowledged the change from power
  setting 0076 to 0000. This is minimum output on the
  [IC-7200 command table](https://www.on5jv.com/_media/ic-7200-eng.pdf#page=118).
  It gives no measurement in watts. Readback stayed in RX on 7.098500
  MHz USB, filter 2, dial locked. The USB gain code was 0239. Both
  ALSA playback channels were on at −20 dB with the device closed.
- The two reference files each decoded exactly after scaling to one
  tenth of the original PCM amplitude. Each contained 258,048 samples
  at 48 kHz with peak absolute sample 1,638. The silent stage reserves
  the device without starting playback.
- The [phone interface](../tools/attended-ptt/PHONE.md) was installed
  separately from the default MCP server. Its worker accepts only
  dummy-load profiles. A phone cannot authorize a field attempt.
  Releasing the button, losing focus or losing the fresh hold cancels
  permission. Software cannot guarantee shutdown after host failure.
- A local Firefox practice completed a three-second hold and review.
  Several automated trials also aborted on stale or missing browser
  responses. No desktop trial establishes phone connectivity or RF
  release. The 350 ms active hold timeout is separate from the 500 ms
  hardware readback acceptance limit.

## Physical evidence

**Qualification failed.** The operator confirmed that the external
wattmeter indicated **20 W forward during the silent pulse**. The
phone also displayed a 20 W commissioning ceiling. The operator
explicitly distinguished the instrument reading from that limit.
The supervisor did not start playback. The external reading and the
internal meter code remain unreconciled. No cause has been established.

Reflected watts, SWR and numeric analyzer levels during and after the
pulse are unknown. The earlier report of 3 dB had no confirmed reference.
The −70 dBm value is the selected threshold. The operator later confirmed
a quiet analyzer by observation. No Linkwise frame was attempted.
Investigate [#203](https://github.com/8r4n/linkwise/issues/203) before
any further physical keying. Keep the antenna disconnected.

The operator reported pairing. No corresponding pairing event appeared
in the station's LAN practice log at that check. Keep the operator
interface under [#201](https://github.com/8r4n/linkwise/issues/201) and
the two physical trials under [#189](https://github.com/8r4n/linkwise/issues/189).

The phone screenshot showed the station page reporting a connection
or hold failure. The original server had no successful phone pairing.
The exact cause was unresolved. The updated page uses same-origin
HTTPS requests for both pairing and control, without a separate
WebSocket connection. The server logs page requests, authentication
and a practice receipt for comparison. The revised local browser test
completed the hold and review. All 38 offline tests passed against
the installed modules, including 25 original tests and 13 interface
tests with virtual hardware. The default MCP server was unchanged.
No physical keying, playback or antenna transmission followed these
offline checks.

### Confirmed phone and physical silent trial

The replacement HTTPS practice received a real handset connection,
continuous hold and review. The operator returned the matching receipt.
A separate single-use session paired the phone for the silent trial.
The installed client requested PTT through MCP on the selected dummy
load at 22:17:19 UTC. No audio start event occurred. The transmitter
reported TX and then a raw forward meter code of 0001. That tripped
the zero-code silent rule immediately. The release request occurred
87.826 ms after the key request. The raw code cannot be converted to
a measured wattage from this observation.

| Event from the monotonic supervisor log | Time |
| --- | ---: |
| TX readback after assertion request | 41.579 ms |
| First RX readback after release request | 41.787 ms |
| Second RX readback after release request | 87.880 ms |
| Third RX readback after release request | 133.382 ms |
| Completed three-read check after release request | 133.403 ms |

The CI-V release check passed within 500 ms. The silent trial failed.
A separate query at 22:17:25 UTC showed receive, minimum power setting,
forward and SWR meter codes 0000 and closed audio playback. The live
profile and waveform were removed. The persistent lockout remained.
Neither the actual RF duration nor an independent timed RF release
can be inferred from the CI-V timestamps.

The first trip led to a generic connection reset on the phone. The
follow-up software change retains the original trip, releases before
reporting the fault and allows only a nonqualifying incident review.
The revised suite passed 40 tests using virtual hardware, including
a regression for forward code 0001. The software also allows early
pairing to wait for the existing approval window. It cannot move that
window or extend the hold deadline.

At 22:19:03 UTC a fresh phone pairing completed release-only recovery.
The operator confirmed panel RX, audio stopped and analyzer quiet.
The software recorded the attempt as unaccepted and cleared the lockout
after fresh RX readbacks. The spent approval and frame ID remain
unusable. A later readback at 22:19:15 UTC confirmed PTT off.
