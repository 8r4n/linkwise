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

## Full-length keyboard input

An extra Linux pseudoterminal trial sent a 1,024-byte line and Enter in
a single write. The terminal displayed the full draft but left Enter in
the input queue. Changing the message content reproduced the timeout.
Sending Enter separately after the draft appeared worked in six
consecutive alternating calls. The failure preceded the modem write.

The terminal now uses Crossterm’s level-triggered Unix reader and handles
up to 64 input events per tick, stopping at submit or exit. With those
changes, the synthetic peer received the exact 1,024-byte message from a
single paste with Enter. A 1,025-byte draft stayed local. This check now
runs in the peer regression.

Faster input also exposed an error in the original reconnect bench. The
screen still showed the previous call in scrollback, so the runner typed
before the new call connected. The terminal correctly kept that draft.
The test now waits for the live status line. Default chat then passed both
roles on both host profiles with the combined daemon. The peer test also
checks for idle status before asking who is connected.

## Checking terminal restoration

The first two macOS file jobs completed the file checks, then reported
different terminal attributes on exit. See [issue 129](https://github.com/8r4n/linkwise/issues/129).
The original failure logs did not identify which attribute differed.
On Linux ARM64 the file scenario passed twice, and both ends of 40
pseudoterminals matched their initial settings after exit.

One possible difference is a kernel flag. On Darwin the
[return to canonical input](https://github.com/apple-oss-distributions/xnu/blob/main/bsd/kern/tty.c#L1313-L1345)
can set PENDIN. A [queue-length query](https://github.com/apple-oss-distributions/xnu/blob/main/bsd/kern/tty.c#L1664-L1673)
processes that pending state. The revised harness reports such a transition,
queries the queue without consuming input and reads the attributes again.
It never masks flags or writes settings back. Each descriptor is compared
with its own baseline. Diagnostics report the descriptor and differing
fields without printing chat text.

The harness first runs the same comparison against the active raw terminal
and requires that comparison to fail. On the Linux host this negative
control, default chat over both profiles and the complete synthetic peer
test passed. The Darwin hypothesis requires confirmation in macOS CI.

## Open qualification

The synthetic peer deliberately transmits after idle. It cannot establish
whether a stock VarAC and VARA HF pair will hand over the channel under
those conditions. A separate trial must compare both real displays,
test queued replies, confirm teardown at both ends and reconnect three
times in each direction on a recorded build. Keep file and key exchange
outside the printable ASCII text claim. The new mode does not provide
a calling-frequency negotiation service or a receipt from the remote UI.
