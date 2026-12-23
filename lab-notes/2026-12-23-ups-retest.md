# 23 December 2026 · BE550G cutoff trials on utility power

**The isolated lamp went dark and came back on by itself.** This
configuration failed the sustained-off check. Keep the radio supply
separate from the UPS and leave automatic transmitter control disabled.
The operator reported manual restoration during the earlier mixed-load
trial. Both subsequent lamp trials showed an unexpected return.

## First trial · Conditions and method

The operator reported a new battery, utility power, no alarms and
separate Jetson and network power. The initial
preflight indicated only a lamp on backup. The operator subsequently
confirmed the radio supply was also connected and corrected the original
visual observation. This was an attended, untimed check. No acceptable
cutoff interval was specified. All times below are Jetson UTC.

A private serial check matched one APC Back-UPS ES 550G, firmware 904.W1.
The [Linkwise utility](../tools/bench-power/apc_cutoff.py) checked the
live driver, model, USB identity, state and command list. The temporary
loopback NUT 2.7.4 server allowed only `load.off` for this trial. The
utility requested whole-bank shutdown once. We removed the temporary
credentials and restarted the server with the read-only profile for
observation. The USB driver stayed running across that server change.

### First trial timeline

| UTC | Observation |
| --- | --- |
| 21:08:31.270 | Final preflight showed `OL CHRG`, 122 V input, battery 13.5 V at 38%, load 8%. |
| 21:08:31.370 | Launch marker before calling the utility. |
| 21:08:31.608 | Utility had returned `off_request_accepted` with `power_verified: false`. |
| 21:08:32.688 | First read-only query showed `OL CHRG`. |
| 21:08:34.767 | NUT reported `OL`. |
| 21:08:36.848 | One query reported `OL OFF` at 8% load. |
| 21:08:41.933 | NUT reported `OL CHRG` again at 8% load. No power-on command was sent. |

The [sample log](../docs/testing/data/watchdog-2026-12-23/mixed-load.csv)
uses query start times. The 238 ms between software markers includes
process startup and exit. The sample at +5.478 s records a
status query. There was no measured time to darkness, output voltage
trace or independent electrical measurement. The operator restored
power manually. The return to charging cannot be classified as an
automatic restart. The 8% load reading alone cannot identify the
connected appliances or verify the outlet state.

The driver logged `instcmd(load.off, [NULL])` followed by
`instcmd(load.off.delay, 0)`. The [NUT 2.7.4 HID driver](https://github.com/networkupstools/nut/blob/v2.7.4/drivers/usbhid-ups.c#L536-L538)
implements that translation internally. The server logged one request.
The driver also logged a socket write failure during the server change.
Subsequent queries succeeded. The [APC driver mapping](https://github.com/networkupstools/nut/blob/v2.7.4/drivers/apc-hid.c#L121-L127)
interprets a device status flag. The visual check establishes the
interruption independently of the transient status flag.

### Concurrent USB events

The [kernel event timeline](../docs/testing/data/watchdog-2026-12-23/usb-events.csv)
shows the radio interface hub disconnecting at 21:08:32.083, 0.713 s
after the launch marker. The audio codec and serial bridge disconnected
at 21:08:32.085 and 21:08:32.147. The host started enumerating the hub
again at 21:08:37.151, about 5.07 s after the disconnect. Both interfaces
were detected by 21:08:37.979. The APC stayed on a separate USB port.

The USB event interval measures host device availability. It cannot
establish the duration of lamp darkness, loss of radio DC supply or
release of PTT. The same hub previously disconnected at 20:55:35 and
returned at 21:00:33, outside the switching trial.

## Change of setup

During the first watch the UPS reported `OB DISCHRG`, 0 V input
and 0% load at 21:12:37.840. We paused before the next request.
The operator confirmed restored utility and a lit lamp. The status
returned to `OL CHRG` before the voltage reading refreshed. The
input read 122 V again at 21:13:25.107, 21:13:30.183 and 21:13:38.008.
Both USB status reports confirmed AC present after driver handover.
No off command was sent while on battery. This was an incidental
transfer during setup, with no controlled runtime or transfer measurement.

## Second trial · Isolated lamp on utility power

The operator confirmed the radio supply was physically unplugged from
the UPS, only the lit lamp was on backup and the Jetson and network
remained separate. The radio hub, audio codec and serial interface
were absent at both USB checks. The operator agreed to leave the
controls untouched for five minutes. We ran the same separate utility
once with fresh temporary credentials. No power-on command was sent.

| UTC | Observation |
| --- | --- |
| 21:13:55.766 | Final preflight showed `OL CHRG`, 122 V input, battery 13.5 V at 37%, load 0% despite the lit lamp. |
| 21:13:55.994 | Launch marker. |
| 21:13:56.222 | Utility had returned `off_request_accepted` and `power_verified: false`. |
| 21:13:57.294 | First query showed `OL CHRG`. |
| 21:13:58.375 | First `OFF` sample showed `OL CHRG OFF`. |
| 21:13:59.457 and 21:14:00.541 | Two samples showed `OL OFF`. |
| 21:14:01.625 | Status returned to `OL CHRG`. |

The [lamp-only samples](../docs/testing/data/watchdog-2026-12-23/isolated-lamp.csv)
include both preflight checks. The launch and completion markers
were 228 ms apart. The first `OFF`
sample at +2.381 s and its absence at +5.631 s give the sampling
timeline. They cannot measure physical switching latency.

**Observed result.** The operator saw the lamp go dark and relight
without intervention during the five-minute watch. The last sample
at 21:19:19.713 was 323.719 s after launch. Across the 44 queries,
utility input stayed at 122 V and the load reading stayed at 0%.
The driver received one off request in each trial. We issued no
power-on, delayed retry, self-test, radio or battery-mode command.

Both temporary command profiles were removed. The NUT services were
stopped and the loopback listener closed. USB permissions and the Linux
HID driver were restored. At 21:19:23 both status features showed
AC present, battery present and charging at a reported 38%.

## Third trial · Same NUT server throughout

On request we repeated the lamp cutoff with one change. The same NUT
server and driver ran from preflight through the observed return of
light. The radio hub, audio codec and serial bridge remained absent
at both preflight checks. The UPS reported 122 V input and 38% charge.
The server logged exactly one `load.off`. Linkwise issued no power-on
command.

| UTC | Observation |
| --- | --- |
| 21:20:58.890 | Launch marker. |
| 21:20:59.119 | Utility had returned `off_request_accepted`. |
| 21:21:01.224 | First sample containing `OFF`. |
| 21:21:02.304 and 21:21:03.384 | NUT reported `OL OFF`. |
| 21:21:04.468 | NUT reported `OL CHRG` again. |

The operator saw the lamp go dark and come back on by itself. This
reproduces the failure without restarting the NUT server. The
[query log](../docs/testing/data/watchdog-2026-12-23/continuous-server.csv)
does not measure the duration of darkness. We stopped after the
observed return, removed temporary credentials, stopped the driver
and server and restored USB permissions and Linux HID ownership.

## Disposition

[Issue 199](https://github.com/8r4n/linkwise/issues/199) tracks the
unexpected return. The evidence does not identify its cause. Review
whether a documented way exists to keep the load off until a manual
reset. Do not
treat the current setup as a shutdown interlock. Further qualification
under [#191](https://github.com/8r4n/linkwise/issues/191) remains on
hold. There is no measured DC decay, RF release or battery-mode cutoff.

## Battery presence after replacement

The [22 December check](2026-12-22-ups-test-plan.md) found inconsistent
battery presence. On 23 December both USB status features, `0x16` and
`0x7a`, consistently showed AC and battery present and charging before
and after two read-only NUT sessions. Four inspections returned
`inspect_only` and advertised both `load.off` and `load.off.delay`.

| Query times (UTC) | Input | Battery | Charge | Load | State |
| --- | ---: | ---: | ---: | ---: | --- |
| 20:54:20 and 20:54:30 | 123 V | 13.5 V | 37% | 8% | `OL CHRG` |
| 20:56:12 and 20:56:22 | 122 V | 13.5 V | 37% | 8% | `OL CHRG` |

After the second handover, refreshed UPower readings at 20:56:53 and
20:57:23 showed the battery present and charging with no warning. Direct
USB reads at 20:58:05 agreed. We did not conduct a controlled test of
battery capacity, runtime or transfer under load. The original discrepancy remains unexplained
under [#198](https://github.com/8r4n/linkwise/issues/198).

## Separate offline and passive tests

All 113 checks passed across the bench utility (11), radio unit tests
(26), MCP bench integration tests (12 plus two explicit watchdog sweeps)
and qualification tools (62). A separate loopback NUT server with a
dummy driver received exactly one simulated off command.

The [21 simulated freezes](../docs/testing/data/watchdog-2026-12-23/simulated-freeze.csv)
covered five trials each at 1, 2, 5 and 10 seconds and one at 120 seconds.
Each trial produced one simulated off request on restart, latched a fault
and kept `power_verified` false. The restart-to-receipt range of
27.603–37.882 ms excludes the suspension and any physical power change.
The [simulation](https://github.com/8r4n/linkwise/pull/195) cannot
dispatch while the process is frozen.

A [passive watchdog observation](../docs/testing/data/watchdog-2026-12-23/irq.json)
recorded four counter increments over 120.0664 seconds. The configured
timeout remained 120 seconds. We did not force a host reset. The real
lamp command used the separate operator utility. MCP recovery to physical
cutoff remains unverified under [#189](https://github.com/8r4n/linkwise/issues/189).
No RF was requested. [#49](https://github.com/8r4n/linkwise/issues/49)
tracks independent RF release evidence.

## NVIS preflight after reconnecting the radio supply

**23 December, 21:26–21:28 UTC. Zero transmissions.** The operator
reported connecting the radio supply to the UPS and required physical
MCP control. The radio USB serial and audio devices reappeared. CI-V
readback at 21:27:50 and 21:28:21 showed receive at 14.105 MHz USB,
filter 2. Codec playback was closed at both checks. This confirms
receive access after reconnection. No keyed recovery was tested.

The installed MCP catalog denied physical key-up. Both bench builds
reported physical key-up disabled and no independent watchdog. The
separate [guarded prototype](https://github.com/8r4n/linkwise/pull/188)
matched its build checksum. Startup without a keying request exited 2
because the station profile was absent. No dedicated guard controller
was enumerated. The UPS cannot supply that controller's independent
PTT and RF feedback.

The UCSD status page at 21:27:02 showed four of four channels in use,
four preemptible and zero good GPS satellites. We did not acquire a
channel, retune, play audio, switch power or request PTT. This preflight
provides no propagation, link SNR or skip-zone measurement. Physical
qualification remains open under [#59](https://github.com/8r4n/linkwise/issues/59)
and [#189](https://github.com/8r4n/linkwise/issues/189).
