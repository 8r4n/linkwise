# 23 December 2026 · Phone control of the attended bench

## Scope and limits

The operator reported the antenna disconnected, dummy load selected,
amplifier bypassed, instruments connected, panel settings checked and
a manual power stop available. Both the dummy load and meter were
reported rated at 50 W. The operator approved minimum radio power and a
500 ms limit from the release request to three RX confirmations.
The entered −70 dBm threshold had no supporting instrument measurement.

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

**Correction on 23 December 2026.** The operator retracted the
reported 20 W wattmeter reading as false. Actual forward power during
the pulse is unknown. The 20 W commissioning ceiling remains a setting.
The supervisor saw raw code `0001` with playback stopped and aborted
the trial. The code alone establishes neither the presence nor the
absence of RF. The silent stage remains unqualified.

Reflected watts, SWR and numeric analyzer levels during and after the
pulse are unknown. The earlier report of 3 dB had no confirmed reference.
The operator identified the RigExpert AA-600 as the only analyzer
and confirmed that its antenna jack was disconnected from the radio
during the 22:17 UTC pulse.
The earlier description of a spectrum analyzer was incorrect.
No independent measurement establishes whether RF was present during
the pulse or when it stopped. No Linkwise frame was attempted.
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
These offline checks used virtual hardware. The physical attempt is
documented below.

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
The operator reported panel RX and audio stopped. The original phone
review included a quiet indication. The subsequent instrument
clarification invalidates that indication as evidence of RF release.
The software recorded the attempt as unaccepted and cleared the lockout
after fresh RX readbacks. The spent approval and frame ID remain
unusable. A later readback at 22:19:15 UTC confirmed PTT off.

### NVIS preflight at 22:23 UTC

The installed modules matched their recorded checksums. Julian
reported RX at 7.098500 MHz USB, filter 2, with dial lock on, minimum
power code 0000 and closed audio playback. All 25 receive-only samples
between 22:23:34 and 22:23:37 UTC showed forward and SWR codes 0000.
This establishes the idle readings only. The earlier keyed reading
remains unresolved. The previous review was recorded as unaccepted.

At 22:23:12 UTC the UCSD status page showed an active receiver with
the antenna connected and all four channels occupied and marked
preemptible. No receiver channel was claimed. A fresh reference was
generated and checked by a file-only decode. No RF was involved in
that decode.

### RigExpert AA-600 suitability

The operator's photo identifies an AA-600. At 22:25 UTC the station
USB inventory showed no identifiable RigExpert device. No analyzer
measurement, repeat keying or on-air test took place during preflight.

At 22:27 UTC Linux identified the RigExpert AA-600 via the FTDI USB
serial driver on `/dev/ttyUSB1`. This was a descriptor check only.
The device number can change on reconnection. The serial port was
left closed and no scan was requested.

For an isolated check, power down the transmitter and physically
disconnect the dummy-load coax from it. With only the coax and load
on the analyzer, check for roughly 50 ohms resistance, near-zero
reactance and SWR close to 1 at 7.100 MHz, the planned signal center.
Connect the isolated cable before USB. Keep the analyzer out of the
transmit path. The [manufacturer's manual, pages 5–6 and 28](https://rigexpert.com/wp-content/uploads/2023/06/aa-600-1000-1400-manual-1.pdf#page=6)
describes the internal test source, external RF and DC restrictions
and computer connection. USB measurement acquisition remains untested.

An impedance check cannot establish live forward watts, RF cessation
or the cause of the keyed meter reading. [Issue #203](https://github.com/8r4n/linkwise/issues/203)
remains open.

## Attended 40 m tuner check

The operator reconnected the antenna through the LDG Z-100A and confirmed
the AA-600 was detached. Local receive checks found a persistent peak
near 7.099941 MHz. Moving the receive dial 300 Hz moved the peak by the
same amount in audio. Its origin remains uncertain. The 7.102 MHz
candidate also failed the channel screen. The operator substituted
7.098000 MHz for the single automatic match. One preflight stopped on a
busy playback device before any tune command. A fresh 15-second receive
screen passed with a persistent peak 0.87 dB above the median.

The IC-7200 acknowledged the one CI-V tune at 22:54:48.631 UTC.
The [44 status polls](evidence/2026-12-23-40m-tuner.csv) include 37 TX
states with forward codes 0000 to 0056 and SWR code 0000 throughout TX.
The first RX reply with the tuner engaged followed the acknowledgement
by 5.054 seconds. This is a polling interval, with no independent RF
timing. Three RX replies and restoration of the locked 7.098500 MHz USB
dial, filter 2, tuner engaged and minimum power setting were verified
by 22:54:54.279 UTC. A separate RX query agreed at 22:55:08 UTC.

The operator observed STATUS out and SWR solid green. The
[LDG manual, page 4](https://irp.cdn-website.com/4d6cc687/files/uploaded/Z-100A_Manual_Rev_B_10.pdf#page=4)
classifies that as a good match. This meets the operator's 3:1 limit
by indicator at 7.098000 MHz. The numerical ratio, transmitter watts
and match at the 7.100000 MHz frame center remain unmeasured.

## One attended reception check

The operator approved an unscored check with a separate phone hold.
The new profile omits the prior bench acceptance and external measurements
for this purpose alone. No bench result was revised. The supervisor
requires the minimum radio power code, an engaged tuner, zero idle meter
codes, a fresh waveform, authorization and the continuous phone hold.
The selected audio multiplier was 0.050, with a 100 ms lead, raw stop
thresholds of 83 forward and 80 SWR, and a 500 ms limit for three RX
confirmations. The operator retains control of identification, channel
clearance and the independent power stop. No automated UPS action is used.

The 45 tests passed in the checkout and again against the installed
modules. These used simulated hardware, the actual MCP executable and
a virtual audio sink. Checks included rejection of an old phone page,
meter trip release, a full unscored frame and rejection of qualification
through review. The fresh scaled reference decoded exactly before arming.

### 7.100000 MHz receive-only control

At 23:01:13, 23:03:22 and 23:04:09 UTC the persistent 1440 Hz audio
bin measured 3.52, 3.65 and 3.87 dB above the median in the local
1000–2000 Hz check. Each exceeded the 3 dB screen. The 23:04 profile
was retired before arming. No phone session, permit or PTT followed.
The operator approved a move to the previously matched frequency.

UCSD captured 120.021 s at 7.098500 MHz USB starting near 23:03:09.858
UTC. The full visit had 7,767 sequential packets. WWVB decoded 23:02
and 23:06 UTC. Apparent delay changed by +9.729 ms and estimated sample
slip was −6 ms. Seven Starlink checks gave offsets of −2.303 to −0.652 ms.
Absolute receiver timing remains unresolved.

For each whole second, integrate the 1250–1749 Hz bins of the original
12 kHz PCM with Hann window energy correction and one-sided power.
Relative to 32,768 counts RMS, the median was −48.37 dBFS in 500 Hz.
The 10th and 90th percentiles were −49.17 and −47.40 dBFS. The decoder
found no copy of the retired ID. This is a control, with no path verdict.

### Matched-frequency preflight

At 23:04:38 UTC the radio confirmed 7.096500 MHz USB with filter 2,
dial lock, minimum power, engaged tuner and PTT off. There was no second
tune. This places the 1500 Hz audio center at 7.098000 MHz. The first
15-second screen at the new dial passed at 23:05:19 UTC with persistent
peak 0.68 dB above median.

The check profile now binds one of the two approved dials to the phone,
CAT readbacks and MCP preflight. A mismatch stops the client before it
requests a permit. The other purposes retain their original fixed dial.
All 46 tests passed both in the checkout and using the installed modules
with simulated devices. An offline rendering verified the antenna
instructions, disabled initial hold and unscored review with no meter
entry. The new scaled reference passed the native file decode.

## Operator-started 40 m check and outcome

**UCSD did not decode the frame.** The IC-7200 and MCP completed a
modulated playback sequence on the second attended attempt. Actual RF
output was not independently observed. The result cannot determine
whether the path was in the skip zone. All timestamps below use UTC
on 23 December 2026.

### Control recordings and phone changes

The first 7.096500 MHz USB session expired during phone preflight.
The next paired session cancelled before the hold opened. Neither
obtained a permit. The two UCSD controls each retained 120.021 seconds
of 12 kHz audio. Their median 500 Hz levels were −49.13 and −49.10 dBFS.
Neither yielded its unused ID. The latter visit had 7,792 continuous
packets and decoded WWVB at 23:16 and 23:20. Estimated sample slip was
−19.333 ms and apparent delay changed by +6.607 ms. Those timing checks
belong to the control only.

The first operator-started panel timed out waiting for a heartbeat before
the press. No permit was spent. The revised panel can pair with the
recorder already running and waits for an explicit press before it starts
hold challenges. No fixed schedule constrains the operator in this mode.
The burst timeout, meter trips, receiver freshness check and the three
RX replies remain in force. The unscored profile cannot qualify another
stage.

### First key-up and audio repair

At 23:25 UTC the first phone-held MCP key-up stopped 26.8 ms after
the playback command. Three RX replies took 132.969 ms after the stop
request. The 91.093-second UCSD recording contained no exact frame.
After the operator reviewed release, the original dial was restored.

A repeat with all-zero samples and PTT off reproduced player exit 6.
The codec accepted only 128 of 256 samples on write eight. Submitting
the remaining 128 immediately returned EAGAIN. The player now advances
by the accepted count, waits briefly for buffer space and submits only
the unsent suffix. Zero progress, an underrun or exceeding the bounded
wait trips release. The installed player completed the all-zero stream
in 5.3962 s with 126 progress indications and PTT off. All 49 offline
tests passed, including the simulated short write and EAGAIN.

### Separately authorized retry

The local 15-second screen passed at 23:28:33 with persistent peak
0.796 dB above median. The control operator held the phone control
for one attempt. Both stations used 7.096500 MHz USB. A 1500 Hz audio
offset placed the intended signal at the 7.098000 MHz match frequency.
The operator selected minimum power and a 25 W ceiling. The PCM scale
was 0.050. These settings establish no wattage.

| Evidence | Observation |
| --- | --- |
| MCP key request | Approximately 23:29:36.331 |
| TX readback | 41.641 ms after key request |
| Audio start command | Approximately 23:29:36.475 |
| Playback to drain indication | 5.398665 s for 5.376 s of audio |
| PTT readbacks while playing | 43 of 43 TX |
| Forward code | 39 at 0000 and four at 0001 |
| SWR code | 43 at 0000 |
| Release to three RX replies | 132.456 ms, within 500 ms |
| Operator review | Panel RX and audio stopped at 23:29:57 |
| Dial restoration | 7.098500 MHz USB, filter 2, tuner engaged and PTT off at 23:30:24 |

UCSD saved 1,931 consecutive 512-sample packets, 988,672 mono samples
at 12 kHz, or 82.389 s. There were no clipped samples or sequence gaps.
The largest packet arrival interval was 391 ms. The original PCM had a
median level of −48.74 dBFS in 500 Hz across 82 whole seconds. Two
Starlink checks indicated −3.51 and −3.60 ms offsets. The recording
had no independent WWVB bracket. The timestamps locate the search
approximately. Absolute delay remains unknown.

The full BW500 decode returned zero exact matches. The strongest
full-recording correlation score was 0.0771. In the local playback
window the score was 0.0664 against the short-window threshold of
0.60. No signal could be attributed to the frame and no link SNR was
assigned. The forward code also seen during the earlier silent trial
cannot distinguish weak modulation from a meter offset.
[Issue #205](https://github.com/8r4n/linkwise/issues/205) tracks local
modulation verification. Receiver audio and operational credentials
remain private. No automatic retry was scheduled.

## Nominal 25% repeat at 23:36 UTC

**The MCP playback completed. UCSD recorded the interval but found no
matching frame.** The control setting and forward meter do not establish
a 25 W transmission.

The operator approved one phone-held frame with the original trips,
5% audio scaling and a temporary 10 dB increase to the codec mixer.
The installed Hamlib 4.7.2 Icom conversion truncates 0.25 times 255
to control code 63. Three receive queries confirmed 0063. This is a
setpoint. The separate nominal forward meter table associates code
83 with 20 W and 95 with 25 W. The trip above 83 was retained, so
the experiment could stop before reaching the requested power.
The software does not infer wattage from this table.

Both USB playback channels moved from −20 to −10 dB. The scaled PCM
peak was 819 counts, about −32 dBFS before the mixer. The RF power
control and mixer changed together, so this comparison cannot isolate
the effect of either change. The local channel check passed with a
persistent peak 1.23 dB above the median. Both stations used 7.096500
MHz USB for a signal centered on 7.098000 MHz.

| Observation | LOW run | Nominal 25% repeat |
| --- | ---: | ---: |
| Playback command UTC | 23:29:36.475 | 23:36:31.561 |
| Audio duration in source | 5.376 s | 5.376 s |
| TX replies during polling | 43 / 43 | 43 / 43 |
| Forward samples at 0001 | 4 / 43 | 2 / 43 |
| Peak raw SWR code | 0000 | 0000 |
| Release to three RX replies | 132.456 ms | 133.095 ms |
| Continuous UCSD samples at 12 kHz | 988,672 | 1,005,056 |
| Median level in 500 Hz | −48.74 dBFS | −49.36 dBFS |
| Full recording exact matches | 0 | 0 |

The second recording held 1,963 consecutive packets and 83.755 seconds
of audio with no clips. Two checks against Starlink were −3.84 and
−4.15 ms. The largest packet arrival gap was 356 ms. There was no
WWVB bracket on this recording. A search around the estimated start
at 42.102 seconds gave 0.0716 against a 0.60 threshold. The strongest
alignment anywhere was 0.0783. No attributable SNR, path delay or
skip-zone determination follows. No calibrated output was measured.

The operator reviewed panel RX and stopped audio. Both mixer channels
returned to −20 dB. Readback confirmed LOW, 7.098500 MHz USB, filter 2,
tuner engaged and PTT off. The phone server closed, station audio service
resumed and the spent profile was retired. No further attempt was armed.
[Issue #205](https://github.com/8r4n/linkwise/issues/205) remains open
for independent verification of the modulation path.

## Tracing USB audio in receive

The IC-7200 reported normal USB mode with data off. Both modulation
selectors returned 03 and the USB level returned 0239 out of 0255.
[Icom's input selection table](https://www.manualslib.com/manual/75712/Icom-Ic-7200.html?page=17)
and [level settings](https://www.manualslib.com/manual/75712/Icom-Ic-7200.html?page=18)
confirm the USB route for this mode. The earlier tuner carrier produced
36 nonzero forward readings in 37 polls, peaking at raw 0056. Both
frames stayed at 0000 or 0001, within the earlier silent range. The
carrier exercises a different modulation path.

The [offline audit](../tools/attended-ptt/README.md#audit-saved-audio-without-opening-the-radio)
reproduced both private frame decodes after scaling. Each source peaked
at 16384 counts. The 0.050 multiplier reduced this to 819 counts, or
−32.04 dBFS peak and −35.05 dBFS RMS relative to full-scale peak. A
whole-frame FFT placed 99.40% and 99.42% of the respective positive
frequency energy between 1250 and 1750 Hz.

| Assumed mixer gain | Estimated peak before radio gain | Full-scale amplitude |
| ---: | ---: | ---: |
| −20 dB | −52.04 dBFS | 0.25% |
| −10 dB | −42.04 dBFS | 0.79% |
| 0 dB | −32.04 dBFS | 2.50% |

These are scenarios. Hardware mixer values were not captured continuously
during the two on-air frames. Starting PulseAudio from idle reproduced a
change from −20 to 0 dB on both hardware channels while the desktop
still displayed −20 dB. The direct ALSA player bypasses desktop software
volume. The diagnostic stopped on unexpected gain before playback. Both
channels were restored to −20 dB and checked again after service exit.

### Muted codec observations

With VOX off, hardware playback muted and the station exclusively held,
two receive-only runs used the repeat's scaled audio. ALSA reported mono
S16_LE at 48 kHz with a 1920-sample buffer. The USB monitor retained
only the paired codec's isochronous playback endpoint. Neither trace
reported monitor loss. The radio returned RX throughout polling.

| Observation | Installed player | Temporary padded build |
| --- | ---: | ---: |
| RX replies during playback | 133 | 134 |
| Exact samples submitted out of 258048 | 258000 | 258048 |
| Submitted trailing zeros | 0 | 1872 |
| Final canceled transfers | 2 | 2 |

The installed player reported a successful drain, yet submissions ended
one millisecond early. Conservatively dropping the final two transfers
removes another 480 samples. With 500 ms of zeros appended offline for
the decoder, the remaining audio still produced the exact frame ID.
The experimental build appended 2048 zeros (42.67 ms) before drain.
The final cancellations then fell within silence. This was one trial
per variant. The installed player, PTT timing and deployment are
unchanged. Both traces stop at host USB submission and completion status.
They cannot establish the codec's analog output.

### Interpretation and open measurement

Low audio drive is the leading explanation. The short ending cannot
explain the full interval of low forward readings. A downstream fault
is still possible. [Issue #205](https://github.com/8r4n/linkwise/issues/205)
tracks checking the mixer during playback and comparing silence with
modulation on a rated load under separate attended authorization. Hold
RF gain constant and vary one audio stage at a time. Record raw forward,
ALC and an independent local RF indication. No absolute power or path
loss follows from the present data. No PTT command or tuner cycle was
issued during this investigation.

The first offline suite invocation used a simulator build without
attended support and lacked the phone dependency. With the installed
attended binary, bundled h11 and the working tree's Python modules,
all 54 tests passed, including four new audio audit cases. The tests
used a virtual radio and virtual PCM. Private captures stayed local.

## ALC telemetry and the controlled gain experiment

The installed attended backend now reads the IC-7200 ALC meter with
[CI-V 15 13](https://icomuk.co.uk/files/icom/PDF/productManual/IC-7200%20instruction%20manual.pdf#page=94).
Forward power, SWR and ALC are separate raw readings. Each snapshot
includes the last value, peak, count and last sample time from TX
confirmation. The session API and heartbeats carry the same snapshots.
The journal keeps the individual polls, play, stop and RX events.

Five receive-only groups on the station returned 0000 for all three
meters and 00 for PTT. Each group took about 80 ms including PTT. The
installed readback repeated the idle result. The station's two playback
control locks and readbacks worked at −20 dB. These checks show that
the queries work in receive. They tell us nothing about ALC during the
earlier antenna frames.

### Prepared gain steps

The operator authorized at most four separately held attempts into
the dummy load only. The [sweep procedure](../tools/attended-ptt/PHONE.md#dummy-load-audio-sweep)
uses LOW, 7.098500 MHz USB, radio USB level 239, a fixed −10 dB mixer
and a 500 ms limit for three RX replies. Each row below comes from the
actual scaled samples of a different locally decoded test frame.

| Linkwise amplitude | PCM peak counts | PCM peak dBFS | Estimated peak after mixer, dBFS |
| ---: | ---: | ---: | ---: |
| 5% | 819 | −32.04 | −42.04 |
| 10% | 1638 | −26.02 | −36.02 |
| 20% | 3277 | −20.00 | −30.00 |
| 40% | 6554 | −13.98 | −23.98 |

Any ALC above zero, forward above the observed silent range of 0–1,
meter trip or fault ends the series. A step can end before all meters
have been sampled. Missing values remain unknown. A rising forward
reading with increasing drive would support the underdrive hypothesis.
A flat reading could reflect the meter floor, gain settings or a fault
after USB submission. The raw codes cannot determine actual watts.

The deployment preserved the preceding installation. All 21 Rust radio
tests and 63 attended tests passed. Virtual tests covered a nonzero ALC
response through MCP, the forward endpoint, a malformed reading, gain
locking and restoration, release, review and step ordering. The physical
load cannot be identified by CI-V. The last readback showed the tuner
engaged. No RF step was armed at this checkpoint. Physical evidence
remains pending in [issue #205](https://github.com/8r4n/linkwise/issues/205).

A separate end-to-end rehearsal passed all four steps using the installed
MCP executable, virtual PCM and a simulated radio with fixed zero meters.
The journal captured 42 ALC polls and 41–42 forward and SWR polls at
each step. The simulator confirmed release and the review gate before
progression. No physical TX readings were used in this rehearsal.

### 24 December UTC · Physical sweep preflight

The operator confirmed a direct 50 W dummy load, antenna and AA-600
disconnected, and attendance at the controls. At 00:00:30 UTC the
IC-7200 acknowledged the [tuner OFF command](https://icomuk.co.uk/files/icom/PDF/productManual/IC-7200%20instruction%20manual.pdf#page=95).
Three successive readbacks showed RX, tuner off, and 0000 on forward,
SWR and ALC. The station was on 7.098500 MHz USB, filter 2, LOW, USB
modulation level 239. VOX and both automatic tune options were off.
Both playback controls read −20 dB before the attempt.

The first 5% profile passed the device, waveform hash, journal and
receive checks. The LAN operator page served the sweep interface over
verified HTTPS. This checkpoint covers preparation only. The mixer moves
to −10 dB only after a physical operator hold. The idle readings do
not measure modulation. [Issue #205](https://github.com/8r4n/linkwise/issues/205)
tracks the outstanding physical evidence.

### 24 December UTC · IC-7200 telemetry review

The [receive inventory](../docs/testing/data/ic7200-receive-2026-12-14/controls.csv)
has 58 entries. Forty returned values, including 26 levels, ten functions
and four basic state fields. Ten requests failed, six controls were
unreadable and two split readings were unverified. These results cover
a particular RX profile. They do not qualify transmit accuracy.

The [Hamlib 4.7.2 IC-7200 tables](https://github.com/Hamlib/Hamlib/blob/4.7.2/rigs/icom/ic7200.c)
and [Icom conversions](https://github.com/Hamlib/Hamlib/blob/4.7.2/rigs/icom/icom.c)
show why polling additional power names would add little. RFPOWER is
the setpoint. RFPOWER_METER and RFPOWER_METER_WATTS share CI-V 15 11.
The former scales the latter by 0.01 on this driver. The watt conversion
uses a model curve. The first nonzero table point is 21 at 5 W. A raw
1 also occurred during silent keying. Treat 0–1 as unresolved in these
trials. An idle SWR of 1.0 follows from the model mapping of zero and
cannot establish a match.

The earlier LOW and nominal 25% frames had 43 forward samples each.
Median reply spacing was 132.9 and 134.3 ms respectively, with maximum
gaps of 141.9 and 145.8 ms. These are pre-ALC journals. They describe
sampling, not RF onset or peak capture. Do not infer that a brief event
between polls was absent.

| Recommended addition | Timing and purpose |
| --- | --- |
| Meter samples and drive | Correlate PTT, forward, SWR and ALC to keyed silence, actual playback progress and release. Preserve unknowns and independent timestamps. |
| Transmitter configuration | Publish existing checks of mode, USB input, USB level, tuner, lock, VOX, compressor and RF setting alongside measured mixer state and digital peak/RMS. |
| Receive conditions | Sample RAWSTR and derive STRENGTH in dB relative to S9. Record AGC, gain, attenuation, squelch, filtering and DSP changes around each recording. |
| Unsupported observations | Keep split enable, VFO, RIT and XIT unknown without reliable readback. The model lacks advertised voltage, PA current, temperature and separate reflected-watt levels. |

The [implementation task](https://github.com/8r4n/linkwise/issues/206)
keeps a single serial owner and the existing trip rules. This analysis
used saved evidence and source inspection. It did not query the live
radio, change the pending sweep or request RF.

### 24 December UTC · MCP telemetry and sweep preflight

[Issue #206](https://github.com/8r4n/linkwise/issues/206) adds
[three read-only snapshots](../rust/docs/mcp-usage.md#reading-radio-and-audio-snapshots).
The attended supervisor records receiver controls before the phone
hold and reuses its existing checks while keyed. The release path
requests RX before closing the player or saving telemetry. The nominal
power conversion uses one forward sample. SWR interpretation requires
a forward code of at least 21 and fresh, same-phase observations within
150 ms. The lower stop threshold for the diagnostic remains in force.

**Verified on the station in receive.** The IC-7200 reported a 2,400 Hz
passband, fast AGC and full RF gain. One raw strength sample of 52 maps
to about 31 dB below S9. Playing 258,048 digital zero samples on the
physical USB codec completed with zero reported underruns and 152 RX
checks during playback. The radio read LOW, 7.098500 MHz USB, USB
level 239 and tuner bypass. Both mixer channels read −20 dB after
playback. This check supplied no modulated drive.

**Journal replay and offline verification.** The two prior completed
reception checks both ended with raw forward and SWR codes of 0000.
Replay kept ALC, estimated watts and the SWR ratio unknown. The test
suite passed 71 attended cases, 23 Rust radio tests and 15 station
integration tests including the separately invoked virtual BW500 test.
Coverage includes a lead-in trip, missing readings, clock
age, mixer drift, partial ALSA transfers and an underrun.

**Virtual sweep with the installed MCP binary.** Each row used a
simulated radio with idle meter replies and a virtual PCM device. RMS
is calculated from the scaled reference before the hardware mixer.
The last column times the release request through three synthetic RX
replies. All four players submitted 258,048 frames with zero underruns.

| Audio | RMS (dBFS) | First ALSA accept after TX (ms) | Longest same-field poll gap (ms) | Release (ms) |
| ---: | ---: | ---: | ---: | ---: |
| 5% | −35.05 | 120.49 | 141.05 | 50.78 |
| 10% | −29.03 | 125.11 | 140.17 | 50.41 |
| 20% | −23.01 | 120.63 | 140.19 | 50.58 |
| 40% | −16.99 | 124.02 | 137.78 | 50.45 |

**Physical sweep pending at 00:43 UTC.** The 5% phone session had
no pairing or consumed permit. No RF was requested in these checks.
The physical serial timing, ALC response and first forward response
remain open under [#205](https://github.com/8r4n/linkwise/issues/205).

### 24 December UTC · Physical dummy-load attempt at 00:53:05

**Phone access.** The station served the operator page locally during a
handset timeout. After temporarily disabling Wi-Fi power saving and
retrying the HTTPS address, the phone paired and completed the hold
needed for one attempt. These observations do not isolate the cause of
the original connection failure.

**Observed on the IC-7200.** The attended 5% profile used LOW at
7.098500 MHz USB with tuner bypass and USB level 239. Both playback
channels read −10 dB and unmuted. The ready check required idle ALC,
forward and SWR readings of 0000. Times below use the confirmed TX
reply as the origin.

| Event | Elapsed (ms) |
| --- | ---: |
| PTT readback 01 | 20.856 |
| First ALC reply 0009 | 49.088 |
| Release requested | 49.288 |
| First RX reply | 90.399 |
| Second RX reply | 136.469 |
| Third RX reply | 182.508 |

**Outcome.** The ALC stop occurred before the 120 ms playback delay
elapsed. MCP never requested audio playback. No keyed forward or SWR
sample was taken. The three RX checks completed in 133.274 ms from the
release request, within the 500 ms limit. The codec closed and both
mixer channels returned to −20 dB. No higher step ran.

**Unresolved.** This single lead-in reading cannot establish a response
to the 5% waveform, actual RF power or independent RF cessation.
[Issue #205](https://github.com/8r4n/linkwise/issues/205) tracks the
modulation investigation. Keep the existing stop conditions until the
source of the pre-playback indication is understood.

**Operator review at 00:55 UTC.** The initial review timed out and
the lockout remained in place. A subsequent read-only check returned
three RX replies and idle forward, ALC and SWR codes of 0000. The
operator paired with the release-only page and confirmed panel RX and
stopped audio. The journal closed the review without qualifying the
step. The one-use permit was spent, the listener closed and station
Wi-Fi power saving was restored.

### 24 December UTC · Repeat and silent ALC investigation

The [IC-7200 command table](https://icomuk.co.uk/files/icom/PDF/productManual/IC-7200%20instruction%20manual.pdf#page=94)
identifies CI-V 15 13 as the ALC readout. The
[Hamlib 4.7.2 model](https://github.com/Hamlib/Hamlib/blob/4.7.2/rigs/icom/ic7200.c)
maps codes 0–120 to 0–1. Raw 0009 maps to 0.075 on that meter scale.
It cannot establish power, gain reduction in dB or a safe audio setting.

**Receive controls.** ALC, forward and SWR each returned 0000 on
72 consecutive polls per meter with PTT released. These covered
24 sets before reserving the codec, 24 with the player reserved and
idle, and 24 after closing it. Both mixer channels stayed at −20 dB.
This baseline does not reproduce the keyed state or the −10 dB sweep
setting.

**Two physical 5% attempts.** The operator used LOW on the direct
dummy load. Both channels read −10 dB while armed. The [journal audit](../tools/attended-ptt/lead_in_audit.py)
measures the first ALC reply from confirmed TX and the RX checks
from the release request.

| UTC | First ALC code | Reply (ms) | Release request after TX (ms) | Three RX replies (ms) |
| --- | ---: | ---: | ---: | ---: |
| 00:53:05 | 0009 | 49.088 | 49.288 | 133.274 |
| 00:59:30 | 0009 | 48.604 | 48.761 | 133.006 |

Both stops preceded the 120 ms playback delay. No audio command was
sent and no keyed forward or SWR samples were available. The operator
confirmed RX and stopped audio on both reviews. The codec closed,
the mixer returned to −20 dB and the idle readings returned to zero.
The 10%, 20% and 40% steps remained blocked. The repeat rules out
drive from the requested frame as the cause of this early reading.

**Diagnostic scope.** A separate authorization covered one phone-held,
silent check with a 300 ms software limit, a zero-only reference and
playback disabled. The diagnostic ends on raw ALC above 9, forward
above 1, SWR above 80 or a fault. It cannot advance the gain sweep.
The ordinary sweep retains its stop on any ALC. All 82 attended tests
passed including the MCP simulation, trip checks and replay tests.

### 24 December UTC · Silent check at 01:05:14

**Measured on the dummy load.** One separate phone hold keyed the
IC-7200 at LOW, 7.098500 MHz USB with the tuner bypassed. The player
reserved the codec with an all-zero buffer. Playback remained disabled.
Both mixer channels read −10 dB. The following times use the confirmed
TX reply as the origin. All meter values are raw CI-V codes.

| Time (ms) | Observation | Value |
| ---: | --- | ---: |
| 50.117 | ALC | 0009 |
| 76.507 | Forward | 0000 |
| 102.139 | SWR | 0000 |
| 132.476 | ALC | 0009 |
| 163.442 | Release requested | |

The software requested release 204.425 ms after requesting key-up.
The supervisor measured 134.382 ms from its release timer start through
three RX checks. The event log spans 134.440 ms between the release
request and completion entries. The timer and event log sampled the same clock at
different points in the code. The operator confirmed panel RX and no
audio. The control page closed and the one-use profile was spent.
A subsequent station read returned RX with all three meters at zero.
Both mixer channels returned to −20 dB and Wi-Fi power saving was
restored.

**Interpretation.** The second ALC reading still equalled 9 beyond the
normal 120 ms playback delay. A first-poll exception would leave the
same unexplained reading at the second observation. ALC is repeatable
during keyed silence under this setup. These two samples do not
establish continuous ALC activity, a universal offset or the cause.
The single forward reading cannot exclude a brief pulse. The SWR
reading has insufficient forward indication to interpret as a match.
The diagnostic gives no basis for choosing a higher gain or
subtracting 9 from future readings.

[Issue #205](https://github.com/8r4n/linkwise/issues/205) tracks the
remaining question of whether the indication originates in the USB
path or the radio. A separately authorized comparison with the codec
muted at the hardware mixer and independent RF observation would help
distinguish the two. No additional transmission was requested.

**Verification.** The offline audit now displays the supervisor timer
and the event interval separately. All 83 tests passed after this
change. The audit processed all seven private result journals.

### 24 December UTC · Hardware mute comparison

**Control and method.** The 01:05 UTC unmuted check is the comparison
record. The new [muted diagnostic](../tools/attended-ptt/PHONE.md#matched-control-with-the-playback-switch-muted)
uses its reviewed session ID and the same zero-only reference. Both
checks reserve the USB player without requesting playback. The radio
remains at LOW on 7.098500 MHz USB with the tuner bypassed and USB
level 239. The paired playback gain is −10 dB. The experimental change
is to switch off the codec's joined PCM playback control. The 300 ms
software limit and the ALC, forward, SWR and release limits are unchanged.

**Verified before the hold.** The hardware exposed one playback
switch and two volume values. The receive-only rehearsal read the
switch off twice at −10 dB. Five idle sets of ALC, forward and SWR
returned 0000. Both channels returned to −20 dB with the switch on.
All 88 tests passed, including the simulated muted MCP check, wrong
switch refusal and restoration order on abort or missing RX confirmation.

**Observed at 02:16:42 UTC.** One phone-held attempt completed. All
three mixer observations in the muted run showed the switch off on
both channels at −10 dB. The three observations in the earlier run
showed playback enabled at the same gain. Neither run issued a play
command. The query times below are milliseconds after the first
confirmed TX reply. Displayed values are raw CI-V codes.

| Meter reply | Unmuted code | Time (ms) | Muted code | Time (ms) | Change in codes |
| --- | ---: | ---: | ---: | ---: | ---: |
| First ALC | 0009 | 50.117 | 0007 | 51.201 | −2 |
| Forward | 0000 | 76.507 | 0000 | 79.216 | 0 |
| SWR | 0000 | 102.139 | 0000 | 104.906 | 0 |
| Second ALC | 0009 | 132.476 | 0008 | 130.795 | −1 |

**Release and restoration.** The interval from assertion request to
release request was 205.329 ms muted and 204.425 ms unmuted. The
supervisor measured 133.273 ms and 134.382 ms respectively from
release through three RX confirmations. Both met the 500 ms limit.
The operator confirmed RX and stopped audio. The phone session
closed. A subsequent query confirmed RX, idle meters at 0000, tuner
bypass and LOW. The player closed and the playback switch returned
to on with both channels at −20 dB. Wi-Fi power saving was restored.

**Interpretation.** The nonzero ALC indication persisted with the
hardware switch muted. Both muted readings were lower. These two
attempts were about 71 minutes apart, with only one attempt per
condition. They cannot separate a small mute effect from ordinary
variation between key-ups. Neither the switch readback nor one
forward sample establishes analog isolation or RF absence. SWR
cannot be interpreted at this forward reading. The sweep limits
remain unchanged. [Issue #205](https://github.com/8r4n/linkwise/issues/205)
tracks independent RF observation and repeatability.

### 24 December UTC · MCP documentation verification

**Scope.** The [MCP guide](../rust/docs/mcp-usage.md#choose-a-radio-backend)
now distinguishes the four radio backends and the separate station
profile. The [phone guide](../tools/attended-ptt/PHONE.md#choose-a-phone-action)
maps each attempt to its recovery action. The [developer guide](../rust/docs/developer-guide.md#telemetry-contract)
records how observations reach the client. The manual originally
failed its environment check because it omitted `LINKWISE_ATTENDED_SOCKET`.
The manual and command help now describe the attended build and its
exclusive connection.

**Verified offline.** Both the default and Linux `attended-ptt` builds
returned all 26 tool names. The documented simulator client produced
the expected state on each build and received `unsupported` for the
three hardware snapshots. Selecting `attended` failed on the default
build. The feature build refused a missing supervisor socket and also
refused a defined `LINKWISE_RADIO_WRITES=false`. A synthetic replay
through `telemetry.snapshot` reproduced the illustrative ALC field.
All 11 manual checks, 23 Rust radio tests, three stdio bench tests and
88 attended tests passed.

**Limits.** This documentation check opened no station devices and
sent no RF. The earlier silent comparison remains the physical
evidence. CI-V receive replies do not establish RF cessation.
[Issue #205](https://github.com/8r4n/linkwise/issues/205) remains
the record for independent observation and repeatability.
