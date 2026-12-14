# Direct P2P forwarding after an interrupted exchange · 14 December 2026

[Issue 55](https://github.com/8r4n/linkwise/issues/55) asks for durable
forwarding and separate evidence for submission, acceptance and delivery.
These [recovery tests](../rust/src/winlink/mailbox/forwarding_restart.rs)
exercise the existing B2F state machine and directory mailbox. They change
no production forwarding behavior.

This records the baseline in [PR 94](https://github.com/8r4n/linkwise/pull/94).
The [subsequent implementation](2026-12-14-durable-forwarding.md) changed
the sender’s result after a lost acknowledgement to a held ambiguous state.

## Method

The tests use private temporary directories and in-memory byte streams.
Each exchange opens a new mailbox, drops it on return and checks persistent
state through a fresh handle. In the lost-acknowledgement and truncated
transfer cases, the caller reads scripted B2F replies. The listener reads
the caller’s actual output and its answers are checked against the script.
There are no sockets, mail services, radios or live accounts in these tests.

## Observations

| Event | Sender evidence | Receiver evidence |
| --- | --- | --- |
| Local MIME submission | One B2F envelope queued with a generated message ID | No delivery claim |
| Complete transfer, next turn lost | Proposal accepted with `FS +`. Envelope remains queued byte for byte with no finish marker | One exact inbox copy survives reopening |
| Retry of that ID | Same proposal, no second payload, terminal `rejected` marker | Listener returns `FS -` for the known ID. One inbox copy remains |
| Final checksum byte missing | Retry sends the original proposal and transfer | Inbox stays empty until the complete retry |
| Accepted proposal, incomplete `FF` line | Envelope remains pending with no finish marker | Scripted reply only |
| Mixed `FS +=-` followed by a complete `FF` line | A confirmed, B deferred, C rejected. Only B retries for this peer. D stays queued for another peer | Scripted replies only |
| Outbox file restored alongside a finish marker | Reopening suppresses the stale offer | No peer involved in the recovery check |

The duplicate refusal illustrates a gap in the sender’s evidence. The test
can inspect both inbox and outbox. The sender alone sees a refusal and
cannot distinguish prior receipt from another reason for rejection.
A protocol confirmation also leaves final recipient retrieval unverified.

Two privacy checks cover the direct-peer boundary. Envelopes with different
To or Cc destinations remain queued and are withheld from every tested peer.
MIME import rejects the additional To, Cc and Bcc cases without echoing
the synthetic callsigns, subject or body in its returned errors.

## Local results and reproduction

All seven recovery and privacy tests passed on Linux ARM64 with Rust
1.100.1. A second selection ran those seven tests with ten existing
MIME, proposal, transfer and compression tests. All 17 passed with zero
ignored. The existing [mobile modem CI job](../.github/workflows/mobile-modem.yml)
selects this module through its `winlink::` filter.

Run from the repository root with the locked Rust dependencies, a native
linker and a writable temporary directory.

```sh
cargo test --locked --manifest-path rust/Cargo.toml --features station-evaluation --lib winlink::mailbox::forwarding_restart
cargo test --locked --manifest-path rust/Cargo.toml --features station-evaluation --lib -- \
  winlink::mailbox::forwarding_restart winlink::mime:: winlink::proposal:: \
  winlink::transfer:: winlink::compression::
```

## Remaining work under issue 55

This exercise covers handle closure and reopening on one host. It does
not simulate power loss or a service process kill. The stale outbox case
recreates the two files that could coexist during finalization.
Results are per envelope. Durable per-recipient attempt history, explicit
ambiguous outcomes, bounded retries and single-owner scheduling still
need implementation and qualification. A separate trial must exercise
authenticated access to the packaged service with production trust,
verify payload and credential exclusion from logs and telemetry, and
collect independent evidence of recipient retrieval.
