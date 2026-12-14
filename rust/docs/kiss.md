# KISS data channel

[Issue 119](https://github.com/8r4n/linkwise/issues/119) tracks the complete
service. The [Rust transport](../src/host/kiss.rs) handles the data command
from the [public KISS framing specification, pages 2–3](https://erikarn.github.io/ax25/CNC1987-KISS-TNC-K3MC-KA9Q.pdf#page=2).
It runs on a stream the station has already assigned to one owner and epoch.
It opens no port and grants no radio access. The modem daemon does not yet
advertise a KISS service.

## Try a local TCP exchange

Use the repository's Rust toolchain, locked Cargo dependencies and permission
to open a temporary IPv4 loopback socket. From the repository root, run

~~~sh
cargo test --locked --manifest-path rust/Cargo.toml --lib host::kiss
~~~

The test `round_trip_over_one_isolated_tcp_stream` creates a TCP pair on an
ephemeral loopback port, closes the listener and gives one synthetic owner
two one-frame queues. All frame examples use hexadecimal bytes.

| Direction | KISS wire bytes | Opaque payload |
| --- | --- | --- |
| Host to station queue | `C0 00 01 DB DC C0` | `01 C0` |
| Station queue to host | `C0 00 02 DB DD C0` | `02 DB` |

Expect the test to check both byte sequences, close the stream and exit
without radio, sound device or vendor software. Other cases cover every
split point, malformed and truncated input, queue exhaustion, blocked
writes and stale ownership. The tests do not send anything over the air.

## Export a private WAV replay

The [varac_kiss example](../examples/varac_kiss.rs) accepts a single
locally recorded BW500 audio interval on standard input. It requires a
complete mono 48 kHz WAV, either signed 16-bit PCM or 32-bit floating
point, with finite samples and no trailing chunks. Limit the file to
300 seconds and 60 MiB. Supply a lossless recording on a fixed dial with
the desired narrow channel centered. The example never opens a radio,
playback device, listener or network connection.

From the repository root on a POSIX shell, use a fresh private folder.
The commands below place the binary output in a file with restricted
permissions and show only its byte count.

~~~sh
cargo test --locked --manifest-path rust/Cargo.toml --example varac_kiss
umask 077
private=$(mktemp -d) || exit 1
cargo run --quiet --locked --manifest-path rust/Cargo.toml --example varac_kiss -- \
  --private < capture.wav > "$private/data.kiss" && wc -c < "$private/data.kiss"
~~~

The exporter requires the exact `--private` flag and refuses terminal
output. It emits one KISS data frame on port zero for each CRC-checked
BW500 level-2 frame accepted by
[`kiss_generic_payload`](../src/modem/receiver.rs). That method returns
exactly twenty seven-bit bytes per match. Each wire record therefore has
23 bytes, including two delimiters and the type byte. The example waits
until the input passes validation before writing. It rejects more than
1,024 matching frames and returns a nonzero status on invalid input or
I/O failure. Discard the output after any error. A valid recording with
no matches produces an empty file.

These bytes may contain an identifier or locator. Keep the recording and
output private. The export omits timestamps and does not establish AX.25
addressing, the meaning of a generic payload, application delivery or
stock-client compatibility. The synthetic test generates audio for an
unrelated DATA frame and an alphabet sample. Only the alphabet sample
reaches the output as a KISS frame.

## Integrating the transport

Use a dedicated authenticated stream and fresh bounded queues for each
session. For instance, given an admitted Tokio TCP stream `stream` and
the station's current `Identity` named `id`, the supervisor can start a
receive-only channel as follows.

~~~rust
use linkwise::host::kiss::{Access, Channel, Frame};
use tokio::sync::{mpsc, watch};

let (lease, active) = watch::channel(Some(id));
let (to_station, mut submissions) = mpsc::channel(8);
let (to_host, received) = mpsc::channel(8);
let channel = Channel::new(id, 0, Access::ReceiveOnly)?;
let task = tokio::spawn(channel.serve(stream, active, to_station, received));
~~~

Keep the admission publisher and both queue endpoints in the supervisor.
Use `to_host.try_send(Frame::new(id, 0, payload)?)` and handle queue pressure
explicitly. In receive-only mode any host input ends this KISS attachment.
For a separately authorized duplex channel, use `Access::Duplex` and consume
`submissions.recv()`. Check each frame's identity against the active session
again at dequeue. Validate addresses, channel use and station permission
before any downstream operation. Neither KISS bytes nor a loopback address
prove who owns a session.

On release, send `None` through `lease`, await `task` and discard the old
queues. The admission watch is dedicated to this attachment. Any change
or publisher loss revokes it. Never replay a failed chunk or partial write.

## Limits

- Each channel accepts one configured four-bit KISS port. The data command
  is zero. The high nibble selects the port. Each payload contains 1–2,048
  bytes. KISS escapes apply to the port octet and payload.
- This strict subset retires the KISS connection on malformed framing,
  unsupported control requests, wrong port, full submission queue or a
  five-second write timeout. Previously submitted complete frames may
  already be queued. The application must inspect the task result.
- This component has no AX.25 address validation, channel access logic,
  modem-specific extensions, broadcast delivery or acknowledgment logic.
  Keep it separate from connected DATA, command parsing and RF policy.
  The TCP test provides no evidence of stock VarAC compatibility.
