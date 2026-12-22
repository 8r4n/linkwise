# 22 December 2026 · APC cutoff after simulated watchdog recovery

## What ran

The [reproduction procedure](../rust/docs/mcp-usage.md#simulated-jetson-freeze-and-automatic-cutoff-on-recovery)
uses the MCP bench simulator. An external Linux test harness stopped
every thread of the simulated station process while PTT was asserted.
The harness confirmed the stopped state, waited 1.2 seconds past the
initial stop, checked that a competing process could not take ownership,
terminated the stopped process and launched its replacement.

## Observed results

- A durable session record preceded simulated key-up. An unused permit
  alone caused no recovery action. A failed record write prevented key-up.
- No dispatch occurred during the freeze. The backup timer in the same
  process could not execute.
- On restart, before the first MCP initialization message, the replacement
  wrote its dispatch intent and recorded one accepted simulated off request.
  The virtual bank was off. PTT remained unknown and the session faulted.
- A second restart retained the same receipt. The previous permit and a
  new reservation were both denied. A separate trial stopped recovery
  between dispatch intent and receipt. The resulting uncertain state
  persisted without another request.

| Simulated APC behavior on restart | Off requests | Virtual bank | Further key-up |
| --- | ---: | --- | --- |
| Accepted with power loss | 1 | Off | Blocked |
| Accepted without power loss | 1 | On | Blocked |
| Lost acknowledgment | 1 | Unknown | Blocked |
| Unavailable | 0 | On | Blocked |

The radio and journal test selection passed 35 tests, MCP stdio passed
14 and the IC-7200 fixture replay passed 59. All 11 tests of the
[APC utility](https://github.com/8r4n/linkwise/pull/192) also passed.
A local comparison matched its simulated NUT results to the four
recovery outcomes and request counts. No live UPS protocol was used.

## Limits and open work

Only the isolated station process froze. The host continued running
the test harness. The time to power loss would include the entire freeze
and restart interval plus USB availability, switching and supply decay.
This exercise provides no bound on those intervals. The simulator treats
any restart with an outstanding record as recovery and requires the same
intact local journal. It cannot establish the reset cause, physical power
loss or RF release. No system service was installed and no host watchdog,
radio or UPS state was changed.

[Issue 189](https://github.com/8r4n/linkwise/issues/189) tracks inhibited
Jetson recovery tests. [Issue 191](https://github.com/8r4n/linkwise/issues/191)
tracks bench power measurements and the physical integration decision.
