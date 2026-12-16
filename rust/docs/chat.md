# Direct chat over Linkwise

`linkwise chat` opens a terminal for one direct call through a local
modem. **Ordinary chat starts unencrypted.** The 0.1.1 preview installers
include experimental encrypted native chat. Installation leaves it off.
Use disposable identities, test text and isolated virtual links with
radio hardware disconnected for encrypted chat tests.

| Command | What to expect |
| --- | --- |
| `linkwise chat LOCAL` | Native v2, plaintext, no peer authentication. |
| `linkwise chat --pki FILE LOCAL` | A version 1 profile signs v2 text and can require encryption. An enrolled version 2 profile requires encrypted v3. |
| `linkwise chat --pki FILE --encrypt LOCAL` | Require encryption from the start using the selected profile. |
| `linkwise chat --varac LOCAL` | Experimental plain text for a VarAC peer. The other operator runs VarAC. |

Replace `LOCAL` with your modem callsign. Put options before the callsign.
The default port pair is 8300 for commands and 8301 for DATA. To override
it, append both distinct ports, for example `linkwise chat AA1AA 18300 18301`.
Both sockets use IPv4 loopback. Chat needs a terminal for input and output.
Use `linkwise chat --help`, `linkwise chat --varac --help` or
`man 1 linkwise-chat` for the command reference.

## Start a station

For ordinary chat, use the [station setup guide](modem-setup.md) to
configure BW500 and obtain the measurement profile. Start the daemon
and client in separate terminals on the same computer. Use the callsign
from your station configuration.

~~~sh
linkwise-modemd --serve-station station.json
linkwise chat YOURCALL
~~~

The modem starts with listening off in chat. To receive a direct call, enter
`/listen on`. To originate one, enter `/connect PEERCALL`. Once the peer
window opens, wait for `Chat v2 ready` before typing a line and pressing
Enter. With `--pki`, wait for the verified peer notice and let `TX pending`
clear. With `--encrypt`, check for `verified, encrypted`. Use the current
client at both ends. Ordinary Linkwise calls now require v2. Earlier
native clients cannot join. To call a VarAC operator, start the client in
[VarAC text mode](#chat-with-a-varac-operator) before connecting.

Use `/disconnect` to end the call or `/quit` (also Ctrl-C) to close the
session and release the modem. When coordinating a direct bench call with
VarAC, use BW500 and select a regular operating frequency in VarAC to avoid
its calling-frequency QSY exchange. Use virtual audio with CAT, PTT, CQ,
beacons, and reporting disabled during a radio-free test.

## How to confirm delivery

On a native call, send a line such as `&IT&` or `<SFAB>`. Both appear as
ordinary text. Only a file command can start a transfer. Numbering starts
at one in each direction and resets on the next call.

| Terminal indication | Meaning |
| --- | --- |
| Local echo and `TX pending` | Your station queued the line. |
| `Modem acknowledged queued text #2` | The modem cleared your second line. Peer confirmation can arrive separately. |
| `Peer received through #2` | The other application reports accepting your first two lines into the peer window. |
| `Delivery unconfirmed` | No matching confirmation arrived before the call ended. The text may have arrived. |
| `Incomplete incoming record discarded` | The incoming stream ended partway through a record. Its contents are discarded. |

Your next reply automatically confirms all peer text accepted so far.
If you have nothing to add, type `/ack` in the peer window. This sends
one cumulative receipt when one is due. Silence generates no receipt
traffic and a receipt never triggers another receipt. Let the modem
finish before leaving. Disconnecting does not send an automatic receipt.

A receipt says nothing about whether a person read the message. Plain
receipts are unauthenticated. Both [signed and TLS calls](pki.md)
verify the sender and bind receipts to that call. In strict v3, a receipt
also commits to the sequence of accepted signed messages. After 256
unconfirmed lines the sender must wait for the peer to reply or use
`/ack`. See the [v2 format](chat-v2.md) and
[strict v3 records](../../docs/architecture/experimental-pq-chat.md#session-and-record-format).

## Chat with a VarAC operator

Use the normal Linkwise modem on your station. The other operator uses
VarAC with their own supported VARA HF modem. Agree on a regular operating
channel and BW500 at both ends. The local modem needs the same callsign
you pass to the terminal. A receive-only diagnostic socket cannot host a
two-way call.

~~~sh
linkwise chat --varac YOURCALL
~~~

Replace `YOURCALL` with your station callsign. If your ordinary Linkwise
command and DATA ports differ from 8300 and 8301, append both numbers in
that order. This option selects the application behavior for the terminal.
It needs no special modem profile or second pair of ports.

1. To call, enter `/connect PEERCALL`. Wait for the peer window and
   `Connected at BW500`, then type a short line and press Enter.
2. To take a call, enter `/listen on` and have the VarAC operator call
   your station. Let the caller send the first line. Listening starts off.
3. Watch the queue indicator. An acknowledgment records modem progress.
   Ask the peer to confirm receipt if the message matters. Use
   `/disconnect` to drain and leave, or `/quit` to exit.

**Peer mode is experimental.** The [earlier VarAC 16.1.8 trial](../../docs/testing/varac-chat.md#observed-text-round-trip)
demonstrated two text round trips with Linkwise calling. Each needed
another caller line to release a queued reply. With the other end calling,
only the connection was confirmed. The [current automated test](../../tools/test-varac-peer.md)
uses a synthetic peer. [Issue 127](https://github.com/8r4n/linkwise/issues/127)
tracks fresh tests of real keyboard delivery, idle replies and reconnects.

### What the terminal sends

Enter submits one length-prefixed text record, up to 1,024 printable ASCII
bytes. An invalid line stays in the draft. Edit it or clear it with Ctrl-U.
Use `//` for a literal leading slash. No sign-on, typing, automatic reply
or filler text is generated. The mode blocks Linkwise file transfers,
certificates and encryption. Start ordinary chat without `--varac` for
those Linkwise features and UTF-8 transmission.

### What the terminal displays

A matching sign-on appears as an unverified notice. A different callsign
cannot change the active peer. The typing indicator clears on another
record, after eight seconds or at disconnect. A frequency-change request
is shown for manual coordination. The terminal cannot change the dial.
File and PKI records are ignored with a local notice. Incoming text uses
the ordinary bounded decoder and terminal display protections.

## Verify a station identity

### Enrolled version 2 profile and strict chat v3

Run `linkwise pki capabilities`. For strict chat require
`experimental_pq_chat` and `strict_profile_requires_encryption` to be true
and `encryption_default` to be false. This describes the build.
Check each live session separately.

Use the [encrypted chat guide](../../docs/install/encrypted-chat.md)
and [offline enrollment procedure](../../docs/architecture/pq-enrollment.md)
for two separately provisioned virtual stations. Each needs its own
version 2 profile selecting `p256_mlkem768_mldsa65`, private key and
private `LINKWISE_PQ_STATE` directory. Obtain the exact manifest digest
through an independent trusted channel. Once enrolled, keep that state
across restarts. Setting the variable blocks ordinary and version 1
native chat in that shell. Explicit VarAC mode is separate.

With the receiver's virtual modem on ports 18310 and 18311 and the
caller's on 18300 and 18301, run each pair in its own enrolled terminal.
Stop if a profile check fails.

~~~sh
linkwise pki check BB2BB.json &&
  linkwise chat --pki BB2BB.json --encrypt BB2BB 18310 18311
~~~

~~~sh
linkwise pki check AA1AA.json &&
  linkwise chat --pki AA1AA.json --encrypt AA1AA 18300 18301
~~~

Enter `/listen on` at BB2BB, then `/connect BB2BB` at AA1AA. Both ends
must show `Chat v3`, the expected verified peer and `verified, encrypted`.
Confirm the TLS 1.3 notice with P-256 plus ML-KEM-768 and ML-DSA-65.
Even without `--encrypt`, the strict profile requires encryption.
There is no in-call upgrade or fallback. This hybrid key exchange
retains P-256. The preview has no production approval or FIPS validation
claim.

The default width is 500 Hz. Only a strict profile accepts
`--bandwidth 500`, `--bandwidth 2300` or `--bandwidth 2750`.
Select the same width at both virtual modems and both clients.
Strict chat excludes `--enroll`, `--secure-config`, file transfer and
VarAC. An in-call offer or QSL card cannot enroll a strict peer.
On failure, preserve the profile and trust state. Check the peer,
clock, provider and revocation list before retrying.

### Version 1 profiles and signed v2

The [shared PKI guide](pki.md) covers version 1 credentials. Start both
clients with `--pki FILE --enroll` for [certificate exchange](pki.md#exchange-certificates-in-chat)
or import from a [QSL postcard](pki.md#mail-a-qsl-card-with-public-certificates).
Verify the full certificate fingerprints independently. Relaunch without
`--enroll` for text. Signed plaintext displays `|V` and remains readable.
Use `--encrypt` at both ends for protection from the first line.
The [earlier hybrid profile](pki.md#require-hybrid-post-quantum-chat)
uses classical identities and the separate `pqc-chat` feature.

In a verified signed call, use `/encrypt` at both terminals to upgrade
when both profiles allow it. Wait for `verified, encrypted` and review
the draft before pressing Enter. Earlier text remains exposed. A failed
upgrade ends the call. The `|E` marker indicates encryption without
identifying the key exchange.

### Exchange a signed line

Use two separately provisioned version 1 profiles with current certificates,
independently checked peer identities and a current revocation list. Both
must permit signed plaintext for this example. Use a separate test bench
outside any strict launcher. Preserve the policy on enrolled stations.
The [setup command](../../docs/install/encrypted-chat.md#guided-setup)
creates strict version 2 credentials only.

In BB2BB’s private working directory run the receiver, then enter
`/listen on`.

~~~sh
linkwise pki check BB2BB-v1.json &&
  linkwise chat --pki BB2BB-v1.json BB2BB 18310 18311
~~~

In the other terminal start AA1AA and enter `/connect BB2BB`.

~~~sh
linkwise pki check AA1AA-v1.json &&
  linkwise chat --pki AA1AA-v1.json AA1AA 18300 18301
~~~

1. Check the expected peer at both ends. Wait for `verified, signed`.
   From AA1AA send `Test log 042`. BB2BB should see AA1AA with `|V`.
   This line is readable to anyone who captures it.
2. At BB2BB enter `/proof message.json`, then `/ack`. AA1AA should see
   `Peer received through #1`. This confirms application acceptance.
3. After `/disconnect` and `/quit`, BB2BB runs
   `linkwise pki verify-chat BB2BB-v1.json message.json`. Require a
   successful exit, `verified_sender` equal to `AA1AA`, `recipient` equal
   to `BB2BB` and the expected `message.text`. A signature authenticates
   a station key. It cannot identify the person at the keyboard.

For confidentiality from the first line set `allow_chat_encryption` to
true in both version 1 profiles and add `--encrypt` before each callsign.
Repeat the call. Wait for `verified, encrypted`, expect `|E` and verify a
fresh proof. Check that `message.transcript.encrypted` is true. If a
signature or identity check fails, stop the exchange and recheck the
trusted certificates, clock and revocation list with the peer.

### Keep a signed message or receipt

In the selected peer window, use `/proof message.json` for the latest
verified incoming text. In strict v3, `/receipt-proof receipt.json`
saves the latest verified acknowledgment. It may include a reply.
**Both files can reveal plaintext.** Use a private directory and a new
filename for each export. Save before another message or call replaces
the evidence. Run `linkwise pki verify-chat FILE PROOF` with the
recipient's profile. Reconstructing the acknowledged prefix also needs
the ordered signed messages. See the [proof history guide](../../docs/architecture/pq-proof-history.md)
for archiving public keys before rotation.

## Terminal controls

| Command or key | Effect |
| --- | --- |
| `/ack` | Confirm accepted native text when no reply is planned. Unavailable in VarAC mode. |
| `/status` | Show the link and listen state in the current window. |
| `/who` | Show your callsign and the current peer. In the Status window, show the active call. |
| `/window N` or Alt+0–9 | Select a numbered window. Window 0 is status. An asterisk indicates activity in another window. |
| Up/Down | Recall up to 100 recent submissions across windows. Check the selected peer before sending. |
| Page Up/Down | Navigate the current window's scrollback. |
| Backspace or Ctrl-U | Delete the last character or clear the draft. |
| `//text` | Send a literal leading slash. |
| `/help` | Show commands and key bindings. |

Each window has its own draft and bounded scrollback. Chat keeps up to nine
peer windows and 200 records per window in memory. A new peer evicts the
oldest retained peer window once the limit is reached. Messages wrap at word
boundaries and reflow when you resize the terminal. Long words and URLs
can span several rows.

Native messages can contain up to 1,024 UTF-8 bytes without control
characters. The CLI keeps a draft while the modem sends the previous
line. Review a draft in its peer window before sending it. The client
never replays an interrupted line.

## Presence

The peer and Status windows show local-time notices when a station joins,
leaves, disconnects, or hits a call timeout. A PKI peer joins after
verification. A locally requested orderly disconnect is shown as a leave.
An unqualified modem disconnect is shown as a disconnect. The client uses
connection notices and existing call deadlines, so a quiet peer stays
connected. Each roster covers one direct call.

## Transfer a file

In ordinary v2 chat without `--pki`, select the connected peer window
and enter `/sendfile PATH`. The peer reviews the offer and enters
`/accept 1` to save under the offered basename in the directory from
which chat was started. Use `/accept 1 PATH` to save elsewhere or
`/reject 1` to decline. Enter paths with spaces directly, without
shell quotes. Only one plain transfer can run at a time. Each file is limited to
32 KiB at the sender and after expansion, with a small allowance
for gzip overhead on the wire.

Linkwise compresses the file with gzip and verifies SHA-256 over the
compressed bytes before publishing the received file. The received file is
published only if the chosen path is free. `/transfers` shows progress.
The sender reports delivery only after the peer sends its application
receipt. If the receipt is lost, the peer may already have the file.
`/cancel 1` stops queued file writes and notifies the peer at a record
boundary. If cancellation would leave a partial record, the client
aborts the call. The client does not automatically resume or resend.

All file transfers require a build with the secure-transfer feature.
Linkwise checks the AWS-LC provider's FIPS mode before hashing.
Plain SHA-256 checks file integrity without authenticating the peer.
VarAC text mode ignores file offers. Neither version of authenticated
chat accepts plain file offers.

## Use an encrypted file session

Build with the `secure-transfer` feature and follow the
[secure transfer guide](secure-transfer.md) to configure certificates
and peer pins on both stations. Each chat configuration must use the
same local callsign and ports as the chat instance. Start both clients
with `linkwise chat --secure-config FILE LOCAL [COMMAND_PORT DATA_PORT]`.

This file configuration does not encrypt chat text. It can accompany a
version 1 PKI profile. Strict v3 and VarAC text exclude it.

The receiver enters `/receivefile --encrypt PATH` first and chooses the
destination. The sender enters `/sendfile --encrypt PATH`. Each chat
client uses its modem attachment for a dedicated mutually authenticated
TLS 1.3 session. An active chat call closes before the transfer starts,
and the terminal returns with listening off. Reconnect to continue
the conversation. Ctrl-C interrupts a running encrypted transfer.

The secure session requires the AWS-LC FIPS provider and authenticates
the configured peer before sending the gzip stream. The receiver verifies
the authenticated SHA-256 digest, enforces the configured size limit
after decompression and publishes
without overwriting. The filename is selected locally by each operator.
Errors stop the transfer without trying plaintext. Both peers need the
`secure-transfer` feature. Deployment validation depends on the
module version and operating environment described in the secure transfer
guide. Use encryption on virtual audio or
another transport where it is authorized. U.S. amateur-radio rules
generally prohibit transmitting messages encoded to obscure their meaning.
[47 CFR § 97.113(a)(4)](https://www.ecfr.gov/current/title-47/chapter-I/subchapter-D/part-97/subpart-B/section-97.113)

## Radio-free checkout

From the repository root, build the client and modem, fetch the verified
profile, and run the two-station terminal regression. It uses PTYs and two
Linkwise daemons wired together by their virtual audio sockets.

~~~sh
cargo build --locked --manifest-path rust/Cargo.toml --features audio-device --bins
profile=$(python3 tools/fetch-modem-profile.py)
python3 tools/test-varac-chat.py rust/target/debug/linkwise rust/target/debug/linkwise-modemd "$profile"
~~~

The [installed encrypted client checks](../../docs/install/encrypted-chat.md#try-both-roles-without-a-modem)
exercise strict v3 separately.

The ordinary v2 bench uses the terminal program and BW500 modem.
It checks literal controls, a compressible reply, cumulative
receipts, the final `/ack`, an unanswered line, reconnect and terminal
restoration. For signed and encrypted checks, rebuild with
`--features secure-transfer` and run
`python3 tools/test-pki.py rust/target/debug/linkwise rust/target/debug/linkwise-modemd "$profile" --receipts-only`.
The latter needs OpenSSL on PATH for temporary test credentials.

## Troubleshoot

| Observation | Action |
| --- | --- |
| Modem setup fails | Confirm the callsign, selected bandwidth and both command and DATA ports. If overriding the defaults, pass both ports as `linkwise chat YOURCALL COMMAND_PORT DATA_PORT`. |
| Modem is occupied | Exit the existing chat or mail RF client. One client holds the paired local ports at a time. SMTP and IMAP services can run independently of that RF session. |
| Call times out | Check the peer's listen setting, the audio route, and the station configurations. The client abandons an unanswered modem call after 90 seconds. |
| Verification takes several minutes | The signed proof and TLS handshake can span many BW500 frames. A new DATA fragment or a decrease in the modem queue extends the idle deadline. Verification ends after 120 seconds without progress or 30 minutes in total. |
| Stock VarAC reply stays queued after sign-on | In the tested Linkwise-originated call, a follow-up text line opened a new transmit turn and allowed the queued reply to arrive. |
| Pending output followed by link loss | The peer may already have the line. Check before resending manually. |
| Disconnect takes too long | The client allows 120 seconds without transmit acknowledgment progress while draining, then 30 seconds for the modem to disconnect. It requests an abort if either deadline expires. |

## Stream audio from a KiwiSDR

For a receive-only check, pipe a public receiver's audio into Linkwise. This
example uses the KiwiSDR project's `kiwirecorder.py` and FFmpeg. Use an open
receiver with a free slot. Set the frequency in kHz and keep a separate
decoder process for each continuous connection.

~~~sh
python3 kiwirecorder.py --nc --nc-wav -s kiwisdr.kfsdr.com -p 8075 \
  -f 14105.750 -m usb -L 100 -H 3000 --tlimit 60 -q -u Linkwise-RX |
  ffmpeg -hide_banner -loglevel warning -f wav -i pipe:0 \
    -ac 1 -ar 48000 -f s16le pipe:1 |
  linkwise receive-pcm
~~~

`receive-pcm` emits CRC-checked BW500 frames as JSON with sample positions,
control fields, and payload hex. Passive conversation reconstruction needs
session context, DATA reassembly, and decoding of compressed text where used.
The interactive `linkwise chat` path gets application bytes from the modem's
connected DATA socket.

### Passive VarAC observations

The BW500 outputs of `receive-pcm`, `receive-audio` and `decode-wav` retain
each CRC-checked frame’s level, sample range, control and payload hex. A
recognized level-2 frame gains a `varac` object. The following examples
use synthetic identities.

~~~json
{"kind":"beacon","sender":"N0TEST","locator":"DN00AA"}
~~~

~~~json
{"kind":"vmail_waiting","sender":"K1ABC","recipient":"N0TEST"}
~~~

Keep raw JSON private. The object exposes plain-text station identifiers,
and a beacon exposes its own reported six-character Maidenhead cell
(5 minutes of longitude by 2.5 minutes of latitude). A locator identifies the reported
cell. The sender’s exact position remains unknown. No location follows from a notice.
To print only the recognized event types from a saved 48 kHz mono WAV,
use a current Linkwise build and jq.

~~~sh
linkwise decode-wav recording.wav | jq -r '.bw500_data_frames[].varac.kind // empty'
~~~

The decoder accepts a measured subset. It checks the generic 20-character
KISS envelope, observed prefix characters, upper-case locator and padded
station field for beacons. For status letter K, the recognized prefixes
are exactly `20K` and `21K`. The receiver only reports a call and a grid.
The [field replay](../../lab-notes/2026-12-14-beacon-prefixes.md) documents
the evidence and the limits on inferring station services.

The compact addressed form requires control
zero, two addresses with zero SSIDs, a zero flag, the exact seven-bit
`<SMP>` tag, six one bits and the measured delimiter and fill. The
byte after that delimiter is opaque. The decoder requires 3–7 upper-case
letters or digits including at least one of each per station. Unsupported
or malformed input omits `varac`. Applications must treat absence as
unknown. Changing channels or losing audio requires starting a fresh
receiver to keep discontinuous samples separate.

Count each frame start as an observation. Even reciprocal or repeated
mail-waiting announcements cannot prove the number of messages, a DATA
exchange, CMS acceptance or retrieval. The passive output has no complete
session evidence. Never issue a delivery notification from these events.

#### Classify arriving or retained JSON Lines

The [varac_stream example](../examples/varac_stream.rs) reads one private
receiver-checked frame per line from stdin. It never opens a device or
network connection. It passes the frame bytes to the same
`ReceivedFrame::varac_observation` parser as the live decoder, ignoring
supplied classifications and other recorder annotations. The JSON has
no wire CRC. Use the output of a trusted receiver that checked it.

This synthetic input shows the required Julian record format. The sample
range is half-open. Supply the actual dial frequency in Hz and bandwidth
in Hz. An optional `mode` must be `USB` when supplied.

~~~json
{"bw":500,"dial_hz":7105000,"samples":{"start":0,"end":10},"level":2,"control":0,"payload_hex":"2164c27c49cc184183398548b4ea204081020f140000"}
~~~

Use the repository Rust toolchain and locked dependencies. From the
repository root, run the synthetic tests, then read an authorized private
log. Use `--summary` for a single shareable aggregate at end of input.
With no option the example flushes updated counts after each input line.
Both aggregate modes omit callsigns, grids, coordinates, dial, sample
positions and payloads. Keep the original input private.

~~~sh
cargo test --locked --manifest-path rust/Cargo.toml --example varac_stream
cargo run --quiet --locked --manifest-path rust/Cargo.toml --example varac_stream -- --summary < "$frames"
~~~

To follow new records in a single growing log, start at a record boundary.
The reader does not store a copy. Repeat the invocation for each capture
segment so that reused sample clocks cannot collide.

~~~sh
tail -n 0 -f "$frames" |
  cargo run --quiet --locked --manifest-path rust/Cargo.toml --example varac_stream
~~~

For an arriving 48 kHz mono signed 16-bit little-endian PCM stream, the
following pipeline requires the `linkwise` CLI, Python 3 and a known fixed USB
dial. Set `DIAL_HZ` from that receiver’s current metadata. The command
reads PCM on stdin. `receive-pcm` produces BW500 frames in burst groups,
so flatten the groups before classification. Keep the intermediate
output private. Restart both processes after a retune or audio loss.

~~~sh
linkwise receive-pcm |
  python3 -u -c '
import json, sys
dial = int(sys.argv[1])
for line in sys.stdin:
    for frame in json.loads(line)["bw500_data_frames"]:
        print(json.dumps(dict(frame, bw=500, dial_hz=dial, mode="USB")))
' "$DIAL_HZ" |
  cargo run --quiet --locked --manifest-path rust/Cargo.toml --example varac_stream
~~~

For authorized local viewing only, use `-- --private` in place of
`-- --summary`. Recognized rows then include an `observation`. A notice
reports its ordered sender and recipient without a location. A beacon
reports the sender and its own six-character locator, the cell center
in degrees (north and east positive), and the full cell size in arc
minutes. The center is an approximation of the reported cell. There is
no lookup or carryover of location from earlier frames. Keep this output
off public logs and displays.

Each row contributes to exactly one of the following counters.

| Counter | Meaning |
| --- | --- |
| `oversized` | More than 8,192 bytes before LF. The reader discards the rest of that line. |
| `malformed` | Invalid JSON or fields, missing frame bytes, zero dial, empty or reversed range, or invalid level-2 payload length or hex. |
| `wrong_bandwidth` | Bandwidth other than 500 Hz. |
| `unsupported` | Another level or an explicit non-USB mode. |
| `duplicates` | Same dial, start, end, control and decoded bytes as a retained entry. |
| `conflicting_starts` | Same dial and start but different content or end. The first entry stands. |
| `unknown` | A 22-byte candidate that the typed parser cannot classify. |
| `beacons`, `notices` | Recognized observations. A later start counts again even with identical bytes. |

`rows` includes rejected lines. Check all counters before using the
denominator. The process continues past bad rows, exits 1 on I/O errors
and exits 2 on invalid options. It keeps the latest 4,096 new candidate
starts in arrival order. After `history_evictions` increases, older
duplicates may count again. Distinct `beacon_senders` and ordered
`notice_pairs` each stop at 4,096. Treat these as lower bounds when
`identity_limit_reached` is true. `dial_changes` and `overlaps_or_rewinds`
compare consecutive new candidates. Silence between decodes cannot
establish continuous capture. These counts provide no evidence of a
completed exchange, number of waiting messages, CMS state or retrieval.

#### Reproduce the checks

Use the pinned Rust dependencies from the repository root without radio or
audio device access. The first two commands run synthetic parser,
stream and WAV tests. The optional third command expects the station
owner’s original December 14 Julian log with 94 consecutive saved frame
objects, each containing `bw`, `dial_hz`, `samples`, `level`, `control` and
`payload_hex`. The anonymized CSV has no raw frame bytes and cannot
substitute for that private log. The ignored test checks positions and
group counts against the field study and prints no station identifiers.

~~~sh
cargo test --locked --manifest-path rust/Cargo.toml --lib modem::receiver::varac
cargo test --locked --manifest-path rust/Cargo.toml --bin linkwise wav_analysis::tests
LINKWISE_JULIAN_FRAMES=/private/path/to/frames.jsonl \
  cargo test --locked --manifest-path rust/Cargo.toml --test varac_field_replay -- --ignored
~~~

### Check one externally verified exchange transcript offline

The [varac_exchange example](../examples/varac_exchange.rs) checks the order
and consistency of **already verified** events for one BW500 USB attempt.
It cannot infer events from receiver JSON. It accepts only a transcript
provided by a trusted observer who has independently established both
directions, the setup, DATA content, corresponding acknowledgements and
endpoint closes. It cannot authenticate those observations. Do not use a
positive result as an automated on-air notification or a mail receipt.

Use the repository’s Rust toolchain and locked dependencies. These commands
need no radio or audio devices. The first runs synthetic cases. The second
reads a private JSON Lines file, with an example maximum interval of
480,000 samples (10 seconds at 48 kHz). Choose the gap bound before
reviewing the result.

~~~sh
cargo test --locked --manifest-path rust/Cargo.toml --example varac_exchange
cargo run --locked --manifest-path rust/Cargo.toml --example varac_exchange -- 480000 < verified-session.jsonl
~~~

A synthetic opening record looks like this.

~~~json
{"session":{"segment":"capture1","attempt":"trial1","dial_hz":7105000,"bandwidth_hz":500,"mode":"USB","caller":"A","responder":"B"},"ordinal":1,"sample":100,"side":"caller","event":{"kind":"request"}}
~~~

Repeat the same session fields on each line. Use distinct, stable
pseudonyms for each station. Identifiers accept 1–64 ASCII letters,
digits, periods, dashes or underscores. Use one continuous sample clock.
Ordinals start at one and increment by one. Sample offsets increase
strictly. Each line has a 4,096-byte limit including the newline.

| Event kind | Required evidence |
| --- | --- |
| `request` | Caller initiation. Repetition before establishment is allowed. |
| `established` | Responder-side confirmation of completed setup. |
| `data` | Include `id`, `bytes` and `sha256` in `event`. Use sequential logical block IDs from one per direction, positive byte counts and 64 hex digits for the verified block digest. |
| `ack` | Opposite side confirmed the outstanding block. Include its `id`. Only one block may be outstanding across both directions. An identical retry before ACK counts once. |
| `close` | Independent clean close from each side after the last block was acknowledged. |

At EOF, stdout reports `unknown` for empty input, `partial` for a valid
incomplete or one-way trace, or `complete_bidirectional_modem_exchange`
only after acknowledged DATA in both directions and both closes.
CMS acceptance and recipient delivery stay unknown. An explicit `gap`,
`retune` or `abort`, unexpected event, mismatched or missing record,
excessive interval, bad retry or parse failure returns nonzero with no
completion result. Preserve interruptions in the input. The checker has
no way to detect omissions hidden by renumbering. Real sessions outside
this restricted stop-and-wait model can remain unclassified.
