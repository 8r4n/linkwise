# 14 December 2026 · Native platform inventory

## Verified offline

Compared the six Rust targets with the package jobs, operating guides,
[Rocky record](../docs/architecture/station-integration-status.md),
[Mac build manifest](../docs/testing/data/network-calibration-2026-12-13/build-manifest.json)
and [November and December bench entries](lab-notes.tex).
The [inventory](../packaging/platform-evidence.md) records four historical
digests and two explicit gaps. No installer bytes were rehashed. Rocky's
unsigned RPM digest cannot identify the signed copy used in the guest.

The first checker run failed on the Rocky record because of an incorrectly
escaped pattern. After correction, Python 3.8.10 passed both commands.

```sh
python3 tools/check-platform-evidence.py
python3 tools/test-platform-evidence.py
```

All six rows were unqualified. Four regression tests passed, including
removal and duplication of each row, incorrect evidence and guide links,
altered digests, a missing gap, an incorrect backend and an attempted
promotion. No package, native audio, radio or live client test was run.

## Remaining evidence

Keep [#86](https://github.com/8r4n/linkwise/issues/86) open. No common
candidate ties signed release artifacts, CI results, selected-device
lifecycle tests, reference peers and rollback together. The inventory lists
the records required before a support claim. WSL remains separate under #57.
