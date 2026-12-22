# 22 December 2026 · Attended MCP implementation plan

**Planning only.** No code, operating profile or radio state was changed.
No receiver slot was reserved and no RF was sent.

The earlier [Hamlib sweep](../docs/testing/data/ic7200-receive-2026-12-14/controls.csv)
reported a PTT error with that route disabled. The independent watch
record at 19:08:25 UTC showed RX at 14.105 MHz USB through its CI-V
reader. Neither result measures the transition from keyed SSB to RX.
The operator described a manual load selector and visual analyzer
observation. The [19:07 control](https://github.com/8r4n/linkwise/pull/187)
had no transmission.

The [attended plan](../docs/architecture/attended-mcp-ptt.md) proposes
one MCP-controlled burst, a separate software supervisor and a local
operator able to stop power. Audio completion, radio state and RF
observations remain distinct. Host loss remains an explicit limitation.
The external guard prototype in [PR 188](https://github.com/8r4n/linkwise/pull/188)
stays separate. [Issue 189](https://github.com/8r4n/linkwise/issues/189)
tracks the design review, engineering work and bench decision. Release
limits, physical measurements and field eligibility remain open.

## Jetson watchdog inspection

**Observed on 22 December 2026.** The station identifies as Jetson AGX
Xavier (Tegra194) running Jetson Linux R35.7.0, kernel `5.10.216-tegra`.
The platform device `30c0000.watchdog` is bound to `tegra_wdt_t18x`.
Its live device tree reports `status = okay`, `nvidia,enable-on-init`
and `timeout-sec = 120`. The watchdog interrupt count advanced between
readings. Systemd reported `RuntimeWatchdogUSec=0`, which describes
systemd's runtime configuration only.

The kernel configuration includes `CONFIG_WATCHDOG_NOWAYOUT=y`.
The [Linux watchdog API](https://docs.kernel.org/watchdog/watchdog-api.html)
explains how opening a device can start a timer that may remain armed
after close. Inspection left both watchdog nodes unopened. The 20 m
receive service remained active.

**Unverified.** These observations establish hardware and driver presence.
They do not identify the current servicing path or measure effective
timeout, reset, boot recovery, PTT state or RF release. No reset was
induced. [Issue 189](https://github.com/8r4n/linkwise/issues/189) tracks
separate MCP stall and inhibited host recovery tests.
