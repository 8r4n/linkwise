# 22 December 2026 · Julian UPS test readiness

## Evidence

The [22:12 UTC USB check](https://github.com/8r4n/linkwise/pull/196)
identified an APC Back-UPS ES 550G. A second read at 22:16 UTC found
one APC device at `051d:0002`. UPower still reported full charge and no
warning. The firmware string reported through UPower cannot substitute
for a NUT model check.

Using the [utility at e4539e3](https://github.com/8r4n/linkwise/commit/e4539e35c226e82b116679dc84e9a86c6eb98757),
all 11 simulated tests passed. The following checks were run from the
checkout root with Python bytecode generation disabled.

```sh
python3 -B -m unittest discover -s tools/bench-power -v
ss -ltn 'sport = :3493'
python3 -B tools/bench-power/apc_cutoff.py inspect
```

There was no TCP listener on port 3493. Inspection passed the local
USB identity check and failed to connect to the loopback server at
22:16:21 UTC. Exit 2 returned `no_command_sent`,
`ConnectionRefusedError` and `power_verified: false`. No service was
installed, driver detached, outlet switched, radio operated or watchdog
changed. NUT capabilities and physical load loss remain unknown.

## Proposed decision sequence

Use the [test plan](../docs/testing/apc-test-plan.pdf). During approved
maintenance, verify isolation and NUT ownership first. Require the exact
immediate off capability. Set timing limits before collecting results.
Three isolated lamp trials per mode and at least five minutes of
observation after each restoration event are proposed screening criteria.
They establish no reliability guarantee. Extend observation beyond known
delays and hold if restart behavior is unknown.

[Issue 191](https://github.com/8r4n/linkwise/issues/191) tracks physical
UPS qualification. [Issue 189](https://github.com/8r4n/linkwise/issues/189)
covers inhibited recovery. The [21 simulations](https://github.com/8r4n/linkwise/pull/195)
dispatched only on restart. Keep the physical utility separate from MCP.
[Issue 49](https://github.com/8r4n/linkwise/issues/49) covers independent
RF release evidence.
