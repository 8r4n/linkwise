# WWVB timing at UCSD

Use WWVB as the UTC reference for this path and the local Starlink NTP
gateway to check the host clock. The two radio time words bracket the
recording on one uninterrupted browser socket. Neither host arrival time
nor a scheduled time supplies missing UTC bits. There is no fallback to
WWV if a WWVB word fails.

## Supervised receive-only verification

Use the project checkout with both `tools/hf-sounder` and
[`tools/wwvb`](../wwvb/README.md). The live tool needs Linux,
Python 3.8+, NumPy, SciPy, Firefox at `/usr/bin/firefox`,
systemd-timesyncd synchronized to the configured Starlink peer and
permission for the entire receiver visit and private recording.
The tool uses one muted Firefox window, a temporary profile and the
receiver's web client. It never accesses a transmitter.

Pick a UTC anchor for a permitted receiver window. For example, a
minute-aligned anchor at 18:48 UTC uses the 18:46 and 18:50 UTC words.
Start the command during the ten minutes preceding the launch at
18:45:10 UTC. Remain present through 18:51:20 UTC. Set ANCHOR to a
future ISO timestamp with whole seconds and a trailing Z. From the
repository root, run

```sh
umask 077
out=$(mktemp -d) || exit 1
python3 tools/hf-sounder/wwvb_visit.py "$out/visit" "$ANCHOR" \
  --center-hz 7100000 --supervised-recording-permitted
python3 tools/hf-sounder/wwvb_time.py "$out/visit/trace.json"
```

The alternative 20 m center is 14106500 Hz. This diagnostic never
selects a transmission frequency, issues a permit or starts the
campaign scorer. Keep the WAV and trace private. The fresh destination
prevents accidental replacement. No retry occurs on a busy receiver.
A connection, decoding or integrity failure can leave a partial directory.
Reject the visit. The offline command reads only the trace. It can check
timing without certifying the stored WAV. Both commands return nonzero on
a failed interval. A passed interval alone cannot qualify a field visit.

## What the tools measure

1. The dial starts at 59 kHz USB to place the 60 kHz carrier at 1 kHz
   in a 300–2,600 Hz passband. The browser retains signed in-phase and
   quadrature sums every 120 samples. AGC and compression are off and
   gain is fixed at 50. The phase decoder checks synchronization, minute
   count, parity and the duplicate bit before the host compares the label
   to the scheduled minute. The decoder makes no bit repairs.
2. The first word starts on the minute at or before anchor minus 120 s.
   After 64 s, retune to the selected center minus 1,500 Hz. Save 2,813
   512-sample PCM16 blocks at 12 kHz starting around anchor minus 50 s.
   Retune to WWVB at anchor plus 72 s and start reference collection six
   seconds later. The second word starts on the minute at or after anchor
   plus 85 s. End collection 65 s after its start. Avoid minute numbers
   10–15 and 40–45 for either word because of the [six-minute symbols in section 7 of the NIST specification](https://www.nist.gov/system/files/documents/2017/05/09/NIST-Enhanced-WWVB-Broadcast-Format-1_01-2013-11-06.pdf).
3. Require consecutive packets, confirmed retunes and unaltered settings.
   Compare the two decoded labels with the **nominal** sample span before
   interpolation. Reject an interval error or fitted arrival-delay change
   above 50 ms. Require consistent second edges and a valid Starlink clock
   sample at least every 90 s. Arrival delays include propagation, receiver
   processing and network delivery. They do not identify any single delay.
4. On a passing interval, interpolate sample zero between the two labels.
   Preserve the 10 ms measurement grid, edge variability, clock allowance,
   delay change and slip in the timing budget. A separately supported
   residual bound still has to cover propagation, band-dependent processing,
   start-time bias and RF-monitor uncertainty. The combined limit is
   250 ms. Without that independent evidence, keep the result diagnostic.
5. Preserve the original WAV and its digest. Reject raw clipping or packet
   overload. The verified WWVB analysis path uses 0.5 linear gain on a
   floating-point copy before resampling to 48 kHz. It records this gain
   in the analysis output. The scale applies to signal and noise together.
   The raw and derived overload checks remain active.

## Configuring the campaign listener

Select this profile explicitly for UCSD in the
[campaign listener](campaign.md). The example is deliberately disabled.
Supply the actual receiver agreement, receiver ID, dates, visit count
and measured residual bound in private configuration. Include the
reference carrier and the signal center. Do not enable both time sources.

```json
{
  "host": "kiwisdr.kk6uc.org", "port": 443, "receiver": "R00",
  "authorized": false, "agreement_id": "", "gain_db": 50,
  "wwvb_browser": true, "centers_hz": [60000, 7100000],
  "residual_bound_ms": null, "max_visits": 1,
  "from_utc": "2026-12-22T18:45:10Z", "until_utc": "2026-12-22T18:51:20Z"
}
```

The listener reserves time from 50 s before the first word until 80 s
after the second word. Its private receipt identifies the reference.
The scorer replays both labels from the hashed trace and verifies the
calibration, band, time budget and WAV digest. Failed visits stay excluded.
The previous WWV profile remains available for explicit comparisons and
old evidence. There is no automatic change of reference.

## Offline tests

```sh
python3 -m unittest discover -s tools/wwvb -v
python3 -m unittest discover -s tools/hf-sounder -v
```

Set LINKWISE_TEST_BINARY to the absolute path of a trusted Linkwise
executable for waveform tests. A local Firefox installation enables the
browser packet fixture. It uses a synthetic socket on a blank page.

## Separate manual reception check

Use this only for a supervised, unscored observation. It can identify a
known frame without an independent local RF recording. The operator
handles the transmitter separately. The tools below never key a radio,
play a file, establish clearance or generate transmitter evidence.

Use the same software and recording permission as above. On a shared
station, isolate browser playback from all transmitter inputs. With a
PulseAudio server, set PULSE_SINK for the receiver process to an existing
muted null sink and verify its routing. Keep the server running through
the visit. The optional analysis needs a trusted local Linkwise binary
and its verified reference directory as described in the
[campaign guide](campaign.md). Keep the input files private.

From the repository root, set ANCHOR and an unused output path VISIT.
Set REFERENCE to the directory with the unique reference.wav and
oracle.json, and DECODER to the pinned executable.

```sh
umask 077
tools=tools/hf-sounder
python3 "$tools/wwvb_visit.py" "$VISIT" "$ANCHOR" \
  --center-hz 7100000 --supervised-recording-permitted --reception-only
```

The progress messages show the first decoded word or its error and the
number of verified target blocks after approximately 5, 15, 30, 45, 60,
90 and 120 seconds. They describe data already received. The session
can still fail. Check the actual dial, elapsed time, last arrival and
current errors. A missing first word in this mode allows the recording
to continue. The time check still fails and returns a nonzero exit code.
No host timestamp can repair the missing code. Other acquisition errors
can leave an incomplete folder. The standard timing visit and the field
listener still stop early on a failed first word. The field scorer always
rejects a reception-only trace, even if both words decode.

For a complete visit with result.json, target.wav and trace.json, run

```sh
python3 "$tools/reception.py" "$VISIT" "$REFERENCE" "$DECODER" > review.json
```

The review checks the audio digest, format, packet sequence, retunes,
reference and executable hashes. It replays the timing outcome. It then
searches the complete recording for the strongest waveform alignment.
The score is exploratory. The short-window detection threshold is
unsuitable after searching so many potential start times.

Three parallel native decoder processes each handle one third of the
recording with an extra frame plus a second of context on either side
where available. Each retains matches starting in its own third.
Allow memory and temporary disk for all three clips. The result lists
exact level, control and payload matches by decoded sample position at
48 kHz. Exit zero means analysis completed. Check the outcome separately.
A negative result cannot establish whether a transmission occurred.
Even exact bytes cannot identify the propagation mode or establish RF
power, onset, release, path delay or an absolute sample timestamp.

For diagnostics, subtract nominal packet pacing from monotonic arrival
times. Compare the fifth percentile in adjacent 250-packet windows at
every boundary. Report the largest absolute change with sign, the
largest interarrival time and the loudest retained block relative to
the median block power. Indices are zero-based. Negative relative
positions precede the target. Browser scheduling, receiver buffering
and network delays affect these measurements. They are not sample-loss
proof and never correct the WWVB result.

For an offline check, run
`python3 -m unittest discover -s tools/hf-sounder -p test_reception.py`.
The fixtures cover failed words, scoring rejection, progress validation,
packet timing, overlapping clips and alignment at an unknown start.
