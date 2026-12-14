# Offline station mission rehearsal · 14 December 2026

[Issue 84](https://github.com/8r4n/linkwise/issues/84) · [Reproduction and evidence format](../tools/mission-rehearsal/README.md)

## Decision

**Operational promotion remains blocked.** Eleven synthetic admissions produced three simulated local transfers. All eleven CMS and recipient outcomes remained unknown. Two releases were unknown and one failed. The running simulator inhibited preparation after the journal write failure and the release fault. A fresh simulator reported the inhibit clear. Recovery used only read-only tools, with no retry after an uncertain release. A production receive-only latch still requires independent reconciliation.

## Executed workload

The Linux rehearsal used the compiled Linkwise stdio server, MCP 2025-06-18 and a generated scripted shadow profile. Each of eleven cases used a new private journal and a second process for recovery. The plan fixed two admissions per case at most. The client checked the advertised argument schema before every tool call. Every admission repeated the same start request once. No duplicate attempt appeared.

| Case | Selection or fault | Durable outcomes in order |
| --- | --- | --- |
| Stale inventory | Wait, preparation denied | No attempt |
| Outside dial range | No route, preparation denied | No attempt |
| First choice | Newest eligible report | Completed |
| Alternate | Retry on second channel | Failed, completed |
| Cooldown | Both candidates exhausted, wait | Failed, failed |
| Time limit | One second without completion | Timed out |
| Operator abort | Abort repeated | Aborted |
| Orderly stop | Close stdin during active attempt | Aborted |
| Process loss | Kill active simulator | Interrupted on restart |
| File-size pressure | Terminal journal write failed, preparation denied | Interrupted on restart |
| Release failure | Client transfer confirmed, preparation denied | Release unconfirmed |

All 14 rankings matched their retained inputs after restart. The 81 journal records contained exactly eleven ordered preparation, grant, start and terminal sequences after recovery. Restarted session lookups, history and metric denominators agreed. Of six known client outcomes, three were positive and three negative. The remaining five stayed unknown. The disk test applied a zero-byte file-size limit to the child after admission. It left the host volume and live services untouched.

Before restarting the affected profiles, the driver synced three receive-only receipts covering the process loss, file-size fault and release failure. The driver rejected all three attempts to reuse the old grants locally. All 69 recovery tool calls were reads. The receipts remained in place after reconciliation. A separate test verified that an otherwise write-capable driver refused admission with a valid, empty or altered receipt.

The read-only telemetry projector from [PR 88](https://github.com/8r4n/linkwise/pull/88), revision `0007be0`, independently checked the stopped journals at 15:18 UTC. All eleven terminal digests, outcomes and stage values matched. There were no unresolved starts, expired or capped rows, or non-simulated observations.

## Policy comparison

On three deterministic two-route fixtures the observed selector with one retry reached two local transfers. Choosing only the newest or only the oldest report would have reached one each. A post-run evaluator with perfect knowledge of the scripted outcomes could reach two. These are fixture checks with different attempt budgets. They establish neither superiority nor a reliability bound and do not extend the station policy benchmark.

## Provenance and limits

All five Python tests passed, including a complete mission with conflicting inherited station settings. A separate evidence run reproduced the counts. The local debug binary came from a parallel development build with the station-evaluation feature enabled. Its MCP, station and simulated radio sources matched `f054bf7`. Evaluator controls were absent from the advertised tools.

| Artifact | SHA-256 |
| --- | --- |
| Local executable | `c4f76ddc44b3d5b2c5b959cbc59efc04bf6c4e9dbb749283e6409c7b727972fe` |
| Rehearsal script | `c16f4da4944216bc2e5c1f63d7a0193ff37d739b1b044eb8b41cd7d9bb103156` |

No radio, audio interface, external provider, modem peer, mailbox or live gateway took part. The trial used no signed release candidate and measured no physical stop latency, propagation, delivery or operational reliability. Package qualification, physical release, durable inhibition, forwarding and an independently authorized trial remain separate gates under issue 84.

## Follow-up on the receive-only latch

[Review 4915350272](https://github.com/8r4n/linkwise/pull/98#discussion_r4915350272) identified a gap in the original rehearsal. The driver previously wrote its receipt only after the server exited successfully. A lost start reply could leave a durable admission without a local block. The revised driver syncs a pending receipt before the first admission request and keeps it until the stopped journal and read-only restart agree. An unresolved release retains the block.

The revised driver (SHA-256 `cb458dea60b4abcef0f83f127087a13168c448bcf5701dc425ee753cf274d518`) passed all eight Python tests using the same executable above. Four separate fault injections simulated loss of a start reply, a failed check during an active attempt, a failed exit check and a failed restart audit. Each case had a journaled start and rejected fresh admission. Injected sync failure prevented dispatch. An injected rename failure preserved the pending receipt. The full eleven-case mission retained its earlier totals and three unresolved receipts. These regressions cover the offline driver. The simulator and physical station behavior remain unchanged.
