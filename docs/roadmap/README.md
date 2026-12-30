# Linkwise strategic roadmap · 14 December 2026

[Read the 12-page technical report](roadmap.pdf) · [Complete LaTeX source](roadmap.tex) · [51 requirements](requirements.csv) · [Evidence inventory](evidence-inventory.csv) · [Lab review](../../lab-notes/2026-12-14-strategic-review.md)

**Proposed first release** — one Rocky Linux 9 ARM64 station, IC-7200, qualified audio route, 500 Hz baseline and a supported gateway client. The first live milestone is a documented Winlink exchange with an independently confirmed outcome. The operational milestone is a repeatable, policy-controlled mission that survives faults and restart. The eventual product supports native VARA interoperability and bounded link management across the qualified platform matrix.

The review uses [main at f054bf7](https://github.com/8r4n/linkwise/tree/f054bf76c2de74126c9b80acee5ffd7e06aad3b9), separate pending branches and private evidence held by the station owner. Proposed targets below require owner review. This plan confers no transmit authority.

[Implementation and integration results](../../lab-notes/2026-12-14-integration.md) cover the nine follow-up pull requests, 258 Rust tests, 82 Python tests and four missing stock replay inputs. The original report and inventory preserve the baseline.

The [post-quantum chat plan](../architecture/post-quantum-chat-plan.md)
adds a separate native chat qualification track on 15 December. It
preserves the Winlink and station milestones below.

## Critical path

~~~mermaid
flowchart TD
    R["#48 Powered receive inhibition"] --> S["#49 Timed fault and stop trials"]
    S --> C["#59 Conducted station measurements"]
    L["#59 Offline permit and durable recovery tests"] --> C
    R --> A["#73 Independent channel assessment"]
    T["#58 Supported gateway contract and access"] --> P["#58 Authorized pilot and abort"]
    C --> P
    I["#53 Qualified inventory and path inputs"] --> P
    V["#51 Stock modem and mixed clients"] --> P
    K["#50 Signed installation and recovery"] --> P
    P --> O["#84 Repeatable autonomous mission"]
    A --> O
    D["#56 Retention and restart"] --> O
    F["#55 Durable retries for forwarding"] --> O
    O --> M["#86 Publish qualified support matrix"]
~~~

The pilot requires an approved channel decision and all station safeguards. Any autonomous start, including during a pilot, requires a qualified clear assessment under [UC-04](../architecture/requirements-and-use-cases.md). An attended test cannot substitute for the autonomous evidence. Prove the initial switch function once and preserve that operator result. Measure manual release, watchdog independence and powered inhibition separately.

## First two development cycles

These are proposed work allocations. They assume access to a maintainer, a test operator and an independent bench observer. They carry no promise of hardware, external access or a delivery date.

| When | Owner | Concrete output | Review decision |
| --- | --- | --- | --- |
| First two working days | Maintainer | Review [PR 80](https://github.com/8r4n/linkwise/pull/80), update the base of [PR 81](https://github.com/8r4n/linkwise/pull/81) after 80 lands, reconcile [PR 82](https://github.com/8r4n/linkwise/pull/82) with the field log. Recheck CI and reviews after each change. | No lost records, regenerated lab PDF, no unreviewed change in radio behavior. |
| Cycle 1, first code PR | Client developer | [#58](https://github.com/8r4n/linkwise/issues/58) capture the present host rejection in a device-free test. Document a supported client’s negotiation, authentication ownership, B2F outcome and abort events. | Choose a permitted route and freeze its fixtures. If the client cannot expose evidence, leave that stage unknown and keep the live pilot pending. |
| Cycle 1, parallel | Station developer | [#59](https://github.com/8r4n/linkwise/issues/59) bind simulated grants to the current owner and attempt. Carry unresolved release across process death. Add stop, expiry and cancellation races. | No stale grant or unconfirmed restart can enable a second admission. Keep the physical write path disabled. |
| Cycle 1, parallel | Data and release owners | [#56](https://github.com/8r4n/linkwise/issues/56) define source-specific storage limits and checkpoint tests. [#70](https://github.com/8r4n/linkwise/issues/70) establish a clean strict lint baseline. Book access to stock VARA, the approved gateway client, signing infrastructure and the bench. | Review limits, credentials ownership, access availability and collection terms before external tests. |
| Cycle 2, offline | Modem and planning teams | Run [#51](https://github.com/8r4n/linkwise/issues/51) against a frozen virtual route on the stock host. Exercise [#53](https://github.com/8r4n/linkwise/issues/53) stale, partial and unavailable input cases. Prepare [#85](https://github.com/8r4n/linkwise/issues/85) sanitized frame tests and [#55](https://github.com/8r4n/linkwise/issues/55) restart scenarios. | Publish attempts, hashes, unsupported cases and a working fallback. Do not tune against the old policy holdout. |
| Cycle 2, attended when ready | Operator and observer | Verify the [#48](https://github.com/8r4n/linkwise/issues/48) setup. Start [#73](https://github.com/8r4n/linkwise/issues/73) independent captures after the profile is verified. Schedule [#49](https://github.com/8r4n/linkwise/issues/49) instrumented trials only when limits and coverage are documented. | Stop for missing protection or independent observations. Advance to conducted commissioning only with reconciled evidence. |

**External dependency.** [Winlink’s developer notice](https://winlink.org/content/developers) reports a hold on new production API and new client CMS access requests. Confirm any existing authorization and supported client route early. If access is unavailable, finish the local P2P, receiver and conducted milestones with explicit exclusions. Keep the gateway milestone open.

## Release review

At each review publish one manifest identifying source revision, binary and waveform digests, signed package, client and peer versions, station profile, device and audio routes, policy and limits, tests run, failures, excluded cases, approvals and rollback target. Keep private links and identifiers out of public receipts. Use the [ledger](requirements.csv) for traceability. The rows map draft requirements to a proposed owner and next check. The ledger gives no acceptance credit by itself.

| Measure | Decision rule |
| --- | --- |
| Station control | No unauthorized actions. Reconcile every attempt and release independently against the preset timing limit. An unknown release blocks restart. |
| Occupancy | Freeze the study before collection. Report false clears, false busy decisions, abstentions, missing labels and independent-session bounds. The [PR 81 screen](https://github.com/8r4n/linkwise/blob/68e7317418fe634b1673870f494136326a8bd925/tools/ic7200-qualification/bench.md) is a proposal. |
| Modem reliability | Three consecutive verified passes for each required #51 row on one build. Retain failures. Repeat affected rows when the receiver, host or runtime changes. |
| Delivery | Record connection, client completion, CMS acceptance, recipient retrieval and safe release independently. Require an authorized success and a representative abort. Require zero duplicate publication in the forwarding recovery suite. |
| Planning | Report on-time outcomes over all offers, attempt cost, timeouts, churn and uncertainty by family. Compare both prior policies on a fresh holdout for [#71](https://github.com/8r4n/linkwise/issues/71). Freeze a minimum useful improvement and allowable regressions beforehand. |
| Operations | [#50](https://github.com/8r4n/linkwise/issues/50) signed upgrade and recovery on the installed candidate. [#84](https://github.com/8r4n/linkwise/issues/84) predeclared workloads, session independence, duration, success thresholds, incident recovery and operator sign-off. Treat a failed safety case as a release blocker. |

Public distribution follows [#86](https://github.com/8r4n/linkwise/issues/86). Keep registered maximum rates, the short-gap experiment, additional mail clients and the multihop simulator out of the initial reliability claim until their specific checks pass. Publish known exclusions with each release.

## Reproduce the audit

Use a full Git checkout of this review, Git, Python 3.8+ and the standard library. From the repository root, choose a new path for the generated CSV. The optional archive check takes the directory containing the two dated subdirectories and their original content-addressed tarballs. It reads regular files as a stream and never extracts or executes archived programs.

~~~sh
python3 tools/check-roadmap-evidence.py --inventory /tmp/linkwise-inventory.csv
diff -u docs/roadmap/evidence-inventory.csv /tmp/linkwise-inventory.csv
python3 tools/check-roadmap-evidence.py --archives "$HOME/Linkwise-Qualification"
~~~

The checker reads tracked paths from the Git index and hashes working-tree bytes. Run in a clean checkout. It inventories the nine evidence locations listed in the script, parses JSON, JSONL and compressed globe JSON, checks the field tables, MCP outcome count, PRBS9 hashes, SRS coverage, network endpoints, exact transfers and timing. It also reports historical DSP hash coverage across all tracked content. A failed invariant or missing requested input returns a nonzero status. The inventory comparison detects drift. A different revision may legitimately differ and must be reviewed separately.

Full raw journal verification uses the [station policy verifier](../../tools/verify-station-policy-evidence.py) as recorded in the lab review. The inventory cannot certify private audio, third-party clients, release trust or a live station. Archive checks establish byte consistency within the operator’s trust boundary.

Compile the self-contained report from this directory with LuaLaTeX twice. Use TeX Live with KOMA-Script, geometry, fontspec, microtype, booktabs, graphicx, xcolor, marginnote, hyperref, Libertinus and Fira Sans. JetBrains Mono is preferred and Libertinus Mono is the fallback. The build uses no external figures or shell escape.

~~~sh
mkdir -p /tmp/linkwise-roadmap-build
lualatex -halt-on-error -output-directory=/tmp/linkwise-roadmap-build roadmap.tex
lualatex -halt-on-error -output-directory=/tmp/linkwise-roadmap-build roadmap.tex
~~~
