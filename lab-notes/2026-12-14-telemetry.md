# 14 December 2026 · Derived telemetry trial

The [offline projector](../tools/station-evidence/README.md) reads one immutable station journal at a time. The first trial used copies from the [December 13 archive](../docs/testing/data/station-policy-2026-12-13/archive.json), after validating the archive digest. Both splits used 14 December 00:00 UTC, a 172,800-second window and a 100-row cap per journal. No live services or private mail were involved.

| Synthetic split | Journals | Final attempts | Client yes | Client unknown | CMS unknown |
| --- | ---: | ---: | ---: | ---: | ---: |
| Development | 48 | 64 | 38 | 4 | 64 |
| Held out | 384 | 507 | 298 | 45 | 507 |

Neither split had unresolved starts, expired rows or count exclusions. The 298 held-out transfers equal 149 for each policy, including late outcomes. They are local simulated transfers. All CMS outcomes remained unknown.

Eight synthetic tests covered redaction and separate outcome groups, age and count expiry, duplicate or missing records, invalid fields and future timestamps, replay with altered or missing input, replacement failure, clock rollback, and destination safety. The injected failure left the prior cache readable and the original journal unchanged.

Issue [56](https://github.com/8r4n/linkwise/issues/56) remains open. This work bounds a derived cache at refresh time. Primary-journal compaction, scheduled enforcement, provider terms, access policy, backups and authorized disposal remain unverified.
