# RMS gateway evidence contract

This is the offline part of [issue 58](https://github.com/8r4n/linkwise/issues/58).
The production gateway route is unqualified. The tests do not enable RF,
implement a Winlink login, or indicate that the station can reach a gateway.

## Proposed client boundary

Start with an existing authorized Winlink client as the gateway protocol
owner. Evaluate Winlink Express first because the [mixed-peer bench](vara-interoperability.md)
already exercised it in P2P mode. Confirm the actual supported version,
adapter permissions and availability of structured outcomes with the
operator before selecting it for an RMS trial. Preserve the account,
credentials and any challenge handling inside that client. Do not put
credentials, message text, addresses, or client screen contents in a trace.

An external client cannot by itself make the current modem host accept
a gateway session. The [command parser](../../rust/src/api.rs) recognizes
`WINLINK SESSION`. The [shared host](../../rust/src/bin/linkwise-modemd/virtual_host.rs)
returns `WRONG` in a paired idle session. The current
[Open B2F caller](../../rust/src/winlink/host_session.rs) sends `P2P SESSION`
and [rejects an authentication challenge](../../rust/src/winlink/session.rs).
On a refused or missing mode reply, end this candidate attempt without
sending CONNECT or DATA. Keep P2P results separate.

The next integration step requires a permitted client transcript on an
isolated reference bench. Pin client and modem versions, command ordering,
required options, operating mode, paired command and DATA ownership,
disconnect semantics and each available outcome source. Verify the client
can attach through a supported, exclusive route. Contract tests must cover
both acceptance and rejection before changing the current negative host
regression. If access is unavailable, leave the gateway work open. Check
the [provider's developer notice](https://winlink.org/content/developers)
for onboarding conditions. This test uses no provider credentials or endpoints.

## Run the offline checks

Prerequisites are a Rust toolchain supported by the repository, Cargo
with access to the locked dependencies, and local loopback sockets for
the host regression. No stock installation, measured profile, audio
device, serial connection or online account is required. From the repository
root, run the tests and the synthetic example.

~~~sh
cargo test --locked --manifest-path rust/Cargo.toml \
  --lib --bin linkwise-modemd --example rms_evidence gateway_

for case in unsupported abort success; do
  cargo run --quiet --locked --manifest-path rust/Cargo.toml \
    --example rms_evidence < "rust/examples/rms-fixtures/$case.json"
done
~~~

The paired loopback test fragments the gateway command and tests a retry
after ordinary host setup. It expects two `WRONG` replies, no connection
notification, and no DATA or waveform bytes. A separate in-memory client
test checks that a challenge leaves the queued envelope unchanged.

The [example](../../rust/examples/rms_evidence.rs) reads one JSON
document from stdin and emits one JSON report to stdout. It only
reconciles synthetic events. Exit zero means the input was valid.
Read the report to determine the result. Invalid input returns nonzero
without echoing the supplied document. The input limit is 32 KiB.

| Fixture | Expected outcome |
| --- | --- |
| [Unsupported](../../rust/examples/rms-fixtures/unsupported.json) | Host refusal, all five observation fields unknown. |
| [Abort](../../rust/examples/rms-fixtures/abort.json) | A local B2F transfer followed by abort. CMS and recipient outcomes stay unknown. Release met the fictional fixture limit. |
| [Success](../../rust/examples/rms-fixtures/success.json) | All five observations are affirmative and the session closes normally. Only this fixture yields a complete success. |

## Interpretation and replay

One record set represents one attempt, one test object and one destination.
Use the fixed scope `synthetic_rms_v1` and an opaque, non-nil UUID per
attempt. Each event contains that same `attempt_id`, a one-based
`sequence` and exactly one typed `observation`. Sequence numbers describe
append order and must be contiguous. Exact repeats at the same sequence are
counted once. The replay rejects gaps, conflicting repeats, mixed attempts,
new observations for completed stages, unknown fields and contradictions.
Use a fresh ID for every new attempt. Do not splice retries together.

| Observation | Evidence represented |
| --- | --- |
| `host_reply` | First event, one of `ok`, `wrong` or `no_reply` for the gateway mode command. Only `ok` permits further events. |
| `modem_connected` | Modem confirmation of the expected station pair. A mode reply alone gives no connection evidence. |
| `client_transfer` | Explicit client completion of B2F transfer for the test object. Socket writes and an empty transmit queue are insufficient. |
| `cms_accepted` | Explicit CMS outcome from the permitted client or service interface. |
| `recipient_retrieved` | The independent recipient checked the agreed test object. Reported as `recipient_delivered`. |
| `session_end` | `closed` after observed clean teardown at both ends, or `failed`, `timed_out` or `aborted`. No later transport activity belongs to the attempt. |
| `independent_release` | After session end, elapsed time from final stop to an independent release observation plus uncertainty. The sum must be within the supplied positive `release_limit_ms` for the fixture to pass. The illustrative values have no station authority. |

Use a Boolean only for direct positive or definitive negative observations.
Omit an unavailable observation. A later confirmation can be recorded after
teardown without filling missing stages. An abort never erases previous
evidence. Missing acknowledgement leaves acceptance unknown, so reconcile it
before any retry. Never infer release from socket cleanup or the manual
shutdown report. Leave release absent when the observer cannot verify it.

The example cannot verify source authenticity, peer identity, delivery,
hardware timing or authorization. It neither writes the station journal nor
schedules retries. A commissioned test still requires the
[station prerequisites](../architecture/station-integration-status.md#external-qualification-gates),
an established account, an approved client and gateway window, and a
separate authorized success and representative failure. Retain a private
cross-reference from each attempt to its endpoint and instrument records.
