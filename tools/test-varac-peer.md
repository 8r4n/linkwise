# Connected text in the Linkwise terminal

[test-varac-peer.py](test-varac-peer.py) runs the real `linkwise chat --varac`
terminal against a synthetic text peer. Two Linkwise modems exchange virtual
BW500 waveforms on loopback. Both use their normal local command and DATA
sockets. The Python peer independently constructs and checks the printable
ASCII records described in the [Linkwise chat reference](../docs/testing/varac-chat.md).
It uses original messages and no external client, recordings or private data.

## Run the test

Use Linux or macOS with Unix pseudoterminals, Python 3.8 or later with
assertions enabled, and the repository's Rust toolchain. Keep
[test-varac-chat.py](test-varac-chat.py) and
[test-virtual-bw500.py](test-virtual-bw500.py) beside the script.
The initial build and [fixture preparation](fetch-modem-profile.py)
can require network access. The test needs only loopback. Run it on a
trusted isolated host because the virtual sockets have no authentication.
Allow twelve minutes for CI on a slow runner.

From the repository root with the default Cargo target directory, run

~~~sh
cargo build --locked --manifest-path rust/Cargo.toml --bin linkwise --bin linkwise-modemd
profile=$(python3 tools/fetch-modem-profile.py)
python3 tools/test-varac-peer.py rust/target/debug/linkwise \
  rust/target/debug/linkwise-modemd "$profile"
~~~

## What a passing run establishes

1. The terminal calls and sends one ordinary line. The synthetic peer checks
   the exact decimal length, space and ASCII body. It sends a sign-on and
   typing indicator together. The terminal labels the sign-on unverified
   and shows a typing status.
2. After a silent interval the peer sends a long reply in three separately
   acknowledged writes, splitting both the decimal length and the text.
   The terminal displays the complete reply without another caller message.
3. The terminal flags a frequency-change request, a file offer, a PKI
   record and a sign-on with a different identity. It keeps the connected
   callsign and accepts subsequent text. A local file command is unavailable.
4. The runner submits a 1,024-byte line plus Enter in one terminal write.
   The peer receives the exact frame without another keystroke. A 1,025-byte
   line stays in the draft for correction and the peer receives nothing.
5. The terminal disconnects. The peer calls back on the same sockets and
   both applications exchange fresh text. The terminal rejects a non-ASCII
   draft. The peer disconnects and the terminal restores its settings on exit.
6. A fresh pair completes only the six BW500 setup bursts. The runner
   withholds further waveforms and closes the cable with text pending.
   The terminal must report unconfirmed delivery and exit with an error.
   A cable-closed diagnostic is expected during this negative control.

The runner prints SHA-256 digests for both executables and the profile,
one result per call direction and a final pass message. Unexpected bytes,
missing terminal rows, failed buffer drains and timeouts exit nonzero.
The receiver checks application delivery independently of modem queue
acknowledgments. Finite quiet intervals also check for unsolicited DATA.

This covers a limited text subset on a clean virtual cable. It does not
exercise a stock VarAC client, another modem implementation, RF, automatic
frequency changes, signed chat or file delivery. A successful run alone
cannot establish interoperability with a particular third-party version.
