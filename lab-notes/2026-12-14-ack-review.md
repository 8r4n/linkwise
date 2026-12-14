# 14 December 2026 · BW500 ACK-loss evidence review

The [November records](../docs/testing/vara-interoperability.md#november-11-sign-off-retests)
show streaks on different builds. The [review tool](../tools/bw500-review/README.md)
checks one build and waveform at a time. Historical prose is insufficient
to re-score individual attempts.

## Verified offline

Python 3.8.10 passed six tests. The tests replaced the transport and
blocked socket creation. They used the fixture's own payload generator,
ACK withholding functions, saved bursts, transcript writer and result
serializer. A synthetic set of twelve attempts produced three consecutive
passes per row. Injecting a bench fault after two passes and then a pass
left a longest sequence of two and a current sequence of one.

Changes to either received file, the recorded burst, withheld audio,
transcript, manifest, close evidence or candidate digest stopped review.
Reusing an attempt or copying a passing transcript also stopped review.
The summary omitted the fixture callsigns and local directory name.

## Unresolved

No new stock modem or mail-client run was performed. The tests supply
synthetic timings, results and audio buffers. They cannot establish
actual retry or successful close. Keep [issue 51](https://github.com/8r4n/linkwise/issues/51)
open for the frozen virtual route, independent retry and close evidence,
mixed clients and three verified consecutive passes in each required row.
