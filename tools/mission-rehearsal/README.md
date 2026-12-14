# Offline station mission rehearsal

This Linux command drives the real Linkwise MCP stdio server against fresh synthetic station fixtures. It uses a scripted simulated radio at zero power. It requires no network, hardware, audio, provider, modem or live service. It never issues radio writes or PTT commands. The server receives an explicit environment containing the simulated backend, disabled direct writes, a generated station profile and private working paths. Use only a trusted executable. The harness does not sandbox arbitrary programs.

## Run from the repository root

Use Linux with Python 3.8 or later, its standard library, a local filesystem supporting advisory locks, file and directory fsync and atomic rename, and permission to set a file-size limit on a child process. The disk test requires Linux prlimit and the normal CPython setting that ignores SIGXFSZ. The example uses a default-feature Linkwise build. The same driver can inspect a station-evaluation build and rejects exposed evaluator tools. To build one offline, install the repository Rust toolchain, a native linker and the locked crate dependencies beforehand.

~~~sh
cargo build --locked --offline --manifest-path rust/Cargo.toml --bin linkwise
binary="${CARGO_TARGET_DIR:-rust/target}/debug/linkwise"
run_root=$(mktemp -d)
python3 -B tools/mission-rehearsal/rehearse.py "$binary" "$run_root/evidence"
REHEARSAL_BINARY="$binary" python3 -B -m unittest discover -s tools/mission-rehearsal -v
~~~

The second argument must be a new directory inside a trusted existing parent. Each invocation creates a private evidence tree. It refuses to reuse existing output. The tests use temporary storage and skip the two stdio tests when REHEARSAL_BINARY is absent. The Linux CI job builds the binary and runs all cases.

## What the rehearsal checks

Each case starts a fresh server and profile, negotiates MCP 2025-06-18 and reads tools/list. Every request checks its argument names and string types against the advertised input schema. This is a check of the used subset of each schema. Each case has at most two admissions. Replaying a consumed grant must return the same attempt. Restart creates a second client that allows only status, session, history, metrics, ranking replay and radio state reads.

| Fixture | Required observations |
| --- | --- |
| Stale source and out-of-profile dial | Wait and no-route respectively. Preparation denied and no start. |
| First choice, alternate succeeds, both fail | Select the newest eligible channel. Retry once on a different eligible channel after failure. When both fail, observe cooldown wait. |
| Timeout | Reach the one-second session limit with transfer unknown. |
| Abort and stop | Repeated abort returns the same result. Closing stdin during an active session triggers orderly shutdown. |
| Process loss | Kill the child after durable start. Recover an interrupted attempt with release unknown. |
| File-size pressure | Set only the child writer's file-size soft limit to zero after start. Aborting fails to journal the terminal result. Inhibit further admission and recover the start as interrupted. |
| Release fault | A scripted local transfer succeeds while release fails. The running server must inhibit and deny new preparation. |

Other session limits are 30 seconds. The driver allows 10 seconds per RPC and for normal child exit. A failed assertion exits nonzero. Preserve partial evidence for diagnosis and use a new destination for another run. The disk test forces a regular-file write failure without filling the host volume. It does not exercise volume exhaustion, filesystem corruption or power loss.

## Evidence and interpretation

The initial plan.json records the executable and driver hashes, expected outcomes and a blocked promotion decision. Per-case directories retain synthetic inputs, discovered schemas and the unmodified station journals. The mission.jsonl and recovery.jsonl files record tool names, arguments, observed statuses and selected result fields. These traces contain synthetic handles. Keep them private and follow local retention policy. The command has no background collection or automatic deletion. The final report.json includes each terminal attempt and comparisons against the restarted history, metrics and recomputed rankings. It requires exact preparation, grant, admission and terminal order. A successful run reports 11 cases, 11 unique attempts, 14 matched rankings, two unknown releases, one failed release and 11 unknown recipient outcomes. All CMS observations must be unknown. Timings, identifiers and hashes can differ between runs.

The comparison uses only the three scripted two-route cases. After reconciliation it scores the observed two-attempt policy against choosing only the newest or only the oldest report. An evaluator with the hidden outcomes can pick either successful route directly. This gives a ceiling for local transfer in these deterministic fixtures. The evaluator never sends hidden outcomes through MCP. Neither the denominator nor the workload supports a reliability estimate.

## Receive-only receipts

Promotion stays blocked even when every test passes. Each profile has a separate private `receive-only.json` receipt. Before the first preparation, authorization or start request, the driver exclusively creates a pending receipt and syncs both the file and its parent directory. A sync failure prevents dispatch. Only the original client can continue its scripted admissions while the pending bytes still match. A fresh client refuses admission on receipt presence alone, even for an empty or malformed file.

After the first server stops, the driver checks the journal for a confirmed release for every admitted attempt. Before any restart, it atomically replaces the pending marker with a synced list of unresolved attempts if release is missing or negative. A failed replacement leaves the pending marker in place. A separate read-only allowlist protects the recovery client. Each affected fixture probes the start denial locally using the original grant. The expected report has three receipt denials after process loss, file-size pressure and release failure.

The driver removes only its own pending marker after successful restart reconciliation and confirmation of every release, or proof that no attempt occurred. A lost start reply, failed assertion, unexpected shutdown or failed audit leaves that profile blocked even when the driver never learned the attempt ID. There is no command to clear an unresolved receipt. Preserve the evidence and choose a new output directory for another synthetic trial.

The simulator may reset its own inhibit when creating a fresh in-memory radio. The receipt belongs to this rehearsal driver. It cannot enforce a physical release, prevent other clients from accessing a station, establish successful forwarding or verify CMS acceptance or recipient delivery. See [the lab notes](../../lab-notes/2026-12-14-mission-rehearsal.md) and [issue 84](https://github.com/8r4n/linkwise/issues/84).

## Optional independent projection

On a checkout with the station telemetry tool from PR 88, the following checks the synthetic terminal evidence against the retained attempt records. Run it within an hour of the rehearsal. It reads each stopped journal, checks the record digests and stage fields and requires the same number of terminal attempts. It writes no telemetry cache.

~~~sh
PYTHONPATH=tools/station-evidence python3 -B - "$run_root/evidence" <<'PY'
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import sys
import telemetry

root = Path(sys.argv[1])
now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
cases = json.loads((root / "report.json").read_bytes())["results"]
for name, case in cases.items():
    journal = root / name / "journal"
    view = telemetry.project(journal, now, 3600, 100)
    assert view["unresolved_starts"] == view["expired"] == view["capped"] == 0
    assert view["groups"]["non_simulated"]["total"] == 0
    terminal = {}
    for path in journal.glob("*.json"):
        raw = path.read_bytes()
        event = json.loads(raw)["event"]
        if event["type"] == "attempt":
            terminal[sha256(raw).hexdigest()] = event["data"]
    assert len(terminal) == len(view["rows"]) == len(case["attempts"])
    for row in view["rows"]:
        attempt = terminal.pop(row["record_sha256"])
        assert attempt in case["attempts"]
        assert all(row[key] == attempt[key] for key in (*telemetry.STAGES, "outcome", "simulated", "ended_at"))
print("Matched", len(cases), "journals")
PY
~~~
