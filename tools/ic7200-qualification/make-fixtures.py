#!/usr/bin/env python3
"""Generate or verify the retained SYNTHETIC occupancy contract corpus.

Python 3.8 standard library only; no devices/network/radio are opened. Usage:
  python3 tools/ic7200-qualification/make-fixtures.py --output-dir NEW_DIRECTORY
  python3 tools/ic7200-qualification/make-fixtures.py --verify EXISTING_DIRECTORY

Without either option, generate the repository's dated fixtures directory;
generation refuses to overwrite an existing directory. All WAVs and timestamps
are deterministic. Known-stimulus labels are fixed before evaluator invocation.
The weak-tone case intentionally exposes an energy-proxy false clear. See the
generated README and the qualification README for scope and limitations.
"""

import argparse
import copy
import csv
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import struct
import wave

import occupancy

ROOT = Path(__file__).resolve().parents[2]
DEFAULT = ROOT / "docs/testing/data/ic7200-receive-2026-12-13/fixtures"
AT = datetime(2026, 12, 13, 23, 0, tzinfo=timezone.utc)
SAMPLE_RATE = 48000
NOISE_SEED = 0x48C0
CONTEXT = {
    "receiver_id": "SYNTHETIC-receiver", "route_id": "SYNTHETIC-pcm-input",
    "frequency_hz": 7100000, "mode": "USB", "passband_hz": 2400,
    "gain_profile": "SYNTHETIC-fixed-integer-stimuli-v1",
}
PROFILE = {
    "profile_id": "SYNTHETIC-ic7200-contract-v1", "estimator": occupancy.VERSION,
    "sample_rate_hz": SAMPLE_RATE, "channels": 1, "channel": 0,
    "silence_floor_dbfs": -100, "clear_below_dbfs": -50, "busy_above_dbfs": -30,
    "min_duration_ms": 1000, "max_age_ms": 5000, "duration_tolerance_ms": 250,
    "clear_assessment_supported": True,
    "clear_support_basis": "SYNTHETIC ONLY: generated known-stimulus oracle in make-fixtures.py; no physical/RF clear qualification",
    "expected_context": CONTEXT,
}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2, sort_keys=True, allow_nan=False) + "\n", encoding="utf-8")


def triangle(step):
    """A 48-sample integer triangle period: exactly 1 kHz at 48 kHz."""
    result = []
    for index in range(SAMPLE_RATE):
        phase = index % 48
        level = phase if phase < 12 else (24 - phase if phase < 36 else phase - 48)
        result.append(level * step)
    return result


def noise():
    state = NOISE_SEED
    result = []
    for _ in range(SAMPLE_RATE):
        state = (1664525 * state + 1013904223) & 0xFFFFFFFF
        result.append(((state >> 24) & 127) - 64)
    return result


def write_wav(path, samples):
    with wave.open(str(path), "wb") as output:
        output.setparams((1, 2, SAMPLE_RATE, 0, "NONE", "not compressed"))
        output.writeframes(struct.pack("<{}h".format(len(samples)), *samples))


def definitions(inputs):
    """Fixed truth labels/expectations; no estimator results are read here."""
    rows = []

    def add(identity, wav, truth, expected, reason=None, mutate=None, basis=""):
        capture = {
            "capture_id": identity, "evidence_kind": "synthetic_fixture",
            "wav": "inputs/" + wav,
            "sha256": digest(inputs / wav) if (inputs / wav).is_file() else "0" * 64,
            "capture": {
                "started_at_utc": occupancy.utc_text(AT - timedelta(seconds=2)),
                "ended_at_utc": occupancy.utc_text(AT - timedelta(seconds=1)),
                "continuous": True, "receive_path_verified": True,
                "gain_verified": True, "squelch_open": True, "muted": False,
                "source_status": "connected", "context_status": "verified",
                "context": copy.deepcopy(CONTEXT),
            },
            "label": {"value": truth, "independent_of_estimator": True,
                      "method": "controlled_fixture_oracle",
                      "basis": basis or "SYNTHETIC known-stimulus/invalid-observation oracle: " + identity},
            "fixture_expected": {"state": expected, "reason": reason},
        }
        if mutate:
            mutate(capture)
        rows.append(capture)

    def metadata(key, value):
        return lambda row: row["capture"].update({key: value})

    def time_shift(milliseconds):
        def apply(row):
            end = AT - timedelta(milliseconds=milliseconds)
            row["capture"].update({"ended_at_utc": occupancy.utc_text(end),
                                   "started_at_utc": occupancy.utc_text(end - timedelta(seconds=1))})
        return apply

    add("strong-tone", "strong-tone.wav", "busy", "busy",
        basis="SYNTHETIC oracle: an injected 1 kHz periodic triangle tone is present")
    add("noise-only", "noise-only.wav", "clear", "clear",
        basis="SYNTHETIC oracle: seeded low-level background noise; no injected activity")
    add("weak-tone-false-clear", "weak-tone.wav", "busy", "clear",
        basis="SYNTHETIC oracle: an injected weak 1 kHz tone is present, regardless of its RMS")
    add("uncertain-tone", "uncertain-tone.wav", "busy", "unknown", "energy_uncertainty_band",
        basis="SYNTHETIC oracle: a 1 kHz tone is present; estimator may abstain")
    add("freshness-boundary", "noise-only.wav", "clear", "clear", mutate=time_shift(5000))
    add("stale-by-one-ms", "noise-only.wav", "unknown", "unknown", "observation_stale", time_shift(5001))
    add("future-observation", "noise-only.wav", "unknown", "unknown", "observation_in_future", time_shift(-1))
    for identity, key, value, reason in (
        ("disconnected", "source_status", "disconnected", "source_disconnected_or_unavailable"),
        ("unsupported-context", "context_status", "unsupported", "context_unsupported_stale_or_missing"),
        ("stale-context", "context_status", "stale", "context_unsupported_stale_or_missing"),
        ("missing-context", "context_status", None, "context_unsupported_stale_or_missing"),
        ("gain-unverified", "gain_verified", False, "gain_verified_not_verified"),
        ("path-unverified", "receive_path_verified", False, "receive_path_verified_not_verified"),
        ("squelch-closed", "squelch_open", False, "squelch_open_not_verified"),
        ("input-muted", "muted", True, "input_muted_or_unknown"),
        ("input-gap", "continuous", False, "continuous_not_verified"),
    ):
        add(identity, "noise-only.wav", "unknown", "unknown", reason, metadata(key, value))
    add("wrong-route", "noise-only.wav", "unknown", "unknown", "context_mismatch",
        lambda row: row["capture"]["context"].update({"route_id": "WRONG-SYNTHETIC-route"}))
    add("wrong-frequency", "noise-only.wav", "unknown", "unknown", "context_mismatch",
        lambda row: row["capture"]["context"].update({"frequency_hz": 7200000}))
    add("duration-gap", "noise-only.wav", "unknown", "unknown", "capture_duration_mismatch",
        metadata("started_at_utc", occupancy.utc_text(AT - timedelta(seconds=3))))
    add("clipped-input", "clipped.wav", "busy", "unknown", "wav_clipped",
        basis="SYNTHETIC oracle: known tone plus clipping; invalid observation must abstain")
    add("silent-input", "silent.wav", "unknown", "unknown", "wav_silent_or_flatline")
    add("empty-input", "empty.wav", "unknown", "unknown", "wav_empty_or_too_short")
    add("missing-input", "deliberately-missing.wav", "unknown", "unknown", "wav_missing")
    add("wrong-hash", "noise-only.wav", "unknown", "unknown", "wav_hash_mismatch",
        lambda row: row.update({"sha256": "0" * 64}))
    add("truncated-input", "truncated.wav", "unknown", "unknown", "wav_truncated")
    return rows


def verify(path, require_checksums=True):
    manifest_path = path / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    retained = json.loads((path / "report.json").read_text())
    actual = occupancy.evaluate_manifest(manifest_path, AT)
    if manifest["fixture_provenance"]["generator_sha256"] != digest(Path(__file__)):
        raise ValueError("retained generator hash differs from current generator source")
    if actual != retained:
        raise ValueError("retained report differs from a fresh evaluation of exact inputs/code")
    if manifest["profile"] != PROFILE:
        raise ValueError("fixture profile differs from the predetermined profile")
    expected = {row["capture_id"]: row["fixture_expected"] for row in manifest["captures"]}
    counts = {state: 0 for state in occupancy.STATES}
    for row in actual["results"]:
        case = expected[row["capture_id"]]
        if row["state"] != case["state"]:
            raise ValueError("unexpected prediction: " + row["capture_id"])
        if case["reason"] and case["reason"] not in row["reasons"]:
            raise ValueError("missing rejection/uncertainty reason: " + row["capture_id"])
        if row["state"] == "unknown" and row["channel_clear"]:
            raise ValueError("unknown case improperly grants channel-clear")
        if row["channel_clear"] != (row["state"] == "clear" and row["capture_valid"]):
            raise ValueError("channel-clear validity invariant failed")
        counts[row["state"]] += 1
    summary = actual["by_evidence_kind"]["synthetic_fixture"]
    if (counts != {"busy": 1, "clear": 3, "unknown": 21}
            or summary["false_clear_count"] != 1 or summary["false_busy_count"] != 0
            or summary["rejected_capture_count"] != 20 or summary["rejected_label_count"] != 0
            or actual["by_evidence_kind"]["physical_receive"]["captures"] != 0):
        raise ValueError("fixture denominator/error-count regression")
    expected_matrix = {
        "busy": {"busy": 1, "clear": 1, "unknown": 2},
        "clear": {"busy": 0, "clear": 2, "unknown": 0},
        "unknown": {"busy": 0, "clear": 0, "unknown": 19},
    }
    if summary["confusion_matrix"] != expected_matrix:
        raise ValueError("independent truth/prediction matrix regression")
    # Reconcile raw labels/results independently of occupancy.summarize().
    truth_by_id = {row["capture_id"]: row["label"]["value"] for row in manifest["captures"]}
    cross_tab = {truth: {state: 0 for state in occupancy.STATES} for truth in occupancy.STATES}
    for row in actual["results"]:
        cross_tab[truth_by_id[row["capture_id"]]][row["state"]] += 1
    if cross_tab != expected_matrix:
        raise ValueError("raw-row independent reconciliation failed")
    if require_checksums:
        checksums = {}
        for line in (path / "SHA256SUMS").read_text().splitlines():
            expected_hash, name = line.split("  ", 1)
            candidate = (path / name).resolve()
            candidate.relative_to(path.resolve())
            if name in checksums or len(expected_hash) != 64:
                raise ValueError("invalid checksum manifest entry")
            checksums[name] = expected_hash
        actual_names = {item.relative_to(path).as_posix() for item in path.rglob("*")
                        if item.is_file() and item.name != "SHA256SUMS"}
        if set(checksums) != actual_names:
            raise ValueError("checksum manifest does not cover the exact retained file set")
        for name, expected_hash in checksums.items():
            if digest(path / name) != expected_hash:
                raise ValueError("retained file checksum mismatch: " + name)
    return actual


def generate(path):
    path.mkdir(parents=True, exist_ok=False)
    inputs = path / "inputs"
    inputs.mkdir()
    strong = triangle(500)
    clipped = strong[:]
    clipped[123] = 32767
    for name, samples in (
        ("strong-tone.wav", strong), ("weak-tone.wav", triangle(3)),
        ("uncertain-tone.wav", triangle(50)), ("noise-only.wav", noise()),
        ("clipped.wav", clipped), ("silent.wav", [0] * SAMPLE_RATE),
        ("empty.wav", []),
    ):
        write_wav(inputs / name, samples)
    (inputs / "truncated.wav").write_bytes((inputs / "strong-tone.wav").read_bytes()[:144])
    captures = definitions(inputs)
    manifest = {
        "schema_version": 1, "profile": PROFILE, "captures": captures,
        "fixture_provenance": {
            "scope": "SYNTHETIC ONLY; no devices or physical receive evidence",
            "evaluation_time_utc": occupancy.utc_text(AT),
            "generator_sha256": digest(Path(__file__)),
            "generator": "tools/ic7200-qualification/make-fixtures.py",
            "evaluator_sha256": digest(Path(occupancy.__file__)),
            "noise_generator": "LCG32: (1664525*x+1013904223) mod 2^32; ((x>>24)&127)-64",
            "noise_seed": NOISE_SEED,
            "tone_generator": "48-sample integer triangle; 1kHz at48kHz; steps500/50/3",
            "baseline_revision": "f72f39f2c6b1967efadaed74935472d019b4b66e",
        },
    }
    write_json(path / "manifest.json", manifest)
    report = occupancy.evaluate_manifest(path / "manifest.json", AT)
    write_json(path / "report.json", report)
    with (path / "cases.csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(("case", "independent_truth", "expected_prediction", "actual_prediction", "channel_clear", "reason"))
        for source, result in zip(captures, report["results"]):
            writer.writerow((source["capture_id"], source["label"]["value"], source["fixture_expected"]["state"],
                             result["state"], str(result["channel_clear"]).lower(), ";".join(result["reasons"])))
    rows = ["| Case | Known-stimulus truth | Prediction | Channel clear |", "| --- | --- | --- | --- |"]
    for source, result in zip(captures, report["results"]):
        rows.append("| {} | {} | {} | {} |".format(source["capture_id"], source["label"]["value"],
                                                   result["state"], str(result["channel_clear"]).lower()))
    readme = """# Retained SYNTHETIC occupancy fixtures

These are generated stimuli and metadata faults, not radio recordings or
physical/RF qualification. Evaluation is frozen at **2026-12-13T23:00:00Z**.
The fixed profile uses -100/-50/-30 dBFS floor/clear/busy thresholds and an
explicitly SYNTHETIC-only clear-support basis. Labels come from the recipes,
not measured energy or evaluator output. The 1 kHz uncertain and weak tones
are labeled busy because their known stimuli contain activity.

From the repository root, reproduce into a new directory:

```sh
python3 tools/ic7200-qualification/make-fixtures.py --output-dir /tmp/ic7200-fixtures-new
python3 tools/ic7200-qualification/make-fixtures.py --verify docs/testing/data/ic7200-receive-2026-12-13/fixtures
```

The generator refuses overwrite and uses only Python 3.8 standard-library
integer arithmetic for stimuli. `--verify` freshly evaluates retained bytes,
compares the report and explicitly checks expected states, unknown/clear
invariants, denominators, the independent confusion matrix and all retained
file checksums. Exact source,
profile, manifest and WAV hashes are retained. Changing the evaluator or
generator requires a new reviewed corpus/report, not silently updating hashes.
Reported RMS is normalized to nine decimal places; classification still uses
the full-precision measurement before reporting.

## Observed results

25 attempts: **1 busy, 3 clear, 21 unknown**. There are **20 rejected captures**
and no rejected labels. Physical capture count is **zero**. All unknowns have
`channel_clear=false`. The weak-tone case deliberately produces **one false
clear**; a simple energy threshold misses known low-energy activity. This is
a retained limitation, not a pass for a physical clear detector. Physical
profiles must keep clear support disabled until independently qualified.
Every report retains `transmit_authorized=false` and no production integration.

Confusion matrix (rows = independent truth; columns = prediction):

| Truth | Busy | Clear | Unknown |
| --- | ---: | ---: | ---: |
| Busy | 1 | 1 | 2 |
| Clear | 0 | 2 | 0 |
| Unknown | 0 | 0 | 19 |

## Cases

""" + "\n".join(rows) + "\n"
    (path / "README.md").write_text(readme, encoding="utf-8")
    verify(path, require_checksums=False)
    names = sorted(item for item in path.rglob("*") if item.is_file())
    (path / "SHA256SUMS").write_text("".join("{}  {}\n".format(digest(item), item.relative_to(path).as_posix()) for item in names), encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--output-dir", type=Path)
    group.add_argument("--verify", type=Path)
    args = parser.parse_args()
    try:
        if args.verify:
            verify(args.verify)
            print("Verified retained SYNTHETIC fixtures, counts and channel-clear invariants")
        else:
            output = args.output_dir or DEFAULT
            generate(output)
            print("Generated and verified SYNTHETIC fixtures: " + str(output))
    except (ValueError, OSError, KeyError) as error:
        parser.exit(2, "make-fixtures: {}\n".format(error))


if __name__ == "__main__":
    main()
