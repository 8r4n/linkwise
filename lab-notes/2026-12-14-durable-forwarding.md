# Direct mail recovery and bounded retries · 14 December 2026

[One-page bench record](evidence/forwarding-2026-12-14/2026-12-14-forwarding.pdf) ·
[Complete LuaLaTeX source](evidence/forwarding-2026-12-14/2026-12-14-forwarding.tex) ·
[Queue guide and reproduction](../rust/docs/forwarding.md) ·
[Issue 55](https://github.com/8r4n/linkwise/issues/55)

## What changed

In the [baseline test](2026-12-14-forwarding-restart.md) at `5c86780`,
the receiver had committed one message. When the acknowledgement was
lost, the peer declined a second copy and the sender recorded a rejection.
That reply alone could not establish whether the peer already had the
message. Repeating the same script now leaves one receiver copy and a
held original at the sender. The marker reads `ambiguous`. The ID cannot
be queued again. An initial refusal for a known fresh message still
records a rejection. An old pending message has no reliable transfer
history, so a subsequent refusal is also ambiguous.

A per-mailbox lease protects the forwarding session. Submission remains
available and uses a separate lock. The test also acquires the submission
lock during finalization to show that an unrelated submission cannot
block the acknowledgement. A new envelope and a contradictory terminal
marker without an intervening offer now produce an error.

## Measurements

Tests ran on Linux ARM64 with Rust 1.100.1, Python 3.8.10, two test
threads and private temporary mailboxes. Run the following at the repo
root before the commands in the [offline guide](../rust/docs/forwarding.md#reproduce-offline).
The recorded binaries enabled the station evaluator. The mail paths do
not require that feature. Reuse those binaries for the Python checks.

```sh
export RUST_TEST_THREADS=2 CARGO_PROFILE_TEST_DEBUG=0 CARGO_PROFILE_DEV_DEBUG=0
cargo test --locked --manifest-path rust/Cargo.toml --features station-evaluation --lib winlink::
cargo build --locked --manifest-path rust/Cargo.toml --features station-evaluation --bin linkwise --bin linkwise-modemd
```

| Exercise | Observed result |
| --- | --- |
| Rust mail suite | 36 passed, zero failed or ignored |
| Retry after disconnect | Two client processes received connection refusals. The third reported no due work. The deadline was exactly 60 seconds after reservation two. The outbox retained the original bytes. |
| Simulated clock and restarts | Reservations at seconds 100, 100, 160 and 460. Early attempts and a fifth offer were blocked. Fresh mail remained eligible. |
| IMAP only | Mailbox state and UIDs survived reopening. Parser and session checks passed. |
| Two virtual BW500 peers | Both messages confirmed in one attempt each. Both modems disconnected. Conditional calls skipped the empty queues. |
| SMTP and IMAP bridge | Live test inbox returned the exact submitted attachment. The Sent copy survived reopening. Both modems disconnected. |

The first IMAP check exposed missing timeout and UNSELECT support in
the Python 3.8 standard library client. The bench adapter adds bounded
socket creation and uses the extension command on that runtime. The
results above are from the subsequent successful run. No installed mail
client or running station was changed.

Each exchange used the same deterministic 1,400-byte inputs. Both
received hashes matched the source in each exchange.

```text
BENCH0  16204c9398c84b19b0d017616fb354db278fc7f81cf7e4dc422eae3ccd661b72
BENCH1  7a696e90c8b93164618d275024654834030b6a2453729fbb0d674352b6d1ab83
```

The local debug executable SHA-256 values identify this run only.

```text
linkwise         736d59640a22a055200e7169d9a9dbb50f07fa2fe196ad38afeb9edf7c38507f
linkwise-modemd  fa5678243f810cd76e99293d66fe8d24585a53701f2d145ed57463606ce08056
```

## Limits and next decision

This covers a single direct destination. The retry limit and delay values
are implementation choices for this bench. The command initiates at most
one session per invocation. Service supervision, production trust and
authenticated packaged clients still require qualification under #55.
The queue tests inspect synthetic fields in local records and command
output. Full log and telemetry review, physical power loss, multi-peer
routing and independent proof of recipient retrieval remain outside
these results. No RF, external gateway or real account was involved.

To build the linked record, run LuaLaTeX twice on the source from its
directory with TeX Live, KOMA-Script, Libertinus, Fira Sans and the packages
in the preamble. JetBrains Mono is preferred with a Libertinus fallback.
The record needs no external figures or shell escape.
