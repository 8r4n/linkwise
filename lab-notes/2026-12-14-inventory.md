# 14 December 2026 · File-backed inventory and forecast fallback

## Reproduction

Using the station's paused evaluator clock and scripted simulator at
`f054bf7`, I ran four new [ranking cases](../rust/tests/olm_replay/inventory_fallback.rs)
against temporary files. Three passed. The fourth exposed a source-order
dependency. When conflicting active forecasts shared a channel and issue
time, reading them before a newer issue produced an ambiguity warning.
Reading the newer issue first left the warning null and allowed model
scores from the same document.

The validator now tracks every active channel and issue-time pair before
choosing the newest forecast. Conflicting imports consistently fall back
to report order. Disjoint validity windows and distinct issue times remain
usable. The input bound stays at 4,096 forecasts.

## Verification

All ten replay tests and three selected station tests passed after the
change. The new cases checked the following behavior.

- Missing inventory produces unknown counts. A partial first import remains
  visible and ineligible. Later failed collection retains the last complete
  snapshot, source and retrieval times, exclusions and wait decision.
  Replacing the file restores eligibility. The failed ranking replays.
- Report and snapshot ages each accept their exact maximum and expire one
  millisecond later. Stale reports exclude even a higher-scoring candidate.
- Forecast windows include their start and exclude their end. A missing
  file triggers a warning. An inactive or omitted channel has unknown utility.
- The newest unique active issue wins in either order. Three permutations
  of conflicting issues produce the same warning and report-only ordering.

Run from the repository root with cached Rust dependencies.

```sh
cargo test --offline --locked --manifest-path rust/Cargo.toml --features station-evaluation --test olm_replay
cargo test --offline --locked --manifest-path rust/Cargo.toml --features station-evaluation --test olm_station -- ranking_deduplicates refresh_journal scheduled_refresh
```

## Scope

The [operator guide](../rust/docs/mcp-usage.md#station-inventory-and-shadow-operation)
describes eligibility and missing evidence. This edit changes the ranking
implementation fingerprint. Earlier recorded pages remain readable.
Recomputing them needs the matching implementation. The historical policy
benchmark and its archived results are unchanged.

Keep [#53](https://github.com/8r4n/linkwise/issues/53) open. These cases
use synthetic files only. An authorized RMS acquisition adapter and
a pinned VOACAP runner with per-path provenance remain unverified. No live
service, radio or forecast engine was used.
