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

## Combined regression run

A disposable integration tree included the direct queue, VarAC stream,
deadline study, receiver parser, policy replay, permit recovery, gateway
examples and lint changes. The first local process exited with status
143 partway through the tests. No cause was established. After applying
the last queue fixes, a fresh run passed strict Clippy and 260 default
tests. The same 17 opt-in selections as the [initial integration
record](https://github.com/8r4n/linkwise/blob/main/lab-notes/2026-12-14-integration.md)
also passed, including the private 94-frame replay. The total is 277
passes. The 36 mail tests above are included in that count. Four stock
cases still lacked inputs for keyed ACKs, noise sweeps, delivery fallback
and wide-mode setup.

To reproduce the Rust tree from the repository root in Bash, first fetch
the listed PR commits. This recipe uses a disposable index and temporary
checkout. Run the Clippy, default and optional selections in the linked
record at that checkout with the same profile and fixture variables.

```sh
set -eo pipefail
work=$(mktemp -d)
(
    export GIT_INDEX_FILE="$work/index"
    git read-tree f054bf7
    for tip in 776632d cf54b46 a7f6c6d 3fd909c 5c86780 0039991 87d5600
    do
        git diff --binary f054bf7 "$tip" -- rust | git apply --cached
    done
    git diff --binary 5c86780 b50be04 -- rust/src | git apply --cached
    git diff --binary a7f6c6d b90b1cf -- rust | git apply --cached
    test "$(git write-tree --prefix=rust/)" = cefefd7d55faddf3331a659408cfe3d5a34c5d51
    git checkout-index -a --prefix="$work/source/"
)
cd "$work/source"
```

The combined local debug CLI had SHA-256
`3950e0d40eb02f1c6f9bca5f4c5c8295295a708d3cfc27d0db2427e4891ff125`.
These are local integration results. Each branch has its own CI and review.

## Authenticated virtual exchange

The first CA generated under the host’s OpenSSL 1.1.1f configuration
contained two basic constraints extensions. Strict chain verification
failed. A private request configuration now supplies each extension once
and sets key identifiers explicitly. Verification succeeded for the
localhost server and its TLS purpose. The system trust store was unchanged.

The [standalone TLS check](../tools/ios-thunderbird/README.md#standalone-authenticated-queue-check)
used CPython 3.14.4 and the ARM64 debug binaries with the `mail-tls`
and `station-evaluation` features. The SHA-256 values were

```text
linkwise         f63b1438684dd1323994f48e19a5eaed1b0be6151609b72e34cdd8a91435e935
linkwise-modemd  60bea24b438b9d3a5e53bbc1f99b0b4581e862b699edd9c123b90aedc0ffe8b7
attachment       5af8f01f9fb8310f3815941a0629b40b45dd0b15f380640d02fc3f69073efd8b
```

Before submission, the test checked certificate and login rejection,
sender restrictions and interrupted or oversized DATA. The negative
cases left the outbox empty. Two SMTP disconnect diagnostics appeared
during preflight. Both listeners continued to serve the valid clients.

A Python SMTP client submitted over STARTTLS. The conditional caller
completed one virtual BW500 session and both ends disconnected cleanly.
An authenticated IMAP client fetched the matching 1,400-byte attachment
over implicit TLS from the single inbox entry. Sender evidence before
and after that independent read was identical. One attempt confirmed
peer acceptance while the sender’s recipient retrieval field stayed null.

A separate local check examined the combined client and server output
and the three attempt records (queued, reserved, sending). It found no
test body, subject, attachment name, first 64 binary bytes, fixture
password or base64 PLAIN response. This is a finite marker check. It
cannot certify all logging or telemetry sinks. The authority was
disposable. No production credentials, Rocky RPM, iOS app, CMS access
or radio were involved. Issue 55 remains open.
