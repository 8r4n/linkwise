# 22 December 2026 · APC bench power cutoff

## Evidence

The Jetson's USB inventory contained no APC device during inspection.
NUT was absent from the installed packages. The read-only check returned
`no_command_sent` with zero APC devices. The 20 m watch remained active.
No station service, radio control, physical outlet or watchdog was changed.

Eleven Python 3.8 offline tests passed against simulated USB sysfs and
NUT responses. They covered the exact off request, read-only inspection,
identity and permission failures, missing confirmation, device changes,
bounded network waits and ambiguous command results without retry.

A separate integration check used the Ubuntu arm64 NUT 2.7.4 server
extracted into a temporary directory. An unprivileged instance listened
only on a temporary loopback port. The USB tree was synthetic and a fake
driver answered on a private Unix socket. Inspection reported the
advertised command. The cut request was acknowledged and the driver
observed exactly one `INSTCMD load.off`. The test server was then stopped.
This verifies protocol compatibility up to the driver boundary.

## Decision and open work

The [bench utility](../tools/bench-power/README.md) exposes only an
operator-requested group shutoff. Keep it separate from MCP keying.
The USB path shares host failures with the transmitter controller.
An acknowledgment establishes neither power loss nor RF release.

[Issue 191](https://github.com/8r4n/linkwise/issues/191) tracks physical
identity, outlet isolation, lamp timing, restart behavior, input ratings
and inhibited supply testing. No result yet establishes the suitability
of the BE550G as a station protection device.
