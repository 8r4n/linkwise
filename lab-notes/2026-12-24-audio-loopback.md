# 24 December 2026 · Linkwise audio loopback and mixer reset

**Finding.** Starting PulseAudio on the Julian Jetson reproduced the
20 dB upward step on both PCM2901 channels. During that step the
desktop service still reported −20 dB. The radio player uses direct
ALSA and bypasses desktop software volume. Check the hardware before
relying on a gain setting.

## Digital test

The [receive-only collector](../tools/attended-ptt/LOOPBACK.md) used
the BW500 level 1 fixture H1BAC0001, control 153, 48 kHz mono PCM16.
The ALSA file plugin returned the samples written by the player to a
private file with a null destination. The physical USB device received
no diagnostic frames. The following are digital levels before any
physical mixer attenuation.

| Digital gain | Peak counts | Peak dBFS | RMS dBFS | Correlation | Decode |
| ---: | ---: | ---: | ---: | ---: | --- |
| 0% | 0 | — | — | — | Silent control |
| 5% | 819 | −32.0433 | −35.0518 | 1.0 | Exact ID |
| 10% | 1638 | −26.0227 | −29.0311 | 1.0 | Exact ID |
| 20% | 3277 | −19.9995 | −23.0105 | 1.0 | Exact ID |
| 40% | 6554 | −13.9789 | −16.9900 | 1.0 | Exact ID |

Each trial returned all 258,048 samples with zero mismatches and zero
full-scale counts. The same results were obtained after mixer restoration.
The first run used the preceding modem build for encode and decode.
The repeat used the new default build for both operations.
The [MCP reader](../rust/docs/mcp-usage.md#read-a-loopback-report) listed
one tool. It reported a passing digital check during the initial watch
and returned the completed reports after both watches.

## Mixer observations in UTC

The USB codec initially read 0 dB before the first PulseAudio inquiry.
That inquiry woke the user service via its listening socket and opened
the codec. The initial passive watch then logged 259 observations over
60 seconds, all at 0 dB with playback closed. That sequence alone did
not identify the reset trigger.

The operator confirmed RX, VOX off and an idle station for one separate
controlled test. A local harness used the same observer, changed only
the two playback gains, and made one `pactl list sinks` query. It
polled faster than the normal watch. No Linkwise modulation, CAT, PTT
or tuner command was sent. Times are observations on the host.

| UTC | Event |
| --- | --- |
| 15:59:32.256 | Both hardware channels read −20 dB, playback closed. Both stayed there for the five-second baseline. |
| 15:59:37.308 | Single status query launched with the service inactive and its socket listening. |
| 15:59:37.969 | First observed PulseAudio ownership, both gains still −20 dB. |
| 15:59:38.141 | PulseAudio owned playback again after a brief closure. Both gains still −20 dB. |
| 15:59:38.304 | Both channels first read 0 dB. PulseAudio owned playback. The query reported −20 dB on both channels and hardware volume control. |
| 15:59:44.707 | Playback closed. Both gains remained 0 dB. |
| 15:59:59.749 | Brief observation of another playback owner. The gain stayed at 0 dB. |
| 16:00:01.357 | Service inactive and endpoints idle. Hardware still at 0 dB. |
| 16:00:01.559 | Restored −20 dB on both channels after release. |
| 16:00:03.830 | Final controlled check confirmed −20 dB, switch on and playback closed. |

The controlled log contained 399 observations with no missing reads
and no mute changes. A separate 20-second passive check after restoration
returned 88 readings at −20 dB, playback closed, with no gain or mute
changes. No desktop configuration, station service or radio setting
was changed.

## Interpretation and limits

The first 0 dB sample followed query launch by about one second.
The user service is socket activated. Its configuration loads device
discovery, restore and idle suspension. The [PulseAudio module guide](https://wiki.freedesktop.org/Software/PulseAudio/Documentation/User/Modules/)
describes those roles. The local analog output path merges PCM
volume into the desktop sink. The query reproduced the reset at
service activation. The observer samples the owner and mixer
sequentially, so the precise write and internal module remain
unattributed. An idle endpoint can retain the changed setting.
[Issue #207](https://github.com/8r4n/linkwise/issues/207) tracks
reversible isolation and verification.

The [ALSA file and null path](https://www.alsa-project.org/alsa-doc/alsa-lib/pcm.html)
checks digital content. It cannot test real USB pacing, DAC amplitude
or transmitter behavior. The [earlier silent checks](2026-12-23-bench-operator.md#24-december-utc--hardware-mute-comparison)
reported ALC even with playback disabled. This result cannot attribute
that indication to the mixer, calibrate power or qualify transmission.
[Issue #205](https://github.com/8r4n/linkwise/issues/205) remains open.

## Software verification

Both the default and Linux `attended-ptt` binaries built from the
locked workspace. The six new tests passed with the default binary
and again within the 94-test attended suite. The integration test
checked isolation from station configuration, single-tool discovery,
digital failure reporting and invalid report handling. All 23 Rust
radio tests, the MCP control shape test and 11 manual checks passed.
The station's installed transmitter software remained unchanged.

## PulseAudio isolation on the Julian Jetson

**Installed.** The IC-7200 serial adapter and PCM2901 were paired on
the same USB hub. The serial identity matched the station profile.
The audio device lacks a unique serial number. A root-owned udev rule
at `/etc/udev/rules.d/99-linkwise-ic7200.rules` therefore matches
the USB port path, 08bb:2901 and sound card events. After a rule
reload and a change event for that card alone, only the radio had
`PULSE_IGNORE=1`. Direct ALSA remained available. The
[installation, verification and rollback procedure](../tools/attended-ptt/LOOPBACK.md#isolate-the-ic-7200-from-desktop-audio)
generates a local rule without publishing the station identity.

**Verified in receive.** Two independent socket activations queried
PulseAudio sinks, cards and sources after a five-second idle baseline.
The service exited after each activation. Each inventory retained a
desktop ALSA output and two sources. The radio was absent throughout
the inventory queries. No sampled radio playback or capture endpoint
opened. The switch remained on and both channels read −20 dB.

| Start UTC | Duration (s) | Observations | Missing | Gain or mute changes |
| --- | ---: | ---: | ---: | ---: |
| 16:05:32 | 30.254 | 289 | 0 | 0 |
| 16:06:03 | 30.259 | 287 | 0 | 0 |

The rule isolates this USB position from PulseAudio discovery.
It does not set the gain or exclude other direct ALSA clients.
Reconnect, suspend/resume and reboot behavior remain unverified
under [issue #207](https://github.com/8r4n/linkwise/issues/207).

## Attended 5% repeat after isolation

**One physical attempt at 16:08 UTC.** The operator confirmed the
direct 50 W dummy load and local stop. The 7.098500 MHz USB session
used LOW, filter 2, tuner bypass, USB level 239 and a 120 ms lead-in.
The previous stop thresholds remained in force. All five hardware
checks around keying read −10 dB on both channels with playback
enabled, the temporary sweep setting. The scaled reference peaked
at 819 counts with no full-scale samples.

Times below are host observations relative to the first TX reply.

| Event | Time (ms) | Reading |
| --- | ---: | --- |
| ALC during lead-in | 48.658 | 0000 |
| Playback request | 128.655 | |
| First ALSA acceptance | 129.015 | |
| ALC during playback | 186.143, 318.426 | 0000, 0000 |
| ALC stop | 450.511 | 0001 |
| Release request | 450.590 | |
| Three RX replies | 490.02, 535.64, 579.68 | RX confirmed |

**Release and review.** The supervisor measured 129.116 ms for three
RX replies against the 500 ms limit. The latest recorded ALSA progress
was 17,280 accepted samples, a lower bound. The frame was interrupted.
The operator confirmed panel RX and stopped audio through the phone.
The review closed without qualification. No higher step ran. The
listener closed. Follow-up readback showed RX and idle forward, SWR
and ALC codes of 0000. All 88 passive readings over the following
20-second check showed both channels unmuted at −20 dB with playback
closed.

**Interpretation.** The [two earlier 5% attempts](2026-12-23-bench-operator.md#24-december-utc--repeat-and-silent-alc-investigation)
stopped on code 0009 before playback. This attempt reached playback
and stopped 321.496 ms after the first ALSA acceptance. All three
forward and all three SWR samples read 0000. No SWR ratio or calibrated
watts can be inferred. One repeat cannot establish why the ALC changed
or confirm physical RF cessation. [Issue #205](https://github.com/8r4n/linkwise/issues/205)
remains open. The 29 focused isolation, loopback, sweep, silent ALC
and journal tests passed.

## Assessment of raw ALC 0001

**Decision on 24 December UTC.** Keep the current sweep stop on the
first positive ALC code. One count is a small meter indication. Its
appearance alone does not demonstrate overload. The record also cannot
show that continuing at the same drive would have been safe or that
the indication would have stayed small.

**Meter interpretation.** The [Icom command table](https://icomuk.co.uk/files/icom/PDF/productManual/IC-7200%20instruction%20manual.pdf#page=94)
identifies CI-V 15 13 as the ALC readout. [Hamlib 4.7.2](https://github.com/Hamlib/Hamlib/blob/4.7.2/rigs/icom/ic7200.c#L65-L69)
maps codes 0 and 120 to 0 and 1. Linear interpolation puts 0001
at about 0.83% on this scale. This does not measure gain reduction
in dB, watts, distortion or remaining headroom. [Icom's PC audio guidance](https://icomuk.co.uk/files/icom/PDF/productManual/IC-7200%20instruction%20manual.pdf#page=48)
uses the front-panel ALC zone for SSB data mode. The actual profile
used USB sideband with DATA off and the [USB modulation input](https://icomuk.co.uk/files/icom/PDF/productManual/IC-7200%20instruction%20manual.pdf#page=82).
The manual gives no validated one-count exception for this setup.

**Additional evidence.** At 16:11 UTC, after isolation, the idle
receiver returned 0000 on 72 polls each of ALC, forward and SWR over
7.67 seconds. PTT remained in receive at each check. No new keying or
playback was requested. Receive readings cannot establish the keyed
baseline. The earlier zero-playback controls ended before this event's
450.511 ms observation time and predated isolation. Their positive
readings cannot serve as a fixed correction.

The saved frame hash matched the private profile and journal. Scaling
the source to 5% reproduced 819 peak counts and 579.24 RMS counts.
The first 17,280 samples, the latest confirmed submission count,
contained 36 successive 10 ms intervals. Peak magnitude stayed at
819 counts and RMS rounded to 576–582 counts across these intervals.
No large digital level step appeared in the submitted prefix. These
times cannot align physical RF or DAC output to a specific meter poll.

**Replay.** The [offline comparison](../tools/attended-ptt/README.md#replay-the-alc-stop-offline)
preserved the lead-in stop in all cases. The numeric entries below
are the first observed stop codes, with no extrapolation past release.

| 5% trial UTC | Current rule | Allow repeated 0001 | Allow a single 0001 |
| --- | --- | --- | --- |
| 00:53 | 0009 | 0009 | 0009 |
| 00:59 | 0009 | 0009 | 0009 |
| 16:08 | 0001 | End of record | End of record |

The last ALC poll came 132.085 ms after the previous zero. No later
ALC reply was recorded. The final forward observation preceded the
trip by 104.001 ms. The last SWR observation preceded it by 78.072 ms.
Neither observation establishes output power or match at the trip.
An above-one rule would tolerate a continuous stream of 0001 readings.
The single-exception alternative would stop on the next positive reply.
Neither is enabled. The replay and related regression tests passed
33 focused checks.

**Separate limits.** The [supervisor](../tools/attended-ptt/supervisor.py)
also stops on a forward code above 1. The [next-step check](../tools/attended-ptt/station.py)
requires a clean, fully played and reviewed preceding trial with peak
ALC zero and forward at most 1, along with the other interlocks.
The diagnostic is designed to find the first response. Completion
of all four levels is not its acceptance criterion.

**Evidence needed to reconsider.** Under [issue #205](https://github.com/8r4n/linkwise/issues/205),
compare matched post-isolation keyed silence and 5% trials with
independent RF observation. Repeat the existing protected 5% setting
before changing any limit. The current short silent mode cannot reach
the 450 ms comparison point. Extending observation past a trip would
require a separately reviewed, bounded bench diagnostic and fresh
operator authorization. Preserve immediate stops, release monitoring
and the prohibition on advancing after a fault.

## Single-count ALC diagnostic at 5%

The operator subsequently requested a separate attended check under
[issue #205](https://github.com/8r4n/linkwise/issues/205).
The [one-count profile](../tools/attended-ptt/PHONE.md#single-count-alc-check)
permits one raw ALC 0001 only after the supervisor has observed accepted
ALSA frames. A play request alone gives no allowance. The next positive
ALC, even after zeros, ends the attempt. Early ALC, ALC above 1, forward
above 1, SWR trips, loss of hold and faults retain immediate stop behavior.
The ordinary sweep and its advancement rules remain unchanged.

**Verified offline.** All 112 tests passed with the installed MCP binary
and the virtual audio test binary. A simulated MCP session showed two
successive 0001 readings, one allowance event and verified PTT release.
Other tests covered the gap between play and ALSA acceptance, separated
counts, higher codes, completion with one count and refusal to advance
from a clean diagnostic. The phone script passed a syntax check.

**Station preflight.** Verified the installed profile and decoded the
fresh 258,048-sample reference offline. The IC-7200 reported RX,
7.098500 MHz USB filter 2, dial lock, LOW, USB level 239, tuner and
VOX off, and zero idle ALC, forward and SWR codes. The isolated playback
device was closed with both channels unmuted at −20 dB. The radio
rejected the split query, leaving that check with the operator.

**One phone-held MCP attempt at 16:29 UTC.** The operator confirmed the
dummy-load setup. All eight mixer checks showed both channels at −10 dB
with playback enabled. The 5% digital reference peaked at 819 counts
with no full-scale samples. Times are host observations relative to the
first TX reply.

| Event | Time (ms) | Observation |
| --- | ---: | --- |
| Lead-in ALC | 46.716 | 0000 |
| Playback request | 133.340 | |
| First ALSA acceptance | 133.529 | |
| Playback ALC | 180.924, 312.729, 450.877, 582.438 | 0000 at each poll |
| Allowance consumed | 718.524 | 0001 at 28,800 recorded frames |
| ALC endpoint | 857.010 | 0001 again |
| Release requested | 857.123 | Frame interrupted |
| Three RX replies | 898.410, 943.928, 987.940 | RX confirmed |

**Result.** The first positive reading came 584.995 ms after ALSA
acceptance, compared with 321.496 ms on the prior attempt. The next
poll returned the same code 138.486 ms later. MCP reported a fault
at the ALC endpoint as designed. The latest recorded ALSA progress
was 36,480 accepted frames, a lower bound. Forward and SWR each
returned 0000 on all six polls. These readings cannot establish watts
or SWR. Two successive positive polls show recurrence during playback.
The mechanism and behavior between polls remain unknown. This result
does not justify ignoring repeated counts or advancing to 10%.

**Release and review.** Three RX confirmations took 130.829 ms against
the 500 ms limit. The operator confirmed panel RX and stopped audio,
closing the review without qualification. The one-use frame was spent.
The listener closed and no retry ran. Readback confirmed RX with all
three idle meter codes at 0000.
All 87 passive checks over the following 20-second observation period
showed both channels unmuted at −20 dB and the playback device closed.

## Why ALC 0001 can coincide with forward 0000

**Decision.** Hold the physical sweep at 5%. The two post-isolation
trials stopped on ALC. Neither yielded a clean, fully played 5% step.
There is evidence for digital headroom at 10%. The radio's modulation
headroom remains unknown. This investigation used saved records and a
virtual player. No new PTT, mixer write or station profile change occurred.

**What the meters observe.** The [IC-7200 service manual](https://manualzz.com/doc/4192174/icom-ic-7200-transceiver-service-manual)
describes a forward detector compared with the power setpoint and
protection circuitry that also acts on the control path. The CPU reads
separate ALC and forward signals on pins 86 and 88. The [CI-V table](https://icomuk.co.uk/files/icom/PDF/productManual/IC-7200%20instruction%20manual.pdf#page=94)
and [Linkwise queries](../tools/attended-ptt/ic7200.py) agree on
15 11 for power, 15 12 for SWR and 15 13 for ALC. The transport
checks the echoed command in each response and validates the BCD digits.

[Hamlib's IC-7200 curves](https://github.com/Hamlib/Hamlib/blob/4.7.2/rigs/icom/ic7200.c#L65-L83)
put ALC 1 at 1/120 of the normalized scale. The first positive forward
calibration point is code 21 at 5 W. This is an interpolation point,
not a measured detection threshold. [Icom specifies](https://www.icomjapan.com/lineup/products/IC-7200/)
a 2–100 W SSB range. The LOW setting does not guarantee 2 W from an
arbitrary input. A small offset, quantization or a real low-level
control response could produce these observations. None is established.
The [MCP conversion](../tools/attended-ptt/telemetry.py) withholds watts
for forward codes 0 and 1, which also occurred during silent controls.

**Timing evidence.** Both runs used LOW, DATA off, USB input code 03,
level 239, compression off and −10 dB at all observed hardware checks.
All nine forward and nine SWR polls returned 0000. Times below are
milliseconds. Forward offsets refer to the corresponding ALC reply.

| Trial UTC | ALC 0001 after first ALSA acceptance | Prior forward offset | Next forward offset |
| --- | ---: | ---: | ---: |
| 16:08 | 321.496 | −104.001 | None before stop |
| 16:29 | 584.995 | −105.725 | +31.778 |
| 16:29 | 723.481 | −106.708 | None before stop |

The first 16:29 count was bracketed by forward zeros. The second
followed the last forward poll by over 100 ms. Neither observation
measures simultaneous RF. The earlier muted control showed positive
ALC without submitted audio, but it predated isolation and ended too
early for a matched comparison. No constant offset can be inferred.

**Digital check.** The [saved-frame replay](../tools/attended-ptt/LOOPBACK.md#replay-a-saved-5-attempt)
verified both source hashes. The two submitted prefixes covered 36 and
76 complete 10 ms windows. Each window peaked at 819 counts with RMS
between 576 and 583 counts. No digital amplitude jump was present.
For both references the virtual player returned all 258,048 samples at
each level with exact decode, zero mismatches and no full-scale samples.

| Gain | Peak counts | Peak dBFS | RMS dBFS |
| ---: | ---: | ---: | ---: |
| 5% | 819 | −32.0433 | −35.0518 |
| 10% | 1,638 | −26.0227 | −29.0311 |

At fixed mixer gain the proposed increase adds 6.02 dB of drive.
The virtual return excludes the USB DAC, analog modulator and RF stages.
It cannot predict the change in watts or validate a higher ALC trip.

**Open question under [#205](https://github.com/8r4n/linkwise/issues/205).**
A matched post-isolation silent control covering the same keyed interval,
followed separately by 5% with independent RF observation, would help
distinguish a keyed baseline from audio-dependent behavior. A suitable
observation is a receiver on a properly attenuated, rated RF sampler
at the dummy load. The AA-600 stays disconnected. The short silent
mode cannot cover this interval. Any longer check needs separate
operator approval, bounded duration, existing release protection and
a stop on unexpected output. No automatic retry or escalation.

**Regression evidence.** All 115 offline tests passed with the MCP and
virtual audio binaries. The saved-frame replay reproduced the meter
offsets for both station journals. The raw logs and references remain
private.

## Matched dummy-load comparison

**Finding on 24 December UTC.** The IC-7200 returned ALC 0001 twice
while the player was submitting digital zeros. A nonzero Linkwise
waveform is unnecessary for this indication. This observation cannot
distinguish a meter offset from a transient or an analog or RF effect.

**Method.** The [matched MCP diagnostic](../tools/attended-ptt/PHONE.md#matched-playback-comparison)
uses the same player, mixer, poll order and 120 ms lead-in for both
holds. The target is one second from the TX reply with a 1.2 s software
limit from the keying request. A second positive ALC ends either hold.
The 5% arm depends on a clean, reviewed, single-use zero control.

**New zero control at 16:42 UTC.** The operator confirmed the direct
50 W dummy-load configuration through the phone. The source contained
258,048 zero samples. Peak and RMS were both zero. Four hardware
observations showed the unmuted mixer at −10 dB on both channels.
The last ALSA progress report confirmed at least 10,560 accepted samples.

| Event | Milliseconds from TX reply | Raw observation |
| --- | ---: | --- |
| Lead-in ALC | 48.327 | 0000 |
| Playback request | 129.194 | |
| First ALSA acceptance | 129.522 | |
| ALC allowance used | 182.747 | 0001 |
| Forward poll | 208.480 | 0000 |
| SWR poll | 238.169 | 0000 |
| ALC stop | 316.565 | 0001 |
| Release request | 316.711 | |

**Release.** The supervisor reported an ALC endpoint fault and three
RX replies in 131.278 ms against the 500 ms limit. The operator
confirmed panel RX and stopped audio. The listener closed, the session
was spent and the review closed without qualification. Follow-up checks
confirmed RX, idle ALC, forward and SWR at zero and playback closed
with both channels unmuted at −20 dB.

**Comparison with two earlier 5% observations.** The zero control
ended early. The operator retained the clean-control requirement and
selected the saved records for comparison. No new 5% transmission
was armed. The [offline comparison](../tools/attended-ptt/README.md#compare-digital-silence-with-playback)
verified the device and radio settings across all three runs, including
7.098500 MHz USB filter 2, LOW, USB input 239, compression and tuner
off. All recorded mixer checks agreed. Each run used an effective
forward stop above 1. The earlier profiles had a separate hard limit
of 83 and the new profile set that limit to 1. The 16:08 sweep stopped
on the first positive ALC. The other two allowed one count.

Times below start at each run's first ALSA acceptance. The shared
interval ends at 187.189 ms. The last column uses each available
record through its own release request.

| UTC and input | ALC polls in the shared interval, ms | Raw ALC replies | First positive ALC, ms |
| --- | --- | --- | ---: |
| 16:42 digital zeros | 53.225, 187.043 | 0001, 0001 | 53.225 |
| 16:08 saved 5% | 57.128 | 0000 | 321.496 |
| 16:29 saved 5% | 47.395, 179.200 | 0000, 0000 | 584.995 |

All three runs had one forward and one SWR poll in the shared interval,
both zero. No observations were interpolated. Polls are asynchronous,
and ALSA acceptance is a host event. Neither the missing tail of the
control nor the small number of observations supports an inference
about ALC versus gain. The control cannot establish zero RF, a fixed
correction, calibrated watts or headroom for 10%. Independent RF
observation remains open in [issue #205](https://github.com/8r4n/linkwise/issues/205).

**Software verification.** The 126 predeployment tests passed with the
installed MCP executable, simulated radio and virtual audio path. After
adding the common-interval comparison, all 128 tests passed. The
comparison reproduced the table from the three private station
journals. The station files matched the tested supervisor, client,
station policy and phone implementation.

## Independent RF evidence without a wattmeter

**Scope of this investigation.** No keying, audio playback, tuner or
UPS operation occurred. The Jetson USB inventory showed the IC-7200
serial bridge, PCM2901 audio codec, radio hub and APC UPS. No second
USB RF receiver or connected scope was evident. The host player, CI-V
meter readings and AC load cannot independently establish transfer
of a particular waveform to the dummy load.

**Existing external evidence.** The [23 December tune](2026-12-23-bench-operator.md#attended-40-m-tuner-check)
at 7.098000 MHz produced a solid SWR light with STATUS out. The
[LDG Z-100A guide](https://irp.cdn-website.com/4d6cc687/files/uploaded/Z-100A_Manual_Rev_B_10.pdf#page=4)
distinguishes a successful match from no RF or lost RF. This is
independent qualitative evidence for the tuning carrier. The radio's
own forward codes exceeded 1 in 36 of 37 TX polls on that occasion.
Neither observation tests modulation through the USB input. The
[RigExpert AA-600 manual](https://rigexpert.com/files/product_documentation/aa1000/aa-600-1000-1400-manual.pdf#page=26)
warns of damage from transmitter power. Keep the AA-600 disconnected
during transmission.

**Archived UCSD check.** A [separate coherent search](../tools/attended-ptt/README.md#recheck-archived-ucsd-audio)
used each full frame's original reference, two same-frequency control
captures and the original 12 kHz UCSD audio. The historical on-air
checks used 7.096500 MHz USB for a 7.098000 MHz RF center. The present
bench profile uses a different dial. Each reference was searched in
24 control windows with the same ±2 s and ±20 Hz search as the target.
The runs share the control recordings. Scores use different processing
from the earlier detector and cannot use its 0.60 threshold.

| 23 December UTC | Candidate | Control median | Control maximum | Controls at least as high | Synthetic check |
| --- | ---: | ---: | ---: | ---: | ---: |
| 23:29 LOW | 0.05383 | 0.05206 | 0.05733 | 8 of 24 | 0.10214 |
| 23:36 nominal 25% | 0.05509 | 0.05323 | 0.05784 | 7 of 24 | 0.10335 |

The detector recovered both offline injections at +137 ms and +3.2 Hz.
These use copies of control audio and a reference at 10% of the
baseband RMS. Both physical candidates fall inside the control range.
No signal can be attributed to Linkwise. A path fade or poor coherence
could also hide a signal. This result establishes neither a transmitter
failure nor a skip zone. The remote receiver cannot evaluate a shielded
dummy-load test.

**Proposed local evidence.** Identify the load and instrument before
making any connection. A documented rectified detector output can
drive a voltmeter following its manufacturer's instructions. An example
of the principle is the [QRP Labs detector](https://qrp-labs.com/images/dummyload/dummyload.pdf#page=1).
A sample jack may instead carry RF with specified termination and
attenuation. No such jack has been verified on the station load.
A meter can miss a short burst. Supply current also rises when the rig
keys, so a change in current alone cannot establish RF.

If a suitable oscilloscope is available, the [Tektronix loop technique](https://www.tek.com/en/documents/whitepaper/abcs-probes-primer)
uses a passive probe's ground lead clipped to its own tip. Leave the
insulated loop outside the load and connector with no electrical
contact. Keep protective grounding intact. Under a separately approved
test, compare receive, keyed zeros, a permitted modulated interval and
release with fixed geometry and a common time reference. Look for a
component near 7.100000 MHz for the current 7.098500 MHz USB bench
dial. Check that the scope retains adequate sample rate at the actual
record length. A repeatable local field is evidence of RF nearby.
Leakage can originate upstream of the load. Shielding can hide an
otherwise valid transmission. Prefer a documented load-side sample
for evidence of delivered RF. Independent release and modulation
observations remain open in [issue #205](https://github.com/8r4n/linkwise/issues/205).

**Verification.** Both receiver searches reproduced identical reports
on a second run. All 131 offline tests passed, including signed
frequency offsets, search boundaries and rejection of duplicate,
corrupt, truncated and silent inputs.

## UCSD tuning carrier and Linkwise reception

**Question.** Could the UCSD KiwiSDR hear an attended 40 m match and
then identify one BW500 frame from Julian? Both visits used 7.096500 MHz
USB at UCSD for a 7.098000 MHz RF center. The recordings remain private.
This was an unscored reception check under [issue #205](https://github.com/8r4n/linkwise/issues/205).

**ALC limit.** The operator chose the top of the marked panel zone as a
ceiling. The [phone procedure](../tools/attended-ptt/PHONE.md#separate-unscored-antenna-check)
now calls for watching that mark. The reception check requires zero
idle ALC and stops at raw 120 or higher as a backup. The exact panel
mapping remains unverified. Dummy-load limits are unchanged. All 132
offline tests passed, including rejection of idle ALC 1 and the keyed
119 to 120 transition with PTT release. The installed supervisor,
station and phone runner matched the tested files byte for byte.

**Observations on 24 December UTC.** Local 15 s screens before tuning
and playback gave persistent peaks 1.86 and 1.21 dB above median.
All three 12 kHz UCSD recordings had consecutive 512-sample packets
and zero clipping flags. The preflight control lasted 21.461 s.

| Event | IC-7200 and operator | UCSD |
| --- | --- | --- |
| Match, 16:54:02 | 14 TX polls, forward 51–52, SWR 0. Operator saw STATUS go out and SWR stay green. | 41.387 s, 970 packets. A brief tone at 1508–1509 Hz coincided with the match. |
| Frame, 16:57:19 | LOW, 5% audio, USB level 239. Mixer at −20 dB before and after. | 59.904 s, 1,404 packets. No decoded BW500 frame. |

The tune peak reached 21.36 dB above the median of the 1250–1750 Hz
spectrum in a 1 s Hann window, stepped by 100 ms. The 1506–1511 Hz
bins peaked at 9.82 dB outside ±3 s of the first local TX report.
This is evidence consistent with reception of the tuner carrier.
The peak compares individual bins and supplies no 500 Hz SNR.
Browser arrival times give only approximate alignment. The longest
packet arrival gap during the frame visit was 417 ms. Absolute timing
and propagation delay remain unverified.

**Frame and release.** The operator held the phone control and
reported ALC within the zone. ALSA accepted 258,048 samples at
48 kHz, starting 105.648 ms after the local TX event. Each meter
returned 41 readings. Peak ALC, forward and SWR codes were 2, 1 and 0.
Forward and ALC already read 1 during lead-in. These readings cannot
establish watts, modulation or an SWR ratio. The supervisor requested
release at 5505.408 ms and confirmed three RX replies within 133.142 ms
against a 500 ms limit. The operator confirmed panel RX and audio stop,
closed the review and completed CW identification. We verified RX back
on 7.098500 MHz USB, filter 2, LOW, tuner engaged. The phone service
closed. Independent RF release remains unmeasured.

**Receiver analysis.** The decoder recovered the exact ID from the
unscaled reference. It found zero data frames in the complete capture,
in the 9.376 s window around the expected start at 18.556 s, or in a
copy of that window shifted down 8.5 Hz. The [offline search](../tools/attended-ptt/receiver_replay.py)
compared the exact reference against the same 24 archived controls as
above, plus two nonoverlapping windows from today's control. The second
search used the tuner offset as an exploratory guide. We applied each
search to all 26 controls.

| Search around estimated start | Peak | Control median | Control maximum | Controls at least as high |
| --- | ---: | ---: | ---: | ---: |
| ±2 s, ±20 Hz | 0.05602 | 0.05323 | 0.05964 | 3 of 26 |
| ±1 s, +6.5 to +10.5 Hz | 0.04401 | 0.04719 | 0.05362 | 24 of 26 |

The broad search recovered the synthetic control at +137 ms and
+3.2 Hz with a score of 0.10901. The physical frame remains
unconfirmed. The tune and frame used different excitation. This
comparison cannot distinguish weak SSB drive from fading or establish
NVIS propagation or a skip zone.

### Repeat with 10% audio drive

At 17:05:24 UTC the operator held the phone control for one new MCP
frame on the same 7.098000 MHz center. The existing reception profile
allows 10% at LOW. We changed the software gain from 50 to 100 per
thousand and used a fresh ID. The scaled PCM passed the exact-ID check.
Its RMS level rose by 6.02 dB. The USB level remained 239 and the mixer
read −20 dB before and after. The tuner remained engaged. There was
no second tune. The 15 s channel screen passed at 1.93 dB persistent
peak above median and UCSD was recording before the hold.

**Local observations.** Each meter supplied one keyed lead-in sample
and 40 playback samples. Both lead-in ALC readings were 1. The operator
reported the panel stayed within the marked ALC zone on both runs.

| Playback observations | 5% | 10% |
| --- | ---: | ---: |
| Raw ALC 1 / 2 | 23 / 17 | 1 / 39 |
| Raw forward 0 / 1 | 38 / 2 | 38 / 2 |
| Raw SWR 0 | 40 | 40 |
| Samples accepted | 258,048 | 258,048 |
| Release to three RX confirmations | 133.142 ms | 133.295 ms |

**Receiver evidence.** The second recording retained 1,448 consecutive
packets at 12 kHz, lasting 61.781 s with no clipped samples. The largest
packet arrival gap was 434 ms. Playback aligned approximately 19.976 s
into the recording. The BW500 decoder returned zero data frames on
the full file, the 9.376 s target window and the frequency-adjusted
window. The synthetic check recovered +137 ms and +3.2 Hz. The same
26 control windows gave the following results for the new reference.

| Search | Peak | Control median | Control maximum | Controls at least as high |
| --- | ---: | ---: | ---: | ---: |
| ±2 s, ±20 Hz | 0.05293 | 0.05253 | 0.05793 | 11 of 26 |
| ±1 s, +6.5 to +10.5 Hz | 0.04899 | 0.04755 | 0.05164 | 8 of 26 |

**Interpretation and closeout.** ALC reached code 2 more frequently.
The forward meter distribution stayed the same and neither recording
established reception of the data frame. The two trials cannot resolve
actual RF output or distinguish a drive problem from propagation.
The second release passed the 500 ms limit. The operator confirmed
RX, audio stop and CW identification. The phone review closed and the
listener exited. Readback confirmed 7.098500 MHz USB, filter 2, LOW,
tuner engaged and RX. Audio, meter polls and plots remain private.

### Repeat with 20% audio drive

**Station change.** The [phone procedure](../tools/attended-ptt/PHONE.md#higher-audio-drive-at-minimum-rf-power)
now supports one additional operator-started audio setting. It requires
LOW, 7.096500 MHz USB, radio USB level 239 and 200 thousandths digital
gain. The phone displays both audio settings. The supervisor locks
the playback controls at the verified −20 dB baseline without changing
either channel. It checks the controls before keying and at PTT polls.
The ALC, forward, SWR and time limits remain in force. The 25% RF
option retains its 5% audio constraint. All 135 offline tests passed,
including a virtual MCP frame, rejection of a scheduled 20% profile,
wrong mixer gain before keying and a mixer lock with no control writes.

**Julian, 17:11:55 UTC.** The 15 s screen gave a persistent peak
1.25 dB above median. After UCSD audio was live, the operator held
for one fresh frame at 7.098000 MHz center with the LDG still engaged.
The exact scaled waveform passed the offline decode. The digital peak
was 3,277 counts and RMS was −23.01 dBFS, 6.02 dB above the 10% trial.
All 42 mixer observations, including 41 while keyed, showed both
channels unmuted at −20 dB. ALSA accepted all 258,048 samples.

| Observation | 5% | 10% | 20% |
| --- | ---: | ---: | ---: |
| Raw ALC before playback | 1 | 1 | 2 |
| Raw ALC 2 during playback, out of 40 | 17 | 39 | 40 |
| Raw forward 1 during playback, out of 40 | 2 | 2 | 4 |
| Raw SWR 0 during playback, out of 40 | 40 | 40 | 40 |

ALC and forward already read 2 and 1 before the first audio sample
was accepted. Neither meter establishes modulation or power. The
operator reported ALC remained within the marked zone. Three RX
confirmations took 131.458 ms after the release request. The phone
review closed after panel RX and audio stop. The operator completed
CW identification. The restored dial read 7.098500 MHz USB, filter 2,
LOW, RX, tuner engaged, mixer −20 dB. No second frame or tune followed.

**UCSD, possible signal without a decode.** The 62.165 s recording
contained 1,457 consecutive packets, no clipped samples and a maximum
arrival gap of 355 ms. The full recording and the 9.376 s target window
yielded no BW500 frame. Corrections of −8.5 Hz and −9.0 Hz on the target
window also yielded no decode. The broad synthetic control recovered
+137 ms and +3.2 Hz at 0.09863. Both searches below selected the same
peak at 20.696 s into the recording, +226 ms relative to the estimated
start and +9.0 Hz relative to the waveform. The offset includes receiver
and network buffering. It cannot measure propagation time.

| Search | Peak | Control median | Control maximum | Controls at least as high |
| --- | ---: | ---: | ---: | ---: |
| ±2 s, ±20 Hz | 0.05775 | 0.05260 | 0.05972 | 2 of 26 |
| ±1 s, +6.5 to +10.5 Hz | 0.05775 | 0.04761 | 0.05319 | 0 of 26 |

**Exploratory checks.** The guided peak also exceeded four disjoint
off-time windows in this capture (maximum 0.04857). Searching only
the first 2.688 s selected the same alignment. At that alignment the
second half scored 0.03987, exceeded by one of 26 controls when each
was aligned using its own first half. Searching the second half alone
selected −772 ms and +8.0 Hz. The searches share data and the controls
are limited. No unique payload, calibrated RF output, propagation
mechanism or skip-zone boundary has been established. Recordings and
per-poll details remain private.

### Repeat with 40% audio drive

**Purpose and setup.** The operator selected one 40% phone-held attempt
on the same 7.098000 MHz center. The [MCP station profile](../tools/attended-ptt/PHONE.md#higher-audio-drive-at-minimum-rf-power)
accepts this additional digital gain only at LOW, USB level 239 and
7.096500 MHz USB with the same operator start and −20 dB mixer lock
as 20%. The meter stops, hold, time limits and review stayed in force.
All 137 offline tests passed. The installed station and supervisor code
matched the tested versions. The local 15 s channel screen measured a
persistent peak 1.62 dB above median. UCSD recording was live when
the operator held the control. The LDG remained engaged with no retune.

**Local observations.** At 17:20:25 UTC the player accepted 258,048
samples. The first acceptance was 106.673 ms after TX confirmation.
The scaled digital peak was 6,554 counts, with RMS −16.99 dBFS and no
clipping. The 6.02 dB increase applies to digital drive. All 42 mixer
observations showed −20 dB and both channels unmuted. ALC moved from
2 before playback to 4 on all 39 playback polls. The operator observed
ALC inside the marked zone. Forward read 1 on four of 40 playback
polls, unchanged from 20%. The other forward readings and all SWR
readings were zero. Watts and SWR remain unresolved.

**UCSD evidence.** The recording contained 1,408 consecutive packets,
720,896 samples at 12 kHz and no clipping. The longest arrival gap was
844 ms after the target window. Within the 9.376 s search window it
was 111 ms. We estimated the start at 18.065 s using packet arrivals.
Before the run we specified a third search around the earlier 20%
candidate of +226 ms and +9.0 Hz. Each search used the same 26 controls
and the new reference waveform.

| Search bounds | Peak | Control median | Control maximum | Controls at least as high |
| --- | ---: | ---: | ---: | ---: |
| ±2 s, ±20 Hz | 0.08684 | 0.05352 | 0.05902 | 0 of 26 |
| ±1 s, +6.5 to +10.5 Hz | 0.08684 | 0.04742 | 0.05902 | 0 of 26 |
| +76 to +376 ms, +8.5 to +9.5 Hz | 0.08684 | 0.03990 | 0.04351 | 0 of 26 |

All three searches selected the same peak at 18.280 s, +215 ms and
+9.1 Hz. The fixed point from the previous trial scored only 0.00698.
The new peak moved 11 ms and 0.1 Hz. The timing includes buffering and
network latency. These nested searches share the same data.

**Cross-checks.** The two 2.688 s halves searched separately gave
+215 ms at +9.0 Hz and +216 ms at +9.1 Hz. Using each half's peak
to score the other half beat the corresponding 26 control scores in
both directions. Four disjoint off-time windows peaked at 0.05170 in
the guided search. Using the earlier three frame references against
the current target window gave guided peaks no higher than 0.05173.

**Interpretation.** This is strong evidence that UCSD received the
40% waveform. No BW500 payload decoded in the full 60.075 s recording,
the target window, or copies shifted by −8.5 or −9.0 Hz. Two additional
decodes aligned to the peak and corrected by −9.1 Hz, with and without
250 ms padding at each end, also returned no frame. Correlation with a
known reference cannot substitute for a successful data link. The
control set is limited. No NVIS mode or skip-zone conclusion follows.

**Closeout.** MCP confirmed three RX replies 132.845 ms after the
release request. The operator verified RX and stopped audio, closed
the phone review and completed CW identification. Readback confirmed
7.098500 MHz USB, filter 2, LOW, RX, tuner engaged and mixer −20 dB.
The phone service closed. Private evidence includes the audio, the
four-drive comparison, per-poll meters and the control searches.

### 80% drive and a CRC-valid offline decode

**Result.** The UCSD recording yielded the exact nine-byte Linkwise
ID with control 153 and a valid CRC in an offline Level 1 pilot search.
The standard streaming decoder returned no frame. This single attended,
unscored Julian-to-UCSD trial establishes reception of the data in
the recording. It does not establish the propagation mode, path delay,
RF watts or reliability of unattended reception.

**Station and execution.** We added 80% to the [operator-started
audio settings](../tools/attended-ptt/PHONE.md#higher-audio-drive-at-minimum-rf-power)
with LOW power, 7.096500 MHz USB, radio USB level 239 and the locked
−20 dB mixer. The RF center was 7.098000 MHz. The LDG remained engaged.
All 139 offline tests passed, including virtual MCP playback and
rejection of neighboring gains, scheduled starts, the wrong mixer
setting and quarter-power operation at 80%.

The first pairing disconnected before the permit. No PTT was issued.
UCSD saved 14.891 s of background. A fresh pairing and ID followed.
The local 15 s screen measured a persistent peak 1.14 dB above median.
The operator held for one frame with recording live. First ALSA
acceptance was 17:30:49.442 UTC on 24 December, 106.045 ms after the
reported TX transition. The 258,048 samples peaked at 13,107 counts,
RMS −10.97 dBFS, with no clipping. Both channels stayed unmuted at
−20 dB on all 42 checks. The digital level rose 6.02 dB from 40%.

| Measurement | 40% | 80% |
| --- | ---: | ---: |
| Raw ALC before playback | 2 | 4 |
| Peak raw ALC during playback | 4 | 25 |
| Forward above zero during playback | 4 of 40 | 40 of 40 |
| Peak raw forward | 1 | 4 |
| Peak raw SWR | 0 | 0 |
| Release to three RX replies | 132.845 ms | 131.495 ms |

ALC fell from 25 on the first playback reading to 8 on the last.
The operator reported ALC inside the marked zone. Forward readings
were 2 twice, 3 on 34 polls and 4 on four polls. No meter trip or
fault occurred. The operator verified RX, stopped audio and completed
CW identification. Phone review closed. The restored radio reported
7.098500 MHz USB, filter 2, LOW, RX, tuner engaged, mixer −20 dB.

**UCSD evidence.** The 76.885 s original WAV contains 922,624 samples
in 1,802 consecutive packets without clipping. The maximum arrival gap
was 402 ms. The known waveform peaked at 35.538 s, +219 ms from the
packet-based estimate and +9.4 Hz from nominal. Both halves selected
the same start to the millisecond. Their offsets were +9.4 and +9.5 Hz.
The broad and guided peaks both scored 0.31874. None of 26 background
windows reached this value. The largest broad control scored 0.05748.
Six disjoint off-time windows peaked at 0.05205 in the guided search.
The four earlier references each scored at most 0.11329 against the
current window. These comparison scores are separate from pilot scores.

**Offline verification.** The stock BW500 decoder returned zero frames
on the complete capture, target window, shifted windows and aligned
copies. We separately searched the entire original WAV for the 24
protocol pilots without a waveform, expected payload or start hint.
At 35.539083 s and +9.5 Hz the selected candidate scored 0.06918
after resampling. This falls below the normal Level 1 acquisition
threshold of 0.65. The offline tool passed that candidate directly
to the existing [aligned decoder](../rust/src/modem/bw500.rs).
It retained the existing error correction and CRC. The payload matched
the fresh ID after decoding. A second search in the shorter target
window recovered the same ID. These are replays of the same RF event.
The installed receiver thresholds remain unchanged.

The private package includes the WAVs, meter polls, comparison results,
the replay source and instructions. Only aggregate results belong in
the repository. The 500 Hz channel power rose about 0.83 dB relative
to adjacent time windows. This comparison includes background noise
and interference and cannot establish the signal's SNR.

The packaged pilot replay recovered the correct nine-byte payload
digest only from the 80% recording. The receive-only control and
the four lower-drive captures returned no valid CRC under that same
single-candidate procedure. A missed decode alone cannot exclude
reception of a weak waveform.

## 17:45 UTC · Streaming pilot acquisition and an attended 80% repeat

**Result.** The [Level 1 scanner](../rust/src/modem/bw500/scan/weak.rs)
recovered the exact earlier 80% payload once on continuous replay before
end of input. At 17:45 UTC the fresh signal was detected at UCSD.
Neither the live receiver nor replay produced a CRC-valid payload for
this repeat. Both transmissions remain unscored.

The new path tracks weak peaks, requires support from at least half
of the 24 pilots and refines timing and frequency before the existing
error correction and CRC check. The [receiver guide](../rust/docs/modem.md)
describes both normalizations. The earlier 0.06918 offline score used
the full audio passband. The comparable rolling FFT peak was 0.21185
against the old 0.65 gate. Acquisition took no expected bytes or
transmission timestamp. We compared IDs only after decoding.

| 80% run | In-band peak | Full-band score | Pilot offset | Reference correlation | Valid payloads |
| --- | ---: | ---: | ---: | ---: | ---: |
| 17:30 replay | 0.21185 | 0.06900 | +9.5 Hz | 0.31874 | 1 exact |
| 17:45 repeat | 0.14363 | 0.05107 | +7.0 Hz | 0.16190 | 0 |

Instrumented replays supplied the pilot scores above. Four prior
receive-only recordings and the 5%, 10%, 20% and 40% recordings
returned no CRC-valid frames. This is a small comparison set.

**Station.** One phone-held MCP check sent 258,048 samples at LOW
on 7.096500 MHz USB with a 7.098000 MHz center, USB level 239,
80% software amplitude and a −20 dB mixer. Peak raw codes were 25
for ALC, 4 for forward and 0 for SWR. Three RX replies took 132.7 ms
from the release request. The operator confirmed RX, stopped audio,
ALC within the marked region and CW identification. Readback confirmed
7.098500 MHz USB, filter 2, RX, LOW and tuner engaged after restoration.
The installed transmitter binary was unchanged. Output watts remain unknown.

**UCSD.** The independent receiver process streamed the validated
12 kHz audio through a continuous 4× resampler into `receive-pcm`.
All 1,433 packets were consecutive with no clipping over 61.141 s.
The saved audio reproduced the live input exactly at both rates.
The pilot search put DATA at sample 947,392 at 48 kHz. Removing the
two lead symbols gives a waveform start at 19.652 s. A separate
known-waveform search found that same start at +8.4 Hz. Its correlation
exceeded all 26 prior control windows (maximum 0.05870) and four
disjoint off-time windows in this visit (guided maximum 0.05021).
Neither that correlation nor the apparent 209 ms lag measures absolute
propagation delay. The observations do not distinguish NVIS from other paths.

[Issue 208](https://github.com/8r4n/linkwise/issues/208) tracks offline
evaluation of frequency tracking and confidence weighting. The reason
for the repeat's CRC failure is unresolved. The private package retains
audio, telemetry, control scores, replay instructions and checksums.

**Software verification.** The optimized Jetson CLI ran the live check
and private replays. The broader optimized test build ended before
execution. With optimization disabled for the Linkwise test crate,
five scanner tests and eleven receiver and BW500 tests passed. Cases
include adjacent weak frames with detuning in both directions, a
partial final hop, varied input chunks and pilots with erased DATA.

## Pilot phase tracking · Offline replay of both 80% recordings

**Verified.** The [phase-tracked retry](../rust/src/modem/bw500/scan/weak/tracking.rs)
recovered one exact Level 1 payload from the 17:45 recording. The 17:30
recording still returned its own payload once. The earlier live verdict
stands. The new result used saved audio after receiver development.

The scanner placed the 17:45 DATA field at 947,392–1,201,344 samples
(half-open, 48 kHz). The initial +7.00 Hz energy estimate became
+8.46 Hz by maximizing pilot coherence (0.606). A local complex gain
estimate then weighted the phase contribution. The single retry reused
the soft decoder and CRC. It recovered the complete nine-byte ID and
control 153 without an expected payload or transmit epoch. The verifier
read the expected digest after decoding.

For 480-sample inputs the receiver emitted the repeat 2,016 input
samples (42 ms) past the DATA end, before EOF. In one Jetson replay
the reporting callback arrived 160 ms into that processing block.
This wall time is separate from the 42 ms of input lookahead. Run
the detector off the capture thread. Across 658.35 s of audio in ten
CLI processes the candidate consumed 19.33 CPU seconds. The baseline
at `1e3bd26` used 19.11. These are single measurements under shared load.
Four control visits (276.39 s) and the 5% through 40% recordings
yielded no frames with either receiver.

**Held-out comparison.** The 17:45 recording informed the algorithm.
The [synthetic evaluation](../tools/test-bw500-weak.md) used different
payloads and seeds 208000–208059 after the receiver parameters were
fixed. Both builds recovered 8/12 fading cases, 12/12 drift cases,
12/12 interference cases and 6/12 combined cases. Neither emitted
unexpected frames or any frames on the 12 noise-plus-tone controls.
The aggregate recovery rate was unchanged on this sample. Twenty-four
focused Rust tests passed, including the case with stronger competing
tones where energy decoding fails and the coherent retry recovers
adjacent drifting frames, including the last one at EOF.

[Issue 208](https://github.com/8r4n/linkwise/issues/208) covers the
receiver study. The two personal recordings, decoded IDs and checks
remain in the private evidence package.

## 18:00 UTC · Prospective payload test

**Failed the exact live decode criterion.** At 17:58:52 UTC we froze
the receiver, committed to a fresh payload digest and recorded the
criteria privately. The operator authorized one attended phone-held
MCP check on the same matched 40 m setup. Success required exactly
one matching CRC-valid frame before EOF, continuous audio and 30 s
of background on each side. This procedure leaves K1 open.

Julian accepted the first audio at 18:00:54.651 UTC and completed
258,048 samples at LOW, 80% software gain and −20 dB hardware gain.
Raw ALC, forward and SWR peaks were 25, 4 and 0. Three RX replies
arrived within 133.5 ms of the release request. The operator confirmed
both background intervals, ALC within the marked region and CW ID.
The radio returned to 7.098500 MHz USB in receive. Watts were unmeasured.

UCSD captured 2,091 consecutive blocks without clipping over 89.216 s.
The recording reproduced the live PCM exactly. Neither the live stream
nor the full replay returned a frame. Post-run reference correlation
put the waveform at 45.695 s, leaving 38.145 s after it. Its score of
0.10385 exceeded the 26 prior controls (maximum 0.06020). This supports
detection. It cannot establish the transmitted bytes or propagation mode.

Recomputing the rolling FFT on the 48 kHz input put the strongest
peak at 0.09421 with nine supported pilots. That falls below both
acquisition requirements, so the new phase tracker never ran on this
signal. [Issue 209](https://github.com/8r4n/linkwise/issues/209) tracks
offline evaluation of that acquisition problem. No second attempt
was armed. The test provides no independent absolute RF timestamps.

## 18:12 UTC · Nominal 40% RF with 80% audio

**Interrupted transmission.** The one authorized frame stopped at
the existing forward trip. The prospective payload criterion was
unmet. This run cannot evaluate decoding of a complete transmission.

The [attended station profile](../tools/attended-ptt/PHONE.md#nominal-40-rf-with-80-audio)
checks code 102, radio USB level 239, 80% software audio, an unmuted
−20 dB mixer and 7.096500 MHz USB for a 7.098000 MHz center. The
operator confirmed the equipment ratings and authorized one attempt
by control setting. Output watts were unmeasured. The operator hold,
live recording check and meter limits stayed in force. The qualification
profiles were unchanged. All 142 offline tests passed, including a
simulated code 84 trip and a complete simulated frame.

The local 15-second screen passed. The same frozen streaming decoder
and 30-second background requirements applied to a fresh ID. The
first local audio acceptance was logged at 18:12:28.384 UTC.
Playback forward samples were 79, 80, 83 and 84. Code 84 exceeded
the limit of 83. Peak raw SWR and ALC codes were 2 and 26.
The last ALSA progress report showed 25,440 of 258,048 samples.
That count measures queued audio and cannot establish RF duration.
The release request came 600.656 ms after TX confirmation. Three
RX replies were verified within 137.1 ms. The operator confirmed
panel RX, audio stop, ALC in the marked zone, clear intervals and CW
identification. The station returned to 7.098500 MHz USB in receive
with nominal 40% still selected. No retry was armed.

UCSD recorded 2,091 consecutive blocks over 89.216 s without clipping.
The saved WAV reproduced the live decoder input exactly. Both the
live decoder and whole-record replay returned zero frames. A post-run
search for the opening 400 ms gave normalized correlation 0.42206 at
45.510 s and +10.5 Hz. The maximum over 35 disjoint background windows
with identical searches was 0.19693. This supports partial reception.
The search used the intended reference and an estimated time window,
so it cannot supply a live decode, an absolute RF timestamp or a
propagation classification. K1 remains open.

## Forward meter review after the 18:12 trip

**Decision.** The operator selected a maximum raw forward code of 95
for the [nominal 40% RF and 80% audio check](../tools/attended-ptt/PHONE.md#nominal-40-rf-with-80-audio)
only. The first sample at 96 or higher requests release. The station
still requires the phone hold, −20 dB mixer, marked ALC zone, raw ALC
stop at 120, raw SWR stop above 80 and three RX confirmations within
500 ms. Existing profiles set to 83 retain their original trip at 84.
The prior attempt remains spent. No RF was generated in this review.

**Conversion check.** The [IC-7200 manual](https://icomuk.co.uk/files/icom/PDF/productManual/IC-7200%20instruction%20manual.pdf#page=35)
describes Po as a relative indication. The
[CI-V command table](https://icomuk.co.uk/files/icom/PDF/productManual/IC-7200%20instruction%20manual.pdf#page=94)
distinguishes control 14 0A from meter 15 11. Readback 0102 is 102/255
of the control range. Meter bytes 00 84 represent decimal 84 in packed
BCD. The supervisor compares the raw reading directly to the ceiling.

Compared all 256 inputs of Linkwise's interpolation function with
`rig_raw2val_float` using the compiled Hamlib 4.7.2
[IC-7200 power curve](https://github.com/Hamlib/Hamlib/blob/4.7.2/rigs/icom/ic7200.c#L70-L85).
The largest numerical difference was below 0.000005 nominal W. This
quantifies software agreement only. Linkwise suppresses watt estimates
for raw 0 and 1 in operational telemetry.

| Time after first ALSA acceptance (ms) | Forward code | Nominal W |
| ---: | ---: | ---: |
| 74.213 | 79 | 18.89 |
| 212.377 | 80 | 19.17 |
| 348.324 | 83 | 20.00 |
| 492.329 | 84 | 20.42 |

**Evidence limits.** The [offline replay](../tools/attended-ptt/README.md#replay-the-forward-stop-offline)
reproduced the 83 trip. No observed sample exceeded 95. The longest
interval between forward replies was 144.005 ms. The last reply came
0.217 ms before the release request. Output later in the 5.376 s frame
and peaks between polls remain unknown. The three earlier complete
80% audio runs used LOW and peaked at code 4. They cannot bound this
run at the higher RF setting.

The [service manual, section 4-5](https://hflink.com/icom/ic7200/Service_Manual_IC_7200.pdf#page=61)
uses an external RF power meter for the HF adjustments. Its 10 W tune
target is not a measured reference for the 16:54 tuning cycle. That
cycle reported codes 51–52, nominally 11.82–12.05 W. The operator had
no independent RF sampling equipment available. No calibration factor
was inferred from the tuner, ALC or remote recording. The 95 and 96
codes map to 25 and 25.5 nominal W. Neither bounds actual peak power.
[Issue 210](https://github.com/8r4n/linkwise/issues/210) tracks the
independent measurement and response-time work.

**Offline tests.** The virtual radio replayed the five saved forward
codes including lead-in, followed by synthetic readings of 95. The
virtual player completed 258,048 samples. Separate simulated samples
of 96 under the new ceiling and 84 under the original ceiling each
stopped playback and produced three RX replies. These checks establish
the software behavior only. Full-frame operation on air remains untested
at the new limit.

The full offline suite passed all 145 tests. The installed policy matched
the tested source. An offline check of the installed module confirmed
the phone summary at 95, rejection of a ceiling of 96 and rejection of
the settings template without an approval, frame ID and waveform hash.
The historical profile and recording were preserved.

## 18:25 UTC · Exact live payload at UCSD

**PASS for the predeclared 40 m payload test.** The frozen receiver
returned exactly one CRC-valid Level 1 DATA frame with control 153
before the live stream ended. All nine ID bytes matched the commitment
made before the operator session. The decoder received continuous PCM
without the expected ID, reference waveform or start hint. The test
remains separate from K1. It establishes reception on this path for
one attempt. Propagation mode, reliability, absolute RF timing and
output watts remain unverified.

**Station.** A new 15 s local screen passed. The operator held for
one MCP frame at 7.096500 MHz USB, 7.098000 MHz center, nominal 40%
RF, 80% software audio, radio USB level 239 and −20 dB mixer. The LDG
was engaged. First audio acceptance was logged at 18:25:49.038 UTC.
All 258,048 samples completed. Three RX replies were verified in
134.611 ms after the release request. The operator confirmed RX,
audio stop, ALC in the marked zone, both clear intervals and CW ID.
Readback after ID confirmed 7.098500 MHz USB, filter 2, in receive
with nominal 40% retained.

| Meter | Raw peak | Release threshold |
| --- | ---: | ---: |
| Forward | 87 | ≥96 |
| SWR | 4 | ≥81 |
| ALC | 26 | ≥120 |

The [forward replay](../tools/attended-ptt/README.md#replay-the-forward-stop-offline)
found 11 of 40 playback polls above 83. Under the old rule the first
84 would have requested release at 450.635 ms from TX confirmation.
No forward poll exceeded 95. The widest gap between forward replies
was 144.078 ms. [Issue 210](https://github.com/8r4n/linkwise/issues/210)
remains open for independent measurement.

**Recording.** UCSD supplied 2,075 consecutive blocks at 12 kHz with
no overload over 88.533 s. The complete waveform had 44.822 s of audio
before it and 38.335 s after it. Both exceeded the required 30 s.
The decoder emitted the result at 18:25:55.194 UTC on the host clock.
The saved WAV reproduced the live decoder PCM byte for byte. Full replay
recovered the same ID once. That replay provides no additional trial.

**Post-run checks.** Reference correlation peaked at 0.33327 at 44.823 s
and +11.4 Hz. The highest of 26 historical comparison windows was
0.05773. The coarse +12 Hz pilot scan scored 0.22044 with 22 supporting
pilots. Recorded 500 Hz channel power was 0.36 dB above the median of
ten nearby windows of the same duration. That comparison includes
background noise and interference and does not establish SNR. The
recordings, payload, station logs and reproducible checks remain private.

## NVIS report and presentation excerpts

Draft 4.0 records the exact live reception separately from K1 and the
unresolved propagation mechanism. The 12-page station report includes
the nine attempts, control and RF paths, recorded meter samples,
terrain, antenna measurements, survey predictions and timing limits.
The editable LaTeX source, received audio and evidence remain private.
All pages were rendered and inspected. The worksheet’s 19 fields
survived a save and reopen check.

Two 15 s cuts use samples 480,124 through 660,123 inclusive of the
12 kHz UCSD recording, counting from zero. The message occupies
4.812–10.188 s. One excerpt preserves the original samples. The other
applies constant gain of +25.52 dB for presentation. The frozen receiver
returned the exact message once from each excerpt. Both are replays of
one signal. The unchanged 88.533 s recording remains the evidence for
the live test and both background intervals.

## Spectrogram of the successful reception

Draft 4.1 adds the 15 s UCSD spectrogram on page 12. The original
180,000 samples matched the corresponding portion of the full WAV.
The overview marks the 1,250–1,750 Hz audio channel and the decoded
4.812–10.188 s interval. Both views share the median background
spectral density in that channel as their reference.

For the detail, we divided the frame into 126 intervals of 512 samples
at 12 kHz, including the two lead intervals. We evaluated the 21 Level 1
tones at the previously fitted +11.4 Hz offset. The strongest received
tone matched the saved transmit reference in 96 intervals. Direct
sinusoidal projection independently reproduced all 2,646 displayed
power cells and the comparison strip. The comparison used the known
waveform after reception. It does not measure bit error rate or SNR.

The live result remains one exact nine-byte payload. The propagation
mode and K1 timing remain open. The private report package includes
the editable source and the offline plotting procedure. All 13 pages
were rendered and inspected. The bookmark, link and 19 form field
checks passed.

## 20 m comparison • receive checks from 18:46 to 18:53 UTC

We prepared the 40% RF and 80% audio comparison for 14.105000 and
14.113500 MHz USB. Each profile selects one dial. The phone hold,
−20 dB mixer, raw meter stops and 500 ms release check remain in force.
The offline receiver comparison rejects controls from another center.

At Julian, the first two 15 s checks of the 14.106500 MHz center found
persistent peaks 6.43 and 8.52 dB above the median. A 15 s recheck
and an extended 45 s check passed. At 18:52:37 UTC the final check
found activity at 14.106560 MHz, 3.61 dB above the median. This exceeded
the 3 dB screen. The check stopped before the tuner command. The radio
returned to 7.098500 MHz USB in receive with nominal 40% selected.
No tuner carrier or Linkwise frame was sent. The alternate center at
14.115000 MHz passed two earlier receive checks. It requires separate
operator clearance before use.

The UCSD KiwiSDR delivered four continuous, unclipped captures with
manual gain 50 and a 300–2600 Hz USB passband. The values below are
medians of 20 one-second recorded power measurements in the first
20 seconds of each visit. Each measurement integrates 1250–1750 Hz
using 100 ms Hann windows and 50% overlap. The reference is full-scale
amplitude squared. Times mark packet arrival at the host.

| UTC | Center MHz | Median dBFS |
| --- | ---: | ---: |
| 18:46:15 | 14.106500 | −47.89 |
| 18:47:31 | 7.098000 | −48.48 |
| 18:48:34 | 14.115000 | −49.79 |
| 18:52:15 | 14.106500 | −48.84 |

The 14.115 MHz background was 1.31 dB lower than the 7.098 MHz
background in recordings 62 seconds apart. These samples include
interference. They cannot establish relative path loss or SNR. The
18:25 UTC 40 m live decode remains the reference. There is no 20 m
payload score for this visit. Audio, traces and the reproducible
comparison remain in the private station archive.

All 149 offline tests passed with the installed attended MCP modem and
the separate loopback observer. Virtual 20 m checks exercised both
USB dials and the stop at forward code 96. These checks did not key
the physical radio or deploy a new live profile.

## 20 m attended attempt at 14.115000 MHz • 18:59 UTC

**Interrupted during playback.** After separate clearance for the
alternate center, both stations used 14.113500 MHz USB. One attended
automatic tune ended at 18:56:47 UTC. The operator reported STATUS
off and solid green SWR. The IC-7200 returned three RX replies with
the tuner engaged. The 33 tuner samples peaked at raw forward 56 and
SWR 0. UCSD recorded that visit separately.

We installed the tested station policy and verified the frozen decoder
against the successful 40 m run. The operator held for one fresh frame.
The nominal RF setting was 40%, digital amplitude 80%, USB level 239
and both playback channels at −20 dB. The first two forward codes in
playback were 90 and 96, compared with 79 and 81 on 40 m. The second
sample crossed the ceiling of 95 at 318.521 ms after the TX reply.
Release was requested at 318.659 ms. Three RX replies followed in
134.274 ms. SWR and ALC peaked at raw codes 33 and 59.

The player accepted 12,000 of 258,048 samples. Those 250 ms of audio
cannot establish the duration of RF output. The operator confirmed
panel RX, audio stop, ALC within the marked zone and CW identification.
The station returned to 7.098500 MHz USB filter 2 with nominal 40%
selected. Both mixer channels read −20 dB. No retry was armed. The
20 m match does not verify a match on 40 m.

UCSD returned 2,057 sequential blocks at 12 kHz, or 87.765 s, without
gaps or clipping. The receiver used the same fixed gain 50 and
300–2600 Hz passband as on 40 m. The saved recording reproduced the
decoder input exactly. Live decoding and replay both yielded zero
valid frames.

An exploratory search of the first 200 ms used ±1 s around estimated
playback and ±40 Hz. On 20 m, 27 of 29 background windows equaled or
exceeded the target correlation of 0.229. On the earlier 40 m run,
none of 29 exceeded the target of 0.367. The 20 m opening could not
be distinguished from background. An interrupted attempt cannot rank
band performance. K1 and the propagation mechanism remain open.
Recordings, identifiers and replay scripts remain private.

## IC-7200 band response and trip review • 24 December

**Decision.** Retain the forward ceiling of 95, the SWR ceiling of 80
and the ALC stop at 120. This review used archived data only. No radio
settings, live policy or authorization changed.

| UTC | Band | First two forward codes | First ALC | First SWR | Audio frames accepted |
| --- | --- | --- | ---: | ---: | ---: |
| 18:12 | 40 m | 79, 80 | 26 | 2 | 25,440 |
| 18:25 | 40 m | 79, 81 | 26 | 2 | 258,048 |
| 18:59 | 20 m | 90, 96 | 59 | 33 | 12,000 |

These are staggered playback polls. The 20 m record contains one ALC
and one SWR reading during playback. The three intended waveforms
share the first 4,097 scaled samples. Their first 12,000 samples differ
by less than 0.002 dB in RMS level. Every logged mixer check read
−20 dB on both channels with playback enabled. The first forward polls
were 74–79 ms after the first audio acceptance. This weakens the case
for a mixer reset or louder opening. Host times cannot align those
samples to RF precisely.

The [IC-7200 service manual, section 3-1](https://www.radioamatore.info/attachments/272_IC-7200_service_manual.pdf#page=50)
shows how forward detection feeds ALC. Reflected power and PA current
can also affect control. Changes in gain, detector response or the
load across bands remain plausible. ALC gives no independent wattage
check. Native [Hamlib 4.7.2](https://github.com/Hamlib/Hamlib/blob/4.7.2/rigs/icom/ic7200.c#L56-L85)
and the station power curve agreed within 0.000005 W across all 256
codes. That checks conversion arithmetic only. The nominal values of
25 W at 95 and 25.5 W at 96 have no measured uncertainty for this rig.

Offline replay reproduced all three historical outcomes. The 20 m
forward polls were 133.404 ms apart. Release was requested 0.138 ms
after the second reply. The third RX reply arrived 134.199 ms after
the request and the RX check completed at 134.274 ms. Neither time
measures RF decay. A ceiling of 96 would pass both observed samples.
The remaining 95.35% of the frame is unobserved. On the complete 40 m
record the highest forward code first appeared 1.158 s after initial
audio acceptance, well beyond the 20 m record.

All 27 targeted offline checks passed. The private review package
contains the replay, meter traces, reference excerpts and curve table.
[Issue #211](https://github.com/8r4n/linkwise/issues/211) tracks a
reduced-drive option and the independent two-band measurements needed
to evaluate a higher ceiling. A changed drive would preclude a direct
same-settings comparison.

## Reduced drive at 14.115000 MHz • 24 December

For [#211](https://github.com/8r4n/linkwise/issues/211), the attended
[60% audio profile](../tools/attended-ptt/PHONE.md#reduced-drive-at-14115000-mhz)
binds the 14.113500 MHz USB dial to nominal 40% RF, USB level 239 and
the −20 dB mixer lock. The control change reduces digital amplitude by
2.50 dB. The raw meter limits and PTT release deadline are unchanged.

All 154 distinct offline tests passed, including the separately run
loopback observer. The simulated MCP run completed 258,048 samples.
Independent forward 96, SWR 81 and ALC 120 injections each stopped the
virtual player and produced three RX replies. Tests rejected 60% on
the other dials, LOW power and adjacent gain settings.

We froze a fresh identifier and the existing receiver before the attempt.
The positive control reproduced the successful 40 m recording with
one exact payload. The 20 m acceptance rule requires a complete request,
one exact live decode before end of input, continuous unclipped audio
and at least 30 seconds of background on each side.

### Attended 20 m result • 19:14:51 UTC

**Forward trip. No complete payload received.** The first handset
session failed the hold freshness check before the permit was spent.
The IC-7200 remained in RX. We kept that 42.069 s UCSD recording as a
background control. The operator paired again with a fresh code and
the same heartbeat limit. A new 15 s local screen passed. Only the
second session issued a permit. We used the previous 20 m match and
sent no tuning carrier.

| 14.115000 MHz center | 80% audio | 60% audio |
| --- | ---: | ---: |
| Forward codes during playback | 90, 96 | 85, 87, 90, 93, 96 |
| Highest sampled ALC code | 59 | 43 |
| Highest sampled SWR code | 33 | 32 |
| Audio samples accepted | 12,000 | 31,680 |
| Trip poll after TX reply, ms | 318.521 | 720.655 |
| Valid live payloads | 0 | 0 |

At 60%, ALC declined from 43 to 31 while the forward indication rose.
Seven mixer observations confirmed both channels unmuted at −20 dB.
The accepted samples represent 660 ms of buffered audio, 12.28% of
the planned frame. The radio returned three RX replies within 133.1 ms
of the release request. Neither duration measures actual RF. The
operator confirmed panel RX, stopped audio, ALC inside the marked zone
and CW identification. We verified 7.098500 MHz USB filter 2 in receive
with nominal 40% and the mixer at −20 dB. The permit is spent.

The KK6UC receiver supplied 2,072 consecutive blocks over 88.405 s at
12 kHz with no clipping. The saved audio reproduced the live decoder
input exactly. Live and replay decoding returned zero valid frames.
In exploratory searches, 10 of 29 background windows equaled or
exceeded the 200 ms opening score and 3 of 26 matched or exceeded the
500 ms score. Neither search establishes reception. The incomplete
attempt cannot rank the bands or establish the propagation mode.
K1 remains open. The controls, audio, release evidence and replay
tools remain in the private station archive.

## Nominal 25% RF and 60% audio at 14.115000 MHz • 24 December

For [#211](https://github.com/8r4n/linkwise/issues/211) the new
[attended comparison](../tools/attended-ptt/PHONE.md#reduced-drive-at-14115000-mhz)
accepts power code 63 only with 60% audio on the 14.113500 MHz USB
dial for 20 m. The phone displays unmeasured watts. The original 40 m
quarter-scale check keeps its 5% audio and separate ceiling. The 20 m
profile retains the live recording check, one phone hold, −20 dB
mixer lock, USB level 239 and three RX replies within 500 ms.

The virtual MCP player completed a full frame. Forward 96, SWR 81
and ALC 120 each stopped a separate simulated session. The unchanged
receiver reproduced exactly one matching payload from the archived
40 m reference before the on-air attempt.

### Attended match • 19:19 UTC

The local 15 s screen passed. One CI-V tuner cycle at 14.115000 MHz
started at the minimum RF setting with UCSD recording separately.
Fourteen keyed meter polls returned forward codes 55–56 and SWR code
zero. These codes do not establish watts or an exact SWR. The tuner
reported engaged and the radio returned three RX replies at 19:19:20.
UCSD saved 1,009 sequential blocks (43.051 s) without overload flags.
The operator reported STATUS off and a steady green SWR light.

We could not identify the tuning carrier in the UCSD recording.
Using the first local TX poll and a median fit to receiver packet
arrivals, we searched a 3 s interval starting 0.5 s before the
estimated onset. We stepped a 1 s Hann window by 100 ms and compared
the strongest bin within ±40 Hz of 1,500 Hz with the median power
in the 500 Hz channel. Five of eleven nonoverlapping background
intervals scored at least as high as the 10.39 dB peak. At the
1,500 Hz bin alone, four of eleven equaled or exceeded the 6.37 dB
peak. Neither result measures calibrated SNR or absolute timing.

All 159 offline tests passed. The local station verified nominal
25% RF, USB filter 2, engaged tuner and the −20 dB mixer before
receiver preparation. The local 15 s channel check passed again.

### One phone-held MCP frame • 19:22:39 UTC

**The station completed playback. UCSD did not decode the payload.**
MCP delivered all 258,048 samples in the 5.376 s frame with zero
underruns. All 43 mixer observations confirmed −20 dB and playback
enabled on both channels. The observed forward peak fell from 96
in the earlier interrupted 40% RF and 60% audio run to 68 on this
visit. The two visits also differed in tuning and time.

| Raw meter | Peak of 41 polls | Stop at or above |
| --- | ---: | ---: |
| Forward | 68 | 96 |
| SWR | 29 | 81 |
| ALC | 31 | 120 |

The third RX reply arrived within 134 ms of the release request.
The operator confirmed RX, stopped audio, panel ALC inside the
marked zone and CW identification. We restored and verified RX on
7.098500 MHz USB filter 2 with nominal 40% selected. The 20 m match
does not establish a 40 m match. The permit is spent. No automatic
retry or change to a trip threshold occurred.

UCSD supplied 2,117 consecutive 12 kHz blocks (90.325 s) without
clipping. The recorded audio reproduced the live decoder input
exactly. Live processing and replay each returned zero valid frames.
The estimated opening was 46.315 s into the recording. Without a
decoded frame there is no verified arrival time or measured guard
interval relative to arrival.

The full-waveform correlation was 0.0497, below all four independent
background windows from the earlier unkeyed visit. In the same recording,
13 of 30 background windows scored at least as high as the first 200 ms
and 19 of 26 at least as high as the first 500 ms. We found no convincing
evidence of reception. Neither the tune nor the frame establishes a skip
zone or propagation mode. RF output and decay remain unmeasured. K1
remains open. Private station files include both recordings and checks.

## Nominal 25% RF and 60% audio at 7.098000 MHz • 24 December

The [40 m comparison](../tools/attended-ptt/PHONE.md#reduced-drive-at-7098000-mhz)
uses 7.096500 MHz USB. We held the nominal power setting, audio gain,
−20 dB mixer, USB level 239, raw trips, release deadline and frozen
receiver constant relative to the 19:22 UTC 20 m visit. A fresh
identifier and one-use approval were required. We retained the
separate 5% audio profile and its original ceiling. A virtual 40 m
run completed all samples. Separate forward 96, SWR 81 and ALC 120
injections each stopped playback. The positive control again returned
one exact payload from the earlier successful 40 m recording.

### Attended tune • 19:27 UTC

After a fresh local screen and confirmation of UCSD recording,
one automatic CI-V cycle ran at 7.098000 MHz with the minimum RF
setting. Fourteen TX polls peaked at forward code 55 and SWR code 0.
The operator observed STATUS off and a solid green SWR light.
The IC-7200 confirmed RX three times with the tuner engaged.

The separate UCSD recording contains 998 consecutive blocks over
42.581 s. A narrow tone near 1,515 Hz appeared around the estimated
tuning interval. Using the same 1 s Hann search as on 20 m, its peak
was 17.39 dB above the 500 Hz channel median. The largest peak in
11 background intervals was 11.28 dB. The timing and duration are
consistent with the local carrier. This is a candidate detection.
The search cannot identify the sender or measure absolute RF timing.

### 40 m frame • 19:31:08 UTC

**Strong waveform evidence, no live decode.** All 164 offline tests
passed before installation. After a separate 15 s local screen and
UCSD pre-roll, one phone-held MCP session completed 258,048 samples
with zero underruns. All 42 mixer checks read −20 dB and unmuted.
The operator closed the RX and audio-stop review. The permit was
spent and no further transmission was armed.

| Same nominal 25% RF and 60% audio | 20 m | 40 m |
| --- | ---: | ---: |
| Center, MHz | 14.115000 | 7.098000 |
| Forward peak, raw | 68 | 30 |
| SWR peak, raw | 29 | 13 |
| ALC peak, raw | 31 | 12 |
| Three RX confirmations, ms | 133.9 | 132.3 |
| UCSD recording, s | 90.325 | 90.197 |
| Full reference correlation | 0.0497 | 0.1393 |
| Valid live frames | 0 | 0 |

The 40 m recording contains 2,114 consecutive blocks without clipping.
It reproduced the input hash of the frozen live decoder. Full replay,
frequency-corrected replay and reference-aligned excerpts all returned
zero valid frames. The exact payload criterion failed.

A separate search using the known 5.376 s waveform placed its start
at 46.576 s into the 40 m capture. Each 2.688 s half independently
selected that same start on a 1 ms grid. Their offsets were +14.6
and +14.7 Hz, close to the tuning tone. The full-frame score exceeded
the maximum of 0.0571 in seven disjoint off-time searches and
0.0547 in two earlier 40 m background windows.
The +209 ms shift relative to the host estimate includes receiver
and network latency. It cannot establish propagation delay.

The evidence supports a 40 m signal at UCSD on this visit. A known
reference search cannot supply a blind decode. The bands differed
in observed forward indication, matching, noise and time. Neither
relative path loss nor an NVIS mechanism is established. K1 remains
open. Waveforms, logs and search outputs remain private.

After the operator confirmed CW identification and released the
controls, we restored and twice verified RX at 7.098500 MHz USB
filter 2 with nominal 40% RF, the tuner engaged and the mixer at
−20 dB. No separate panel ALC observation was recorded for this run.

### Pilot acquisition and coded decisions on the 19:31 UTC recording

For [#208](https://github.com/8r4n/linkwise/issues/208) we reconstructed
the 48 kHz decoder input for three complete visits and verified the
input hashes against the live logs. An offline double-precision scan
used the 128-sample hop, 25-bin normalization, 24 Level 1 reference
positions and 0, −12 and +12 Hz rotations. Support counts pilots with
at least 10% of local power in the expected bin at the best hop.

| Visit UTC | Best whole-visit score | Support | Hops meeting 0.14 and 12 | Live exact |
| --- | ---: | ---: | ---: | ---: |
| 18:25, 40 m, 40% RF and 80% audio | 0.2204 | 22 | 7 | 1 |
| 19:22, 20 m, 25% RF and 60% audio | 0.0872 | 9 | 0 | 0 |
| 19:31, 40 m, 25% RF and 60% audio | 0.0888 | 9 | 0 | 0 |

The weak 40 m maximum was one hop after the reference-aligned DATA
start. The 20 m maximum was elsewhere in its recording. Thresholds
fitted to these two maxima would have only 0.0016 score separation.
The 40 m full-passband pilot fraction at reference alignment was
0.0253, below the later 0.03 check as well.

For diagnosis only we supplied the known-waveform time and coarse
offset, then used pilot phase to refine the carrier. We compared the
signs of 300 coded-bit metrics to the clean waveform before error
correction. The 19:31 recording had 104 disagreements using energy,
75 with the six-symbol coherent blend and 64 using only coherent
projections with a 12-symbol Gaussian width. None passed CRC. The
18:25 positive control returned the exact payload with all three
methods. The 20 m comparison returned none. These are assisted
diagnostics. The 20 m visit is a nondecode comparison with no
independent assurance of signal absence.

We retained the frozen receiver, CRC and thresholds. The remaining
question in #208 is whether a pilot-only acquisition and soft-decision
method improves blind recovery on held-out material.

### Attended text check preparation

The 40 m nominal 40% RF and 80% audio comparison now supports optional
short text. The one-use MCP ID stays independent of the nine on-air
bytes. The operator sees both fields. The scaled waveform must decode
to exactly the padded text. The local recording and payload stay
private. Fixed text cannot establish freshness. K1 remains open.

The first preparation stopped after 438 receiver blocks when repeated
progress messages filled the phone queue. No transmit permit was spent,
no lockout appeared and the radio still reported RX. We retained that
short recording as preparation only. The transport now queues at most
one outstanding waiting notice. The two-slot limit stays in effect and
heartbeat messages still fail on overflow. A slow-poll test exercised
70 notices, the hold prompt and the full-queue exception. All 35 phone
tests passed. The optional loopback observer test passed with the
receiver build that provides the audio-loopback command. The installed
transmit executable lacks that optional command.

### 19:46 UTC · exact 40 m text reception

The operator paired again and the local 15 s channel screen passed.
One phone-held MCP frame used the engaged match at 7.098000 MHz,
7.096500 MHz USB, nominal 40% RF, 80% audio, USB level 239 and
−20 dB mixer gain. Playback completed all 258,048 samples without
underruns. Forward, SWR and ALC peaked at raw 87, 17 and 27.
Release to three RX replies took 133.7 ms. The operator reported
ALC inside the marked zone, clear intervals and completed CW ID.
The station returned to RX at 7.098500 MHz USB filter 2 and nominal
40% RF. Two readbacks agreed.

The unchanged streaming receiver returned exactly one CRC-valid
Level 1 control 153 frame before EOF, matching the six text bytes
and three spaces. All 2,079 audio blocks were consecutive without
clipping. The 88.704 s recording contained 45.300 s before the frame
and 38.028 s after it. The reconstructed PCM hash matched the live
input and a full replay reproduced one exact frame. The separate
40 m payload criterion passed. These two successes on the same day
do not determine path mode, calibrated RF power or absolute delay.

### Draft 4.3 · One-page reception summary

The first page of the private field report now pairs the two 40 m
spectrograms with their live decode results. A standalone copy uses
the same evidence. For each visit, the transmitted waveform, live
decoder log and fresh full-recording replay agreed on all nine bytes.
Both recordings were continuous and unclipped, with more than 30 s
of background on each side of the frame.

The rings show a separate comparison made after reception. Direct
projection of the saved audio reproduced all plotted cells and the
96 and 80 strongest-tone matches across 126 intervals per frame.
These counts describe individual tones. The live payload checks
establish delivery. The propagation mechanism remains unresolved.

Reviewed all 17 pages and the standalone brief, checked the links,
and saved and reopened all 19 worksheet fields in a test copy.
This review used existing recordings only.
