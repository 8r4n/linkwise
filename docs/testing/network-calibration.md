# Paced BW500 network calibration

This experiment measures the Linkwise network transfer protocol through two
production BW500 waveform engines on an isolated virtual audio cable. The
2026-12-13 trial matrix covers both modem caller roles, two training payload
sizes, two held-out sizes and recovery after loss of a durable-hop acknowledgment.
The network roadmap calls for this calibration before assigning measured contact
costs to its simulations. [Issue #62](https://github.com/8r4n/linkwise/issues/62)

The modem was built from `fac8c755e7b153ecaa67e255d7e05b44555b7bb3`. The network
binary adds support for zero usable payload capacity in a contact. Build and
input hashes are recorded with the results. Both binaries use locked dependencies
and the release profile. The host was an Apple M4 Mac with 10 cores, 16 GiB RAM,
macOS 27.2.1 and Rust 1.100.1.

The publication includes a separate station-journal lock repair discovered by CI.
Its inherited-descriptor regression and repeated station tests validate that
repair. It was made after the timed runs. The archived measurement binaries
retain their recorded hashes. [Journal issue #67](https://github.com/8r4n/linkwise/issues/67)

Each relay direction reads a complete length-prefixed PCM record and holds it
until at least its sample count divided by 48,000 has elapsed on a monotonic
clock. The log records the scheduled and actual delivery times. Trials run
serially. Both virtual directions can have output in flight, and the analysis
reports their overlap. Shared-medium interference is outside this cable model.

| Observation | Measurement boundary |
| --- | --- |
| Setup | CONNECT request through the later of the two CONNECTED notifications |
| Forward transfer | LWN1 send/receive startup through sender observation of the durable-hop acknowledgment |
| Destination acceptance | Receiver process completion, an upper bound on its earlier durable commit |
| Return receipt | A second LWN1 transfer carrying the destination's BP receipt back to the original source |
| Source confirmation | Receipt receiver completion plus readback of the original object's confirmed flag |
| Teardown | DISCONNECT request through both DISCONNECTED notifications |
| Total contact | Initial CONNECT request through final two-ended disconnect |
| Other overhead | Observed contact time outside the four named protocol stages |

Each trial verifies the destination payload bytes and hash. The returned receipt
is checked against its exported CBOR digest, and the source's original row must
record confirmation. A successful forward hop and a returned destination receipt
have separate observations.

The recovery cases suppress exactly the final 68-byte LWN1 SYNC and wire-digest
proof after the receiver commits. The harness retains the failed sender attempt,
checks the destination payload and the source's queued state, replaces the modem
attachment and retries the same bundle. It then carries the separately generated
destination receipt back. This fault is injected at the local convergence
adapter.

The original plan fixes training sizes 32 and 128 bytes, held-out sizes 64 and
256 bytes, both roles, and one held-out lost-SYNC case per role. The comparison
uses the existing six-node scenario, its 256-byte offer, all four policies, seed
17 and contact windows of 60 and 120 seconds. An amendment during calibration
clarifies two cost boundaries. Both are published. The original plan and its
hash remain in the run index. [Experiment plans](data/network-calibration-2026-12-13/plan.json)

The analysis fits a separate affine forward-transfer model per role from
successful training trials only. Other stage costs use their training means.
It publishes component and total errors on each clean held-out trial. Recovery
results retain the interruption and reconnect costs separately. Two training
sizes per role provide point estimates with visible holdout errors.

The policy adapter evaluates both a complete direct exchange including its
returned BP receipt and a forward relay hop including LWN1 acceptance. The hop
budget omits the end-to-end BP receipt and retains all observed other overhead.
It evaluates each boundary at both original window sizes, uses the slower role
and caps evaluated payload capacity at 256 bytes. The synthetic simulator still
accounts for its existing 112-byte envelope and control allowance. Multi-hop
source-confirmation timing, radio retuning, physical audio presentation, PTT release, energy,
propagation and real interference require other measurements.

All ten declared trials passed exact payload and returned-receipt checks. The logs
record 12 contact attempts, 12 payload attempts and 10 returned-receipt transfers.
The two intentionally interrupted sender attempts are retained in those counts.

| Split | Sender role | Payload bytes | Fault | Full contact seconds |
| --- | --- | --- | --- | --- |
| train | caller | 128 | clean | 130.662 |
| train | caller | 32 | clean | 114.455 |
| train | responder | 128 | clean | 131.026 |
| train | responder | 32 | clean | 114.903 |
| heldout | caller | 256 | clean | 145.444 |
| heldout | caller | 64 | clean | 119.847 |
| heldout | responder | 256 | clean | 145.711 |
| heldout | responder | 64 | clean | 120.254 |
| heldout | caller | 64 | lost_sync | 142.429 |
| heldout | responder | 64 | lost_sync | 142.475 |

The frozen model's held-out mean absolute error was 3.403 seconds
for a complete exchange and 3.408 seconds for a forwarding hop.
The 64-byte cases interpolate between training sizes. The 256-byte cases test a
prespecified extrapolation beyond the largest training size of 128 bytes.
All numerical coefficients and training-input hashes match the frozen model.

Maximum observed pacing lateness was 11.459 ms. There were
60 pairs of overlapping virtual output records, totaling
35.880 seconds of summed directional overlap.
These observations describe an ideal two-direction software cable.

The existing six-node scenario offers one 256-byte object. Its baseline
delivers that object with either route-adaptive policy and expires it with
either fixed-route policy. The capacities below are useful application bytes
predicted by the point model for the slower measured role.

| Reserved contact | Window seconds | Predicted payload capacity | Destination outcome across four policies |
| --- | --- | --- | --- |
| roundtrip | 60 | 0 bytes | All four expire the 1 offered/admitted object |
| roundtrip | 120 | 62 bytes | All four expire the 1 offered/admitted object |
| relay_hop | 60 | 39 bytes | All four expire the 1 offered/admitted object |
| relay_hop | 120 | 256 bytes | Route-adaptive 1/1 delivered; fixed-route 0/1 delivered |

Only the 120-second forwarding-hop case retains the baseline route-adaptation
advantage. The other budgets cannot carry the offered object and cannot
distinguish the policies. Contact adaptation ties in every case because this
fixture has only primary contacts and no stochastic outages. These deterministic
one-object results provide a capacity-sensitivity check.

Capacities use fitted point estimates without a prediction-error safety margin.
The timing errors and scope remain part of the result. An operational capacity
claim needs an appropriate error allowance and independently qualified hardware.

[Trial index](data/network-calibration-2026-12-13/index.json),
[frozen-model verification](data/network-calibration-2026-12-13/analysis/frozen-model-verification.json),
and [analysis summary](data/network-calibration-2026-12-13/analysis/summary.json)
link the retained outcomes, input hashes, errors and simulator results.

Reproduce from the repository root with Python 3.9 or later and a stable Rust
toolchain.

```sh
cargo build --release --locked --manifest-path rust/Cargo.toml --bin linkwise-modemd
cargo build --release --locked --manifest-path rust/network/Cargo.toml
profile=$(python3 tools/fetch-modem-profile.py)
python3 tools/run-network-calibration.py \
  rust/network/target/release/linkwise-network \
  rust/target/release/linkwise-modemd "$profile" \
  --output /path/to/new-trials
python3 tools/analyze-network-calibration.py \
  /path/to/new-trials rust/network/target/release/linkwise-network \
  --output /path/to/new-analysis
```

The runner preserves each attempt, process exit status, PCM records, events,
payloads, receipt state and failed outcomes. The output directories must be new.
Use a host with room for the retained PCM and database files. The ten trials
take real waveform time, including reconnects.

```sh
python3 -m unittest discover -s rust/network/tests -p test_paced_modem.py
python3 tools/test-network-calibration-analysis.py
cargo test --locked --manifest-path rust/network/Cargo.toml
cargo clippy --locked --manifest-path rust/network/Cargo.toml --all-targets -- -D warnings
```


The full raw archive is retained on Xavier's SSD through the pinned USB SSH
connection. Its transfer digest and every one of the 268 data-file digests were
verified on that device. The archive includes the timed executables, waveform
profile, PCM, station databases, analysis, and separately labeled pilot evidence.
The compact files in this repository retain the measured results and traces.
[Archive receipt](data/network-calibration-2026-12-13/archive.json) and
[raw file manifest](data/network-calibration-2026-12-13/raw-manifest.json)
identify the retained bytes.

On the configured Mac, retrieve the archive with the existing pinned SSH alias.
The archived executables target the measured macOS ARM64 host.

```sh
scp -F ~/.ssh/jetson-rocky9-linkwise.conf \
  xavier-linkwise-usb:/home/agent/Linkwise-Qualification/network-calibration-2026-12-13/raw-797e68c5d6729673757282f94437cf81f3d63a6119824fef0b4c671d4be9e29c.tar.gz \
  ./network-calibration.tar.gz
shasum -a 256 network-calibration.tar.gz
tar -xzf network-calibration.tar.gz
python3 tools/analyze-network-calibration.py \
  measurements measurements/artifacts/linkwise-network \
  --output /path/to/new-reanalysis
```

The expected archive SHA-256 is
`797e68c5d6729673757282f94437cf81f3d63a6119824fef0b4c671d4be9e29c`.
