# Offline station telemetry

Use this tool for a bounded view of one stopped, single-profile station journal, or an immutable copy. It uses Python 3.8+ and its standard library. Refreshing a private cache requires POSIX file permissions and a local filesystem supporting atomic replacement and directory sync. The program never opens a radio, runs a provider, changes a station journal or sends data.

## Usage

Set JOURNAL to a trusted snapshot directory containing contiguous 20-digit JSON records beginning at one. Choose a dedicated private CACHE directory outside the journal. Use an authorized retention window and a UTC snapshot time no earlier than the final record. The values here illustrate a one-day view of a synthetic journal.

~~~sh
python3 tools/station-evidence/telemetry.py "$JOURNAL" \
  --as-of 2026-12-14T00:00:00Z --keep-seconds 86400 --max-rows 500
python3 tools/station-evidence/telemetry.py "$JOURNAL" \
  --as-of 2026-12-14T00:00:00Z --keep-seconds 86400 --max-rows 500 --cache "$CACHE"
python3 tools/station-evidence/telemetry.py "$JOURNAL" \
  --as-of 2026-12-14T00:00:00Z --keep-seconds 86400 --max-rows 500 --verify "$CACHE"
python3 -B -m unittest discover -s tools/station-evidence -v
~~~

The default prints only aggregated JSON. Each stage counts yes, no and unknown separately, with different groups for simulated and non-simulated attempts. The tool reports expired records, count-based exclusions and starts without a terminal record. It never treats an active attempt as delivered. A non-simulated flag is a source assertion, not independent RF proof.

With --cache a successful run replaces one file named linkwise-telemetry-v1.json in an owner-only directory. The projection keeps terminal outcome, end time, simulation flag, five optional stage booleans and a digest of the terminal record for local reconciliation. Treat digests and timings as linkable metadata. No recipient, call sign, attempt ID, payload, profile, channel, path, diagnostic or credential is copied. The file is mode 0600. Use a separate single-writer directory per station and profile.

With --verify the same source, time and policy must regenerate the stored view. Missing inputs, contradictory or malformed records, digest drift, future records and publication failures return nonzero. An unavailable source cannot establish historical delivery. After any error treat the cache as stale. A failure during directory sync can leave the newly renamed file present. Replay verifies the projection, not every unretained input.

## Policy boundaries

| Source | Projection policy and outstanding decision |
| --- | --- |
| Terminal station attempts | Include end times in the interval (as-of minus keep-seconds, as-of], then retain the newest max-rows. Journal sequence breaks ties. UTC comparisons have microsecond resolution. Choose 1–31,622,400 seconds and 1–25,000 rows. |
| Active attempts and safety incidents | Keep authoritative state in the original journal. This projection cannot clear an incident, reconcile a recipient, release a device or resume a session. |
| Gateway and propagation inputs | Exclude the source data. The operator must confirm each provider’s terms and permitted references before enabling collection or archival. |
| Audio, mail, identity and audit records | Exclude from the telemetry view. Access, retention windows, incident holds and disposal for each primary store require separate approval. |

Expiry occurs on a successful refresh. There is no resident timer, deletion of source data, secure erasure or backup management. Use a fresh destination for another policy or earlier historical replay. The caller must schedule refreshes and enforce cache and backup lifetime. Keep original evidence in a separate authorized store. Direct deletion of the earliest journal files breaks contiguous restart checks. The station still needs a crash-safe checkpoint and recovery design before any journal disposal.

Inputs are limited to 100,000 records, 16 MiB per record and a 16 MiB output file. The input must be offline, trusted and stable. The tool does not acquire a running station lock or defend against concurrent filesystem replacement. Test only with synthetic inputs or private copies authorized for the purpose. Do not commit generated caches.

See [the trial results](../../lab-notes/2026-12-14-telemetry.md) and [issue 56](https://github.com/8r4n/linkwise/issues/56).
