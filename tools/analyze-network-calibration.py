#!/usr/bin/env python3
"""Fit paced BW500 contact costs and replay the existing six-node comparison.

Run after rust/network/tests/modem.py has written per-trial result.json files:

    python3 tools/analyze-network-calibration.py TRIAL_ROOT NETWORK --output REPORT_DIR

Requires Python 3.9+ and the exact linkwise-network binary used in the trials.
All inputs and output paths are local. The output directory must be new. The
tool writes the input index, model, held-out prediction errors, five scenario
files, raw simulator JSONL and summary.json. A failure stops the analysis.

The prespecified example is the repository's six-node scenario, seed 17,
unchanged 256-byte offer and topology, and 60/120-second contact windows. Both
budget mappings are always published. The roundtrip mapping reserves the full
two-peer object and return-receipt exchange. The relay_hop mapping omits that
separate receipt transfer, matching the simulator's destination-delivery score.
It retains all measured session overhead as a conservative allowance. A real
overlay destination receipt uses separate later contacts, unmodeled here.
Only clean, successful training trials fit the model. Transfer time is a nonnegative
linear function of useful payload bytes per sender role. Setup, return receipt,
teardown and other measured session overhead are training means. Predictions
are checked on all held-out clean trials before capacities are applied. Fault
trials remain in the denominator.

The conservative capacity is the minimum across caller and responder models.
The evaluated payload range is 32..256 bytes, frozen with the trial matrix.
No contact is assigned capacity above 256 bytes. A window unable to fit the
smallest evaluated payload has zero payload capacity. The existing simulator
still reserves its illustrative 48 control and 64 envelope bytes; this adapter
adds those to useful capacity solely to use the existing eligibility boundary.
Those byte counters, outages, interference and propagation are uncalibrated.
The simulator keeps its one-transfer-per-slot resource model. Virtual PCM wall
times characterize this software route and host, with no physical RF claim.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path
import statistics
import subprocess


COMPONENTS = ("setup_s", "transfer_s", "receipt_s", "teardown_s", "session_overhead_s")
ROLES = ("caller", "responder")
WINDOWS = (60, 120)
BUDGETS = ("roundtrip", "relay_hop")
SEED = 17
MIN_PAYLOAD = 32
MAX_PAYLOAD = 256
SIMULATOR_OVERHEAD = 112


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2, sort_keys=True, allow_nan=False) + "\n")


def finite_seconds(value, field):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{field} must be a numeric duration")
    if not math.isfinite(value) or value < 0:
        raise ValueError(f"{field} must be finite and nonnegative")
    return float(value)


def components(trial):
    result = {field: finite_seconds(trial[field], field) for field in COMPONENTS}
    observed = finite_seconds(trial["contact_total_s"], "contact_total_s")
    if not math.isclose(sum(result.values()), observed, rel_tol=1e-6, abs_tol=0.001):
        raise ValueError(f"contact timing components do not reconcile for {trial['trial_id']}")
    return result


def pacing_stats(path, trial):
    relative = trial.get("waveform_events")
    if not isinstance(relative, str):
        raise ValueError(f"missing pacing events for {trial['trial_id']}")
    events_path = (path.parent / relative).resolve()
    if not events_path.is_relative_to(path.parent.resolve()):
        raise ValueError("pacing events must be within the trial directory")
    events = [json.loads(line) for line in events_path.read_text().splitlines() if line.strip()]
    starts = [event for event in events if event["kind"] == "waveform_start"]
    delivered = [event for event in events if event["kind"] == "waveform_delivered"]
    overlaps = []
    for first in starts:
        if first["direction"] != "A-B":
            continue
        for second in starts:
            if second["direction"] != "B-A" or first["attempt"] != second["attempt"]:
                continue
            overlap = min(first["scheduled_delivery_s"], second["scheduled_delivery_s"]) - max(
                first["start_s"], second["start_s"]
            )
            if overlap > 0:
                overlaps.append(overlap)
    simultaneous = sum(overlaps)
    if not math.isclose(simultaneous, trial["simultaneous_virtual_output_s"], abs_tol=1e-6):
        raise ValueError(f"pacing overlap summary differs from the events for {trial['trial_id']}")
    transfer_events = [event for event in events if event["kind"] == "transfer_started"]
    return {
        "trial_id": trial["trial_id"], "events_path": str(events_path),
        "events_sha256": digest(events_path), "started_records": len(starts),
        "delivered_records": len(delivered),
        "nominal_delivered_pcm_seconds": sum(event["duration_s"] for event in delivered),
        "max_pacing_late_s": max((event["pacing_late_s"] for event in delivered), default=0),
        "overlap_pairs": len(overlaps), "simultaneous_virtual_output_s": simultaneous,
        "contact_attempts_observed": sum(event["kind"] == "setup_requested" for event in events),
        "payload_attempts_observed": sum(event["label"] != "receipt" for event in transfer_events),
        "receipt_attempts_observed": sum(event["label"] == "receipt" for event in transfer_events),
    }


def load_trials(root, binary):
    trials = []
    index = []
    pacing = []
    seen = set()
    binary_hash = digest(binary)
    for path in sorted(root.rglob("result.json")):
        trial = json.loads(path.read_text())
        if not isinstance(trial, dict) or "trial_id" not in trial:
            continue
        identifier = trial["trial_id"]
        if not isinstance(identifier, str) or not identifier or identifier in seen:
            raise ValueError(f"missing or duplicate trial ID in {path}")
        seen.add(identifier)
        if trial.get("split") not in ("train", "heldout"):
            raise ValueError(f"invalid split for {identifier}")
        if trial.get("sender_role") not in ROLES:
            raise ValueError(f"invalid sender role for {identifier}")
        if trial.get("fault") not in ("clean", "lost_sync"):
            raise ValueError(f"invalid fault mode for {identifier}")
        if trial.get("outcome") not in ("pass", "fail"):
            raise ValueError(f"invalid outcome for {identifier}")
        if trial.get("paced") is not True or trial.get("sample_rate_hz") != 48000:
            raise ValueError(f"trial does not declare the paced 48 kHz route: {identifier}")
        size = trial.get("payload_bytes")
        if isinstance(size, bool) or not isinstance(size, int) or not MIN_PAYLOAD <= size <= MAX_PAYLOAD:
            raise ValueError(f"payload outside the declared range for {identifier}")
        expected_sizes = (32, 128) if trial["split"] == "train" else (64, 256)
        if trial["fault"] == "clean" and size not in expected_sizes:
            raise ValueError(f"payload differs from the prespecified clean split for {identifier}")
        if trial["fault"] != "clean" and (trial["split"] != "heldout" or size != 64):
            raise ValueError(f"recovery differs from the prespecified held-out case for {identifier}")
        if trial.get("network_sha256") != binary_hash:
            raise ValueError(f"analysis network binary differs from trial {identifier}")
        if trial["outcome"] == "pass":
            if trial.get("exact_payload") is not True or trial.get("exact_receipt") is not True:
                raise ValueError(f"successful trial lacks exact payload and receipt proof: {identifier}")
            components(trial)
        trials.append(trial)
        index.append({"trial_id": identifier, "path": str(path.resolve()), "sha256": digest(path)})
        pacing.append(pacing_stats(path, trial))
    if not trials:
        raise ValueError("no calibration trials found")
    expected = {(split, role, fault, size) for role in ROLES
                for split, fault, sizes in (("train", "clean", (32, 128)),
                                            ("heldout", "clean", (64, 256)),
                                            ("heldout", "lost_sync", (64,))) for size in sizes}
    observed = {(trial["split"], trial["sender_role"], trial["fault"], trial["payload_bytes"])
                for trial in trials}
    if expected - observed:
        raise ValueError(f"missing prespecified matrix cases: {sorted(expected - observed)}")
    for field in ("modem_sha256", "network_sha256", "profile_sha256", "harness_sha256", "helper_sha256"):
        values = {trial.get(field) for trial in trials}
        if len(values) != 1 or any(not isinstance(value, str) or len(value) != 64 for value in values):
            raise ValueError(f"trials must pin one {field}")
    return trials, index, pacing


def fit_role(training):
    if len(training) < 2 or len({trial["payload_bytes"] for trial in training}) < 2:
        raise ValueError("each sender role needs at least two successful training payload sizes")
    x = [trial["payload_bytes"] for trial in training]
    y = [components(trial)["transfer_s"] for trial in training]
    mean_x, mean_y = statistics.mean(x), statistics.mean(y)
    variance = sum((size - mean_x) ** 2 for size in x)
    slope = sum((size - mean_x) * (seconds - mean_y) for size, seconds in zip(x, y)) / variance
    constrained = slope < 0
    slope = max(0.0, slope)
    intercept = mean_y - slope * mean_x
    return {
        "training_ids": [trial["trial_id"] for trial in training],
        "training_payload_bytes": x,
        "transfer_intercept_s": intercept,
        "transfer_seconds_per_payload_byte": slope,
        "negative_slope_constrained_to_zero": constrained,
        "fixed_seconds": {
            field: statistics.mean(components(trial)[field] for trial in training)
            for field in COMPONENTS if field != "transfer_s"
        },
    }


def predict(model, payload_bytes):
    result = dict(model["fixed_seconds"])
    result["transfer_s"] = max(
        0.0,
        model["transfer_intercept_s"] + model["transfer_seconds_per_payload_byte"] * payload_bytes,
    )
    return result


def fit_and_validate(trials):
    model = {}
    predictions = []
    for role in ROLES:
        training = [trial for trial in trials if trial["sender_role"] == role
                    and trial["split"] == "train" and trial["fault"] == "clean"
                    and trial["outcome"] == "pass"]
        model[role] = fit_role(training)
        heldout = [trial for trial in trials if trial["sender_role"] == role
                   and trial["split"] == "heldout" and trial["fault"] == "clean"]
        if not {64, 256}.issubset({trial["payload_bytes"] for trial in heldout}):
            raise ValueError(f"{role} needs the prespecified 64- and 256-byte held-out trials")
        for trial in heldout:
            predicted = predict(model[role], trial["payload_bytes"])
            row = {
                "trial_id": trial["trial_id"], "sender_role": role,
                "outcome": trial["outcome"], "payload_bytes": trial["payload_bytes"],
                "predicted_seconds": predicted, "predicted_total_s": sum(predicted.values()),
            }
            if trial["outcome"] == "pass":
                observed = components(trial)
                total = sum(observed.values())
                row.update({
                    "observed_seconds": observed,
                    "observed_total_s": total,
                    "error_seconds": {field: predicted[field] - observed[field] for field in COMPONENTS},
                    "total_error_s": sum(predicted.values()) - total,
                    "total_absolute_error_s": abs(sum(predicted.values()) - total),
                    "total_relative_error": (sum(predicted.values()) - total) / total if total else None,
                    "predicted_relay_hop_s": sum(predicted.values()) - predicted["receipt_s"],
                    "observed_relay_hop_s": total - observed["receipt_s"],
                    "relay_hop_error_s": (sum(predicted.values()) - predicted["receipt_s"])
                        - (total - observed["receipt_s"]),
                })
            else:
                row["prediction_error_unavailable"] = "trial failed; incomplete outcome retained"
            predictions.append(row)
    return model, predictions


def capacity(model, window, budget="roundtrip"):
    if budget not in BUDGETS:
        raise ValueError("unknown contact budget")
    capacities = {}
    for role in ROLES:
        fits = []
        for size in range(MIN_PAYLOAD, MAX_PAYLOAD + 1):
            times = predict(model[role], size)
            total = sum(times.values())
            if budget == "relay_hop":
                total -= times["receipt_s"]
            if total <= window:
                fits.append(size)
        capacities[role] = max(fits, default=0)
    return min(capacities.values()), capacities


def run_simulator(binary, scenario_path, output_path):
    result = subprocess.run([str(binary), "simulate", str(scenario_path), str(SEED), "1"],
                            check=True, text=True, capture_output=True)
    output_path.write_text(result.stdout)
    rows = [json.loads(line) for line in result.stdout.splitlines() if line.strip()]
    if len(rows) != 4:
        raise ValueError("simulator did not return all four policy rows")
    policies = set()
    for row in rows:
        key = (row["policy"]["adapt_contacts"], row["policy"]["adapt_routes"])
        if key in policies:
            raise ValueError("duplicate simulator policy")
        policies.add(key)
        counts = row["result"]
        if counts["offered"] != sum(counts[field] for field in ("delivered", "queued", "expired", "rejected")):
            raise ValueError("simulator object accounting mismatch")
        counts["admitted"] = counts["offered"] - counts["rejected"]
    return rows


def policy_scores(rows):
    scores = {}
    for row in rows:
        name = f"contacts={row['policy']['adapt_contacts']},routes={row['policy']['adapt_routes']}"
        counts = row["result"]
        scores[name] = {
            "delivered": counts["delivered"], "offered": counts["offered"],
            "admitted": counts["admitted"], "expired": counts["expired"],
            "rejected": counts["rejected"], "queued": counts["queued"],
            "weighted_score": counts["weighted_delivered"] / counts["weighted_offered"],
        }
    return scores


def compare_policies(binary, model, output):
    scenario = json.loads(subprocess.check_output([str(binary), "scenario", "six"], text=True))
    if any(offer["size"] != 256 for offer in scenario["offers"]):
        raise ValueError("the prespecified six-node offer changed")
    baseline_path = output / "scenario-baseline.json"
    write_json(baseline_path, scenario)
    baseline = run_simulator(binary, baseline_path, output / "policies-baseline.jsonl")
    comparisons = []
    baseline_scores = policy_scores(baseline)
    for budget in BUDGETS:
        for window in WINDOWS:
            usable, per_role = capacity(model, window, budget)
            calibrated = json.loads(json.dumps(scenario))
            for contact in calibrated["contacts"]:
                contact["bytes"] = SIMULATOR_OVERHEAD + usable
            scenario_path = output / f"scenario-{budget}-{window}s.json"
            write_json(scenario_path, calibrated)
            rows = run_simulator(binary, scenario_path, output / f"policies-{budget}-{window}s.jsonl")
            scores = policy_scores(rows)
            unique_scores = {score["weighted_score"] for score in scores.values()}
            comparisons.append({
                "budget": budget, "source_confirmation_reserved": budget == "roundtrip",
                "contact_window_s": window, "seconds_per_slot": window,
                "capacity_payload_bytes": usable,
                "capacity_by_sender_role": per_role, "policies": scores,
                "score_changes_from_baseline": {
                    name: score["weighted_score"] - baseline_scores[name]["weighted_score"]
                    for name, score in scores.items()
                },
                "workload_distinguishes_policies": len(unique_scores) > 1,
                "scenario_sha256": digest(scenario_path),
            })
    return {
        "scenario": "six", "seed": SEED, "baseline": baseline_scores,
        "baseline_scenario_sha256": digest(baseline_path), "calibrated": comparisons,
        "time_mapping": "A slot is one contact window. Integer schedules and deadlines remain fixed; their duration in seconds scales with the selected window.",
        "interpretation": "A deterministic one-object example tests feasibility and waiting. It estimates no field policy advantage or statistical uncertainty.",
    }


def analyze(root, binary, output):
    trials, index, pacing = load_trials(root, binary)
    output.mkdir(parents=True, exist_ok=False)
    write_json(output / "inputs.json", index)
    write_json(output / "pacing.json", pacing)
    model, heldout = fit_and_validate(trials)
    write_json(output / "model.json", model)
    write_json(output / "heldout.json", heldout)
    comparison = compare_policies(binary, model, output)
    failures = [trial["trial_id"] for trial in trials if trial["outcome"] != "pass"]
    recovery = [trial for trial in trials if trial["fault"] != "clean"]
    interrupted = [{"trial_id": trial["trial_id"], "attempt": trial["interrupted_attempt"]}
                   for trial in trials if "interrupted_attempt" in trial]
    summary = {
        "schema": 1,
        "network_sha256": digest(binary), "analysis_script_sha256": digest(Path(__file__)),
        "trial_root": str(root), "trial_count": len(trials),
        "passed": len(trials) - len(failures), "failed_trial_ids": failures,
        "training_trial_ids": [identifier for role in ROLES for identifier in model[role]["training_ids"]],
        "heldout_trial_count": len(heldout), "recovery_trial_count": len(recovery),
        "recovery_trials": recovery,
        "contact_attempt_count": sum(row["contact_attempts_observed"] for row in pacing),
        "payload_transfer_attempt_count": sum(row["payload_attempts_observed"] for row in pacing),
        "receipt_transfer_attempt_count": sum(row["receipt_attempts_observed"] for row in pacing),
        "pacing": {
            "simultaneous_virtual_output_s": sum(row["simultaneous_virtual_output_s"] for row in pacing),
            "overlap_pairs": sum(row["overlap_pairs"] for row in pacing),
            "max_pacing_late_s": max(row["max_pacing_late_s"] for row in pacing),
        },
        "interrupted_attempts": interrupted,
        "interrupted_sender_failure_count": sum(
            item["attempt"].get("sender_exit") not in (None, 0) for item in interrupted
        ),
        "heldout_total_mean_absolute_error_s": statistics.mean(
            row["total_absolute_error_s"] for row in heldout if "total_absolute_error_s" in row
        ) if any("total_absolute_error_s" in row for row in heldout) else None,
        "heldout_relay_hop_mean_absolute_error_s": statistics.mean(
            abs(row["relay_hop_error_s"]) for row in heldout if "relay_hop_error_s" in row
        ) if any("relay_hop_error_s" in row for row in heldout) else None,
        "policy_comparison": comparison,
        "limitations": [
            "Two training sizes per role fit a point model; these trials establish no confidence interval.",
            "Held-out failures remain failures, with unavailable timing errors explicitly reported.",
            "The model is for this paced virtual audio host route and pinned builds.",
            "Policy capacities use the fitted point estimates and the slower role, with no prediction-error safety margin. Held-out errors remain visible and do not refit the model.",
            "The roundtrip mapping reserves the complete two-peer transaction; relay_hop omits the separate receipt transfer and retains all observed overhead. Both are always published.",
            "Separate multi-hop receipt routing and amortized persistent sessions remain unmodeled; physical RF costs are unmeasured.",
            "The one-object simulator comparison retains synthetic control, interference and outage assumptions.",
        ],
    }
    write_json(output / "summary.json", summary)
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("trials", type=Path)
    parser.add_argument("network", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = analyze(args.trials.resolve(), args.network.resolve(), args.output.resolve())
    print(json.dumps({"trials": result["trial_count"], "failed_trial_ids": result["failed_trial_ids"],
                      "summary": str(args.output.resolve() / "summary.json")}, allow_nan=False))
