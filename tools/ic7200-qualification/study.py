"""Offline candidate evaluation with blind labels. No radio access. See bench.md."""
import argparse
import array
import hashlib
import io
import json
import math
import os
from pathlib import Path
import sys
import wave

import bracket
import occupancy as occ
from bracket import require

FIXTURES = Path(__file__).resolve().parents[2] / "docs/testing/data/ic7200-receive-2026-12-13/fixtures"
RULES = dict(max_false_clear=0.01, confidence=0.95, min_known_coverage=0.8,
             min_clear_sessions=30, min_correct_by_truth=0.8,
             required_truth={"weak": "busy", "strong": "busy", "quiet": "clear",
                             "interference": "busy"})
FORMAT = dict(sample_rate_hz=48000, channels=2, channel=0, silence_floor_dbfs=-100,
              min_duration_ms=1000, duration_tolerance_ms=250, max_age_ms=2000,
              clear_assessment_supported=False)


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def detector_hash():
    return occ.canonical_hash({Path(f).name: digest(Path(f).read_bytes())
                               for f in (__file__, bracket.__file__, occ.__file__)})


def periodic(raw):
    """Veto low-energy periodic clips. Inspect three short windows at 48 kHz."""
    with wave.open(io.BytesIO(raw), "rb") as wav:
        require(wav.getframerate() == 48000, "expected 48 kHz")
        for fraction in (0, 0.5, 1):
            wav.setpos(int((wav.getnframes() - 4096) * fraction))
            data = array.array("h", wav.readframes(4096))
            if sys.byteorder != "little":
                data.byteswap()
            data = data[::wav.getnchannels()]
            mean = sum(data) / len(data)
            x = [s - mean for s in data]
            # Delays of 5 to 10 ms. Sparse dot products bound offline work.
            a = x[:3600:7]
            aa = sum(v*v for v in a)
            if not aa:
                continue
            for lag in range(240, 481, 2):
                b = x[lag:lag+3600:7]
                ab = sum(i*j for i, j in zip(a, b))
                if ab > 0 and ab*ab > 0.64 * aa * sum(v*v for v in b):
                    return True
    return False


def predict(raw, level, profile):
    if level >= profile["busy_above_dbfs"]:
        return "busy", "energy"
    if level > profile["clear_below_dbfs"]:
        return "unknown", "uncertain_energy"
    if periodic(raw):
        return "unknown", "periodic_signal"
    return "clear", "low_energy_candidate"


def synthetic():
    path = FIXTURES / "manifest.json"
    manifest, sha = occ.read_manifest(path)
    at = occ.timestamp(manifest["fixture_provenance"]["evaluation_time_utc"])
    rows = []
    for clip in manifest["captures"]:
        require(clip["evidence_kind"] == "synthetic_fixture", "fixture only")
        row = occ.evaluate_capture(FIXTURES, clip, manifest["profile"], at)
        row["baseline"] = row["state"]
        if row["capture_valid"]:
            raw = (FIXTURES / clip["wav"]).read_bytes()
            require(digest(raw) == clip["sha256"], "fixture changed")
            row["state"], reason = predict(raw, row["signal"]["rms_dbfs"], manifest["profile"])
            if row["state"] != row["baseline"]:
                row["reasons"].append(reason)
        row["label"], _ = occ.independent_label(clip)
        rows.append(row)
    return dict(evidence_kind="synthetic_fixture", manifest_sha256=sha,
                detector_sha256=detector_hash(), transmit_authorized=False,
                baseline=occ.summarize([dict(r, state=r["baseline"]) for r in rows]),
                candidate=occ.summarize(rows),
                changes=[dict(id=r["capture_id"], before=r["baseline"], after=r["state"],
                              reasons=r["reasons"]) for r in rows if r["state"] != r["baseline"]])


def load(paths):
    records = {}
    for path in paths:
        raw = (path / "attempt.json").read_bytes()
        record = json.loads(raw)
        key = record["capture_id"]
        require(record["evidence_kind"] == "physical_receive" and key and key not in records,
                "duplicate or non-physical attempt")
        require(record["session"].strip() and record["condition"].strip(), "session/condition")
        records[key] = (record, path, digest(raw))
    return records


def settings(record):
    pre = record["before"]
    return dict(values=pre["values"], panel={k: pre["panel"][k] for k in
                ("receiver_id", "route_id", "usb_level", "firmware")})


def freeze(records, clear, busy):
    require(-100 < clear < busy <= 0, "invalid thresholds")
    contexts = []
    for r, directory, _ in records.values():
        if r["valid"]:
            context = settings(r)
            trial = assess(r, directory, dict(settings=context, profile=dict(
                FORMAT, clear_below_dbfs=clear, busy_above_dbfs=busy)))
            require(trial["capture_valid"], "invalid calibration input: " + str(trial["reasons"]))
            contexts.append(context)
    require(contexts and all(c == contexts[0] for c in contexts), "need one calibration context")
    return dict(detector_sha256=detector_hash(), rules=RULES, settings=contexts[0],
                profile=dict(FORMAT, clear_below_dbfs=clear, busy_above_dbfs=busy),
                sessions=sorted({r["session"] for r, _, _ in records.values()}),
                calibration={k: sha for k, (_, _, sha) in records.items()},
                audio=sorted({r["clip"]["sha256"] for r, _, _ in records.values()
                              if r.get("clip", {}).get("sha256")}))


def blind(records):
    return {key: dict(attempt_sha256=sha, audio_sha256=r.get("clip", {}).get("sha256"),
                      value=None, basis="", method="independent_receive_review",
                      independent_of_estimator=False) for key, (r, _, sha) in records.items()}


def assess(record, directory, frozen):
    row = dict(capture_id=record["capture_id"], session=record["session"],
               condition=record["condition"], capture_valid=False, state="unknown",
               observation_age_ms=None, channel_clear=False, reasons=[])
    try:
        require(record["valid"] is True, record.get("failure", "invalid_attempt"))
        row["bracket_seconds"] = bracket.context(record)
        require(settings(record) == frozen["settings"], "context_mismatch")
        clip = record["clip"]
        end = occ.timestamp(clip["ended_at_utc"])
        age = (occ.timestamp(record["finished"]) - end).total_seconds() * 1000
        row["observation_age_ms"] = age
        require(occ.timestamp(record["finished"]) >= occ.timestamp(record["after"]["finished"])
                and 0 <= age <= FORMAT["max_age_ms"], "observation_stale")
        path = (directory / "input/receive-01.wav").resolve()
        require(directory.resolve() in path.parents and path.stat().st_size <= occ.MAX_WAV_BYTES,
                "invalid_input")
        raw = path.read_bytes()
        require(digest(raw) == clip["sha256"], "hash_mismatch")
        metrics = occ.signal_metrics(raw, frozen["profile"])
        duration = (end - occ.timestamp(clip["started_at_utc"])).total_seconds() * 1000
        require(abs(duration - metrics["duration_ms"]) <= FORMAT["duration_tolerance_ms"],
                "duration_mismatch")
        state, reason = predict(raw, metrics["rms_dbfs"], frozen["profile"])
        row.update(state=state, capture_valid=True, signal=metrics, reasons=[reason])
    except (KeyError, ValueError, TypeError, OSError, EOFError, wave.Error) as error:
        row["reasons"].append(str(error) or "invalid_input")
    return row


def summary(rows):
    result = occ.summarize(rows)
    known = [r for r in rows if r["label"] and r["label"]["value"] != "unknown"]
    busy = {r["session"] for r in known if r["capture_valid"] and r["label"]["value"] == "busy"}
    clear = {r["session"] for r in known if r["capture_valid"] and r["label"]["value"] == "clear"}
    coverage = sum(r["state"] != "unknown" for r in known) / len(known) if known else 0
    # One-sided exact zero-event binomial bound, treating sessions as independent.
    upper = None
    if busy and not result["false_clear_count"]:
        upper = 1 - (1 - RULES["confidence"]) ** (1 / len(busy))
    correct = {}
    for truth in ("busy", "clear"):
        n = result["label_counts"][truth]
        correct[truth] = result["confusion_matrix"][truth][truth] / n if n else None
    result.update(correct_fraction=correct, busy_sessions=len(busy), clear_sessions=len(clear),
                  known_coverage=coverage, zero_event_upper_bound=upper)
    return result


def score(records, frozen, labels):
    require(frozen["detector_sha256"] == detector_hash() and frozen["rules"] == RULES,
            "evaluation code or rules changed")
    profile = frozen["profile"]
    require(all(profile[k] == v for k, v in FORMAT.items())
            and profile["clear_assessment_supported"] is False
            and -100 < profile["clear_below_dbfs"] < profile["busy_above_dbfs"] <= 0,
            "invalid profile")
    require(set(records) == set(labels), "label inventory mismatch")
    template = blind(records)
    rows, seen = [], set(frozen["audio"])
    for key, (record, directory, _) in records.items():
        require(record["session"] not in frozen["sessions"] and key not in frozen["calibration"],
                "calibration overlap")
        label = labels[key]
        for field in ("attempt_sha256", "audio_sha256"):
            require(label[field] == template[key][field], "label binding mismatch")
        sha = label["audio_sha256"]
        if sha:
            require(sha not in seen, "duplicate audio")
            seen.add(sha)
        row = assess(record, directory, frozen)
        row["attempt_sha256"] = template[key]["attempt_sha256"]
        row["audio_sha256"] = sha
        row["label"], row["label_error"] = occ.independent_label(dict(record, label=label))
        rows.append(row)
    totals = summary(rows)
    groups = {c: summary([r for r in rows if r["condition"] == c])
              for c in sorted({r["condition"] for r in rows})}
    eligible = (totals["rejected_label_count"] == 0 and totals["false_clear_count"] == 0
                and totals["zero_event_upper_bound"] is not None
                and totals["zero_event_upper_bound"] <= RULES["max_false_clear"]
                and totals["known_coverage"] >= RULES["min_known_coverage"]
                and totals["clear_sessions"] >= RULES["min_clear_sessions"]
                and all((v or 0) >= RULES["min_correct_by_truth"]
                        for v in totals["correct_fraction"].values())
                and all(c in groups and (groups[c]["correct_fraction"][truth] or 0)
                        >= RULES["min_correct_by_truth"]
                        for c, truth in RULES["required_truth"].items()))
    return dict(evidence_kind="physical_receive", offline_candidate_only=True,
                clear_assessment_supported=False, transmit_authorized=False,
                eligible_for_manual_review=eligible, totals=totals, conditions=groups,
                labels_sha256=occ.canonical_hash(labels), results=rows)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    commands = p.add_subparsers(dest="action", required=True)
    commands.add_parser("synthetic")
    for name in ("freeze", "blind", "score"):
        sub = commands.add_parser(name)
        sub.add_argument("attempts", type=Path, nargs="+")
        if name == "freeze":
            sub.add_argument("--clear", type=float, required=True)
            sub.add_argument("--busy", type=float, required=True)
        if name == "score":
            sub.add_argument("--profile", type=Path, required=True)
            sub.add_argument("--sha256", required=True)
            sub.add_argument("--labels", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    args = p.parse_args()
    if args.action == "synthetic":
        result = synthetic()
    else:
        records = load(args.attempts)
        if args.action == "blind":
            result = blind(records)
        elif args.action == "freeze":
            result = freeze(records, args.clear, args.busy)
        else:
            raw = args.profile.read_bytes()
            require(digest(raw) == args.sha256, "profile pin mismatch")
            result = score(records, json.loads(raw), json.loads(args.labels.read_text()))
            result["profile_sha256"] = args.sha256
    os.umask(0o077)
    with args.output.open("x") as stream:
        json.dump(result, stream, indent=2, allow_nan=False)
        stream.write("\n")


if __name__ == "__main__":
    main()
