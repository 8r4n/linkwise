# 22 December 2026 · Attended 40 m reception check

## Evidence categories

**Correction on 23 December.** The only analyzer was an AA-600, isolated
from the transmitter during the subsequent dummy-load check. The operator
reported no available wattmeter and withdrew the 20 W reading. No independent
measurement substantiates the earlier report of RF release or power.
The station software did not assert PTT or play audio on this visit. Any locally operated check remains separate
from the scored K1 test. The Julian 20 m receive watch shut down cleanly
at 18:59:49 UTC for local control.

The UCSD status page reported zero GPS fixes at 18:57 UTC. Three local
Starlink checks were within 1.72 ms. The 18:59 WWVB phase word lacked
unique synchronization. The timed attempt closed before retuning and
produced no target audio.

## Investigation of the earlier timing failure

The [previous −65.333 ms interval](2026-12-22-wwvb-sounder.md) remains
excluded. Subtract nominal sample pacing from monotonic packet arrival
times. In adjacent 250-packet windows the largest fifth-percentile step
was +53.0 ms. Its boundary was 112 blocks into the 40 m recording.
Block 114 had 32.33 dB more power than the median block. The proximity
of the two observations warrants investigation. It does not establish
the cause, or prove dropped samples. Network and browser buffering can
also move arrival times. In the 18:46–18:50 visit the maximum arrival
gap was 6.064 seconds despite consecutive counters and a passing
WWVB interval. No timing correction was applied.

## Independent file checks

A fresh level-1 frame lasted 5.376 seconds. A complete native decode of
an earlier 120.021-second background found zero copies. A separate
working copy with the waveform digitally added at 54.237 seconds
decoded exactly once. A whole-recording waveform search located the
injection at 54.237 seconds on both saved backgrounds. These controls
do not establish propagation or receiver sensitivity. All 55 local
Sounder tests passed, including browser, native decoder and unscored
reception checks. The [procedure](../tools/hf-sounder/wwvb.md#separate-manual-reception-check)
describes timing exclusion and limitations.

## 19:07 UTC operator window

**Background control only.** The operator confirmed that no local
transmission occurred. The Linkwise stdio MCP with the rigctld backend
reported physical key-up disabled, no independent watchdog integration
and no simulated session. At 19:07:56 UTC the requested key-up was
denied by the backend before any device access. No radio command
reached the transmitter through MCP. The bench simulator was unused.
The score remains zero valid transmissions. No skip-zone conclusion
or path SNR follows.

The read-only station check confirmed receive, 14.105 MHz USB,
filter 2 and the expected width. A fresh watch started at 19:08:33 UTC.
The earlier watch was retained and the live status link updated.

[Issue 49](https://github.com/8r4n/linkwise/issues/49) tracks instrumented
release. [Issue 59](https://github.com/8r4n/linkwise/issues/59) covers
PTT permits. [Issue 180](https://github.com/8r4n/linkwise/issues/180)
tracks the remaining receiver timing evidence.

The 19:05 and 19:09 UTC words bracketed 120.021 seconds of audio
with 7,788 consecutive packets. The interval error was −17.333 ms
and fitted arrival change was +8.100 ms. Both passed the ±50 ms
screen. The observed allowance was 70 ms. Absolute timing remains
unverified. The operator requires MCP for future transmit control.
Check for a commissioned physical session and independent watchdog
before scheduling a new RF window or pausing the receive watch.

The native decoder found zero matching frames in the entire background
control, consistent with no transmission. The strongest alignment score
was 0.0793. The largest arrival step was +78.592 ms during the second
reference. This again shows why arrival behavior alone cannot establish
sample loss. The raw audio and private trace remain local.

## 23 December 2026 · Optional wattmeter readings

[Report 3.9](https://github.com/8r4n/linkwise/pull/196) treats measured
transmitter watts as optional. The [offline scorer](../tools/hf-sounder/campaign.md#interpreting-unmeasured-power)
records unmeasured watts as missing and can group trials by a separate
radio setting. The operator reported reconnecting the antenna to the
tuner after the [AA-600 sweeps](https://github.com/8r4n/linkwise/pull/204).
Tuned SWR remains unknown.

In generated WWV and WWVB fixtures the modem recovered the exact frame
with no wattage fields. An absent source confirmation, unverified release,
unarmed monitor or loss of continuity still excluded the observation.
These are offline results. No new on-air recording or transmitter action
was involved. The [bench investigation](https://github.com/8r4n/linkwise/issues/203)
remains open.
