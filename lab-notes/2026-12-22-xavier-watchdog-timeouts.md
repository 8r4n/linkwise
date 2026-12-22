# 22 December 2026 · Xavier watchdog timeout and simulated APC recovery

**Decision.** Keep the station's 120 s configuration unchanged. One second
is the driver minimum and the shortest interval exercised offline. The
shortest reliable hardware timeout on this station remains unqualified.

## Driver and passive measurements

The Julian Jetson AGX Xavier runs Jetson Linux R35.7.0 with kernel
`5.10.216-tegra`. The platform device `30c0000.watchdog` is bound to
`tegra_wdt_t18x`. The live device tree specifies 120 s, enables the
watchdog on initialization and disables the debug reset stage.

I inspected the [NVIDIA R35.7.0 BSP sources](https://developer.nvidia.com/embedded/jetson-linux-r357)
in `kernel_src.tbz2`, file `kernel/nvidia/drivers/watchdog/tegra_wdt_t18x.c`.
The file's SHA-256 is
`00bef52bee7863b870452d3cb2aa0aa946550d689bd37c56268ebe641d64bbc5`.
Lines 51 and 663 set a 1 s minimum. Lines 194–244 calculate the timer
period from active stages. Line 480 marks the device-tree expiry count
as deprecated. The earlier five-stage interpretation overlooked the
skipped debug stage.

The [passive observer](../tools/ic7200-qualification/README.md#observe-the-jetson-watchdog-interrupt)
saw [four IRQ increments](../docs/testing/data/watchdog-2026-12-22/irq.json)
over 120.067 s. Successive intervals were 29.919, 30.045 and 30.047 s
with a maximum poll gap of 106 ms. This agrees with four active stages
at 120 s. With the same configuration a 1 s setting would put the first
stage at approximately 250 ms. This is a calculation. The 30 s IRQ
spacing is not a measured reset time.

The [NVIDIA platform guide](https://docs.nvidia.com/jetson/archives/r35.7.0/DeveloperGuide/SO/JetsonAgxXavierSeries.html)
describes reset on expiry. Driver lines 172–191 show the interrupt
handler services the timer until userspace takeover. A stalled application
can coexist with a healthy kernel. The running kernel has
`CONFIG_WATCHDOG_NOWAYOUT=y`. Opening a [Linux watchdog device](https://docs.kernel.org/watchdog/watchdog-api.html)
can start ongoing servicing obligations. Neither watchdog node was
opened. No kernel timeout, UPS setting or station service was changed.

## Repeated process-freeze trials

The [test procedure](../rust/docs/mcp-usage.md#repeat-the-freeze-test-at-different-simulated-timeouts)
suspended every thread of a disposable MCP child after simulated key-up.
The baseline ran alongside the shorter trials. [All 21 records](../docs/testing/data/watchdog-2026-12-22/freeze.csv)
show one off request, a virtual bank transition to off, no physical
verification and a faulted session. No dispatch occurred while frozen.
The replacement recorded the result before MCP initialization. Another
restart preserved the result without a repeat. Prior permits were denied.

| Requested freeze | Trials passed | Freeze to receipt, median | Observed range |
| ---: | ---: | ---: | ---: |
| 1 s | 5/5 | 1.034 s | 1.028–1.039 s |
| 2 s | 5/5 | 2.031 s | 2.026–2.041 s |
| 5 s | 5/5 | 5.029 s | 5.028–5.040 s |
| 10 s | 5/5 | 10.034 s | 10.029–10.045 s |
| 120 s | 1/1 | 120.035 s | Single trial |

The receipt measurements include host scheduling, child replacement,
journal writes and polling. The 1 s trials spent 27.7–37.6 ms between
initiating child termination and observing the simulated receipt. The
host stayed up throughout. No Jetson boot, UPS relay, supply decay or RF
release time is represented. The 14 regular stdio tests and 62 offline
qualification tests also passed.

## Hardware question still open

[Issue 189](https://github.com/8r4n/linkwise/issues/189) tracks inhibited
hardware qualification. With a recovery console and a maintenance window,
test descending candidates under the intended servicing mode. Verify
timeout readback, worst-case service margins, absence of unintended
resets under representative loads and repeated intentional expiry with
reset-cause and boot evidence. Measure time to a locked start. Keep
the [isolated load and power measurements](https://github.com/8r4n/linkwise/issues/191)
separate. A recovery-only cutoff cannot interrupt a transmission during
the freeze itself.
