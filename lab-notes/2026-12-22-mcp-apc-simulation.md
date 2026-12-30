# 22 December 2026 · MCP watchdog and simulated APC cutoff

## Scope

The [MCP exercise](../rust/docs/mcp-usage.md#simulated-watchdog-and-apc-cutoff)
extends the one-use [bench simulator](https://github.com/8r4n/linkwise/pull/184).
An explicit stop, a one-second software deadline or the simulated operator
cutoff all serialize on the same session. The first stop retains the PTT
observation before power loss. A failed release latches the session and
prevents a new permit or repeated off request.

## Offline results

The tests ran on the Jetson with a local Rust toolchain and cached Cargo
dependencies. No physical radio, UPS or hardware watchdog was exercised.

| Test group | Passed | Evidence |
| --- | ---: | --- |
| Rust radio tests | 24 | Includes nine bench tests with virtual time, concurrent stop and permit expiry |
| MCP stdio tests | 10 | Includes eight bench tests against the compiled executable |
| IC-7200 offline qualification | 59 | Replayed the existing input fixtures with the new executable |
| APC utility tests from [PR 192](https://github.com/8r4n/linkwise/pull/192) | 11 | Fake USB tree and NUT responses |

The normal timer released simulated PTT without cutting power. A
paused-clock test inspected stored state before any polling call could
enforce expiry. A separate test held the state lock past the deadline.
The late operator request then honored the expired deadline exactly once.
Clock advancement tests ordering and cannot establish wall-clock latency.

For six fault scenarios, a separate local comparison checked the outcome
and off-request count from MCP against the Python utility's simulated
server. The two implementations agreed in every case. The virtual bank
column comes only from the Rust model. A refused connection represented
the absence of a working host path in the Python comparison.

| Scenario | PTT after release attempt | Off requests | Result | Virtual bank |
| --- | --- | ---: | --- | --- |
| Stuck PTT | Asserted | 1 | Accepted | Off |
| Missing readback | Unknown | 1 | Accepted | Off |
| Cutoff unavailable | Asserted | 0 | No command | On |
| Lost acknowledgment | Asserted | 1 | Unknown | Unknown |
| Accepted with no power loss | Asserted | 1 | Accepted | On |
| Host freeze model | Unknown | 0 | No command | Unknown |

Each failed release remained unconfirmed. A repeated stop retained the
first outcome. Missing power or uncertain delivery left current PTT
unknown. Audit failure could not suppress the stop or erase the release
failure. Restart rejected prior session identifiers.

## Still open

An in-process timer and USB request both depend on the host. No result
qualifies the Jetson watchdog, a power disconnect, restart behavior or
actual RF cessation. [Issue 191](https://github.com/8r4n/linkwise/issues/191)
tracks physical UPS tests. [Issue 189](https://github.com/8r4n/linkwise/issues/189)
tracks inhibited host recovery. Independent release evidence remains
under [issue 49](https://github.com/8r4n/linkwise/issues/49).
