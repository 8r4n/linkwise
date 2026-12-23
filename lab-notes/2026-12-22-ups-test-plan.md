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

## 22:22 UTC · NUT configuration prepared, services stopped

The station now has a private user profile for one serial-matched APC
with a single alias, `bench`. The intended listener is `127.0.0.1:3493`.
The Ubuntu arm64 NUT 2.7.4-11ubuntu4 packages and dependencies were
extracted under the station account. The five package SHA-256 values
matched the local APT index. No package installation hooks ran.

Both user units passed `systemd-analyze --user verify`. Both are static
and inactive. The profile has no command accounts, monitor configuration
or boot activation. No listener was present on port 3493. No USB access
grant, driver handover, outlet command or host shutdown took place.

The kernel's read-only HID report descriptor contains feature report
`0x41` at usages `0084:0004 / ff86:0005 / ff86:007d`. The
[NUT 2.7.4 APC mapping](https://github.com/networkupstools/nut/blob/v2.7.4/drivers/apc-hid.c)
maps this path to `load.off.delay`. The
[HID driver](https://github.com/networkupstools/nut/blob/v2.7.4/drivers/usbhid-ups.c)
adds `load.off` when it resolves that mapping. This supports a prediction
only. The running driver has yet to advertise its actual command list.

[Issue 191](https://github.com/8r4n/linkwise/issues/191) remains open.
The station account lacks access to claim the USB device. A later
supervised session needs administrator-provided USB access and a check
for conflicts with UPower. Verify the exact command with
`upscmd -l bench@127.0.0.1` and the utility's `inspect` operation only.
Even a successful list cannot establish physical cutoff.

## 22:24:59 UTC · Live command discovery passed

A temporary device-specific permission allowed the user instance to claim
the serial-matched APC. Only the driver and server ran. The server listened
on `127.0.0.1:3493` with no command accounts. Read-only queries returned
Back-UPS ES 550G, `usbhid-ups` 2.7.4, OL, 123.0 V input, 100% reported
charge and 0% reported load. The command list included both `load.off`
and `load.off.delay`. The Linkwise `inspect` utility exited 0.

```json
{"outcome":"inspect_only","detail":"Back-UPS ES 550G advertises load.off","power_verified":false}
```

No switching or self-test command was sent. Physical output and RF release
remain untested. Both NUT services stopped, port 3493 closed, the initial
USB permissions were restored and the Linux HID driver was rebound.

## Battery presence discrepancy · Hold physical trials

| UTC | Observation |
| --- | --- |
| 22:24:59 | The NUT driver read AC and battery present in both HID feature reports. |
| 22:25:30 | UPower reported a missing battery alongside full charge. |
| 22:25:55–59 | Restarting UPower showed present initially, then absent on refresh. |
| 22:26:44 and 22:26:55 | Direct USB reads of status features 0x16 and 0x7a both returned AC present and battery absent. |

The cause remains unknown. Preserve utility power and resolve
[issue 198](https://github.com/8r4n/linkwise/issues/198) before any lamp,
battery-transfer or radio supply trial. No evidence here establishes
backup availability or qualifies automatic control.

## Plan 1.1 · Replacement pending

The operator reported an order on 22 December. The confirmation did
not show a part number. Verify the cartridge against the
[manufacturer's BE550G listing](https://www.se.com/us/en/product/BE550G/apc-backups-es-550va-120v-8-nema-outlets-4-surge/)
on receipt. Installation and charging remain pending. Repeat the
read-only inspection and verify stable battery presence after the
USB handover before considering a lamp trial. Page 6 records the
observations. This update adds no new hardware measurements.

See the [23 December replacement checks and lamp trial](2026-12-23-ups-retest.md) for subsequent observations.
