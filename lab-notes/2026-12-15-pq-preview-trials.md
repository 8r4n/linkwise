# Ubuntu ARM64 release candidate trials

15 December 2026 UTC · [#136](https://github.com/8r4n/linkwise/issues/136) · [#137](https://github.com/8r4n/linkwise/issues/137) · [#149](https://github.com/8r4n/linkwise/issues/149)

## Result

Both calling roles completed ten consecutive clean BW500 calls on the
[Ubuntu ARM64 build](https://github.com/8r4n/linkwise/actions/runs/49532140956/artifacts/16876911425)
from [20f07c8](https://github.com/8r4n/linkwise/commit/20f07c890c9d53c8318067ec119d3b5b25351082).
Each trial verified three messages, the peer’s signed receipt through
the second caller message, exported proofs and both DATA streams.
All 60 modem acknowledgments arrived. There were no missing bytes
or replacement trials.

| Measured interval, seconds | Median | Maximum |
| --- | ---: | ---: |
| Mutual verification | 160.898 | 162.072 |
| Connection request to signed receipt | 289.645 | 290.918 |
| Receipt queue to confirmation | 29.538 | 29.763 |
| Connection request to completed proof and DATA audit | 289.783 | 291.048 |

The nearest-rank 95th percentile for receipt confirmation was 290.431 s.
Each call used 165 bursts and 287.545 s of generated waveform. The largest
per-process high-water marks were 13,324 KiB for a client and 15,244 KiB
for a modem. The largest recorded scheduling delay beyond the requested
pacing was 4.29 ms.

## Scope and reproduction

The series began at 11:53:18 UTC and the input recheck finished at
12:18:00 UTC. The [plan](evidence/2026-12-15-pq-preview/plan.json)
fixed the order before launch. See the
[protocol](evidence/2026-12-15-pq-preview/protocol.md),
[20 rows](evidence/2026-12-15-pq-preview/trials.csv) and
[aggregate results](evidence/2026-12-15-pq-preview/summary.json).
The pretrial plan SHA-256 was
`3d7b61295d71995a91b1b72145fbe6116809523e4e0528dae536790d4aa9a02f`.
The original trial CSV SHA-256 was
`3114b92d5ffa3ae387b7787d34b11a5c6528f15c490cd1c46e0c69d408c207e2`.

The [virtual bench](../tools/test-pq-bw.md) ran at 48 kHz with the level 4
grid, the negotiated tone profile, `--paced --width 500 --impairment clean
--trace-bursts`, and `--reverse` on even calls. Fresh temporary credentials
were used for every call. The ARM64 host ran up to four pairs at once
and also carried unrelated work. The 780-second outer cutoff left the
existing application deadlines unchanged.

The installer was extracted on the Xavier and the Ubuntu 24.04 loader
and libraries were selected privately for each child. No station service,
host library, radio or operational identity changed. The plan records
launcher hashes and the protocol lists the package and executable hashes.
The candidate predates the final tag. Use these measurements for the
tested files only. The [prior two missed acknowledgments](2026-12-15-pq-cohort.md)
remain unexplained. This is a shared-host test and cannot estimate field
reliability or certify an implementation.

## Other controls on this package

A separate [OpenSSL 3.5.10 peer](../tools/test-pq-provider.md)
accepted both role assignments. Six wrong binding, role and receipt
cases failed as expected. The [negative trial](../tools/test-pq-refusal.md)
rejected seven bad starts with the draft retained and zero responder
DATA, accepted a deliberately fragmented record, and rejected altered,
incomplete and replayed records. The [missing-provider test](../tools/test-pq-no-provider.md)
also refused mixed sessions in both roles. Signing-card round trips
passed at both print sizes. The separate protected mail test needs a
configured CMS provider.

The corrected dependency revision compiled on Linux ARM64 in locked
offline mode. Running `cargo test --locked --offline --manifest-path
rust/Cargo.toml --features audio-device,experimental-pq-chat --bin
linkwise --bin linkwise-modemd` passed 64 CLI and 18 modem tests with no
failures or ignored tests. The [hosted Linux security run](https://github.com/8r4n/linkwise/actions/runs/49532140941/job/152498934689)
also passed those 64 CLI tests and the signing-card round trips. The
[updated audit](https://github.com/8r4n/linkwise/actions/runs/49532140956/job/152498934469)
checked 296 dependencies against 1,650 advisories. One warning remained
for the unmaintained chrono dependency, tracked in [#161](https://github.com/8r4n/linkwise/issues/161).
