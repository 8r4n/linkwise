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
