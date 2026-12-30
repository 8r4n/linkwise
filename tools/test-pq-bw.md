# Benchmark native encrypted chat on a virtual modem pair

Use this bench to compare the same exchange on BW500, BW2300 and BW2750.
It runs two Linkwise terminals on pseudo-terminals, two real software
modems and a loopback cable carrying 48 kHz waveforms. It opens no
radio, audio device or station profile. The modem profile inputs contain
waveform tables. All keys and callsigns are disposable fixtures.
The bench enrolls both stations in private temporary trust state. It
authenticates its own test files, so it cannot establish the provenance
of a real enrollment fingerprint.

## Run the bench

Use a trusted Linux host with Python 3.8 or newer, a working clock, the
locked Rust build environment and an OpenSSL 3.5+ executable as described
in [the credential and proof bench](test-pq-chat.md). Leave Python
assertions enabled. The two fetch commands require network access on the
first run. They verify upstream measurements against pinned hashes. The
bench itself uses loopback only.

~~~sh
cargo build --locked --manifest-path rust/Cargo.toml \
  --features experimental-pq-chat --bin linkwise --bin linkwise-modemd
python3 -B tools/fetch-modem-profile.py
python3 -B tools/fetch-modem-profile.py --bw500-tone
grid=reference/vara/fixtures/level4/bw500-level4.json
tone=reference/vara/fixtures/tone/bw500-tone.json
for width in 500 2300 2750
do
  python3 -B tools/test-pq-bw.py rust/target/debug/linkwise \
    rust/target/debug/linkwise-modemd "$grid" --tone "$tone" --width "$width" --paced
done
~~~

Add `--openssl /path/to/openssl` to select a separate fixture binary.
Repeat with `--reverse` to make BB2BB call AA1AA. Each invocation creates
new certificates with the same parameters. Both terminals omit
`--encrypt` to check mandatory profile enforcement. Leave off `--paced`
to relay immediately for debugging. Add `--handshake-only` to stop
after both terminals report verified encryption. Omit `--tone` for the
basic modem configuration. The grid argument is ignored on wide modes.
With the tone profile the modems can negotiate through level 13 on
BW500 or 14 on the two wide modes.

## Exercise the virtual cable

Select a schedule with `--impairment`. Use `--paced` with
`--tone` for timing comparisons. A new call starts each transmitter's
counter at one. The counter includes every waveform, even during call
setup. The intervention happens after the ordinary pacing wait.

| Option | Action |
| --- | --- |
| `clean` (default) | Forward every burst unchanged. |
| `loss` | Drop the caller's fifth burst. |
| `burst` | Drop the responder's fifth and sixth bursts. |
| `replies` | Drop the responder's eighth and ninth bursts. |
| `pause` | Delay the caller's fifth burst by two extra seconds. |

For example, set `grid` and `tone` as above and run the later erasure pair.

~~~sh
python3 -B tools/test-pq-bw.py rust/target/debug/linkwise \
  rust/target/debug/linkwise-modemd "$grid" --tone "$tone" \
  --width 500 --paced --reverse --impairment replies
~~~

The schedule fixes direction and ordinal. Protocol timing or retries
can change which frame occupies that position. `--reverse` swaps the
callsigns while keeping the schedule tied to the same roles. Each
`impairment` event reports the transmitter, ordinal, action and sample
count. A link can fail before all scheduled events. An incomplete
schedule or a disconnect before the requested result fails the run.
The bench never substitutes a clean retry. These are deterministic
whole-burst interventions on a local cable. They approximate neither
a particular radio path nor a packet error distribution.

## Diagnose a missed acknowledgment

Add `--trace-bursts` to either command above for timing records. Use
`python3 -B tools/test_pq_ack.py` to run the offline regression tests.
They need Python and the Unix terminal helpers in this checkout.

The bench checks both terminals, the modem delivery logs and the two
relays during each wait. A modem failure or disconnect stops the run
even if the expected terminal stays quiet. The poll interval is at most
100 ms before scheduling delays. Existing success deadlines still apply.
Failures record the harness `phase`, original `phase_sender` and
`phase_sequence` where applicable. These describe the check in progress.
The virtual modem does not expose its internal timer phase on this port.

| Event | Evidence |
| --- | --- |
| `delivered` | The receiving terminal displayed the expected prefix. The offline proof check follows. |
| `modem_ack` | The sending terminal reported that its modem acknowledged the queued message. |
| `receipt_queued` | After verifying the third message proof, the peer accepted the explicit receipt command. |
| `confirmed` | The caller reported a receipt through sequence two. Its proof still needs verification. |

For example, a failure in `modem_ack` after `delivered` can occur even
when every byte reached the opposite DATA tap. Without `receipt_queued`
there is no evidence that a signed receipt was queued. Failure reasons
omit terminal tails, raw child diagnostics, credentials and message text.
The fixture hashes remain available for comparing runs.

With tracing enabled each `burst` includes its source, one-based
directional ordinal, action and sample count. `ready_s` records when the
relay finished reading the burst. `dispatch_s` records when it began
forwarding or discarding it. Both use the monotonic run clock.
`delay_s` sums the requested pacing and hold intervals. `late_s` is the
nonnegative excess over this delay, including scheduler and logging
overhead. `send_s` measures the loopback write and is null for a drop.
These observations cannot establish the modem's decode time, the cause
of a missed reply or RF timing. Tracing adds overhead and omits the
per-process resource sampling used at ordinary milestones.

## Interpret the output

The script prints fixture checks followed by JSON lines. Save stdout and
stderr and require exit code zero and a final `pass`. A failure, timeout
or unexpected terminal output exits nonzero. The normal sequence is
mutual verification, a 24-byte line, a 12-byte reply, a 1,024-byte line,
then an explicit signed receipt for the second caller message. Each
recipient exports its proof for exact text and sequence verification.
The reply and maximum line carry acknowledgments. The caller exports
the final receipt and verifies that it covers sequence two in the same
session. The bench records `confirmed` on receipt before that extra
offline check. Setup begins at the connect command. Timings are
cumulative through each milestone and include modem call setup. The
bench stops after the requested check and terminates the disposable
processes. Use the separate terminal bench to check normal shutdown.

* `samples` lists burst samples sent by the caller and responder in that
  order. `waveform_s` is their sum divided by 48,000. Bursts include modem
  control messages, acknowledgments and bursts discarded by the relay.
  Each counts when the relay acts. A receiver can still be processing
  the last burst.
* `elapsed_s` measures monotonic time, including processing and pauses.
  Paced mode waits for the duration of each burst before forwarding it.
  The two relay directions are independent. Concurrent runs can
  contend for CPU. Use isolated repetitions for a performance decision.
* `data_sent` counts bytes from each CLI to its own virtual modem.
  `data_received` counts bytes returned to each CLI. `data_unreceived`
  subtracts the opposite receive offset from each send offset. A temporary
  gap can include bytes still in transit. All three arrays use caller first. The loopback proxies retain up to 65,536 bytes per
  stream in memory and fail closed on overflow. `data_checked` means
  each transmitted stream matched the opposite receive stream byte for
  byte, contained only bounded strict chat frames and contained none of
  the three literal test lines. On failure, `literal_text_seen` covers
  only complete test lines in captures up to that point. A test that
  stops before verification has submitted no chat text. These checks
  alone cannot establish confidentiality.
* `client_peak_kib` and `modem_peak_kib` sample the Linux `VmHWM`
  process high-water marks in KiB. `client_cpu_s` and `modem_cpu_s`
  sum user and kernel ticks for each process, converted to seconds.
  Entries use caller first, accumulate from process startup and exclude
  separate proof verifiers. Unavailable readings appear as null. Compare
  snapshots at `mutual_verification` and `confirmed` for the timed stages.
* `peak_logged_levels` records the highest observed send and acceptance
  levels per endpoint. A zero indicates no matching log entry.
  `modem_failures` retains the latest logged delivery error per station.
  `child_maxrss` uses getrusage for terminated children. On Linux it is
  the largest individual child peak in KiB, including fixture tools.
  It cannot measure the simultaneous memory of all processes.

Keep logs in a private directory. A normal exit removes temporary
credentials. An abrupt process kill can leave a private temporary
directory. Never reuse a bench identity. Record failed attempts separately.
Compare the elapsed time with a predeclared target in addition to
checking exit status. A single pass or an accelerated run cannot qualify
the deadlines, RF operation or a release. See the
[initial impairment results](../lab-notes/2026-12-15-pq-impairment.md).
