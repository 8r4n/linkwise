# Review BW500 acknowledgement-loss evidence

Use Python 3.8 or newer with its standard library. This tool only reads
local evidence from [the interoperability fixture](../test-vara-interop.py).
It never starts a modem or connects to a host. The test suite replaces
the fixture transport in memory. Run both commands from the repository root.

```sh
python3 -B tools/bw500-review/test_review.py
python3 -B tools/bw500-review/review.py /bench/attempt-001 /bench/attempt-002 /bench/attempt-003
```

Replace the example folders with **all** attempts in acquisition order for
one frozen campaign, including failures. Do not rely on filesystem order.
Keep an independent attempt register so a missing directory or interrupted
fixture remains visible. A trial without a result file needs reconciliation
before interpreting any streak.

## Supported records

Each directory must contain the original `result.json`. The four rows are
the intermediate and final withheld ACK from each responder. Stock responds
in `linkwise-caller` and Linkwise responds in `linkwise-responder`.
Use the fixture's standard 200-byte payload with the default six-byte
reply, a 500 Hz channel, one ACK impairment, verified disconnect and no
reconnect, random payload, extended receiver or additional impairment.
Keep the modem and profile digests, callsign pair, bridge setting and
closing role fixed within the review.

For each reported pass, retain the following evidence.

* `received-0.bin` and `received-1.bin` must match the independently
  reconstructed reply and the two 200-byte deliveries. Both hash lists
  and received lengths must agree with the bytes.
* `transcript.log` must identify a single matching withheld ACK, in order
  after the saved burst and before the final payload result.
* `dropped.f32` must match the corresponding `responder-NN.f32` and
  satisfy the fixture's sample-count check. Both close flags must be true.

The tool accepts ordinary files up to 1 MiB for a result, 8 MiB for a
transcript, 400 bytes for a delivery and 140,000 bytes for a burst.
Run against a private, stable local copy. Do not publish source records,
transcripts, station addresses or audio.

## Output and limits

Exit 0 means the evidence was readable and internally consistent. JSON
lists the original outcomes by ordinal, digests and the current and
longest consecutive pass count per row. A failure, blocked run or bench
fault resets that row. Unvisited rows stay at zero. Mixed candidates,
copied pass transcripts, conflicting records, incomplete pass evidence or
missing inputs stop the review with a nonzero exit and no partial result.

A count of three is a candidate for manual review. The tool cannot prove
that the supplied list is complete or chronological, authenticate the
binaries, identify a physical route, establish which frame was retried,
verify its contents over audio or distinguish live evidence from fixtures.
Inspect retry traces and both endpoint logs independently. The report
always sets `sign_off` to false. The stock version, virtual audio
calibration, client versions, Pat and Winlink Express receipts, sender
closure and any affected wide-mode repeats remain separate checks under
[issue 51](https://github.com/8r4n/linkwise/issues/51).
