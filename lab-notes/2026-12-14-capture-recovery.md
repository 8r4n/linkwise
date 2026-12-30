# Passive audio archive recovery · 14 December 2026

[Issue 109](https://github.com/8r4n/linkwise/issues/109) ·
[Checkpoint helper and tests](../tools/capture-archive/README.md)

## Observed interruption

The local 40 m archive log ended with an empty-string integer conversion
while reading two decoder progress files for a retention decision. The
last successful archive ended at block 930 exclusive. Both writers
truncated their files before updating the index. This is consistent
with a concurrent read during a write. The traceback does not identify
which writer was involved. The decoder and recorder continued.

## Independent coverage checks

The evidence cutoff for the following comparison is 16:58 UTC.
The 40 m session contains 2,724 ten-second blocks of 48 kHz mono
16-bit audio. The first 930 were in 155 one-minute FLAC files.
Raw PCM covered blocks 834 through 2,723 inclusive. All 96 overlapping
blocks agreed byte for byte. All 155 decoded FLAC hashes matched the
original PCM log, as did 219 one-minute archives covering the 20 m
interval. These checks found no missing indexed blocks.

| Evidence window | Covered by original PCM hash | PCM only at recovery | Total |
| --- | ---: | ---: | ---: |
| Primary frames | 58 | 57 | 115 |
| Secondary observations | 64 | 59 | 123 |

Secondary observations include duplicate fits of the primary audio.
No secondary row was added to the primary denominator. These checks
establish retention, not the absence of hardware dropouts or missed
signals. The 40 m scan excluded another 485 seconds for 388 planned
retunes. Five primary records used software channels 500 Hz from the
logged receiver dial. Those five matched the offset decoder log.
The private report distinguishes the dial and the decoded channel.

## Reproduction on the station

The original files remain private. The procedure used Linux ARM64,
Python 3.8 and libsndfile. The public helper tests need only Python.
Use the original block boundaries for an independent reconstruction.

1. For each archived minute, decode to little-endian signed 16-bit
   PCM, verify 2,880,000 mono samples at 48 kHz and compare SHA-256
   with the contemporaneous PCM log. Compare any overlapping raw blocks.
2. In isolated work directories, stage disposable links to the 1,794
   remaining blocks and copies of the metadata. Start the local
   compressor at 930, with an empty primary cursor for the first replay
   and both final decoder indices for the second. Keep the originals
   outside the cleanup directory.
3. For each group of six, verify the compressed file against the source
   after decoding. Check the additional ledger against a fresh hash of
   the six concatenated PCM blocks. Compare the two compressed outputs.

Both passes produced 299 verified minutes totaling 568,590,361 bytes
from 1,722,240,000 bytes of PCM. The empty cursor skipped cleanup on
all 299 passes. With final decoder progress, 90 temporary PCM links
remained. All 1,890 original PCM blocks survived. The second run used
the final helper with an additional check on ahead-of-archive indices.
The two FLAC sets agreed byte for byte. Only one supplementary archive
was kept. Its later hashes cannot supply contemporaneous evidence.

## Worker change and limits

The passive 20 m compression worker alone was replaced while idle at
17:09 UTC. Its predecessor finished through block 1,373. The replacement
started at block 1,374. The first new FLAC decoded to the consecutive
six raw blocks and matched the log digest. The receiver, both decoders
and the audio stream retained their process IDs. A LAN stream request
returned 8,192 bytes of MPEG audio. No radio settings were changed.

The active archiver now tolerates unavailable progress. The running
decoders still use the earlier writers. Atomic publisher versions are
staged for a subsequent capture. Live interrupted-writer testing of
the entire pipeline remains open. Eight synthetic checkpoint tests and
20 existing telemetry tests passed locally. The new checks join the
offline telemetry workflow. Source authorizations, retention periods
and backup policy remain separate under [issue 56](https://github.com/8r4n/linkwise/issues/56).
