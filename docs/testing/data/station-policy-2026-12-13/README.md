# Retained station policy evidence, 13 December 2026

The [report](../../station-policy-evaluation.md) describes the method, exact
denominators, negative policy result, uncertainty and reproduction commands.
These inputs and outcomes are synthetic. They contain no mail payloads or
credentials. CMS acceptance and recipient delivery remain unknown.

- [Qualified build](qualified-build.json) pins revision
  `4abe0917c8de4657aa99a87afbfbedb20218713e`, source and lockfile hashes,
  compiler, platform and executable SHA-256.
- [Initial build](initial-build.json) records the earlier candidate whose
  release-mode development launch completed zero cases before a timer error.
- [Execution index](execution-index.json) preserves all three formal launches,
  including that failure. Each run's own revision and binary fields identify
  its candidate. The original index's top-level fields describe the initial
  candidate.
- [Development summary](development/summary.json) covers 24 pairs and 48 runs.
- [Held-out summary](heldout/summary.json) covers 192 pairs and 384 runs.
- Each split retains its exact run manifest, compiled source hashes, full
  evaluator worlds and canonical policy traces in `cases.jsonl`.
- [Development verification](development/verification.json) and
  [held-out verification](heldout/verification.json) reconcile full raw journals,
  inputs, traces, source and executable hashes, and the paired bootstrap.
- [Verifier tamper checks](verifier-tamper-checks.json) preserve rejection of
  changed counts, duplicate cases and altered confidence limits.
- [Local regression checks](local-validation.json) record test commands,
  counts and the explicit existing Clippy allowances.
- [Full archive receipt](archive.json) identifies the verified Xavier copy of
  raw journals, both executables, source snapshots and diagnostic evidence.

Check the compact evidence with Python 3.9 or later from the repository root:

```sh
python3 tools/verify-station-policy-evidence.py \
  docs/testing/data/station-policy-2026-12-13/heldout
```

That command validates coverage, traces, outcome counts and the independently
recomputed interval. It reports raw-journal verification as false because
`raw/` is deliberately retained in the full archive. The checked-in original
verification receipts document the full checks performed before curation.

To verify raw input/journal hashes again, retrieve and unpack the full archive
using the path and SHA-256 in its receipt, then point the same utility at the
archived held-out directory. `--source-root` and `--executable` additionally
check exact source and executable bytes when the named revision is available.
Hashes check consistency within the station-owner trust boundary. They are
not signatures or proof of source-to-binary correspondence.
