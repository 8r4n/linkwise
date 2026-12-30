# What can another researcher verify?

The [dated experiment record](../../lab-notes/2026-12-27-bw500.md)
distinguishes three visits on 27 December 2026. Each used a different
Level 1 frame. The earlier UCSD visits and the Level 2 digital bench are
separate datasets. All times below are UTC.

## Claim index

Run the targets below with `make -C tools/kiwi-pair` from the project root.
The [build guide](README.md) specifies the environment. `report` reruns
`verify`, renders the study with [paper.py](paper.py) and saves the inputs'
SHA-256 digests and numerical series in `build/report/figure-data.json`.
The section names in that file identify the plotted series. Compare rounded
labels only after checking the underlying values.

| Figure or claim | Public input and calculation | Expected check and scope |
|---|---|---|
| UCSD on 24 December | [Visits](../../docs/testing/data/ucsd-20261224-visits.csv), [groups](../../docs/testing/data/ucsd-40m-groups.csv), [plot checker](../ucsd_plots.py) via `verify` | Two exact live decodes at 18:25 and 19:46 in six comparison visits. Check the full and summary plot sources. Audio re-decoding is restricted. |
| Equal paths | `bench` → [bench.py](bench.py), seed 6122701 | 99/100 combined at −15 dB, 95% threshold gain +3.0 dB. Generated Level 2 data. |
| Independent clocks | `bench` → [clockbench.py](clockbench.py), 6122720 | Separate pilot fits −1.5 dB, synthetic WWVB +2.5 dB. Timing and channel are modeled. |
| Joint search | `bench` → [jointbench.py](jointbench.py) and [jointcaf.py](jointcaf.py), 6122722 | Fresh events, +2.5 dB for HF alone and for synthetic assistance. At −15.5 dB the counts were 88 and 92. Preserve the lone wrong perfect-clock output at −16.5 dB. |
| Terrain and geography | [California JPEG](../../lab-notes/figures/bw500-california.jpg), `report`, [credits](DATA.md) | Re-embed the same terrain raster. Public landmarks and receiver locations illustrate separation. The package does not reconstruct the terrain tiles or radio path. |
| 18:21 pair and imbalance | [Field powers](../../lab-notes/evidence/2026-12-27-bw500/field.csv), `verify` and `report` | +0.343 dB over KPH with the two earlier controls, +0.325 dB using later controls. Both singles decoded. Both references failed WWVB stability. |
| 21:56 eastern survey | [Observation log](../../lab-notes/2026-12-27-bw500.md) | Preserve the capture fault, zero exact I/Q decodes and separate UCSD audio success. No gain estimate. Narrative only. |
| 22:35 pulse and controls | Same field powers, `verify` and `report`, raw, blank and common support | Pooled −0.204 dB untreated, +1.222 dB blanked, +1.223 dB with shared exclusion, +1.229 dB untreated after the frame. The original stability screen failed. The pulse occurred in the background. |
| In-frame fidelity | Same table, RMS error column, `report` | Pilot-stability weighting improved SNDR by 0.89 dB over the best fixed individual. Different weights and metric from the SNR result. |

The [97 reference rows](../../lab-notes/evidence/2026-12-27-bw500/bench.csv)
use the 300–3,300 Hz reference band. Every simulated threshold requires
at least 95 exact bodies in 100 at that level and all stronger settings.
Subtract the combined threshold from the better individual threshold.
Compare exact counts and error totals before any rounding. The [sweep
driver](run_sweeps.py) regenerates signals and scores before opening the
reference counts. The [arithmetic checker](../../lab-notes/evidence/2026-12-27-bw500/verify.py)
only reads published summaries.

The 216 field rows reuse two successful frames and six evaluation
windows per treatment and method. In 500 Hz, pool net powers and noise
powers separately, then take 10 log₁₀ of their ratio. Subtract the best
single-site SNR for that control set. The 22:35 net powers were reconstructed
from saved SNR and background values. A public match tests arithmetic.
It cannot establish acquisition quality, alignment or original weighting.

## Replay and validation boundary

The [field adapter](field/README.md) accepts unaligned I/Q and a separate
reference. Use `smoke` to recreate the synthetic case. Use `field` with
a separately permitted manifest to rerun the pilot search, ambiguity
checks, calibration, blanking, weights, decoding and scoring. Neither
expected bytes nor published scores select a fit. For an authorized
comparison require exact decisions and deviations at most 0.01 dB from
unrounded scores. Retain the original exclusion even if an exploratory
analysis succeeds.

During release preparation the project team regenerated both sets of
unaligned windows from restricted native captures. The pair matched 32
archived comparisons within 0.000000005 dB. The triple reproduced
702 SNR estimates exactly, including alternate controls on the same
burst. These are internal checks. Independent field verification remains
open under the [data decisions](DATA.md).

## Source provenance

- Public records and modem modules come from
  [the merged evidence tree](https://github.com/8r4n/linkwise/tree/2c0679478220900ffcfe4f774e7ff9826402ce0b).
  Its three Rust modem files match base `00a7c4b81ed5d116e2b7b316159c80d5b8d047d1`.
- Original source identifiers in the research archives were
  `6b2517a71870f3a57f49c150270aeaeee03f4afd` (prototype),
  `b65544122683a06e16158b14a4a0b74d75ac24fd` (clocks) and
  `ee263ae1b5fb9a00db3e649d7b4d9e7aac8f6e70` (field).
  These identify provenance in local archives. All required sources
  are packaged. No private Git history is needed.
- The clock study retains the prototype. This edition uses the field
  adapter versions of `bridge.rs`, `pair.py`, `clockrx.py` and `jointcaf.py`
  for both levels. It adds a portable field reader and scorer, scripted
  comparisons, generated examples and the illustrated study. For the
  exact distributed revision use tag `research-bw500-1.0` and verify
  `SHA256SUMS` inside the research archive.
