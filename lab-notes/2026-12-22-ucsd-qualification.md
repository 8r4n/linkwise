# KK6UC receiver qualification · 22 December 2026

[Field campaign #180](https://github.com/8r4n/linkwise/issues/180) ·
[Sounder #182](https://github.com/8r4n/linkwise/issues/182) ·
[Reproduction guide](../tools/hf-sounder/qualification.md)

## Decision

**Packet continuity passed for the observed 40 m window. Autonomous
recording remains unqualified.** No audio or IQ was retained from UCSD.
The public browser, the offline file writer and the end-to-end production
recorder are separate evidence paths. No Julian equipment was keyed.

## Receiver and 40 m stream

The [KK6UC status page](https://kiwisdr.kk6uc.org/status) at 16:32 UTC
reported v1.902 with a connected folded multiband EFHW, zero good GPS
channels and zero fixes. The local host reported synchronized NTP with
a last offset of +1.886 ms and jitter of 1.435 ms. Those figures describe
the host. They do not measure the time error of the SDR ADC.

Firefox negotiated WSS. An initial observer attached but captured no
headers because of a browser-context type check. I discarded that attempt,
replaced the check with a byte-length check and repeated in a fresh session.
The second session used a 7.0985 MHz USB dial, 1,000–2,000 Hz cuts centered
at 7.1000 MHz, manual gain setting 50 and compression disabled. It closed at
16:36:11 UTC before the previously scheduled 20 m survey. The current survey
jobs were left intact.

| [Live 40 m transport](evidence/2026-12-22-sounder/kk6uc-40m-packets.json) | Result |
| --- | ---: |
| First and last message arrivals, UTC | 16:34:10.589 – 16:36:10.851 |
| Unsigned sequence range | 132–2952 |
| Packets and samples per packet | 2,821 × 512 |
| Samples and nominal duration at 12 kHz | 1,444,352 · 120.363 s |
| Missing, reversed, duplicated or malformed packets | 0 |
| Overload, full-scale samples and all-zero blocks | 0 |
| Median, 99th percentile and maximum interarrival time | 47, 167 and 366 ms |
| Arrival residual range after nominal sample pacing | 410.333 ms |

The browser read every SND message, including byte-order changes, before
playback resampling. Only packet metadata and aggregate quality counters
were retained. A complete sequence shows delivery at this interface.
It cannot rule out a sample loss upstream of packet numbering. Browser
timestamps alone do not establish the required absolute sample time.

## Independent clock check

After the scheduled 20 m visit released the receiver, I opened a separate
10 MHz USB session with 300–2,600 Hz cuts and fixed gain. I measured only
the 1,000 Hz, 1,200 Hz and total power levels in 5 ms bins. The session
closed at 16:41:14 UTC. The [transport check](evidence/2026-12-22-sounder/kk6uc-wwv-packets.json)
found 2,837 consecutive packets, or 1,452,544 samples. The final browser
poll included 121.045 seconds. This was a metadata observation. It was
not an accepted file from the 120-second recorder.

The [marker analysis](evidence/2026-12-22-sounder/kk6uc-wwv-time.json)
used the [NIST WWV and WWVH format](https://www.nist.gov/pml/time-and-frequency-division/time-distribution/radio-station-wwv/wwv-and-wwvh-digital-time-code).
The nominal 16:40 and 16:41 UTC minute boundaries had strong 1,000 Hz
markers at sample offsets 565,680 and 1,285,620. Their separation of
719,940 samples corresponds to **59.995 seconds**, one analysis bin short
of 60 seconds. Of the 57 expected short ticks in that minute, 54 met
the 10 dB contrast threshold. Both expected omissions at seconds 29 and
59 fell below threshold. The 1,200 Hz candidates failed the tone checks.

The apparent delays from median packet arrival timing were **158 ms and
153 ms**. These include the radio path, receiver filtering, buffering,
transport and host processing. They are neither a calibrated delay
correction nor an uncertainty bound. Minute labels use the synchronized
local clock. The experiment verifies relative timing over one minute
within the marker resolution. It cannot establish absolute UTC within
250 ms on an independently opened 40 m session.

## Recorder path

The [pinned client](https://github.com/jks-prv/kiwiclient/blob/4eb733e6b6147f7fbeb97ced64cdac029b202d18/kiwi/client.py#L160)
uses a plain socket for its handshake. The successful browser connection
used WSS. A direct HTTP client received 403 from the HTTPS status and
landing pages. This leaves the recorder endpoint unconfirmed.

The [offline test](evidence/2026-12-22-sounder/recorder-bench.json)
replayed synthetic big-endian blocks through the pinned audio handler and
WAV writer. All 1,444,352 samples matched in the clean case. Skipping
sequence 903 produced a playable WAV with 512 fewer samples. The new
listener check rejected that file. It compares the hexadecimal block log
and PCM frame count before linking a recording for scoring. It allows
one second of file-duration tolerance around the 120-second request.
The browser probe and the recorder use different transport and stop logic.

The 25-test Sounder suite passed with the local modem enabled. The
standalone JavaScript observer also handled synthetic browser events
and rejected a time-marker claim on a constant negative control.
The live runs used a private Firefox collector with the same packet
layout, polling metadata in batches. Raw diagnostic logs remain private.

## Julian clock verification · 16:49 UTC

The Julian station already used the
[Starlink GPS-backed NTP server](https://starlink.com/na/support/article/0873e885-831a-9f4e-4808-2838a28f2e69)
at `192.168.100.1`. The enabled, active `systemd-timesyncd` service
reported the system clock synchronized. Its last accepted poll at
16:33:47 UTC reported stratum 1, a normal leap indicator, +1.886 ms
offset and 6.160 ms round-trip delay. The two browser checks therefore
shared the same most recent NTP poll.

A separate read-only NTPv4 query at 16:49:01 UTC returned stratum 1,
a normal leap indicator, an estimated server-minus-host offset of
−1.318 ms and round-trip delay of 3.387 ms. The request and reply
timestamps matched at the originate field. The reference ID was zero.
Starlink documents the GPS time source. Instantaneous satellite lock was
not independently observed. Neither offset is a worst-case error bound.
No clock settings changed.

Use this clock for Julian event timestamps. Measure RF onset with the local
monitor and establish UTC for sample zero on the remote recording separately.
The Starlink clock cannot resolve remote buffering or date the UCSD samples
from packet arrival alone.

## Open requirements

Confirm the permitted automated client, dates, duration, concurrency and
retention terms with [KK6UC](https://kk6uc.ucsd.edu/contact/). Prove a
permitted unattended acquisition and release using that client. Match its
saved PCM to packet evidence, verify settings and overload flags, and
demonstrate an independent sample-to-UTC tie within the same recording.
Until then keep the autonomous field recorder disabled for this site.
Track the field decision under [#180](https://github.com/8r4n/linkwise/issues/180)
and implementation under [#182](https://github.com/8r4n/linkwise/issues/182).

## Automatic paired WWV calibration

[Implementation and replay](../tools/hf-sounder/qualification.md#automatic-wwv-calibration-at-ucsd)
· [Commissioning checklist](https://github.com/8r4n/linkwise/issues/180)

I tested two receive-only sessions with 10 MHz WWV on either side of a
40 m listening window. Each visit kept one WSS connection, 12 kHz mono
samples, manual gain 50 and USB cuts of 300–2,600 Hz. The target dial was
7.0985 MHz. The probes retained packet metadata, Starlink clock checks and
WWV tone powers. Neither retained UCSD audio or sent a Julian signal.
The software now checks the first marker before proceeding to the target
and rechecks both markers when committing a recording.

**Rejected first session.** At 16:54 and 16:57 UTC both WWV minute tones
and 18 of 18 short ticks passed. All 5,024 packet numbers were consecutive.
The browser wall time minus monotonic time spanned 28 ms, exceeding the
25 ms limit. Sequence 2572 had an isolated discrepancy of about 27 ms.
The cause is unresolved. A scheduling pause between clock reads can
produce this behavior. I kept the rejection and the limit. The revised
observer bounds each wall-clock read with two monotonic timestamps,
retries a spread above 3 ms at most twice and fails on an unresolved pair.

**Repeat passed the relative timing checks.** The new browser adapter
opened the second session and released it at 17:02:13 UTC. Offline replay
with the final code also confirmed both retune flags and the first marker.
[Results for both visits](evidence/2026-12-22-sounder/kk6uc-wwv-bracket.json)
include hashes of the private traces. The repeat had 5,101 consecutive
packets from 127 through 5,227, including 2,859 target packets. The clock
spread was 3.5 ms. No overload, full-scale sample or all-zero block was
observed.

| Measurement | Before | After |
| --- | ---: | ---: |
| WWV minute, UTC | 16:59 | 17:02 |
| Starlink server minus Julian, ms | −0.777 | −1.021 |
| NTP round trip, ms | 4.583 | 3.873 |
| WWV tone contrast, dB | 30 | 26 |
| Short ticks passing | 9 / 9 | 9 / 9 |
| Global marker sample | 297,780 | 2,457,600 |
| Apparent delay adjusted for station clock, ms | 148.553 | 144.479 |

At the planned center time of 17:00:30 UTC the interpolated effective
delay was **146.5 ms**. The two markers were 2,159,820 samples apart,
or 179.985 s at 12 kHz. The 15 ms shortfall is within the 50 ms screening
limit. It cannot distinguish sample clock error, marker estimation error
and changes in propagation. The first target sample mapped to 16:59:39.828
UTC on the WWV timeline. Reported arithmetic precision exceeds the 5 ms
tone bin resolution.

This visit measures a combined path, receiver and delivery delay. The
28 ms screening allowance excludes the independent residual bound. It
cannot establish the total uncertainty by itself. The listener remains
disabled for real UCSD audio pending the agreement and commissioning
checks in [#180](https://github.com/8r4n/linkwise/issues/180). The 34-test
suite passed with Firefox and the native modem. A synthetic 12 kHz recording
scored an exact frame using the calibrated time. Removing its calibration
file caused exclusion on replay. This verifies the software path only.

## WWV date and UTC verification · 17:16–17:21 UTC

**The decoded UTC labels agreed with Julian. Absolute ADC timing remains
unverified.** The [paired evidence](evidence/2026-12-22-sounder/kk6uc-wwv-epoch.json)
describes one visit, separate from the earlier 146.5 ms result. This
[diagnostic](../tools/hf-sounder/qualification.md#absolute-utc-comparison-at-ucsd)
did not create a field recording, transmit RF or alter survey timers.

At 17:15:19 UTC the receiver reported zero good GPS channels and zero
fixes. Julian was synchronized to the Starlink gateway. Four fresh
stratum-1 replies showed server-minus-host offsets from −0.836 to
−0.134 ms. A separate check at 17:18:31 UTC showed +0.393 ms with a
3.983 ms round trip. These samples check clock agreement at their own
epochs. They do not establish a bound on the gateway's bias against UTC.

The observer offset the USB dial by 1 kHz below WWV to measure both
sidebands of the 100 Hz time code. It then listened at 7.0985 MHz USB
and returned to WWV. The same connection delivered 7,890 consecutive
packets, sequence 131 through 8,020, including both retunes. No full-scale
samples, overload flags or all-zero packets appeared. Only packet metadata
and tone powers were retained. The browser released UCSD at 17:21:13 UTC.

**Decoder development.** The initial amplitude test rejected both minutes.
The two sidebands sometimes changed in opposite directions. I developed
a transition detector on these data. Its thresholds and the paired
calendar check are exploratory. Each hour and minute decoded separately.
The 17:16 frame lacked year bit 52. The 17:20 frame lacked day bits 30 and
33 and two position marks. Combining the repeated date bits gave day 356
of 2026, or 22 December. No host date bits were substituted. Both minutes
agreed with the Starlink clock. The time code is common to WWV and WWVH.
The 1,000 Hz minute markers favored WWV over the 1,200 Hz WWVH tone.

| UTC marker | Clock-adjusted effective delay | Arrival of containing packet after UTC |
| --- | ---: | ---: |
| 17:16 | 157.2 ms | 178.2 ms |
| 17:17 | 152.9 ms | 185.9 ms |
| 17:20 | 161.9 ms | 176.9 ms |
| 17:21 | 156.3 ms | 226.3 ms |

The two full minutes yielded 56 and 55 of 57 expected second ticks above
threshold. Using the two decoded starts to map sample numbers to UTC
placed both end markers 0.83 ms early. This residual is below the 5 ms
bin width. It cannot establish submillisecond accuracy. Both ends also
contributed to symbol alignment. The first 40 m sample mapped to about
17:17:39.913 UTC. Its packet arrived on the host at 17:17:40.108 UTC.

**Sensitivity only.** Assuming no substituted samples, at most 12,012
samples/s, at most 25 ms host error and at most 25 ms marker error, the
calculated envelope for the nominal 120 s target runs from −196 to
+193 ms relative to the fitted timeline. These are scenario limits,
not a measured ADC uncertainty. The independent remote clock, signal
processing delay and local RF monitor have no verified combined bound.
Leave field scoring disabled until [#180](https://github.com/8r4n/linkwise/issues/180)
has an independent receiver timing check and the recording agreement.

**Checks against selection error.** I repeated the search across both
complete reference windows with the timestamps hidden. Maximizing
800 ms tone contrast for two markers 60 seconds apart within 50 ms
recovered the same four indices as the time-guided search. The calendar
and time decoder takes power bins and indices only. These checks used
the same data as development and share the broadcast and receiver path.

**Separate control at 10 MHz.** A fresh session checked the WWV minute
starting near 17:23 UTC. There were 2,283 continuous packets and 56
passing ticks out of 57. The decoder rejected the minute because bit 15
was ambiguous. I kept this rejection. The station clock cannot fill in a
missing bit. The receiver closed at 17:24:13 UTC, before the scheduled
40 m survey, which finished at 17:27 UTC.

**Separate control at 15 MHz.** After the survey released the receiver,
the same decoding rules found 57 passing ticks and 2,302 consecutive
packets in a fresh session covering 17:29–17:30 UTC. Symbols 15 through
31 were unreadable. Both [control results](evidence/2026-12-22-sounder/kk6uc-wwv-controls.json)
are rejected as standalone UTC decodes. The marker times in these two
records are station-assigned search times. The cause of the missing data
remains unresolved. Neither
control independently validates the paired decode. The receiver was
released before the next 20 m survey.

All 41 software tests passed with Firefox and the native modem enabled.
These include a one-minute clock error, contradictory and missing calendar
bits, reversed changes in sideband power, a queued target stream, packet
loss and checks against using the diagnostic for field scoring.
