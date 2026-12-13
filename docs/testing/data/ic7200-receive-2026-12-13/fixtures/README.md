# Retained SYNTHETIC occupancy fixtures

These are generated stimuli and metadata faults, not radio recordings or
physical/RF qualification. Evaluation is frozen at **2026-12-13T23:00:00Z**.
The fixed profile uses -100/-50/-30 dBFS floor/clear/busy thresholds and an
explicitly SYNTHETIC-only clear-support basis. Labels come from the recipes,
not measured energy or evaluator output. The 1 kHz uncertain and weak tones
are labeled busy because their known stimuli contain activity.

From the repository root, reproduce into a new directory:

```sh
python3 tools/ic7200-qualification/make-fixtures.py --output-dir /tmp/ic7200-fixtures-new
python3 tools/ic7200-qualification/make-fixtures.py --verify docs/testing/data/ic7200-receive-2026-12-13/fixtures
```

The generator refuses overwrite and uses only Python 3.8 standard-library
integer arithmetic for stimuli. `--verify` freshly evaluates retained bytes,
compares the report and explicitly checks expected states, unknown/clear
invariants, denominators, the independent confusion matrix and all retained
file checksums. Exact source,
profile, manifest and WAV hashes are retained. Changing the evaluator or
generator requires a new reviewed corpus/report, not silently updating hashes.
Reported RMS is normalized to nine decimal places; classification still uses
the full-precision measurement before reporting.

## Observed results

25 attempts: **1 busy, 3 clear, 21 unknown**. There are **20 rejected captures**
and no rejected labels. Physical capture count is **zero**. All unknowns have
`channel_clear=false`. The weak-tone case deliberately produces **one false
clear**; a simple energy threshold misses known low-energy activity. This is
a retained limitation, not a pass for a physical clear detector. Physical
profiles must keep clear support disabled until independently qualified.
Every report retains `transmit_authorized=false` and no production integration.

Confusion matrix (rows = independent truth; columns = prediction):

| Truth | Busy | Clear | Unknown |
| --- | ---: | ---: | ---: |
| Busy | 1 | 1 | 2 |
| Clear | 0 | 2 | 0 |
| Unknown | 0 | 0 | 19 |

## Cases

| Case | Known-stimulus truth | Prediction | Channel clear |
| --- | --- | --- | --- |
| strong-tone | busy | busy | false |
| noise-only | clear | clear | true |
| weak-tone-false-clear | busy | clear | true |
| uncertain-tone | busy | unknown | false |
| freshness-boundary | clear | clear | true |
| stale-by-one-ms | unknown | unknown | false |
| future-observation | unknown | unknown | false |
| disconnected | unknown | unknown | false |
| unsupported-context | unknown | unknown | false |
| stale-context | unknown | unknown | false |
| missing-context | unknown | unknown | false |
| gain-unverified | unknown | unknown | false |
| path-unverified | unknown | unknown | false |
| squelch-closed | unknown | unknown | false |
| input-muted | unknown | unknown | false |
| input-gap | unknown | unknown | false |
| wrong-route | unknown | unknown | false |
| wrong-frequency | unknown | unknown | false |
| duration-gap | unknown | unknown | false |
| clipped-input | busy | unknown | false |
| silent-input | unknown | unknown | false |
| empty-input | unknown | unknown | false |
| missing-input | unknown | unknown | false |
| wrong-hash | unknown | unknown | false |
| truncated-input | unknown | unknown | false |
