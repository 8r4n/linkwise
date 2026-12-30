# 22 December 2026 · WWVB timing for Julian to UCSD

## Decision

Use two decoded 60 kHz WWVB phase-code minutes on the same receiver
connection as the HF recording. The Starlink gateway checks the local
clock. A missing or invalid word excludes the visit. The Sounder never
substitutes host time or WWV for a missing WWVB reference. See the
[supervised verification procedure](../tools/hf-sounder/wwvb.md).

## Receiver evidence

An earlier ten-minute run decoded all ten UTC words from 17:46 through
17:55. The separate retune experiment checks whether elapsed time in
the received samples agrees with elapsed time on the decoded clock.
A negative result in the error column means fewer samples than expected
at nominal 12 kHz. The interval limit is ±50 ms.

| UTC words | Sample interval error | Interval check |
| --- | ---: | --- |
| 18:04 and 18:08 | −26.667 ms | Pass |
| 18:19 and 18:23 | −65.333 ms | Fail |
| 18:46 and 18:50 | −17.333 ms | Pass |

The second interval was 784 samples short despite 8,117 consecutive
packets. Arrival delay changed by only −2.092 ms. The packet counters
alone cannot locate the discrepancy. Preserve the failed observation.

The new supervised check decoded both minutes around 120.021 s of
40 m audio. All 7,594 packets were consecutive. The timing markers
were 2,879,792 samples apart, 208 fewer than nominal. Fitted arrival
delay changed by −25.334 ms. Seven Starlink offsets ranged from
−3.473 to +1.489 ms. Offline replay reproduced both labels, the
interval result, the audio digest and the converted peak. The observed
timing allowance was 83 ms. This leaves 167 ms for sources
of error still to be measured. This visit remains diagnostic.

## Conversion and modem checks

On one received background, conversion to 48 kHz exceeded full scale
even though the original passed the input checks. Half amplitude on the
floating-point analysis copy reduced the resampled peak from 1.35346
to 0.67673. The original digest stayed unchanged. Raw clipping and
derived overload still cause rejection. At a nominal +6 dB in 500 Hz,
digital injections recovered all three expected payloads. The background
alone yielded no matches. These are file tests.

All 49 Sounder and six WWVB decoder tests passed locally. The corrected
reverse exchange fixture in [PR 185](https://github.com/8r4n/linkwise/pull/185)
also passed the full 275-test modem run. The production modem was unchanged.

## Field status

The 18:35 UTC slot was excluded before keying. The campaign has zero
valid transmissions. Neither NVIS performance nor the presence of a
skip zone can be inferred. The controls in
[PR 184](https://github.com/8r4n/linkwise/pull/184) exercise a simulator
only. Physical PTT remains inhibited.

[Issue 180](https://github.com/8r4n/linkwise/issues/180) tracks receiver
qualification. A known timed input is still needed to bound the residual
delay across bands within the combined 250 ms budget.
[Issue 59](https://github.com/8r4n/linkwise/issues/59) tracks station
controls. The conducted test still needs independent evidence of power,
RF onset, release and the watchdog. No receiver audio or private station
details accompany these notes.
