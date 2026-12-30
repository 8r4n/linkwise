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
