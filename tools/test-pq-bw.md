# Benchmark native encrypted chat on a virtual modem pair

Use this bench to compare the same exchange on BW500, BW2300 and BW2750.
It runs two Linkwise terminals on pseudo-terminals, two real software
modems and a loopback cable carrying 48 kHz waveforms. It opens no
radio, audio device or station profile. The modem profile inputs contain
waveform tables. All keys and callsigns are disposable fixtures.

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

## Interpret the output

The script prints fixture checks followed by JSON lines. Save stdout and
stderr and require exit code zero and a final `pass`. A failure, timeout
or unexpected terminal output exits nonzero. The normal sequence is
mutual verification, a 24-byte line, a 12-byte reply, a 1,024-byte line,
then an explicit signed receipt for the second caller message. Each
recipient exports its proof for exact text and sequence verification.
The reply and maximum line carry acknowledgments. The final receipt
must reach the caller. Setup begins at the connect command. Timings are
cumulative through each milestone and include modem call setup. The
bench stops after the requested check and terminates the disposable
processes. Use the separate terminal bench to check normal shutdown.

* `samples` lists burst samples sent by the caller and responder in that
  order. `waveform_s` is their sum divided by 48,000. Bursts include modem
  control messages and acknowledgments. A burst is counted at relay
  time. A receiver can still be processing the last burst.
* `elapsed_s` measures monotonic time, including processing and pauses.
  Paced mode waits for the duration of each burst before forwarding it.
  It does not simulate propagation, noise, fading or a physical sound
  card. The two relay directions are independent. Concurrent runs can
  contend for CPU. Use isolated repetitions for a performance decision.
* `peak_logged_levels` records the highest observed send and acceptance
  levels per endpoint. A zero indicates no matching log entry.
  `child_maxrss` uses getrusage for terminated children. On Linux it is
  the largest individual child peak in KiB, including fixture tools.
  It cannot measure the simultaneous memory of all processes.

Keep logs in a private directory. A normal exit removes temporary
credentials. An abrupt process kill can leave a private temporary
directory. Never reuse a bench identity. These runs cover a clean local
cable only. Record failed attempts separately. Neither a single pass nor
an accelerated run qualifies the deadlines, RF operation or a release.
