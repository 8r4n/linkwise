# Julian to La Jolla · One-way Linkwise HF test

**Interim report 3.7 and field procedure, 22 December 2026 · [Issue #180](https://github.com/8r4n/linkwise/issues/180)**

Can the [UCSD KK6UC KiwiSDR](https://kiwisdr.kk6uc.org/) recover a known
native BW500 frame from the Julian IC-7200? If it misses, can we distinguish
a short-path propagation gap from a station, receiver or decoder problem?

Use the [field report and plan](julian-ucsd.pdf) and [editable source](julian-ucsd.tex).
Start with the **40 m midday window** if background levels, regional foF2
and the operator checks support a trial. This extension of
[LW-MODEM-KIWI-001](../../rust/docs/kiwisdr-test-plan.md) does not authorize a
transmission, reserve a receiver or change the registered K2 campaign.

## Station diagram

[Page 2](julian-ucsd.pdf#page=2) shows the Julian control and power paths,
the choice of dummy load or antenna and the UCSD audio return. At 22:12 UTC the
Jetson detected the APC Back-UPS ES 550G over USB (`051d:0002`).
The solid USB arrow shows
status flowing to the Jetson. The proposed AC feed to the radio supply
and the untested HF path have dashed arrows. The [21 freeze simulations](https://github.com/8r4n/linkwise/pull/195)
exercised software recovery after restart. Physical power loss and RF
release remain unverified. At [19:07 UTC](https://github.com/8r4n/linkwise/pull/187)
Julian sent no frame. The recording provides a background control.

## UPS inspection and battery replacement

At 22:24:59 UTC the temporary NUT server listed both `load.off` and
`load.off.delay`. Linkwise returned `inspect_only`. No switching or
self-test command was sent. Both services stopped after inspection.
UPower subsequently reported 100% charge with the battery absent.
Two direct USB reads also showed utility present and battery absent.
See the [verification record](julian-ucsd.pdf#page=21).

The operator reported an order on 22 December. Confirm the APCRBC110
part on receipt. Installation and verification are pending. Keep
physical trials on hold until battery presence is consistent and
[issue 198](https://github.com/8r4n/linkwise/issues/198) is resolved.

## First receive survey

At 20:26–20:28 PST on 21 December 2026 (04:26–04:28 UTC on 22 December),
the KK6UC browser meter reported the following levels in a 500 Hz USB
passband. The [six-block summary](data/kk6uc-noise-2026-12-22.csv) and
[lab record](../../lab-notes/2026-12-22-ucsd.md#kk6uc-evening-noise-survey)
give the comparison frequencies and quality checks.

| RF center | Valid readings | P10 (dBm) | Median (dBm) | P90 (dBm) |
|---|---:|---:|---:|---:|
| 7.100 MHz | 150 | −96.62 | −94.90 | −92.60 |
| 3.550 MHz | 150 | −88.91 | −85.85 | −83.00 |

The 7.098 MHz median was 3.7 dB above 7.100 MHz. The 7.102 MHz
median differed by only 0.05 dB. The receiver sampled these channels
sequentially. Recheck for changing conditions and local activity.
No Linkwise burst was sent. Pages 6–7 preserve the original model.

## 40 m interim results through 09:26 PST

The [survey snapshot](data/kk6uc-hourly-20261222T1726Z.csv) covers thirteen
visits from 21:26 PST on 21 December to 09:26 PST on 22 December 2026.
Eleven visits are pending. Twelve primary blocks passed the checks.
The median of their 7.100 MHz medians was **−96.85 dBm in 500 Hz**.
The 00:26 block had a 1.014-second polling gap, above the one-second
limit. Its readings remain in the CSV and its revised SNR fields are blank.

The [revised public forecasts](data/kk6uc-snr-20261222T1726Z.csv) use each
eligible median and that hour’s modeled received power at 10 W. At 09:26
the SSN 75 estimate was +15.91 dB, down 3.16 dB since 08:26. The modeled
signal weakened by 1.51 dB and the measured background rose by 1.65 dB.
Use [interim mode](../../tools/kiwi_hourly.md)
to reproduce the calculation against the public December model.

**Hourly follow-up, 40 m only.** The station is scheduled for 24 hourly
attempts from 05:26 UTC on 22 December through 04:26 UTC on 23 December.
Each visit checks availability, then samples 7.100 MHz for 30 seconds
and 7.102 and 7.098 MHz for 15 seconds each. Allow five seconds to
settle after each tuning. Use USB cuts of 1250–1750 Hz with the dial
1500 Hz below each RF center. Release the slot and flag gaps or failed
attempts. The 80 m comparison below is a possible later attended trial.

## 20 m receiver background

The [initial visit](data/kk6uc-20m-20261222T1537Z.csv) on 22 December
at 07:37 PST measured **−93.60 dBm in 500 Hz** at 14.1065 MHz.
This is the RF center for the Julian watch dial of 14.105 MHz USB.
The 14.115 MHz tuning carrier lay outside the sampled passbands.

The [08:37 PST repeat](data/kk6uc-20m-hourly-20261222T1637Z.csv) gave
a primary median of **−95.00 dBm** from 144 valid readings. All three blocks
passed. At this cutoff 23 visits were pending.

Repeat the primary block for 30 seconds, then sample 14.1085 and
14.1045 MHz for 15 seconds each. Use the same USB cuts and settling
time as on 40 m. Start once an hour from 22 December at 08:37 PST to
23 December at 07:37 PST. Record 24 visits separately from the first
observation. No Julian band change or transmission is needed.

Use [kiwi_background.py](../../tools/kiwi_background.py) to check the
primary and comparison blocks independently. The combined plan will
report medians, primary percentiles, valid counts and missing coverage.
An S-meter survey cannot determine Linkwise SNR without a signal estimate.

## Earlier WWV checks through 17:30 UTC

**WWV agreed with Julian’s Starlink clock. Absolute sample timing at
UCSD remains unverified.** The receiver reported no GPS fixes. The
[paired time-code check](https://github.com/8r4n/linkwise/blob/5370ca62bd7c21fa792d19ae245401607524fb78/lab-notes/evidence/2026-12-22-sounder/kk6uc-wwv-epoch.json)
delivered 7,890 consecutive packets through a 40 m visit and two retunes.
Each frame supplied its own hour and minute, 17:16 and 17:20 UTC.
Combining the readable day and year bits gave 22 December 2026.
The search with station timestamps hidden found the same four markers.

The four effective delays ranged from 152.9 to 161.9 ms. Packet arrival
lags ranged from 176.9 to 226.3 ms. Neither isolates receiver hardware
delay. The earlier 146.5 ms estimate applied to a separate session.
The two end markers fell 0.83 ms early on the fitted timeline, below
the 5 ms analysis interval. This does not establish submillisecond accuracy.

The calculated range of −196 to +193 ms depends on a rate ceiling of
12,012 samples/s, continuous samples without substitution or reordering,
and at most 25 ms error each for marker identification and the host clock.
The [single-minute controls](https://github.com/8r4n/linkwise/blob/5370ca62bd7c21fa792d19ae245401607524fb78/lab-notes/evidence/2026-12-22-sounder/kk6uc-wwv-controls.json)
failed at 10 and 15 MHz due to missing time bits. Neither validates the
paired result. Verify time against documented receiver GPS timestamps or
an independently timed signal at the receiver input. Include local RF
monitor timing in the total uncertainty. No UCSD audio was retained and
Julian sent no test burst during these checks.

## WWVB as the primary time reference

The [UCSD visit](data/kk6uc-wwvb-20261222T1746Z.json) recovered all ten
UTC minutes starting at 17:46 through 17:55 on 22 December. The
[phase decoder](../../tools/wwvb/README.md) checked each time word
without correction or station clock input. All ten matched the
Starlink-synchronized clock. WWV independently decoded 17:57, 33 ms
early against the nominal sample timeline. The next WWV frame failed
framing. The 153.5 ms median effective delay belongs to that visit only.

For an approved window use a single continuous connection. At 59 kHz USB
place the 60 kHz reference at 1 kHz audio and retain complex tone sums.
Decode a full WWVB minute before the target and a fresh minute after it.
Avoid extended sequences at minutes 10–15 and 40–45. Check packet
continuity and both retunes. Compare to fresh Starlink samples. Use WWV
as a separate cross-check. The existing automatic WWV procedure remains
a separate diagnostic. The WWVB decoder is offline.

Record both delays and total uncertainty on the worksheet. Exclude a
failed check, an unverified bound or a combined uncertainty above 250 ms.
The public web receiver reported zero GPS fixes. Obtain KK6UC capture
permission, independent UTC sample evidence and monitored conducted RF
checks before a field attempt. The installed Linkwise MCP interface
[denies key-up](../../rust/src/mcp.rs#L356).

**18:04–18:09 UTC preflight.** Both WWVB time words passed on one
[continuous 40 m receiver visit](data/kk6uc-wwvb-40m-20261222T1804Z.json).
The two markers were 26.7 ms closer together than expected at 12 kHz.
The station and recording prerequisites above remained unresolved.
No Julian RF was sent. This observation has no propagation score.
See [lab notes](../../lab-notes/2026-12-22-ucsd.md#wwvb-before-and-after-the-40-m-visit)
for offline test results.

## Where skip is plausible

The [Julian town reference](data/kiwisdr-candidates.json) and a
[UCSD campus landmark](https://wstyler.ucsd.edu/directions/) give about
64 km at 250° true. A [subsequent terrain check](../../lab-notes/2026-12-22-ucsd.md#follow-up-terrain-check)
using Atkinson Hall as the receiver proxy found multiple obstructions
even from the high tie. Treat UCSD as a short HF path with obstructed
line of sight. Confirm the Kiwi antenna location and height with KK6UC. A [skip zone](https://www.cisa.gov/sites/default/files/publications/COMT%20Pre-Course%20Study%20Guide_v5_0.pdf#page=23)
occurs where the ground wave has faded and the first useful skywave lands
farther away. Distance alone cannot put UCSD inside one.

A single F-layer hop here would be nearly vertical. For a simple flat
reflector at 200–300 km the launch elevation is 81–84°. The ordinary-wave
frequency limit in that model is only about 1% above foF2, the vertical
F2 critical frequency. Use the [foF2 map](https://prop.kc2g.com/fof2/)
near 33° N, 116.9° W, rather than the [3,000 km MUF](https://prop.kc2g.com/about/).
See the [calculation and evening snapshot](../../lab-notes/2026-12-22-ucsd.md).

For later attended trials, listen for five minutes per selected channel on two days.
Record UTC, map time, nearby sounder coverage, noise, interference and
whether ordinary traffic is audible. Compare bands only in separately approved windows. A signal from a known nearby station is a better local
check than distant traffic alone.

| December window in Julian | First choice | Decision before an attended test |
|---|---|---|
| 10 am–1 pm PST (18–21 UTC) | 40 m | Prefer when regional foF2 is comfortably above the occupied RF frequencies near 7 MHz. If low, check 80 m. |
| 4–6 pm PST (00–02 UTC next day) | 80 m | Look for declining absorption while foF2 still supports the actual channel near 3.5–3.6 MHz. Check noise and match. |
| 6–8 am PST (14–16 UTC) | 80 m | Recheck foF2 and noise. If both bands look poor, defer RF. |

Use fresh data before and after each block. Mark stale, poorly sampled or
borderline estimates uncertain. The model omits magnetic splitting, other
layers, absorption and ground losses. Lower frequencies can suffer more
[absorption and noise](https://pmc.ncbi.nlm.nih.gov/articles/PMC6604107/).
A map can prioritize a window. Only a field observation can show reception.

## Freeze the Tree A sloper

Use the supplied EMCOMM III Portable field guide, page 2, layout A.
Keep the stock matching unit and full 73 ft wire from the low feed
(about 2½ ft) to the 25 ft tie. The feed is about 68 ft southwest of
Tree A at 225° true, so the wire rises toward 045°. Keep the 25 ft
counterpoise at 015° with about 22–23 ft on the ground. Photograph or
sketch actual heights, sag, choke, coax routing and ground conditions.

UCSD lies about 25° off the downhill wire axis in plan view. That angle
does not establish a null or a gain peak at 83° elevation. Keep geometry
fixed during comparisons. If later changing the return route or tie height,
change one at a time and repeat the baseline in comparable conditions.

1. Disconnect the radio and bypass the tuner. At the radio end of the
   deployed coax record resistance, reactance and SWR across each proposed
   occupied channel. The guide's 7.100 MHz values are worked examples.
   Leave its illustrative series components out of this baseline.
2. Remove the analyzer before tuning or transmitting. Verify the match
   presented to the radio at the actual operating frequency, with the
   station tuner if needed. Log forward and reflected power. A match
   alone cannot establish radiation efficiency or high-angle coverage.
3. Keep the amplifier bypassed. Use minimum necessary power, capped at
   the lowest applicable limit, including the [manufacturer's 25 W
   high-duty-cycle digital rating](https://chameleonantenna.com/products/cha-emcomm-iii-portable).
   Hold measured power fixed across paired trials. Verify site clearance,
   exposure limits and exclusion of people from the wire and return.

## Conduct the test in stages

1. **Confirm access.** Arrange capture terms, slot limits, operating
   antenna, permitted client and a stop time with [KK6UC](https://studentorg.ucsd.edu/Home/Details/21645).
   Check for masking, overload and local interference. Verify USB dial
   versus actual occupied RF, passband, sample rate, gain and continuity
   on uncompressed audio. Disable squelch and optional processing. Release
   slots at the deadline. Missing access leaves the UCSD question open.
2. **K0 offline and conducted checks.** Follow sections 9 and 14 of the
   parent plan, including [source verification](../../tools/kiwisdr-bench.py),
   gap and negative controls and replay through the intended conversion.
   On a suitable dummy load, verify the complete Linkwise playback and PTT
   path, clean monitored RF decode, manual stop and release. Record which
   software or operator keyed the rig. Review the [station safeguards](../roadmap/README.md)
   with the operator. Keep the receive-only MCP route separate.
3. **Operator review.** Before any on-air test confirm authorization for
   the [test purpose](https://www.law.cornell.edu/cfr/text/47/97.111),
   channel, [emission](https://www.law.cornell.edu/cfr/text/47/97.307),
   [digital code](https://www.law.cornell.edu/cfr/text/47/97.309),
   [identification](https://www.law.cornell.edu/cfr/text/47/97.119)
   and [power](https://www.law.cornell.edu/cfr/text/47/97.313).
   Use clear, documented test data. Listen locally and select a clear
   channel. Neither a past receive dial nor a guide example reserves one.
   Stop for interference, unsafe match, unexpected keying, failed release,
   loss of monitoring or expired permission. Verify return to receive.
4. **K1 at UCSD.** Freeze the source version, binary and waveform hashes,
   unique ID and expected bytes. Capture at least 30 seconds before and
   after one attended level-1 DATA burst under 20 seconds. Log actual UTC
   RF start and stop with an independent local monitor. Review the entire
   capture and resolve acquisition faults before any further block.
5. **Short-path comparison.** After a valid K1 window, propose one unique
   level-1 and one unique level-2 burst per selected band and window,
   each under 20 seconds, in separate calibrated UCSD visits.
   Keep the same recording margins. Repeat on a second day. Where both
   bands qualify, test both in the same window and reverse order on day two.
   Record UCSD, [R01 San Diego](data/kiwisdr-candidates.csv) (60 km, access unconfirmed)
   and [R02 KFS Omni](https://www.kfsdr.com/) (713 km) simultaneously
   with separate permissions. Verify independent feeds. Log missing controls
   and leave weaker comparisons inconclusive. Use distinct source frames
   across sessions. The bench generator repeats IDs on a fresh run.
6. **Score.** Hash originals, validate capture and RF evidence before
   decoding, then convert deterministically to 48 kHz mono PCM16. Run
   `linkwise decode-wav` on each recording and compare level, control and
   complete payload including padding within the expected time window.
   Keep acquisition, exact frame recovery and exclusions separate.

## Interpret the result

| Observation | Decision |
|---|---|
| UCSD recovers an exact frame with local RF confirmation | One-way success for that band and time. Repeat on a separate day before proposing K2. Propagation mode and two-way operation remain open. |
| A time-aligned known waveform is detectable without exact bytes | Check SNR, fading, clipping, tuning and decoder logs. A waterfall trace alone cannot identify the transmitter. |
| R01 succeeds while UCSD misses | Investigate UCSD noise, antenna, gain and local terrain before attributing a regional gap. |
| Both short sites repeatedly miss while KFS succeeds | Consistent with short skip if foF2 is low. Stronger evidence comes from both short sites recovering when foF2 rises or frequency falls. Antenna patterns and terrain remain alternatives. |
| No remote detections with valid RF and recordings | Record valid misses. Recheck the local RF recording, radiation and conditions. Cause unresolved. |
| Missing RF confirmation, bad tuning, gaps or unavailable receiver | Exclude the affected observation with a reason. Do not count it as a propagation miss. |

For each receiver, band, level and UTC window report exact matches over
confirmed complete transmissions with valid captures. List excluded and
aborted attempts separately. Keep raw audio private per capture terms.
Record one row per receiver and burst using the following fields.

```csv
session,burst,receiver,utc_start,utc_stop,dial_hz,rf_low_hz,rf_high_hz,level,antenna_config,forward_w,reflected_w,fof2_mhz,map_utc,noise_notes,local_rf_evidence,capture_hash,settings_log,valid,exclusion,waveform_detected,exact_match,decoder_report
```
