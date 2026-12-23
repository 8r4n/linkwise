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
