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
