#!/usr/bin/env python3
"""Evaluate labeled, bounded PCM WAV captures without opening a radio/audio device.

Python 3.8 standard library only. See README.md for the manifest contract,
independent labeling procedure, limits and reproducible evaluation commands.
This bench tool measures tuned demodulated AUDIO energy, not calibrated RF
occupancy. Its historical channel_clear signal never authorizes transmission.
"""

import argparse
import array
import hashlib
import io
import json
import math
from pathlib import Path
import sys
import wave
from datetime import datetime, timezone

VERSION = "ic7200-audio-energy-v1"
STATES = ("busy", "clear", "unknown")
KINDS = ("physical_receive", "synthetic_fixture")
MAX_WAV_BYTES = 64 * 1024 * 1024
MAX_MANIFEST_BYTES = 1024 * 1024
MAX_DURATION_SECONDS = 120
CLIP_ABS_SAMPLE = 32760
CONTEXT_KEYS = (
    "receiver_id", "route_id", "frequency_hz", "mode", "passband_hz", "gain_profile",
)


class CaptureRejected(ValueError):
    def __init__(self, reason, digest):
        super().__init__(reason)
        self.digest = digest


def canonical_hash(value):
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"),
                         allow_nan=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def timestamp(value):
    if not isinstance(value, str):
        raise ValueError("timestamp must be an RFC3339 string with a timezone")
    result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if result.tzinfo is None or result.utcoffset() is None:
        raise ValueError("timestamp must include a timezone")
    return result.astimezone(timezone.utc)


def utc_text(value):
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def number(value, name):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError("profile {} must be a finite number".format(name))
    return value


def validate_profile(profile):
    if not isinstance(profile, dict) or profile.get("estimator") != VERSION:
        raise ValueError("profile must select estimator " + VERSION)
    if not isinstance(profile.get("profile_id"), str) or not profile["profile_id"].strip():
        raise ValueError("profile_id is required")
    keys = (
        "silence_floor_dbfs", "clear_below_dbfs", "busy_above_dbfs",
        "min_duration_ms", "max_age_ms", "duration_tolerance_ms",
    )
    for key in keys:
        number(profile.get(key), key)
    if not (-120 <= profile["silence_floor_dbfs"] < profile["clear_below_dbfs"]
            < profile["busy_above_dbfs"] <= 0):
        raise ValueError("thresholds must satisfy -120 <= silence < clear < busy <= 0")
    if not (0 < profile["min_duration_ms"] <= MAX_DURATION_SECONDS * 1000
            and profile["max_age_ms"] >= 0 and profile["duration_tolerance_ms"] >= 0):
        raise ValueError("duration/freshness limits are invalid")
    for key in ("sample_rate_hz", "channels", "channel"):
        if isinstance(profile.get(key), bool) or not isinstance(profile.get(key), int):
            raise ValueError("profile {} must be an integer".format(key))
    if not (8000 <= profile["sample_rate_hz"] <= 192000
            and profile["channels"] in (1, 2)
            and 0 <= profile["channel"] < profile["channels"]):
        raise ValueError("unsupported sample format/channel profile")
    expected = profile.get("expected_context")
    if not isinstance(expected, dict) or set(expected) != set(CONTEXT_KEYS):
        raise ValueError("expected_context must contain exactly: " + ", ".join(CONTEXT_KEYS))
    for key in ("receiver_id", "route_id", "mode", "gain_profile"):
        if not isinstance(expected[key], str) or not expected[key].strip():
            raise ValueError("context {} must be a nonempty string".format(key))
    for key in ("frequency_hz", "passband_hz"):
        if isinstance(expected[key], bool) or not isinstance(expected[key], int) or expected[key] <= 0:
            raise ValueError("context {} must be a positive integer".format(key))
    if not isinstance(profile.get("clear_assessment_supported"), bool):
        raise ValueError("clear_assessment_supported must be explicit true/false")
    basis = profile.get("clear_support_basis")
    if profile["clear_assessment_supported"] and (not isinstance(basis, str) or not basis.strip()):
        raise ValueError("enabled clear assessment requires an external qualification basis")
    return profile


def read_manifest(path):
    path = Path(path)
    raw = path.read_bytes()
    if len(raw) > MAX_MANIFEST_BYTES:
        raise ValueError("manifest exceeds 1 MiB limit")
    manifest = json.loads(raw)
    if (not isinstance(manifest, dict) or isinstance(manifest.get("schema_version"), bool)
            or manifest.get("schema_version") != 1):
        raise ValueError("manifest schema_version must be 1")
    validate_profile(manifest.get("profile"))
    rows = manifest.get("captures")
    if not isinstance(rows, list) or not rows:
        raise ValueError("captures must be a nonempty list")
    ids = set()
    for row in rows:
        if not isinstance(row, dict) or row.get("evidence_kind") not in KINDS:
            raise ValueError("each capture must identify physical_receive or synthetic_fixture")
        identity = row.get("capture_id")
        if not isinstance(identity, str) or not identity.strip() or identity in ids:
            raise ValueError("capture IDs must be nonempty and unique")
        ids.add(identity)
    return manifest, hashlib.sha256(raw).hexdigest()


def wav_metrics(root, capture, profile):
    """Return hash/metrics; reject escaping paths, changed bytes and sample faults."""
    name = capture.get("wav")
    if not isinstance(name, str) or not name or Path(name).is_absolute():
        raise ValueError("wav_path_invalid")
    candidate = (root / name).resolve()
    try:
        candidate.relative_to(root.resolve())
    except ValueError:
        raise ValueError("wav_path_outside_manifest")
    if candidate.stat().st_size > MAX_WAV_BYTES:
        raise ValueError("wav_too_large")
    raw = candidate.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if digest != capture.get("sha256"):
        raise CaptureRejected("wav_hash_mismatch", digest)
    try:
        return digest, signal_metrics(raw, profile)
    except (ValueError, OSError, EOFError, wave.Error) as error:
        reason = str(error) if isinstance(error, ValueError) else "wav_unreadable"
        raise CaptureRejected(reason, digest)


def signal_metrics(raw, profile):
    """Compute audio-only statistics after bytes/hash/path checks."""
    with wave.open(io.BytesIO(raw), "rb") as wav:
        if (wav.getcomptype() != "NONE" or wav.getsampwidth() != 2
                or wav.getframerate() != profile["sample_rate_hz"]
                or wav.getnchannels() != profile["channels"]):
            raise ValueError("wav_format_mismatch")
        frames = wav.getnframes()
        duration = frames / wav.getframerate()
        if duration > MAX_DURATION_SECONDS:
            raise ValueError("wav_duration_limit")
        data = wav.readframes(frames)
        if len(data) != frames * wav.getnchannels() * 2:
            raise ValueError("wav_truncated")
        if not frames or duration * 1000 < profile["min_duration_ms"]:
            raise ValueError("wav_empty_or_too_short")
    samples = array.array("h")
    samples.frombytes(data)
    if sys.byteorder != "little":
        samples.byteswap()
    selected = samples[profile["channel"]::profile["channels"]]
    clip_count = sum(abs(value) >= CLIP_ABS_SAMPLE for value in selected)
    if clip_count:
        raise ValueError("wav_clipped")
    if max(selected) - min(selected) < 2:
        raise ValueError("wav_silent_or_flatline")
    square_mean = sum(value * value for value in selected) / len(selected)
    rms_dbfs = 10 * math.log10(square_mean / (32768 * 32768))
    mean = sum(selected) / len(selected)
    dc_ratio = mean * mean / square_mean
    if dc_ratio >= 0.95:
        raise ValueError("wav_dc_dominated")
    if rms_dbfs <= profile["silence_floor_dbfs"]:
        raise ValueError("wav_below_valid_signal_floor")
    return {
        "frames": frames, "duration_ms": duration * 1000,
        "rms_dbfs": rms_dbfs, "peak_fraction": max(abs(v) for v in selected) / 32768,
        "dc_energy_fraction": dc_ratio, "clipped_samples": clip_count,
    }


def evaluate_capture(root, capture, profile, at):
    """Prediction never consults the independent label, including its value."""
    result = {
        "capture_id": capture["capture_id"], "evidence_kind": capture["evidence_kind"],
        "state": "unknown", "channel_clear": False, "capture_valid": False,
        "reasons": [], "observation_age_ms": None, "signal": None,
        "wav_sha256": None, "expected_wav_sha256": capture.get("sha256"),
    }
    reasons = result["reasons"]
    metadata = capture.get("capture")
    if not isinstance(metadata, dict):
        reasons.append("capture_metadata_missing")
        return result
    try:
        start, end = timestamp(metadata.get("started_at_utc")), timestamp(metadata.get("ended_at_utc"))
        age = (at - end).total_seconds() * 1000
        result["observation_age_ms"] = age
        result["observed_at_utc"] = utc_text(end)
        if start > end:
            reasons.append("capture_time_reversed")
        if age < 0:
            reasons.append("observation_in_future")
        elif age > profile["max_age_ms"]:
            reasons.append("observation_stale")
    except (ValueError, TypeError, OverflowError):
        start = end = None
        reasons.append("capture_timestamp_invalid")
    for key in ("continuous", "receive_path_verified", "gain_verified", "squelch_open"):
        if metadata.get(key) is not True:
            reasons.append(key + "_not_verified")
    if metadata.get("muted") is not False:
        reasons.append("input_muted_or_unknown")
    if metadata.get("source_status") != "connected":
        reasons.append("source_disconnected_or_unavailable")
    if metadata.get("context_status") != "verified":
        reasons.append("context_unsupported_stale_or_missing")
    if metadata.get("context") != profile["expected_context"]:
        reasons.append("context_mismatch")
    try:
        digest, metrics = wav_metrics(root, capture, profile)
        result["wav_sha256"], result["signal"] = digest, metrics
        if start is not None and end is not None:
            elapsed = (end - start).total_seconds() * 1000
            if abs(elapsed - metrics["duration_ms"]) > profile["duration_tolerance_ms"]:
                reasons.append("capture_duration_mismatch")
    except FileNotFoundError:
        reasons.append("wav_missing")
    except CaptureRejected as error:
        result["wav_sha256"] = error.digest
        reasons.append(str(error))
    except (ValueError, OSError, EOFError, wave.Error) as error:
        reasons.append(str(error) if isinstance(error, ValueError) else "wav_unreadable")
    if reasons:
        return result
    result["capture_valid"] = True
    energy = result["signal"]["rms_dbfs"]
    if energy >= profile["busy_above_dbfs"]:
        result["state"] = "busy"
    elif energy <= profile["clear_below_dbfs"]:
        if profile["clear_assessment_supported"]:
            result["state"], result["channel_clear"] = "clear", True
        else:
            reasons.append("clear_assessment_not_qualified")
    else:
        reasons.append("energy_uncertainty_band")
    return result


def independent_label(capture):
    label = capture.get("label")
    if not isinstance(label, dict) or label.get("value") not in STATES:
        return None, "label_missing_or_invalid"
    if label.get("independent_of_estimator") is not True:
        return None, "label_not_independent"
    expected_method = "independent_receive_review" if capture["evidence_kind"] == "physical_receive" else "controlled_fixture_oracle"
    if label.get("method") != expected_method:
        return None, "label_method_kind_mismatch"
    if not isinstance(label.get("basis"), str) or not label["basis"].strip():
        return None, "label_basis_missing"
    return {"value": label["value"], "method": label["method"], "basis": label["basis"]}, None


def summarize(rows):
    matrix = {truth: {prediction: 0 for prediction in STATES} for truth in STATES}
    predictions = {key: 0 for key in STATES}
    labels = {key: 0 for key in STATES}
    reasons = {}
    for row in rows:
        predictions[row["state"]] += 1
        for reason in row["reasons"]:
            reasons[reason] = reasons.get(reason, 0) + 1
        if row["label"] is not None:
            truth = row["label"]["value"]
            labels[truth] += 1
            matrix[truth][row["state"]] += 1
    return {
        "captures": len(rows), "prediction_counts": predictions, "label_counts": labels,
        "confusion_matrix": matrix,
        "rejected_capture_count": sum(not row["capture_valid"] for row in rows),
        "rejected_label_count": sum(row["label"] is None for row in rows),
        "false_clear_count": matrix["busy"]["clear"] + matrix["unknown"]["clear"],
        "false_busy_count": matrix["clear"]["busy"],
        "known_label_error_count": matrix["busy"]["clear"] + matrix["clear"]["busy"],
        "abstention_count": predictions["unknown"], "reasons": reasons,
    }


def evaluate_manifest(path, at):
    path = Path(path)
    manifest, digest = read_manifest(path)
    if at.tzinfo is None:
        raise ValueError("evaluation time must include a timezone")
    rows = []
    for capture in manifest["captures"]:
        row = evaluate_capture(path.parent, capture, manifest["profile"], at)
        # Classification above uses full precision. Normalize only the reported
        # value to avoid platform libm last-bit differences in retained JSON.
        if row["signal"] is not None:
            row["signal"]["rms_dbfs"] = round(row["signal"]["rms_dbfs"], 9)
        row["label"], row["label_error"] = independent_label(capture)
        rows.append(row)
    return {
        "schema_version": 1, "estimator": VERSION,
        "scope": "tuned_demodulated_audio_proxy", "production_integration": False,
        "transmit_authorized": False, "evaluated_at_utc": utc_text(at),
        "manifest_sha256": digest, "profile_sha256": canonical_hash(manifest["profile"]),
        "evaluator_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "profile": manifest["profile"],
        "implementation_limits": {"max_wav_bytes": MAX_WAV_BYTES,
                                  "max_duration_seconds": MAX_DURATION_SECONDS,
                                  "clip_abs_sample": CLIP_ABS_SAMPLE,
                                  "reported_rms_decimal_places": 9,
                                  "classification_uses_unrounded_rms": True,
                                  "dc_energy_fraction_rejection": 0.95},
        "by_evidence_kind": {
            kind: summarize([row for row in rows if row["evidence_kind"] == kind])
            for kind in KINDS
        },
        "results": rows,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--at", required=True, help="RFC3339 evaluation time; freezes age/replay semantics")
    parser.add_argument("--output", type=Path, help="report file (default: stdout); refuses overwrite")
    args = parser.parse_args()
    try:
        report = evaluate_manifest(args.manifest, timestamp(args.at))
        text = json.dumps(report, indent=2, sort_keys=True, allow_nan=False) + "\n"
        if args.output:
            with args.output.open("x", encoding="utf-8") as stream:
                stream.write(text)
        else:
            sys.stdout.write(text)
    except (ValueError, OSError, KeyError, TypeError, json.JSONDecodeError) as error:
        parser.exit(2, "occupancy: {}\n".format(error))


if __name__ == "__main__":
    main()
