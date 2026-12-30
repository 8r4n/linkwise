# 15 December 2026 UTC · Recovering lost virtual modem controls

[Loss investigation #145](https://github.com/8r4n/linkwise/issues/145) ·
[Timing #137](https://github.com/8r4n/linkwise/issues/137) ·
[Native chat #136](https://github.com/8r4n/linkwise/issues/136)

## Why calls stopped before verification

In the initial paced trials, five of nine calls disconnected during
opening control traffic. The clients saw a disconnect after about 22 to
24 seconds. Two diagnostic repeats recorded 1,439 bytes from the caller
to its modem and zero bytes delivered by either modem to its client.

The caller opens its first delivery with a poll. A responder can answer
with a short acknowledgment or a queued greeting. The engine had no
recovery for a lost poll acknowledgment. After a valid acknowledgment
the caller asks for the transmit turn. Only BW500 repeated that request
if the request or the grant disappeared. The other widths disconnected
after a single 12-second wait. Neither failure involved the application
verification timer.

## Change under test

For negotiated rates on the virtual cable, the caller now repeats a
missing opening poll at most twice. Each attempt retains a full
12-second response window for a possible greeting. A valid poll
acknowledgment starts a separate turn request budget. Wide virtual
links with negotiated rates use the existing BW500 schedule of three
attempts four seconds apart, with controls synthesized for the actual
width. These retries send only control waveforms. The pending byte
queue and delivery plan remain in place. Exhaustion leaves the bytes
unresolved and closes the session. The native audio route has no new
retries. Chat and modem DATA acknowledgments are unchanged.

## Test plan

Use the instrumented `tools/test-pq-bw.py` with `--tone` and `--paced`
on BW500, BW2300 and BW2750. Run both caller roles for each of
`--impairment loss` and `--impairment burst`. The first schedule removes
caller burst 5. The second removes responder bursts 5 and 6. Count
bursts from one separately per transmitter and include control traffic.
A fixed ordinal can correspond to a different protocol step if timing
changes.

Require both interventions for the paired loss, verified encryption at
each terminal, all three exact messages and the signed receipt for
sequence two within 900 seconds. Require matching strict DATA streams,
no literal test lines, valid offline proofs and a successful bench exit.
Record failures. Do not relax the 120-second application inactivity or
1,800-second total verification limit.

The Xavier runs concurrent trials, up to four in this set, with other
work in progress. Use Linux aarch64, Rust 1.100.1 and disposable
OpenSSL 3.5.10 credentials. The modem build uses
`--locked --offline --features experimental-pq-chat --bin linkwise-modemd`
with debug information disabled. No real credentials, radio or audio
device participate. These trials cannot establish a physical channel
error rate, isolated latency or product qualification.

## Trial artifacts

The saved client is an enrollment-enabled development build. It
predates the added test of reissued certificates with the same station
key. The [instrumented bench](https://github.com/8r4n/linkwise/blob/cdc837cf29cbe8eca70142a3bf9e1eb0f0c9e6eb/tools/test-pq-bw.md)
used a matching copy of the disposable enrollment helper. These
measurements apply to the exact binaries below. The modem was built
from this branch against [6445aee](https://github.com/8r4n/linkwise/tree/6445aee6d11c2ec3b561e8e3da02e40f74aa5e76).
These runs test the virtual modem fix independently of the release
qualification of any chat client.

| Artifact | SHA-256 |
| --- | --- |
| Virtual modem | `de3064a2f3e179208811c1a68f37ddbcf975b8ed7202f075b5cc8ec446e963f4` |
| Client | `33d460d476abd079a210186656da9fc5ec379866d213c6f3ca36774dc418fdbe` |
| Modem Cargo.lock | `eb3e9d4feadb9fa15eb3260452d6d3dc57550061690239c15e6f36522e0af42f` |
| test-pq-bw.py | `56c7960a7494deef3252946d0c1c38a31e7a8c6d26e8b64f52517b16b4bd39bd` |
| test-pq-chat.py | `24f8d36465c0bd0ba73cc988ea2f049f1d4cd48d48c3c8be71ec4fe563a2f590` |

## First observation after the change

At the twentieth waveform burst, the following four sessions had
survived the intended control erasures and reached negotiated modem
DATA. Each caller had submitted 1,439 bytes. Both client receive
streams were still empty. This milestone establishes recovery of the
opening turn only. See [#145](https://github.com/8r4n/linkwise/issues/145)
for subsequent full exchange results and outstanding checks.

| Hz | Caller | Erased | Elapsed seconds | Waveform seconds | Peak accepted level |
| ---: | --- | --- | ---: | ---: | ---: |
| 500 | BB2BB | Responder 5 and 6 | 59.606 | 27.686 | 4 |
| 2300 | BB2BB | Responder 5 and 6 | 55.288 | 27.677 | 4 |
| 2300 | AA1AA | Caller 5 | 40.532 | 33.585 | 5 |
| 2750 | AA1AA | Caller 5 | 41.773 | 33.585 | 5 |
