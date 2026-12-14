# Direct text with a VarAC peer · 14 December 2026

[Operating guide](../rust/docs/chat.md#chat-with-a-varac-operator) ·
[Reproduce the virtual test](../tools/test-varac-peer.md) ·
[Peer qualification](https://github.com/8r4n/linkwise/issues/127)

## Which program owns each end?

The Linkwise operator starts `linkwise chat --varac LOCAL` against a
normal BW500 Linkwise station. The other operator uses VarAC with their
own supported modem. Only the Linkwise terminal needs the new flag.
The [local backend work](https://github.com/8r4n/linkwise/pull/126)
is an independent configuration.

The [earlier mixed-client bench](../docs/testing/varac-chat.md#observed-text-round-trip)
recorded two text round trips initiated by Linkwise. A follow-up caller
line released a queued response. When the other modem originated the call,
the connection succeeded but keyboard delivery remained unconfirmed. Those
observations predate the new flag.

## Evidence from Linux ARM64

The bench used a Linkwise terminal on a Unix pseudoterminal, two local
modems, a 48 kHz virtual cable and a synthetic peer. That peer constructed
and checked its own length-prefixed messages. All inputs were synthetic.
The test exercised the ordinary local command and DATA sockets, with no
special backend setting, third-party software or RF activity.

| Check | Observed behavior |
| --- | --- |
| Linkwise calls | The peer received exactly one framed line. The terminal recognized a combined sign-on and typing indicator. |
| Delayed reply | The peer waited, then sent a long line in three separately acknowledged fragments. The terminal displayed the complete message with no extra caller line. |
| Service isolation | A different sign-on could not change the active callsign. Frequency, file and PKI requests resulted in local notices. The peer received no automatic DATA. |
| Reverse call | The first call ended and the remote station called back on the same attachments. The terminal displayed fresh text and the peer received the exact reply. |
| Loss during send | A separate pair stopped relaying after setup. Cutting the cable with pending text produced an unconfirmed-delivery error and no successful acknowledgment. |
| Deferred close | A synthetic continuation arriving after a disconnect request had cleared the deadline. The corrected host rearmed it after the closing acknowledgment. The regression passed with both an explicit release and expiry after a silent peer. |

The test suite passed 19 CLI tests and 8 modem daemon tests. Strict
Clippy with station evaluation enabled also passed. The virtual
test waits for the terminal redraw after resize because submitting the
first command at the same time as the resize signal could lose it.

## Open qualification

The synthetic peer deliberately transmits after idle. It cannot establish
whether a stock VarAC and VARA HF pair will hand over the channel under
those conditions. A separate trial must compare both real displays,
test queued replies, confirm teardown at both ends and reconnect three
times in each direction on a recorded build. Keep file and key exchange
outside the printable ASCII text claim. The new mode does not provide
a calling-frequency negotiation service or a receipt from the remote UI.
