# Project completion review · 14 December 2026

[Roadmap](../docs/roadmap/README.md) · [Requirement ledger](../docs/roadmap/requirements.csv) · [Inventory](../docs/roadmap/evidence-inventory.csv)

The audit used [f054bf7](https://github.com/8r4n/linkwise/commit/f054bf76c2de74126c9b80acee5ffd7e06aad3b9) and the pending branches below. The review made no changes to the running station. Physical observations and virtual trials remain distinct. Checksums establish byte consistency and cannot independently authenticate the original measurements.

## New verification on Linux ARM64

| Check | Result | Qualification boundary |
| --- | --- | --- |
| Rust 1.100.1, station-evaluation | 202 passed, 0 failed, 20 ignored. Seven ignored cases passed separately with the archived level-4 profile. | 209 distinct passes. Thirteen ignored cases remain outside this run, including tests needing stock or tone captures and profiles. No optional production feature matrix. |
| Network crate | Six tests passed. Normal and live-queue autonomous fixtures both confirmed 4,352 bytes from A through D and E to F with B offline. | Local daemons, no RF. |
| Receive tools | 51 passed on main using the local Linkwise binary. 59 passed in the overlapping PR 81 suite. The initial run without a binary skipped one test, then the complete suite passed. | Simulated backend. Synthetic corpus verified. PR 81 fault and occupancy reports matched byte for byte. |
| Original IC-7200 audio | Replayed the two [December 13 reports](../docs/testing/data/ic7200-receive-2026-12-13/physical/README.md) from the four private WAVs at the original evaluation times. Both files matched byte for byte. | One failed reopen, one independently labelled busy case, no verified clear case. All five decisions remain unknown. |
| Station-policy archive | Compressed hash, manifest and 5,821 data entries matched. The repository verifier reconciled 498 development and 3,954 held-out journal records, 24 and 192 scenario pairs respectively, with original source and executable digests. | The recorded run used 4abe0917. The executable was checked as data. The failed initial launch stays in the evidence. |
| Network archive | Compressed hash, manifest and 268 data entries matched. All ten trial payloads and receipts reconciled with destination and source states. Recomputed four-case mean absolute contact error of 3.402665 seconds. | Twelve attempts. Preserve the original and amended plan. No replay of the archived macOS binaries or claim of half-duplex RF timing. |
| Windows archive | The ARM64 and x64 VM tarballs match their SHA-256 sidecars. The unattended suite receipt reports failure. | Neither image was booted. No new Windows install result. |
| Other retained evidence | Four PRBS9 attachment records matched their sent and received hashes. 34 of the 45 historical soft-metric hashes matched content somewhere in the checkout, 18 at the original relative path. | Eleven entries lack matching bytes here. The hash list describes a historical working set. Keep the result as scoped research. |

The [inventory](../docs/roadmap/evidence-inventory.csv) covers 647 files in nine locations including this review’s three-row supplement. There are 256 testing data files, 145 DSP result files, 201 globe data files, 14 modem media files, 14 lab figure files, eight training inputs, four benchmark fixtures, three antenna survey files and two field CSVs. Some files are source snapshots, documentation, simulator inputs or representations of the same trial. Counting files cannot measure experimental coverage.

## Receiver evidence

Both private observation reports and both traces matched the [December 14 retest](../docs/testing/data/ic7200-receive-2026-12-14/retest.json). The earlier 17 WAVs from the dial sweep matched their private checksum list. The two 20 m tuner logs matched the [published digests](README.md#julian-field-evidence-14-december-2026). The operator confirmed the bench supply switch had been tested successfully. Independent powered inhibition, timed release and watchdog evidence remain open.

The 91 timestamps and ordering from the [original CSV](evidence/2026-12-14-vara-40m.csv) agree with the first 91 frame records in that private run using the same approximate retune correction. The matching station aliases and shortened grids below extend only this run. We checked all 94 distinct sample starts, frequency, level and bandwidth, the 17 beacon identities with their grid prefixes and the two repeated notice payloads. This review used the saved decoder output. It did not decode all audio a second time.

| Record | Approximate UTC | Station alias | Grid prefix | Area inferred from prior full locator | Miles from Julian |
| --- | --- | --- | --- | --- | ---: |
| 92 | 12:56:00 | S04 | EM78 | Louisville, Kentucky | 1,767 |
| 93 | 13:01:32 | S12 | DN13 | Boise, Idaho | 725 |
| 94 | 13:02:32 | S08 | DM79 | Simla, Colorado | 812 |

The [supplement](evidence/2026-12-14-vara-40m-supplement.csv) brings this run to 86 beacons, 17 beacon senders in 11 states and eight notices across two ordered pairs. The first 91 records remain the population for the earlier map. Neither repetition nor the message-waiting tag demonstrates delivery. Earlier separate scans, including a request and two retries, are excluded. A separate 20 m monitor had no logged frames at 14:10 UTC. That snapshot provides no band-closure or sensitivity estimate.

## Reproduction notes

Run from a full checkout with the locked Rust dependencies available and the repository’s documented build prerequisites. Paths below assume a standard local Cargo target. The archived profile and extracted policy directory refer to private, verified local copies. Keep raw inputs outside the checkout. The [roadmap checker](../docs/roadmap/README.md#reproduce-the-audit) verifies archives without extraction.

~~~sh
cargo test --locked --manifest-path rust/Cargo.toml --features station-evaluation --no-fail-fast
LINKWISE_BW500_PROFILE="$PROFILE" cargo test --locked --manifest-path rust/Cargo.toml \
  --features station-evaluation --no-fail-fast --test bw500_waveform --test olm_station \
  -- --ignored --test-threads=2
cargo test --locked --manifest-path rust/network/Cargo.toml
cargo build --locked --manifest-path rust/network/Cargo.toml
python3 rust/network/tests/autonomous.py rust/network/target/debug/linkwise-network
python3 rust/network/tests/autonomous.py rust/network/target/debug/linkwise-network --live-queue
LINKWISE_TEST_BINARY="$PWD/rust/target/debug/linkwise" python3 -m unittest discover \
  -s tools/ic7200-qualification -p 'test_*.py'
python3 tools/ic7200-qualification/make-fixtures.py --verify docs/testing/data/ic7200-receive-2026-12-13/fixtures
for split in development heldout; do
  python3 tools/verify-station-policy-evidence.py "$POLICY/measurements/$split-r2" \
    --source-root "$POLICY/source-snapshots/4abe0917c8de4657aa99a87afbfbedb20218713e" \
    --executable "$POLICY/artifacts/station-policy-bench-3caa622fb51668e56fdf82e8e592148aeefa4ed3f0725d8ed3f046a0d3c3ec6c"
done
~~~

The run used isolated target directories, two Rust test threads and disabled test debug symbols. For PR 81, repeat the receive suite in that checkout with an absolute path to the binary from main and use its [offline workflow](https://github.com/8r4n/linkwise/blob/68e7317418fe634b1673870f494136326a8bd925/.github/workflows/ic7200-receive.yml) to reproduce the two extra reports.

## Decisions still open

At intake 19 issues were open. Closed issues [47](https://github.com/8r4n/linkwise/issues/47), [54](https://github.com/8r4n/linkwise/issues/54), [62](https://github.com/8r4n/linkwise/issues/62), [67](https://github.com/8r4n/linkwise/issues/67), [76](https://github.com/8r4n/linkwise/issues/76) and [78](https://github.com/8r4n/linkwise/issues/78) supplied specific prerequisites. None alone qualifies the whole station.

Reviewed pending [80 at f04a8d8](https://github.com/8r4n/linkwise/pull/80), [81 at 68e7317](https://github.com/8r4n/linkwise/pull/81), [82 at b2a0844](https://github.com/8r4n/linkwise/pull/82) and [42 at 289c0d3](https://github.com/8r4n/linkwise/pull/42). Returned workflow runs succeeded on those heads. Only the website ran for 80 and 82, and 82 still conflicted with the newer lab record. PR 81 targeted 80. Do not infer reviewer approval from workflow conclusions.

The follow-up issues cover [autonomous mission acceptance](https://github.com/8r4n/linkwise/issues/84), [live notification decoding](https://github.com/8r4n/linkwise/issues/85) and [native release evidence](https://github.com/8r4n/linkwise/issues/86). The proposed baseline, work sequence and support matrix remain recommendations. No issue was closed and no operational or RF authority changed.
