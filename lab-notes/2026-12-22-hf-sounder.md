# HF Sounder planning and baseline replay · 22 December 2026

[Design](../docs/architecture/hf-sounder-plan.md) · [Software #182](https://github.com/8r4n/linkwise/issues/182) · [Field work #180](https://github.com/8r4n/linkwise/issues/180)

## Verified offline

At source revision `d4c3e25` I checked the
[existing bench verifier](../tools/kiwisdr-bench.py) against the
[distributed synthetic audio](../docs/media/modem/audio-manifest.json).
Two independent invocations produced identical JSON. Both matched all four
WAV hashes and all six expected frames in order, including level, control and
payload bytes. The level-1 demonstration contains three frames. The clean
level-2, clean level-3 and noise-added level-3 examples contain one each.

The decoder was an existing ARM64 debug build reporting Linkwise 0.1.0 on
Ubuntu 20.04.6. Its SHA-256 was
`774558a6fb8a62724356c7b590270c1eb10b5344509ac4bbfc193548bdf0008d`.
Both verifier reports had SHA-256
`6756749cf99d74470905d94c984da9c50af27c6973c710c98865a3b4d459af98`.
This checks the available binary against the fixtures. It does not qualify
a fresh build, receiver conversion, a detection threshold or any RF path.

To repeat from the repository root with Python 3, a compatible Linkwise
executable and a POSIX shell, set `DECODER` to the executable path.
The verifier reads local files only. Inspect both summaries for four files,
six verified frames and a passing result. A different decoder revision may
change report formatting or sample boundaries.

```sh
out=$(mktemp -d)
for run in 1 2
do
    python3 tools/kiwisdr-bench.py verify \
        --manifest docs/media/modem/audio-manifest.json \
        --decoder "${DECODER:?set DECODER to the Linkwise executable}" \
        --output "$out/replay-$run.json" || exit 1
done
cmp "$out/replay-1.json" "$out/replay-2.json"
```

## Planned work and open questions

Start with a unique single-frame source and separate known-waveform detection
from native decoding. The stock generator restarts its sequence for each
pilot. A campaign registry would prevent accidental token reuse. Whether a
separate pseudorandom probe earns its airtime remains an offline comparison.

The software backlog is open. Receiver access for continuous lossless capture,
clock quality, field false alarms and short-path reception remain unresolved.
The baseline replay used no radio or public receiver and changed no scheduled surveys.

## Autonomous passive monitoring · 16:03 UTC

The [worker](../tools/hf-sounder/README.md) now follows the two existing
hourly survey exports. The initial report matched the one-shot snapshot
byte for byte. At startup 40 m had ten usable windows, one exclusion and
thirteen pending. The median of the ten 500 Hz visit medians was −96.95 dBm.
All 24 scheduled 20 m slots were pending. The earlier spot observation was
outside that schedule. None of these counts measures Linkwise delivery.

I verified that the two collection timers were active and the separate
transient user service was running. It reads the files locally and has a
planned close at 15:43 UTC on 23 December, six minutes after the last 20 m
slot starts. This is a scheduled deadline. Completion remains unverified.
The service has a 24-hour runtime bound and does not survive a reboot.
It leaves both collection jobs untouched and cannot control the station.

Six offline tests passed under Python 3.8, including a simulated 72-hour
schedule, restart at expiry, a transient missing export, bounded retries,
malformed inputs and preservation of the last report. The tests use
synthetic CSV data and a virtual clock.

### Limits and next measurements

The [updated design](../docs/architecture/hf-sounder-plan.md#julian-station-policy)
keeps unattended 20 m, 40 m and 80 m Julian beacon probes disabled.
Existing-traffic analysis, autonomous lossless capture, calibrated detection
and a qualified active station adapter remain open under
[#182](https://github.com/8r4n/linkwise/issues/182). No RF, radio tuning
or additional receiver access was initiated.

## Campaign implementation and bench measurements

The [operator guide](../tools/hf-sounder/campaign.md) documents replay,
input contracts and actual limitations. I used the same ARM64 binary as the
baseline. Its file-only encoder removed the need to launch the modem demo
HTTP service. I prepared unique, verified single-frame references at levels
1, 2 and 3 and imported a separate level-1 source WAV.

### Detector and decoder

The seeded [detector run](evidence/2026-12-22-sounder/validation.json)
used the native level-1 reference and an independent complex baseband noise
sequence for each window. The search used ±250 ms and ±10 Hz. The threshold
was 0.60 before the run.

| Input | Observations | Detections |
| --- | ---: | ---: |
| Noise alone | 400 | 0 |
| Tone and noise | 300 | 0 |
| Different native frames | 300 | 0 |
| Reference at +6 dB in 500 Hz | 200 | 200 |

All 200 positive cases returned SNR estimates with median absolute error
0.054 dB. These trials used white noise and whole-millisecond timing
offsets. They do not measure real interference, fading or field sensitivity.

The separate five-receiver synthetic replay used 12 kHz capture WAVs
and the actual 48 kHz decoder. A clean frame matched exactly. A middle-third
erasure retained detection without exact recovery. An empty noise window
was a valid miss. A declared gap was excluded and a missing recording
remained missing. Replay preserved the report bytes. Altering a WAV after
scoring invalidated the matching cached result. The simulated monitor test
also rejected unverified release.

### Autonomous decisions

A [virtual 72-hour run](evidence/2026-12-22-sounder/virtual.json)
denied all 216 physical-band proposals and all 42 duplicate attempts.
Eighteen interrupted or uncertain cases remained inhibited on reopening
the database. Only the virtual load was eligible. This models the station
interface and supplies no evidence of independent hardware release.

At 16:24 UTC a local file-only timer produced the combined 48-row hourly
table and ranked 40 m first. Its recent median was −95.0 dBm. No hourly
20 m visit had yet occurred. The choice identified the only band with
fresh data. No foF2 or live frame delivery input was supplied. The last
refresh is scheduled for 15:44 UTC on 23 December. The upstream survey
timers were left intact.

No new public receiver connection, over-the-air probe, tuning or radio
configuration change was made. The receiver launcher was tested with an
injected local stand-in. Live client timing and continuity, detector
performance under fading, the optional pseudorandom comparison, active
station controls and physical fault tests remain open in
[#182](https://github.com/8r4n/linkwise/issues/182) and
[#180](https://github.com/8r4n/linkwise/issues/180).

All 18 tests passed with the local decoder enabled. At 16:27 UTC I reran
the file-only priority service against the new 16:26 UTC export. The
40 m primary measured −95.65 dBm in 500 Hz. Across 11 usable visits the
median of visit medians was −96.90 dBm, with one exclusion and 12
pending visits. All 24 hourly 20 m slots were still pending. This verified
ingestion of a new survey result while the original jobs continued.

## UCSD receiver qualification

The [subsequent two-session check](2026-12-22-ucsd-qualification.md)
verified packet continuity and relative minute timing. The permitted
autonomous recorder route and absolute sample timing remain open.
