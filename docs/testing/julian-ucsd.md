# HF Across San Diego County

**Public report 4.3 · Julian to UC San Diego · 24 December 2026 · [Issue #180](https://github.com/8r4n/linkwise/issues/180)**

The [UCSD KiwiSDR](https://kiwisdr.kk6uc.org/) supplied continuous audio
for two successful Linkwise BW500 Level 1 messages on 7.098000 MHz.
At 18:25 and 19:46 UTC the live receiver returned exactly one frame per
recording. Each passed CRC and matched all nine expected bytes. Replaying
each full recording reproduced the same result. The first message used a
random identifier and the second used fixed, padded text.

[Executive summary](julian-ucsd-summary.pdf) · [Full report](julian-ucsd.pdf) ·
[3D terrain view](julian-ucsd-path.html) · [Lab notes](../../lab-notes/2026-12-24-ucsd.md)

[![Executive summary showing two exact nine-byte live decodes](figures/julian-ucsd-summary.png)](julian-ucsd-summary.pdf)

## Evidence and limits

Both successes used nominal 40% RF and 80% USB audio drive.
The two 20 m attempts at 40% RF stopped early on the forward meter.
At nominal 25% RF and 60% drive, one complete frame on each band
failed to decode. See the [six comparison visits](data/ucsd-20261224-visits.csv)
and [page 13](julian-ucsd.pdf#page=13). These six visits are a subset of
the campaign. Channel conditions, drive and transmission length varied.
The data do not support a delivery rate or an isolated frequency effect.

Each 5.376 s success had more than 30 s of clear background on each side.
The operator confirmed the intervals. Both captures were continuous and
unclipped. Local output watts and absolute RF timing remain unverified.
The separate payload test passed. Formal K1 qualification under the
[KiwiSDR plan](../../rust/docs/kiwisdr-test-plan.md) remains open, as do K2
and the cause of propagation. This report grants no station authorization.

Open the downloaded HTML file locally in a JavaScript-enabled browser.
Drag the terrain or use the sliders. Reset returns to 250 km virtual
height and a −9° view. The estimate uses arctan(height / 31.515 km).
The 63.03 km baseline runs from the Julian town reference to Atkinson Hall.
The oblique view uses Mapzen Skadi relief sampled about every 500 m.
The elevated arc and wavefronts are illustrative. The
[public profile](julian-ucsd.pdf#page=6) samples the route at roughly 25 m.

## Rebuild the documents

Use a full current TeX Live with LuaLaTeX, Latin Modern, microtype,
TikZ, mdframed, hyperref and Zapf Dingbats. Copy the
[report source](julian-ucsd.tex) and [brief source](julian-ucsd-summary.tex)
into a new writable directory for a clean build. Each compiles independently.
The report extracts its embedded relief to `lw-ucsd-terrain.png` and
refuses to replace a different image. Run twice to resolve links and totals.

```sh
for name in julian-ucsd julian-ucsd-summary; do
    lualatex -no-shell-escape -halt-on-error "$name.tex" || exit 1
    lualatex -no-shell-escape -halt-on-error "$name.tex" || exit 1
done
```

Expect 17 pages and a separate one-page brief. Use an AcroForm-capable
PDF viewer to save a copy of the page 17 worksheet. Build timestamps can vary.

## Reproduce the public figures

Run the [plot checker](../../tools/ucsd_plots.py) from the repository
root with Python 3.8 or later. It uses only the standard library and
reads the two public CSV files and the selected LaTeX source.

```sh
python3 tools/ucsd_plots.py
python3 tools/ucsd_plots.py --summary
python3 tools/ucsd_plots.py --output rebuilt-report.tex
python3 tools/ucsd_plots.py --summary --output rebuilt-summary.tex
cmp rebuilt-report.tex docs/testing/julian-ucsd.tex
cmp rebuilt-summary.tex docs/testing/julian-ucsd-summary.tex
```

The default checks the embedded plot commands and the six recorded
outcomes. It reports two exact frames, two partial transmissions, two
complete misses and 96 and 80 matching intervals. A mismatch exits
nonzero. With `--output` it writes a new source with regenerated plots
and refuses an existing destination. The surrounding prose, tables and
terrain stay unchanged.

- In the visit table, UTC is HHMM on 24 December. RF and drive are settings,
  the three meter columns are raw codes and player counts are 48 kHz
  samples. A complete frame takes 258,048 samples. Recording length is
  in seconds. The live decision comes from the recorded decoder outcome.
- The [grouped spectra](data/ucsd-40m-groups.csv) have 50 consecutive
  groups per 15 s excerpt. From 12 kHz mono audio we dropped 400 samples
  on each end, then used 350 rectangular 512-sample windows. At each of
  the 21 frequencies (FFT bins 54–74 plus a fitted 11.4 or 16.4 Hz shift,
  respectively), power was divided by its median across the first and
  last 112 windows. Each band averages these linear ratios over three
  adjacent tones and seven windows before conversion to dB.
  Bands 1–7 run from low to high. Colors clip at 0 and +4 dB.
- Groups 16–33 cover the frame. The bars count strongest-tone matches
  against the transmit reference out of seven in each group. Background
  rows have an empty count. This offline comparison was separate from
  the live byte check.

The public files omit recordings, individual tone sequences, payloads,
station coordinates and control logs. The checker reproduces the plots
and validates reported outcomes. It cannot replay a decoder or establish
the propagation mechanism. See the [3.9 archive](https://github.com/8r4n/linkwise/blob/698db3aeba2f26d4ee2f8873cd84d7e626ff458a/docs/testing/julian-ucsd.pdf)
for the earlier field procedure and detailed survey plots.

## Station diagram

[Page 3](julian-ucsd.pdf#page=3) traces the attended transmit chain and
the audio return. The operator supervised each frame and retained a
manual power stop. The [21 freeze simulations](https://github.com/8r4n/linkwise/pull/195)
exercised software recovery after restart. Independent RF release remains
unverified. The [19:07 UTC visit on 22 December](https://github.com/8r4n/linkwise/pull/187)
contained no Julian frame and serves as a background control.

## UPS inspection and battery replacement

At 22:24:59 UTC the temporary NUT server listed both `load.off` and
`load.off.delay`. Linkwise returned `inspect_only`. No switching or
self-test command was sent. Both services stopped after inspection.
UPower subsequently reported 100% charge with the battery absent.
Two direct USB reads also showed utility present and battery absent.
See the [3.9 verification record](https://github.com/8r4n/linkwise/blob/698db3aeba2f26d4ee2f8873cd84d7e626ff458a/docs/testing/julian-ucsd.pdf#page=21).

After the operator replaced the battery, the lamp went dark and returned
without intervention in both isolated trials. The UPS did not keep the
backup outlets off. See the [trial log](https://github.com/8r4n/linkwise/blob/5b32a389b3f09d6bec4be6af96643d477b48b2ed/lab-notes/2026-12-23-ups-retest.md).
The [dummy-load check](https://github.com/8r4n/linkwise/issues/203)
remains unqualified.

## RigExpert measurements on 23 December

[Page 8](julian-ucsd.pdf#page=8) summarizes the untuned measurements.
[Pages 27–29 of report 3.9](https://github.com/8r4n/linkwise/blob/698db3aeba2f26d4ee2f8873cd84d7e626ff458a/docs/testing/julian-ucsd.pdf#page=27) show all four plots. Each plot uses either the full band at 2 kHz spacing or
three 10 kHz sweeps at 500 Hz spacing. The [453 observations](https://github.com/8r4n/linkwise/blob/5db36db420f7304d27d9f01a1c5290f47934666b/lab-notes/evidence/2026-12-23-aa600.csv)
measure the untuned coax input. The narrow sweeps gave median SWR
of 3.046 at 7.1000 MHz and 2.088 at 14.1065 MHz. The antenna was
isolated from the radio. The operator reconnected the antenna to the tuner
afterward. These values cannot establish tuned SWR or
radiated power. No wattmeter is available at the station. The existing model and hourly SNR estimates are unchanged.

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

## Completed 40 m survey

The [40 m observations](data/kk6uc-hourly-20261223T0426Z.csv)
run from 05:26 UTC on 22 December to 04:26 UTC on 23 December 2026.
Of 24 blocks at 7.100 MHz, 23 passed. The median of their medians was
**−94.50 dBm in 500 Hz** from 3,334 accepted readings.
At 00:26 PST on 22 December the longest gap was 1.014 seconds, above
the one-second limit. All 141 readings remain in the private archive.
The summary retains the distribution and leaves the forecast blank.
All 48 comparison blocks passed.

The [public forecasts](data/kk6uc-snr-20261223T0426Z.csv) subtract
each accepted median from the corresponding 10 W received power in
the [town-reference model](data/kk6uc-december-public-2026.csv).
All scenarios had positive predicted SNR from 08:26 through 15:26 PST.
The lowest of the three predictions peaked at 09:26 PST. The three
estimates were +17.17, +15.91 and +14.67 dB for sunspot numbers 25,
75 and 125. The original midday window remains useful for comparison.
The 80 m survey ended after the initial visit.

## Completed 20 m survey

The [initial visit](data/kk6uc-20m-20261222T1537Z.csv) on 22 December
at 07:37 PST measured **−93.60 dBm in 500 Hz** at 14.1065 MHz.
The Julian 14.115 MHz tuner carrier fell outside the three passbands.
The [20 m repeats](data/kk6uc-20m-hourly-20261223T1537Z.csv) started
at 08:37 PST and ended with the 07:37 PST visit the following day.
All 72 blocks passed the [quality checks](data/kk6uc-20m-background-20261223T1537Z.csv).
The median of the 24 primary medians was **−93.40 dBm** from
3,501 readings. No 20 m signal model or measured burst SNR is available.

Both surveys used 1,250–1,750 Hz USB audio with the dial 1,500 Hz below
the center. The primary ran for 30 seconds, followed by 15 seconds each
at +2 and −2 kHz. The visits were staggered and covered different hours.
Traffic and receiver calibration affect these indicated levels.

### Reproduce the tables

Use Python 3.8 or later from the repository root with fresh output names.
The [offline tools](../../tools/kiwi_hourly.md) require only the standard library.

```sh
D=docs/testing/data
python3 tools/kiwi_hourly.py "$D/kk6uc-hourly-20261223T0426Z.csv" "$D/kk6uc-december-public-2026.csv" snr.csv
python3 tools/kiwi_background.py "$D/kk6uc-20m-hourly-20261223T1537Z.csv" background.csv
cmp snr.csv "$D/kk6uc-snr-20261223T0426Z.csv"
cmp background.csv "$D/kk6uc-20m-background-20261223T1537Z.csv"
```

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
The public web receiver reported zero GPS fixes. Confirm the scope of reported KK6UC recording
authorization, independent UTC sample evidence and monitored conducted RF
checks before a field attempt. The installed Linkwise MCP interface
[denies key-up](../../rust/src/mcp.rs#L356).

**18:04–18:09 UTC preflight.** Both WWVB time words passed on one
[continuous 40 m receiver visit](data/kk6uc-wwvb-40m-20261222T1804Z.json).
The two markers were 26.7 ms closer together than expected at 12 kHz.
The station and recording prerequisites above remained unresolved.
No Julian RF was sent. This observation has no propagation score.
See [lab notes](../../lab-notes/2026-12-22-ucsd.md#wwvb-before-and-after-the-40-m-visit)
for offline test results.

### Follow-up receiver checks

The [paired timing audit](julian-ucsd.pdf#page=10) includes the 18:19–18:23
failure. Its markers fell 65.33 ms short despite 8,117 consecutive packets.
The 18:46 and 19:05 pairs each fell 17.33 ms short and passed the interval
check. A separate 18:59 synchronization failure supplied no target.
Neither the 18:35 nor the 19:07 field window had a Julian transmission.
See the [survey closeout](../../lab-notes/2026-12-23-ucsd.md).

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
| 9 am–1 pm PST (17–21 UTC) | 40 m | Prefer when regional foF2 is comfortably above the occupied RF frequencies near 7 MHz. If low, check 80 m. |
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
   station tuner if needed. Forward and reflected wattage are optional. A match
   alone cannot establish radiation efficiency or high-angle coverage.
3. Keep the amplifier bypassed. Use minimum necessary power, capped at
   the lowest applicable limit, including the [manufacturer's 25 W
   high-duty-cycle digital rating](https://chameleonantenna.com/products/cha-emcomm-iii-portable).
   Hold the radio setting fixed across paired trials. Verify site clearance,
   exposure limits and exclusion of people from the wire and return.

## Formal K1 procedure for future visits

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

## Interpret a formal K1 result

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
Transmitter power measurement is optional for both conducting and
scoring this reception test. Log the selected setting or raw code in
the settings log. Leave the numeric fields `forward_w` and `reflected_w`
empty when unmeasured. Never substitute a nominal setting or zero.
Missing wattage alone is no reason to exclude an observation.
The independent RF monitor verifies the presence and timing of the
burst without needing to report absolute watts.

Record one row per receiver and burst using the following fields.

```csv
session,burst,receiver,utc_start,utc_stop,dial_hz,rf_low_hz,rf_high_hz,level,antenna_config,forward_w,reflected_w,fof2_mhz,map_utc,noise_notes,local_rf_evidence,capture_hash,settings_log,valid,exclusion,waveform_detected,exact_match,decoder_report
```
