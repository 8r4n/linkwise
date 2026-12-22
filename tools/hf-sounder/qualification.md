# Qualifying a KiwiSDR receiver

A field result requires three separate checks. Verify contiguous samples,
the UTC time of sample zero and a complete recording through the intended
client. The following diagnostics do not create a `capture.json` or grant
receiver access. Follow the [campaign procedure](campaign.md) for consent,
slot limits and field evidence.

## Julian station clock

The [Julian clock check](../../lab-notes/2026-12-22-ucsd-qualification.md)
verified the Starlink GPS-backed NTP source. On a station using
`systemd-timesyncd`, retain these read-only checks with the private session
log before and after each trial.

```sh
date -u
timedatectl show -p NTPSynchronized -p NTP
timedatectl timesync-status
timedatectl show-timesync -p NTPMessage
```

Check the active peer, synchronization state, last successful poll time,
offset, delay and jitter. Two snapshots can refer to a single poll. Flag
clock steps, loss of synchronization and source changes for review. Keep
the independent local RF monitor timing and remote sample timing in the
uncertainty budget. A small NTP offset alone cannot establish either one.

## Browser transport check

Use a permitted, available session with the standard Kiwi web interface
and an accurate UTC clock. Avoid concurrent surveys. Record the receiver
version, GPS status and local time synchronization report independently.

1. Select USB with a 12 kHz input sample rate, fixed gain and compression
   off. For the 40 m survey check use 7,098.5 kHz USB and cuts of 1,000
   and 2,000 Hz. This 1 kHz capture includes a 500 Hz analysis band.
   Let the receiver settle and keep settings unchanged.
2. Review [packet-audit.js](packet-audit.js). Run it once in the console
   of the connected receiver page. The observer reads the existing SND
   events without transmitting commands, changing settings or retaining
   audio. It stops after 2,813 packets or a 125-second timeout. Keep the
   page active. The observer does not disconnect the browser.
3. On completion export the object as JSON, for example with the Firefox
   console command below. Save the clipboard text as `trace.json` and
   promptly release the receiver. Do not close the page before copying.
4. From the repository root run the Python 3.8+ standard-library audit.

```js
copy(JSON.stringify(window.linkwisePacketAudit))
```

```sh
python3 tools/hf-sounder/audit_stream.py trace.json > packet-report.json
```

The observer depends on the Kiwi page's own JavaScript variables and packet
layout. Check them again after firmware changes. Each row is browser monotonic
milliseconds, UTC arrival milliseconds, unsigned little-endian sequence,
flags, message bytes and sample rate. Each uncompressed mono SND message
has a ten-byte header plus 512 signed 16-bit samples. Respect the endian
flag when measuring clipping. The reference implementations are
[Kiwi audio.js](https://github.com/jks-prv/Beagle_SDR_GPS/blob/efb38e2b25137029cb37a96a94e03366f8d2871e/web/openwebrx/audio.js#L810)
and [KiwiClient](https://github.com/jks-prv/kiwiclient/blob/4eb733e6b6147f7fbeb97ced64cdac029b202d18/kiwi/client.py#L594).

A private automated collector can instead supply one directory containing
`setup.json`, `end.json`, `stats.json` and one row array per line in
`packets.jsonl`. The three JSON files correspond to the same named fields
in the browser export. Keep stats and rows from the same observation window.
The audit requires consecutive numbers modulo 2³², expected packet length and
rate, stable endpoint settings, sufficient duration, matching counts and no
quality faults. Use `--seconds N` for a shorter diagnostic only. Exit 0
means the packet check passed, 2 means it failed and other nonzero status
indicates invalid evidence. Compare the arrival span to one fewer packet
period than the sample duration. Relative arrival range measures the spread
of arrival time minus nominal sample time. Network queues and the event loop
can change arrival time without dropping samples. Neither metric is an
absolute sample timestamp.

## Independent timing diagnostic

For a separate permitted session, use 10,000 kHz USB with 300–2,600 Hz
cuts. Start the two-minute check several seconds away from a minute edge.
On NIST frequencies the observer also emits one three-number row per 60
samples. These are rounded logarithmic levels for 1,000 Hz, 1,200 Hz and
total power. They contain no waveform or phase. The directory input accepts
the same rows in `tones.jsonl`. Run the following against that separate trace.

```sh
python3 tools/hf-sounder/marker_timing.py time-trace.json > timing.json
```

The diagnostic uses the [NIST WWV and WWVH broadcast format](https://www.nist.gov/pml/time-and-frequency-division/time-distribution/radio-station-wwv/wwv-and-wwvh-digital-time-code).
It estimates an arrival-based origin from the median of each packet's UTC
arrival minus cumulative sample duration. At each UTC minute it searches
the following two seconds for an 800 ms tone, in 5 ms steps. A candidate
must be inside the search, at least 8 dB above both guards and 6 dB above
the other tone by median, with over 3 dB dominance for at least 75% of
interior bins. Two like-tone markers within 50 ms of a 60-second spacing
give exit 0. Exit 2 means no qualifying pair. Check the intervening second
pulses against the expected omissions at 29 and 59 seconds. The short-tick
counts are diagnostics. Noise can produce false peaks.

Even a strong pair tests relative timing only for that session. Apparent
delay includes propagation, filtering, packetization, network queues and
host dispatch. The code does not decode the UTC minute number, so it assumes
the local clock is correct. Never transfer the fitted offset to a different
recording. Require an independent clock tie on the same capture with a
documented total uncertainty of at most 250 ms before field scoring.

## File-path regression

Use a trusted, unmodified KiwiClient checkout at the pinned revision with
its Python dependencies including NumPy. This test imports the recorder
directly and opens no network connection. It creates temporary synthetic
WAVs and deletes them on completion.

```sh
python3 tools/hf-sounder/recorder_bench.py "$KIWI_CLIENT_DIR"
python3 -m unittest discover -s tools/hf-sounder -p test_audit_stream.py -v
```

The clean case requires byte-identical PCM from 2,821 counter-pattern
blocks. The negative case omits sequence 903. KiwiClient can write a
readable shortened file. Linkwise checks the progress log before accepting
the file, rejecting the jump from 902 to 904. It also rejects absent logs,
duplicates, reversals, malformed or truncated WAVs and frame-count errors.
The log is expected from the pinned, uncompressed, unsquelched, single
connection with no resampling. It cannot detect a loss before the first
logged block or prove that every analog sample was acquired. Retain the
original and log privately even after rejection.
