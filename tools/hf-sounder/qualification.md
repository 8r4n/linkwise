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

## Automatic WWV calibration at UCSD

The field [listener](listen.py) selects the WWV procedure whenever the
receiver host is `kiwisdr.kk6uc.org`. It uses one continuous browser
connection per sounding. An earlier session's correction is never reused.
It has no transmitter interface. The passive surveys remain separate.

### Prerequisites and operation

Use the [campaign prerequisites](campaign.md), Linux with Python 3.8+,
NumPy, SciPy, Firefox at `/usr/bin/firefox` with local Marionette enabled
by the launch flag, and a private writable campaign directory. The station
must already use systemd-timesyncd with the [Starlink GPS time service](https://starlink.com/na/support/article/0873e885-831a-9f4e-4808-2838a28f2e69)
on UDP port 123. No system configuration is changed. Run on a trusted
single-user station. Firefox opens a temporary loopback control socket
and a new muted profile. The observer depends on the public Kiwi page
internals tested with v1.902. Review changes to the page before use.

Keep this example disabled until the receiver operator has agreed to the
browser client, two retunes, dates, visit budget, concurrency and recording
terms. Keep the agreement private. Commission a residual timing bound
independently and document the basis in the station log. Enter the bound
as a positive number of milliseconds. Replace the example dates and
frequencies to cover the plan. Include 10 MHz as well as each signal
center. Avoid overlap with other receiver jobs.

```json
{
  "authorized": false, "agreement_id": "", "receiver": "R01",
  "host": "kiwisdr.kk6uc.org", "port": 443, "gain_db": 50,
  "wwv_browser": true, "residual_bound_ms": null,
  "from_utc": "2026-01-01T20:09:10Z", "until_utc": "2026-01-01T20:13:25Z",
  "centers_hz": [10000000, 7100000], "max_visits": 1
}
```

From the repository root set `root` to the private campaign containing
`plan.json`. Run one listener per authorized receiver. Start it before
the first reservation. Stop with Ctrl-C. A claimed slot cannot be reopened.

```sh
umask 077
python3 tools/hf-sounder/listen.py "$root" /private/ucsd.json
```

The listener rejects overlapping or out-of-agreement reservations before
opening Firefox. For an onset T, use the last whole UTC minute at least
70 seconds before T and the first one at least 85 seconds after T.
Move a top-of-hour marker one more minute outward. Start 50 seconds
before the first marker and reserve through 25 seconds after the last.
The example fits T = 20:11:30 UTC. Session timeout starts cleanup five
seconds before the end. A late start beyond two seconds consumes the slot.
Check the private journal even after a normal exit. The listener continues
to later slots after a failed visit.

1. [Firefox](kiwi_browser.py) checks public station status once. Require
   an active, connected receiver with spare capacity or a server-reported
   preemptible session and external client availability. The server decides
   admission. No retries, credentials or forced disconnects are used.
2. [The observer](bracket.js) taps uncompressed 12 kHz mono SND packets
   before playback, using USB, manual gain 50 and 300–2,600 Hz cuts for
   the entire visit. Start on 10 MHz WWV. After 13 seconds past the first
   minute, tune to center minus 1,500 Hz. From T − 50 s retain the first
   2,813 target blocks (120.021 s). Return to WWV at T + 72 s, settle
   six seconds and finish 13 seconds after the second minute. Only power
   bins and metadata are kept for the WWV windows.
3. [The calibration](bracket.py) checks synchronization and the active
   peer before and after, making two independent NTP queries. Require
   matching originate stamps, server mode, normal leap status, stratum 1,
   absolute offset at most 10 ms and round trip at most 25 ms. Abort on
   clock steps of 25 ms or more, settings changes, socket loss, missing
   packets, clipping, overload, all-zero blocks or unexpected flags.
   The observer reads the monotonic clock on both sides of each browser
   wall-clock read. If the pair spans more than 3 ms it retries immediately,
   at most twice. Reject an unresolved pair. Allow filter and retune flags
   only during transitions. Require one retune flag to each new carrier.
4. At both scheduled minutes require a unique 1,000 Hz WWV candidate
   using the tone criteria above plus at least five of the next nine
   second ticks at 10 dB contrast. A 1,200 Hz WWVH detection cannot
   substitute. Release the channel before the target window if the first
   marker fails. Add the corresponding Starlink server-minus-host offset
   to each arrival-based delay. Reject a change over 50 ms or a nominal
   sample interval differing from elapsed UTC by over 50 ms.
5. For marker epochs A and B at global sample numbers a and b, assign
   sample n the time `A + (n - a) * (B - A) / (b - a)`. Apply this once
   to the first target sample for `capture.json`. Require a start within
   two seconds of T − 50 s. Report a separate linearly interpolated
   arrival delay at T. Do not subtract that delay from the fitted time.

These thresholds are engineering screening choices. The provisional
allowance rounds up the sum of one 5 ms bin, absolute delay change,
absolute sample interval error and the larger of the two absolute NTP
offsets plus their respective half round trips. The residual bound must
cover remaining absolute errors including WWV propagation, marker bias,
undetected sample discontinuities, frequency-dependent receiver delay,
clock error and local RF monitor timing. Reject totals above 250 ms.
Agreement between endpoints cannot bound a common bias, a transient
delay that recovers between checks, or the actual RF start. Minute labels
depend on the station clock. The method does not decode date or time of day.

### Audit and offline replay

Under `visits/TOKEN/R01`, a completed trace holds both clocks, packet
headers, quality counters and tone bins. The packet rows extend the
six audit columns above with phase, carrier Hz, clipped count, nonzero
indicator and stream index. Each tone row starts with its reference phase.
Replay locally without contacting the station.

```sh
python3 tools/hf-sounder/bracket.py "$root/visits/$token/R01/trace.json"
python3 -m unittest discover -s tools/hf-sounder -p test_bracket.py -v
```

Set `token` to the planned ID. Replay returns JSON and exit 0 when the
relative timing checks pass. Invalid or missing evidence exits nonzero.
Replay never writes audio or certifies the residual bound. The tests use
generated packets, a blank local browser page if Firefox is installed,
and optional modem replay when `LINKWISE_TEST_BINARY` is set.

On field success the directory also contains `calibration.json`, the
central `audio.wav` and the final `capture.json`. The listener records
hashes under `listening/R01/TOKEN.json`. The scorer rechecks the fit and
hashes before using the result, even for cached decodes. CSV and JSON
observations include the two delays, effective delay and sample slip.
A rejected calibration is excluded from delivery statistics. A stopped
or failed acquisition can leave incomplete evidence. Never fill in a
missing marker from another session. Protect all private files and
apply the agreed retention period.
