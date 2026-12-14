# Station ranking replay and policy evaluation

Issue [#54](https://github.com/8r4n/linkwise/issues/54) covers independent
historical ranking recomputation and a radio-free station-policy benchmark.
The replay and evaluation paths use the station methods exposed through MCP.

## Historical replay

A new ranking retains the values consumed by its computation. The bundle
includes evaluation time, profile and configuration IDs, normalized inventory,
profile-visible forecast rows and model provenance, supported channel IDs, and the terminal
attempt history used for cooldown and switching costs. Filesystem paths become
logical labels. Forecast values remain modeled inputs. The bundle contains no
mail payloads or credentials.

The live ranker consumes the captured values once. The read-only
`link_replay_ranking` MCP tool loads those values and independently recomputes
the recorded decision, order, exclusions and scores. It verifies input hashes
and the recorded implementation revision before comparing the result. Hashes
provide integrity checks within the station-owner trust boundary.

```json
{"ranking_id": "UUID returned by link_rank_gateways"}
```

The report distinguishes `matched`, `mismatch` and `unavailable`. Legacy
rankings without retained inputs and unsupported implementation revisions have
explicit unavailable reasons. Corrupt input fingerprints fail validation.
Replay works after source-file changes and across profile revisions retained
in the same journal. An old profile's ranking cannot authorize a session under
the current profile.

## Declared experiment

The active plan is
[`station-policy-benchmark-v1.json`](../../rust/tests/fixtures/station-policy-benchmark-v1.json),
SHA-256 `c628614fd0356ed674d5cb2769e11e1c77116415b9482b2acccee7e763b9d791`.
The initial plan was frozen before any evaluations. The
[original plan](../../rust/tests/fixtures/station-policy-benchmark-v1-original.json)
is retained with SHA-256
`d274e2ddfc58422da1b7ec4d806e7e4969678b65d3cb2ced940317015f6b55f4`.
A pre-result wording amendment clarified that freshest-eligible selection
ignores forecast values present in the common observation. That version is
retained as
[`station-policy-benchmark-v1-pre-timer.json`](../../rust/tests/fixtures/station-policy-benchmark-v1-pre-timer.json),
SHA-256 `8ac3556172d5bac468f5943557045e68b31314143d300bc17499f454e721a3f0`.

The first formal release-mode development launch at `63176c6` failed before
completing its first case. Exact-duration virtual-time advancement exposed
Tokio's millisecond timer rounding. The active plan adds a fixed 1 ms outcome
observation tick for every attempt under both policies. This amendment preceded
all held-out evaluations. Scenario families, seed splits, attempt budgets,
mission/session limits and bootstrap parameters are unchanged. The failed
development output and execution index are retained.
The [timer-amendment snapshot](../../rust/tests/fixtures/station-policy-benchmark-v1-timer-amendment.json)
has SHA-256 `86d055521c57363933895d36771a588397cb5f959dd5293d2130ffa57eba9c34`.
The active plan also clarifies its description to reflect this chronology.

The production deterministic ranker and freshest-eligible selection receive
the same exogenous evidence and eligibility rules. Their own attempts can
produce different cooldown exclusions. Both use the same typed
ranking, preparation, authorization, start and outcome methods. The evaluator
uses the scripted shadow backend, a simulated radio and a paused virtual clock.
Evaluator controls are outside production MCP. The evaluation constructor
rejects native and waveform-device execution.

| Item | Declared value |
| --- | --- |
| Development | Seeds 1–4, six families, 24 paired cases |
| Held-out | Seeds 1001–1032, six families, 192 paired cases |
| Families | Accurate prior, misleading prior, stale-to-fresh inventory, input/eligibility failures, cooldown failures, deadline pressure |
| Workload | One offered/admitted synthetic local object per case |
| Limits | Three attempts, 30-second mission deadline, 20-second session bound |
| Timer observation | Fixed 1 ms tick after the scripted duration or session limit for both policies |
| Primary metric | Production minus freshest-eligible deadline-completion rate |
| Uncertainty | 10,000 paired percentile bootstrap resamples of the 32 seed clusters, preserving all six families; 95% interval |

World outcomes are keyed by scenario and channel before either policy runs.
They remain correlated across retries and independent of policy call order.
Observation updates follow absolute virtual time. Policies receive the station
observation view without generator seeds, latent outcomes or future updates.
The held-out cases are new realizations within the declared families.

The evaluator separates modem connection, local client transfer, transfer
completed after the deadline, timeout with unknown telemetry, waits and
no-route decisions. CMS acceptance and recipient retrieval remain unknown.
The reported deadline metric means local simulated client-transfer completion.

## Results and reproduction

The qualified release executable was built from
[`4abe0917c8de4657aa99a87afbfbedb20218713e`](https://github.com/8r4n/linkwise/commit/4abe0917c8de4657aa99a87afbfbedb20218713e)
with locked dependencies and the `station-evaluation` feature. Its SHA-256 is
`3caa622fb51668e56fdf82e8e592148aeefa4ed3f0725d8ed3f046a0d3c3ec6c`.
The named host was an Apple M4 Mac running macOS 27.2.1 ARM64, with Rust and
Cargo 1.100.1. Both policies used the unchanged `voacap-prior-v1` ranker for
eligibility and ranking observations.

The corrected development run completed 24 pairs and 48 policy runs. The
held-out run completed all 192 pairs and 384 policy runs. No case was omitted
or retried within that held-out denominator. The separate initial failed
development launch completed zero cases and remains in the execution index.
The policies were not tuned after either formal run.

| Held-out count | Production rank | Freshest eligible |
| --- | ---: | ---: |
| Offered / admitted objects | 192 / 192 | 192 / 192 |
| Rejected objects | 0 | 0 |
| Completed local transfer by deadline | 117 (60.9375%) | 135 (70.3125%) |
| Expired without deadline completion | 75 | 57 |
| Attempts | 300 | 207 |
| Modem connected / known telemetry | 194 / 268 | 169 / 194 |
| Local client transfers / known telemetry | 149 / 268 | 149 / 194 |
| Transfers completed after deadline | 32 | 14 |
| Timed out, with unknown connection/transfer | 32 | 13 |
| Failed attempts | 119 | 45 |
| Wait / no-route decisions | 208 / 16 | 208 / 16 |
| Historical rankings independently replayed | 524 | 431 |

The primary paired difference, production minus freshest-eligible deadline
completion rate, was **-9.375 percentage points**, with the declared 95%
seed-cluster bootstrap interval **[-11.9792, -6.25] percentage points**.
Both policies completed 149 local transfers overall. Their timing differed.

| Family, 32 objects per policy | Production deadline completions | Freshest deadline completions |
| --- | ---: | ---: |
| Accurate prior | 30 | 30 |
| Misleading prior | 32 | 32 |
| Stale then fresh | 15 | 14 |
| Input and eligibility | 8 | 8 |
| Cooldown failures | 32 | 32 |
| Deadline pressure | 0 | 19 |

Four families tie on deadline completion. The deadline-pressure family drives
the aggregate difference, while the stale-to-fresh family slightly favors
production. In the accurate-prior family, production uses fewer attempts,
39 versus 62. These results establish a limitation in this declared workload.
They do not justify replacing the installed policy globally.
[Issue #71](https://github.com/8r4n/linkwise/issues/71) tracks the separate
[deadline-aware policy comparison](deadline-study.md) with fresh seeds and
independently reserved families.

Independent verification reconciled all 955 held-out ranking observations,
507 attempts and 3,954 raw journal records. The development verification
reconciled 120 observations and 498 journal records. Input and source hashes,
case coverage, outcome counts, world/timing correspondence and the 10,000
bootstrap samples matched. Deliberately altered counts, duplicate cases and
a changed interval were rejected by the independent verifier.

The [retained evidence index](data/station-policy-2026-12-13/README.md) links the
builds, execution index, complete compact traces, worlds, summaries and
verification receipts. Full raw journals and both candidate executables are
retained separately with a verified archive receipt.
The Xavier archive contains 5,821 data files plus its independently hashed
manifest. Its compressed SHA-256 is
`90c3fd335c7995297d5dc9991dcce34e76d9513d1429f4ab128ef0b60cb7ab32`
and its size is 4,072,087 bytes. Every manifest-listed file was verified on
the remote SSD. Original local evidence remains retained.

Build from the repository root with a stable Rust toolchain, native linker and
the locked Cargo dependencies. Verification uses Python 3.9 or later and only
its standard library. The evaluator runs locally after building, without a
radio, audio device, Windows guest, forecast provider or modem waveform profile.

```sh
cargo build --release --locked --manifest-path rust/Cargo.toml \
  --features station-evaluation --bin station-policy-bench
"${CARGO_TARGET_DIR:-rust/target}/release/station-policy-bench" \
  --split development --output /path/to/new-development
"${CARGO_TARGET_DIR:-rust/target}/release/station-policy-bench" \
  --split heldout --output /path/to/new-heldout
python3 tools/verify-station-policy-evidence.py /path/to/new-heldout \
  --source-root . \
  --executable "${CARGO_TARGET_DIR:-rust/target}/release/station-policy-bench" \
  --output /path/to/new-verification.json
```

Every output directory and verification receipt must be new. Each run writes
the manifest, compiled source and executable hashes, evaluator-only worlds,
policy observations, attempt outcomes, per-family and aggregate statistics,
and raw station profiles and journals. UUIDs and temporary paths are excluded
from canonical policy traces. Normal station journal receipts retain the
original identifiers and frozen inputs. The evaluator verifies every ranking
again after restart with both mutable inventory and forecast files removed.

The independent Python verifier reconciles hashes, exact case coverage,
observations, attempt outcomes, all denominators and the paired bootstrap
interval. When raw journals are available, it also checks frozen-input hashes
and journal-to-trace consistency. Its receipt distinguishes that check from
compact-evidence verification. It does not reexecute the Rust ranker or prove
source-to-binary correspondence.

This benchmark uses synthetic planning priors and scripted outcomes. It does
not inherit the measured modem costs from [#62](network-calibration.md).
Its intervals describe seed variability within this declared synthetic suite.
Physical RF, gateway service behavior, live forecast skill, native audio and
field performance require their own qualification.

## Regression checks

The feature-enabled local suite passed six replay tests, eleven station tests,
two evaluator tests and the journal-lock regression. The separately invoked
managed virtual BW500 MCP test also passed. The optimized evaluator tests cover
fractional clock origins and reproduce canonical outcomes across fresh
directories and UUIDs. Changed Rust files pass formatting checks.

The [original validation record](data/station-policy-2026-12-13/local-validation.json)
preserves the five Clippy allowances used on the benchmark revision.
The [follow-up for issue #70](../../lab-notes/2026-12-14-clippy.md)
checks all targets with warnings denied. The Linux CI job enforces this
command alongside the Linux and macOS station regression tests.

```sh
cargo clippy --locked --manifest-path rust/Cargo.toml --features station-evaluation --all-targets -- -D warnings
```
