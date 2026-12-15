# Linkwise chat v2 on a connected DATA stream

For operation see [Direct chat](chat.md). This format belongs to the
application. The modem transports bytes and reports queue progress. It
does not assign message numbers, interpret file commands or acknowledge
that a chat window accepted a line. The Winlink and explicit `--varac`
paths never initiate this exchange.

## Native plaintext

Each record starts with the decimal byte count of its body followed by
one ASCII space. A body is 1 to 65,535 bytes. TCP reads may contain any
fraction or number of records. Within the body, four bytes `00 4c 57 32`
identify v2. One ASCII kind follows. Multi-byte integers are unsigned
and big-endian. The following table gives the remaining fields in order.

| Kind | Fields | Use |
| --- | --- | --- |
| H | capabilities (1), caller nonce (8) | Caller opens the session. |
| A | selected capabilities (1), caller nonce (8), responder nonce (8) | Responder echoes the challenge and chooses a subset. |
| T | tag (8), sequence (4), through (4), UTF-8 | Literal text. |
| Z | tag (8), sequence (4), through (4), raw DEFLATE | One compressed UTF-8 line. |
| R | tag (8), through (4) | Explicit receipt. |
| F | tag (8), file record | File offer, response, body, completion or cancellation. |

Only bit zero is defined. It permits Z records. Receipts and typed
records are intrinsic to v2. An unsupported version, a wrong challenge,
an unoffered capability in A or a 90-second negotiation timeout ends the
call. There is no automatic downgrade. Each endpoint takes eight bytes
from a fresh random UUID v4. Hash the four prefix bytes, caller nonce,
responder nonce and selected capabilities byte in that order with
SHA-256. Digest bytes 0–7 tag caller records and bytes 8–15 tag replies.
These tags distinguish calls and directions. They offer no protection
against a deliberate forgery.

Text must be nonblank UTF-8, free of control characters and at most
1,024 bytes. The sender compresses only when the result is smaller.
The decoder bounds compressed and expanded sizes, checks the end of the
stream and rejects trailing input. Text never re-enters the file parser.
The F envelope carries a single existing Linkwise file body beginning
with `<SF:`, `<SFB>`, `<SFRD>`, `<SFOK>` or `<SFAB>`. The sender adds one
envelope before dividing it into modem writes. File consent, integrity
and completion remain separate from text receipts.

## Acceptance and recovery

Each sender numbers its text from one. A receiver accepts the next
sequence, ignores repeats and rejects gaps. The client inserts validated
text into the peer window before it can submit another reply. The
cumulative through field refers to the opposite direction. Zero means
no text received yet and is legal only on T and Z. A confirmation cannot
exceed the number sent. A duplicate or older plaintext confirmation
cannot advance the display. Each new reply repeats the cumulative
value, so it can repair a missed standalone receipt.

H and A cost 17 and 25 DATA bytes including framing. A T or Z header
adds 21 bytes inside the body, including four for the receipt. A reply
adds no separate receipt turn. An explicit R costs 20 framed DATA bytes
and requires one outbound application record. These sizes exclude
waveform framing, error correction, link acknowledgments and retries.

The client waits up to 250 ms for the final DATA bytes after a modem
disconnect, restarting the interval when more data arrives. A new call
ends that wait. Partial records are discarded with a warning. Drafts
remain in the peer window while it is retained. Sequence and receipt
state expire at disconnect. The client never automatically resends text.

## Protected calls

Both endpoints select `--pki` in advance. They use the existing
`~LWP1~` signed-record envelope in place of the plaintext negotiation.
The signed hello and challenge transcript require `chat_version = 2`.
The transcript binds both nonces and the encryption choice. Text uses
the signed 64-bit sequence and an optional cumulative `through` value.
An explicit receipt signs the transcript and `through` under the distinct
`linkwise/chat/receipt/2` domain. Verified equal confirmations are
idempotent. A regressing confirmation or replayed signed text fails
verification. TLS mode carries signed application records inside TLS.
A receipt cannot complete a handshake, replace a text proof or trigger
a downgrade. No text compression is negotiated in protected mode.
Certificate enrollment remains a separate certificate-only protocol.

The protected handshake has a separate timer from dialing. Receiving
DATA or observing the modem acknowledge additional bytes extends the
inactivity deadline to 120 seconds. Identical buffer notices do not
count as progress. A 30-minute absolute deadline bounds verification,
including inline TLS setup. A later in-call encryption request starts
a fresh bounded interval. No timeout permits plaintext fallback.
