# Offline telemetry retention audit · 14 December 2026

## Observed

At `0c64769`, a missing journal prevented the verifier from reporting
overdue cached rows. A separate synthetic interruption test inserted
a recipient field into a pending row and updated the filename digest.
The baseline refresh removed that file and replaced the published
snapshot. Its top-level schema and digest checks missed the extra field.

The revised refresh rejected the same fixture and preserved both files.
The [read-only audit](../tools/station-evidence/README.md#read-only-retention-audit)
counted one expired row out of two at the exact ten-second boundary.
With the original journal, replay matched and the expiry still caused
a nonzero exit. With the journal unavailable, the counts stayed the
same and replay reported `unavailable_or_invalid`. The snapshot retained
its original bytes. No record, digest or source path appeared in the
audit output.

## Reproduction and limits

All 20 tests passed with Python 3.8.10 on Linux ARM64 using temporary
synthetic journals. Run from the repository root with the standard library.

~~~sh
python3 -B -m unittest discover -s tools/station-evidence -v
~~~

[Issue 56](https://github.com/8r4n/linkwise/issues/56) stays open.
The audit uses a supplied clock and trusted offline inputs. It performs
no scheduled cleanup, source disposal or primary journal compaction.
Provider terms, approved lifetimes, access and backup controls still
need owner review. No live station data was used.
