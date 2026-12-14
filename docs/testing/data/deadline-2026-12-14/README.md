# Deadline policy evidence, 14 December 2026

The [study](../../deadline-study.md) explains the policy, uncertainty and
the adverse cases. The [pre-result freeze](https://github.com/8r4n/linkwise/commit/14bdae1c3c8ddbb0a83c21bc2f2f160bf2ceb377)
pins the [plan](../../../../rust/tests/fixtures/station-deadline-v1.json).
The [build and execution record](build-and-runs.json) identifies the
executable, lockfile, compiler, platform and two launches. There was one
launch per split. No case was excluded.

| Split | Matched scenarios | Policy runs | Raw journal records | Receipts |
| --- | ---: | ---: | ---: | --- |
| [Development](development/summary.json) | 4 | 12 | 126 | [Verification](development/verification.json) |
| [Held out](heldout/summary.json) | 128 | 384 | 3,678 | [Verification](heldout/verification.json) |

Each directory contains the exact run manifest, compiled source digests,
per-channel synthetic outcomes in `worlds.jsonl` and complete policy traces
in `cases.jsonl` or `cases.jsonl.gz`. Only the evaluator saw the world rows.
The recorded case digest covers the uncompressed JSON Lines bytes.

From the repository root, use the Python standard library verifier to
check either split. The compact check validates traces, counts, policies,
queue estimates, world generation and confidence limits. It reports zero
raw journal records because the larger archive is retained separately.

```sh
python3 tools/verify-station-policy-evidence.py docs/testing/data/deadline-2026-12-14/heldout
python3 tools/test-deadline-evidence.py
```

The original receipts also reconcile raw journal records, source files and
the executable. The [private archive receipt](archive.json) identifies the
Xavier copy by path, size and SHA-256. Each archived file was read back
and verified against the enclosed digest list. With access to that archive,
verify its hash and extract it into a fresh directory. From the repository
root, set `archive` to that directory and run

```sh
python3 tools/verify-station-policy-evidence.py "$archive/heldout" \
  --source-root "$archive/source" --executable "$archive/station-policy-bench"
```

The executable is read only for hashing. The checker validates consistency
within this evidence set. It provides no signature verification, forecast
calibration, RF evidence or proof of end-to-end delivery.
