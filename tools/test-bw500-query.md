# Replay a BW500 DATA query race

Use [test-bw500-query.py](test-bw500-query.py) to check issue #152
and issue #145 with two real software modems. A Python relay decides when each
complete waveform reaches its peer. Both daemons use ephemeral
loopback sockets and synthetic callsigns. The test opens no station,
audio device or credential profile.

## Prerequisites and usage

Use a trusted Linux host with Python 3.8 or later, assertions enabled,
the repository Rust toolchain and the two measured BW500 waveform
tables. The fetch helpers check pinned hashes and need network access
on first use. From the repository root run the following commands.

~~~sh
cargo build --locked --manifest-path rust/Cargo.toml --bin linkwise-modemd
python3 -B tools/fetch-modem-profile.py
python3 -B tools/fetch-modem-profile.py --bw500-tone
grid=reference/vara/fixtures/level4/bw500-level4.json
tone=reference/vara/fixtures/tone/bw500-tone.json
modem=rust/target/debug/linkwise-modemd
for scenario in crossed late duplicate missing rising recover long double-loss paced-long
do
  python3 -B tools/test-bw500-query.py "$modem" "$grid" "$tone" "$scenario" || exit 1
  python3 -B tools/test-bw500-query.py "$modem" "$grid" "$tone" "$scenario" --reverse || exit 1
done
~~~

Each invocation takes roughly 15–35 seconds. The default sender is
the caller. With `--reverse` the caller sends a one-byte greeting and
the responder sends the test payload. A successful case ends with
`PASS`, its case name and sender role. A mismatch, timeout or unexpected
host event exits nonzero. The negative tests expect a modem diagnostic
about unacknowledged DATA and a bounded disconnect.

## What each case checks

| Case | Impairment | Expected result |
| --- | --- | --- |
| `crossed` | A direct ACK crosses a short query. Erase the next DATA and release the old query answer. | Keep 87 bytes outstanding. |
| `late` | Release the same answer only after the new short query. | Keep 87 bytes outstanding. |
| `duplicate` | Accept the first query answer, then duplicate it during the next query. | Keep 87 bytes outstanding. |
| `missing` | Erase full DATA number two and forward both alternate queries. | Peer sends no cached positive verdict for number one. |
| `rising` | Repeat `late` after a level-5 answer. Erase the level-6 DATA. | Keep 367 bytes outstanding. |
| `recover` | Drop direct ACKs for both full overs and the closing over. | Deliver 87 bytes once and drain the sender. |
| `long` | Drop the direct ACK and the short-query answer for full over two. | Recover on the alternate long query and deliver 87 bytes once. |
| `paced-long` | Drop the direct reply and the short-query answer on full over two. Pace the recovery and the next full over at 48 kHz. | Keep receiving until over three arrives, deliver 130 bytes once and drain the sender. |
| `double-loss` | Lose both replies on each of two consecutive full overs. | Disconnect before crediting the ambiguous second over. |

The fixture pins level 4 except for `rising`, which negotiates through
level 13. Assertions include waveform lengths for these specific
profiles. All cases use real query timers. Only `paced-long` delays
forwarding. It sleeps for the sample duration of the second full DATA
burst, both queries, the surviving long answer and the third full DATA
burst. Setup, the first over and the final one-byte close use immediate
forwarding. The discarded replies never reach the sender. The other
cases forward all surviving waveforms immediately. CPU starvation can cause
unrelated setup timeouts. Run serially on an idle machine before
attributing a failure to the protocol.

These checks cover a bounded sequence of loss, delay and duplication
on the ordered virtual cable. They do not establish arbitrary replay
resistance, native audio performance or encrypted application receipts.
