#!/usr/bin/env python3
"""Independently reconcile a station-policy-bench output directory.

Requires Python 3.9+ and only its standard library. Run locally, for example:
  python3 tools/verify-station-policy-evidence.py /path/to/development
  python3 tools/verify-station-policy-evidence.py /path/to/heldout \
    --source-root /path/to/linkwise --executable /path/to/station-policy-bench \
    --output /path/to/new-verification.json

Checks exact manifest coverage, immutable-file and canonical trace hashes,
per-case outcomes/known denominators, family/totals, latent-world timing, and the
10,000-replicate paired seed-cluster confidence interval. If raw/ is retained,
also verifies contiguous journal records, frozen-input/nested hashes and journal
rankings/attempts against the public traces. Optional source/executable arguments
verify those bytes against the recorded build. A JSON receipt is printed on
success. Failure exits nonzero with a diagnostic. --output must be a new file.

This checks consistency and reproducibility, not authenticity or signatures. It
neither reexecutes the Rust ranker nor proves source-to-binary correspondence.
Compact evidence can be checked without raw journals; the receipt states that
limitation. Synthetic worlds/forecasts and local client-transfer outcomes make no
RF, actual VOACAP, CMS acceptance, recipient delivery or field-confidence claim.
"""
import argparse
from collections import Counter
from datetime import datetime
import hashlib
import json
import math
from pathlib import Path
import sys

POLICIES = ["production-rank-v1", "freshest-eligible-v1"]
FAMILIES = ["accurate_prior", "misleading_prior", "stale_then_fresh", "input_and_eligibility", "cooldown_failures", "deadline_pressure"]
COUNT_KEYS = "offered admitted rejected deadline_local_client_transfers expired attempts connected connection_known client_transfers transfer_known late_client_transfers timed_out failed waits no_route replayed_rankings".split()
SOURCE_FILES = {"evaluator": "rust/src/olm/evaluation.rs", "station": "rust/src/olm.rs", "inventory": "rust/src/olm/inventory.rs", "replay": "rust/src/olm/replay.rs", "manifest_default_bytes": "rust/tests/fixtures/station-policy-benchmark-v1.json"}
MASK = (1 << 64) - 1


def require(condition, message):
    if not condition:
        raise ValueError(message)


def pairs(items):
    value = {}
    for key, item in items:
        require(key not in value, f"duplicate JSON key {key}")
        value[key] = item
    return value


def parse(text):
    return json.loads(text, object_pairs_hook=pairs, parse_constant=lambda x: (_ for _ in ()).throw(ValueError(f"nonfinite JSON {x}")))


def read(path):
    return parse(path.read_text(encoding="utf-8"))


def digest(data):
    return hashlib.sha256(data).hexdigest()


def encoded(value, ordered=False):
    return json.dumps(value, sort_keys=not ordered, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode()


def milliseconds(text, epoch):
    delta = datetime.fromisoformat(text.replace("Z", "+00:00")) - epoch
    return delta.days * 86400000 + delta.seconds * 1000 + delta.microseconds // 1000


def noise(value):
    value = (value + 0x9e3779b97f4a7c15) & MASK
    value = ((value ^ (value >> 30)) * 0xbf58476d1ce4e5b9) & MASK
    value = ((value ^ (value >> 27)) * 0x94d049bb133111eb) & MASK
    return value ^ (value >> 31)


def journal_check(directory, case, epoch, implementation_id):
    files = sorted((directory / "journal").glob("[0-9]*.json"))
    require(files, f"missing raw journal {directory}")
    observations = [e for e in case["trace"] if e["event"] == "observation"]
    attempts = [e for e in case["trace"] if e["event"] == "attempt"]
    ranks, terminals = [], []
    for number, path in enumerate(files, 1):
        require(path.name == f"{number:020}.json", f"journal gap {path}")
        record = read(path)
        require(record["version"] == 1, "journal version")
        event = record["event"]
        if event["type"] == "ranking":
            rank = event["data"]
            envelope, inputs = rank["replay"], rank["replay"]["inputs"]
            require(envelope["inputs_id"] == digest(encoded(inputs, True)), "frozen ranking input hash")
            require(inputs["profile_id"] == record["profile_id"], "journal profile mismatch")
            require(inputs["configuration_id"] == digest(encoded(inputs["configuration"], True)), "configuration hash")
            forecast = inputs["forecast_document"]
            require(inputs["forecast_document_id"] == (None if forecast is None else digest(encoded(forecast, True))), "forecast hash")
            snapshot = inputs["inventory"]
            require(snapshot is None or snapshot["id"] == digest(encoded(snapshot["data"], True)), "inventory hash")
            require(implementation_id is None or inputs["implementation_id"] == implementation_id, "ranking implementation ID")
            ranks.append(rank)
        elif event["type"] == "attempt":
            terminals.append(event["data"])
    require(len(ranks) == len(observations) and len(terminals) == len(attempts), "journal/trace denominators")
    for rank, event in zip(ranks, observations):
        for key, observed in [("evaluated_at", "evaluated_at"), ("method", "ranker"), ("decision", "decision"), ("entries", "entries")]:
            require(rank[key] == event[observed], f"journal ranking {key}")
    for attempt, event in zip(terminals, attempts):
        for key in ["channel_id", "outcome", "modem_connected", "client_transfer", "release_confirmed", "cms_accepted", "recipient_delivered"]:
            require(attempt[key] == event[key], f"journal attempt {key}")
        require(milliseconds(attempt["started_at"], epoch) == event["started_ms"] and milliseconds(attempt["ended_at"], epoch) == event["ended_ms"], "journal attempt time")
    return len(files)


def case_counts(case, world, manifest, epoch):
    counts = Counter({key: 0 for key in COUNT_KEYS})
    counts.update(offered=1, admitted=1)
    require(case["trace"], "empty case trace")
    pending, elapsed, delivered, transferred = None, 0, False, False
    no_route = False
    for event in case["trace"]:
        require(not transferred and not no_route, "trace continued after terminal decision")
        if event["event"] == "observation":
            require(pending is None and event["elapsed_ms"] == elapsed and elapsed < manifest["deadline_ms"], "observation virtual time")
            require(milliseconds(event["evaluated_at"], epoch) == elapsed, "ranking wall clock")
            counts["replayed_rankings"] += 1
            action = event["decision"]["action"]
            selected = event["policy_selected"]
            if action == "select":
                eligible = [x for x in event["entries"] if x["rank"] is not None]
                require(eligible and all(not x["exclusions"] for x in eligible), "eligible selection")
                expected = event["decision"]["channel_id"] if case["policy"] == POLICIES[0] else min(eligible, key=lambda x: (-milliseconds(x["channel"]["reported_at"], epoch), x["channel_id"]))["channel_id"]
                require(selected == expected, "policy selection differs from visible inputs")
                pending = selected
            else:
                require(selected is None and action in ("wait", "no_route"), "invalid station decision")
                counts["waits" if action == "wait" else "no_route"] += 1
                no_route = action == "no_route"
                elapsed += min(manifest["wait_step_ms"], manifest["deadline_ms"] - elapsed)
        else:
            require(event["event"] == "attempt" and pending == event["channel_id"], "attempt without selected channel")
            require(event["started_ms"] == elapsed and event["ended_ms"] > elapsed, "attempt timing")
            latent = world["channels"][manifest["channels"].index(pending)]
            timeout = latent["duration_ms"] >= manifest["session_limit_seconds"] * 1000
            require(event["ended_ms"] - elapsed == min(latent["duration_ms"], manifest["session_limit_seconds"] * 1000) + manifest["observation_tick_ms"], "world/attempt duration")
            expected_outcome = "timed_out" if timeout else ("completed" if latent["client_transfer"] else "failed")
            require(event["outcome"] == expected_outcome, "world/attempt outcome")
            for name in ["modem_connected", "client_transfer"]:
                require(event[name] == (None if timeout else latent[name]), "timeout telemetry or latent outcome")
            require(event["release_confirmed"] is True and event["cms_accepted"] is None and event["recipient_delivered"] is None, "station outcome boundary")
            transferred = event["client_transfer"] is True
            delivered = transferred and event["ended_ms"] <= manifest["deadline_ms"]
            require(event["deadline_local_client_transfer"] == delivered, "deadline transfer")
            counts.update(attempts=1, connected=int(event["modem_connected"] is True), connection_known=int(event["modem_connected"] is not None), client_transfers=int(transferred), transfer_known=int(event["client_transfer"] is not None), deadline_local_client_transfers=int(delivered), late_client_transfers=int(transferred and not delivered), timed_out=int(timeout), failed=int(expected_outcome == "failed"))
            elapsed, pending = event["ended_ms"], None
    require(pending is None and counts["attempts"] <= manifest["attempt_budget"], "unfinished selection or excessive attempts")
    require(transferred or no_route or elapsed >= manifest["deadline_ms"] or counts["attempts"] == manifest["attempt_budget"], "case ended before a terminal boundary")
    counts["expired"] = int(not delivered)
    require(case["cms_acceptance"] is None and case["recipient_delivery"] is None and case["physical_measurement"] is False, "case outcome scope")
    require(dict(counts) == case["counts"], "case counts disagree with trace")
    return counts


def verify(args):
    root = args.directory.resolve()
    manifest, report, sources = (read(root / name) for name in ["manifest.json", "summary.json", "source-hashes.json"])
    require(report["source_hashes"] == sources and sources["manifest_canonical"] == digest(encoded(manifest)), "manifest/source linkage")
    require(manifest["version"] == report["version"] == 1 and report["experiment_id"] == manifest["experiment_id"], "experiment identity")
    require(manifest["baseline_policy"] == POLICIES[0] and manifest["comparison_policy"] == POLICIES[1] and manifest["generator_version"] == "station-world-v1" and manifest["forecast_reliability_bp"] == [9000, 6500, 4000], "policy/world version")
    require(manifest["uncertainty"]["replicates"] == 10000 and manifest["uncertainty"]["resampling_seed"] == 20261213 and manifest["uncertainty"]["confidence_percent"] == 95, "frozen uncertainty procedure")
    families = [x["id"] for x in manifest["families"]]
    require(families == FAMILIES and report["split"] in ("development", "heldout"), "fixed families/split")
    seed_ids = manifest[report["split"] + "_seeds"]
    require(0 < len(seed_ids) <= 256 and all(type(s) is int and 0 <= s <= MASK for s in seed_ids), "bounded unsigned seeds")
    require(len(set(families)) == len(families) and len(set(seed_ids)) == len(seed_ids), "duplicate manifest cells")
    require(not set(manifest["development_seeds"]) & set(manifest["heldout_seeds"]), "split leakage")
    for name, expected in {"attempt_budget": 3, "deadline_ms": 30000, "wait_step_ms": 5000, "observation_tick_ms": 1, "session_limit_seconds": 20, "cooldown_seconds": 20, "switch_cost_bp": 200, "inventory_max_age_seconds": 120, "report_max_age_seconds": 120}.items():
        require(manifest[name] == expected, f"fixed generator parameter {name}")
    implementation_id = None
    if args.source_root:
        for name, path in SOURCE_FILES.items():
            require(digest((args.source_root / path).read_bytes()) == sources[name], f"source hash {name}")
        implementation_id = digest(encoded([(args.source_root / SOURCE_FILES[x]).read_bytes().decode("utf-8") for x in ["replay", "inventory", "station"]], True))
    if args.executable:
        require(digest(args.executable.read_bytes()) == sources["executable"], "executable hash")
    rows = {}
    for name in ["worlds", "cases"]:
        data = (root / (name + ".jsonl")).read_bytes()
        require(digest(data) == report["evidence_hashes"][name], f"{name} file hash")
        rows[name] = [parse(line) for line in data.decode().splitlines()]
    worlds = {(x["family"], x["seed"]): x for x in rows["worlds"]}
    expected = {(f, s) for f in families for s in seed_ids}
    require(len(worlds) == len(rows["worlds"]) and set(worlds) == expected, "world coverage/duplicates")
    for world in worlds.values():
        require(len(world["channels"]) == len(manifest["channels"]) == 3, "latent channel coverage")
        for channel in world["channels"]:
            require(type(channel["duration_ms"]) is int and channel["duration_ms"] > 0 and type(channel["modem_connected"]) is bool and type(channel["client_transfer"]) is bool and channel["release_confirmed"] is True and (not channel["client_transfer"] or channel["modem_connected"]), "invalid latent outcome")
    seen, totals, grouped, outcomes, raw_records = set(), {p: Counter({k: 0 for k in COUNT_KEYS}) for p in POLICIES}, {f: {p: Counter({k: 0 for k in COUNT_KEYS}) for p in POLICIES} for f in families}, {}, 0
    epoch = datetime.fromisoformat(manifest["evaluation_time"].replace("Z", "+00:00"))
    for case in rows["cases"]:
        key = (case["family"], case["seed"], case["policy"])
        require(key not in seen and key in {(f, s, p) for f, s in expected for p in POLICIES}, "case coverage/duplicate")
        seen.add(key)
        require(case["trace_sha256"] == digest(encoded(case["trace"])), "canonical trace hash")
        counts = case_counts(case, worlds[key[:2]], manifest, epoch)
        totals[key[2]].update(counts); grouped[key[0]][key[2]].update(counts)
        outcomes[key] = counts["deadline_local_client_transfers"]
        if (root / "raw").exists():
            raw_records += journal_check(root / "raw" / key[0] / str(key[1]) / key[2], case, epoch, implementation_id)
    require(seen == {(f, s, p) for f, s in expected for p in POLICIES}, "missing case cells")
    require(report["scenario_pairs"] == len(expected) and report["policy_runs"] == len(seen), "report denominator")
    require(totals == report["policies"] and grouped == report["families"], "aggregate counts")
    per_seed = [sum(outcomes[f, s, POLICIES[0]] - outcomes[f, s, POLICIES[1]] for f in families) / len(families) for s in seed_ids]
    rng, samples = manifest["uncertainty"]["resampling_seed"], []
    for _ in range(manifest["uncertainty"]["replicates"]):
        total = 0.0
        for _ in seed_ids:
            rng = noise(rng); total += per_seed[rng % len(per_seed)]
        samples.append(total / len(per_seed))
    samples.sort(); uncertainty = report["paired_uncertainty"]
    for key, value in [("mean_difference", sum(per_seed) / len(per_seed)), ("ci95_lower", samples[249]), ("ci95_upper", samples[9749])]:
        require(math.isclose(uncertainty[key], value, rel_tol=0, abs_tol=1e-14), f"paired bootstrap {key}")
    require(uncertainty["seed_clusters"] == len(seed_ids) and uncertainty["scenario_pairs"] == len(expected) and uncertainty["replicates"] == 10000 and uncertainty["resampling_seed"] == 20261213, "bootstrap denominator/procedure")
    return {"verified": True, "split": report["split"], "scenario_pairs": len(expected), "policy_runs": len(seen), "raw_journal_records_verified": raw_records, "source_bytes_verified": bool(args.source_root), "executable_bytes_verified": bool(args.executable), "summary_sha256": digest((root / "summary.json").read_bytes()), "verifier_sha256": digest(Path(__file__).read_bytes()), "scope": "Synthetic consistency checks; no authentication, Rust ranker reexecution or physical qualification"}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--source-root", type=Path)
    parser.add_argument("--executable", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    try:
        receipt = verify(args)
        text = json.dumps(receipt, indent=2, sort_keys=True) + "\n"
        if args.output:
            with args.output.open("x", encoding="utf-8") as handle:
                handle.write(text)
        print(text, end="")
    except (ValueError, KeyError, TypeError, IndexError, OSError) as error:
        parser.exit(1, f"verification failed: {error}\n")


if __name__ == "__main__":
    main()
