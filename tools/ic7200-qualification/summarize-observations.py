#!/usr/bin/env python3
"""Extract a public, allowlisted CAT summary from private observer receipts.

Requires Python 3.8+ standard library only. No network or device access.
Usage from the repository root (use actual private receipt paths):
  python3 tools/ic7200-qualification/summarize-observations.py \
    --valid VALID_OBSERVATIONS_JSON --disconnect DISCONNECT_OBSERVATIONS_JSON \
    --output NEW_PUBLIC_CAT_SUMMARY_JSON

The output must not exist. This deliberately excludes binary/device paths,
raw capability dumps, raw RPC IDs, environment endpoints, stderr and arbitrary
metadata. It retains source-byte hashes, binary provenance, allowlisted CAT
values/descriptors, request times/ages and raw field/API errors when they pass
privacy screening. Screened diagnostics are explicitly omitted, never changed
to successes. Review the generated JSON before public release. This is an
evidence extraction, not an additional radio/firmware or RF qualification.
"""

import argparse
import hashlib
import json
from pathlib import Path
import re

import observe

STATE_FIELDS = (
    "frequency_hz", "mode", "passband_hz", "ptt_asserted", "rf_power_fraction",
    "observed_at_utc", "state_revision",
)
DESCRIPTOR_FIELDS = (
    "supported", "readable", "writable", "value_type", "minimum", "maximum",
    "enum_values", "access_class", "side_effect_class",
)
PRIVATE = re.compile(
    r"/(?:Users|home|private|dev)/|(?:\b\d{1,3}\.){3}\d{1,3}\b|"
    r"\b(?:[A-Fa-f0-9]{2}:){5}[A-Fa-f0-9]{2}\b|"
    r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b|"
    r"IC-7200_[0-9]+|ttyUSB[0-9]+"
)


def public_text(value):
    if not isinstance(value, str):
        return value
    if PRIVATE.search(value):
        return "[private diagnostic omitted; exact source receipt hash retained]"
    return value


def public_state(state):
    if not isinstance(state, dict):
        return None
    result = {key: state[key] for key in STATE_FIELDS if key in state}
    result["field_errors"] = {key: public_text(value)
                              for key, value in state.get("field_errors", {}).items()
                              if key in STATE_FIELDS}
    return result


def assessment(record):
    source = record.get("assessment", {})
    return {key: source.get(key) for key in ("valid_for_use", "reason", "response_age_ms")}


def observation(record, state=False):
    envelope = observe.api_envelope(record.get("raw_response")) or {}
    values = record.get("assessment", {}).get("usable_values")
    return {
        "request_started_utc": record.get("request_started_utc"),
        "response_ended_utc": record.get("response_ended_utc"),
        "elapsed_ms": record.get("elapsed_ms"), "assessment": assessment(record),
        "api_status": envelope.get("status"),
        "api_errors": [public_text(error) for error in envelope.get("errors", [])],
        "transport_error": public_text(record.get("transport_error")),
        "usable_values": public_state(values) if state else values,
        "channel_clear_allowed": record.get("channel_clear_allowed"),
        "occupancy_outcome": record.get("occupancy_outcome"),
    }


def bounds(values):
    values = [value for value in values if value is not None]
    return {"minimum": min(values), "maximum": max(values)} if values else None


def extract(path, role):
    raw = path.read_bytes()
    source = json.loads(raw)
    if source.get("mode") != "hardware":
        raise ValueError("public CAT extraction expects hardware observer receipts")
    metadata = source["metadata"]
    inventory = []
    for row in source.get("control_inventory", []):
        descriptor = row.get("descriptor")
        item = {
            "control_id": row["control_id"], "read_attempted": row.get("read_attempted"),
            "hardware_freshness_independently_verified": row.get("hardware_freshness_independently_verified"),
            "descriptor": {key: descriptor.get(key) for key in DESCRIPTOR_FIELDS}
                          if isinstance(descriptor, dict) else None,
        }
        if row.get("observation"):
            item["observation"] = observation(row["observation"])
        else:
            item["status"] = row.get("status")
        inventory.append(item)
    samples = []
    for row in source.get("samples", []):
        item = observation(row, state=True)
        item["sample_index"] = row.get("sample_index")
        samples.append(item)
    usable = [row for row in samples if row["assessment"]["valid_for_use"] is True]
    unavailable = [row for row in samples if row["assessment"]["valid_for_use"] is not True]
    statuses = {}
    for row in samples:
        reason = row["assessment"]["reason"]
        statuses[reason] = statuses.get(reason, 0) + 1
    result = {
        "role": role, "source_receipt_sha256": hashlib.sha256(raw).hexdigest(),
        "recorded_observer_sha256": source.get("observer_sha256"),
        "started_utc": source["started_utc"], "completed_utc": source["completed_utc"],
        "terminal_error": public_text(source.get("terminal_error")),
        "candidate": {"commit": metadata.get("candidate_commit"),
                      "binary_sha256": source["binary"].get("sha256"),
                      "version_output": public_text(source["binary"].get("version_output"))},
        "hardware": {
            "transceiver": public_text(metadata.get("transceiver")),
            "firmware_status": metadata.get("firmware", {}).get("status"),
            "firmware_reason": public_text(metadata.get("firmware", {}).get("reason")),
            "hamlib_version": metadata.get("hamlib_version"),
            "backend_model_id": metadata.get("backend_model_id"),
            "independent_physical_interlock": public_text(metadata.get("hardware_transmit_inhibit", {}).get("independent_physical_interlock")),
        },
        "control_inventory": inventory, "samples": samples,
        "summary": {
            "samples": len(samples), "timestamp_usable_partial_snapshots": len(usable),
            "unusable_samples": len(unavailable), "assessment_reason_counts": statuses,
            "usable_latency_ms": bounds([row["elapsed_ms"] for row in usable]),
            "usable_response_age_ms": bounds([row["assessment"]["response_age_ms"] for row in usable]),
            "failed_samples_with_usable_values": sum(row["usable_values"] is not None for row in unavailable),
            "all_channel_clear_withheld": all(row["channel_clear_allowed"] is False for row in samples),
            "all_occupancy_unknown": all(row["occupancy_outcome"] == "unknown" for row in samples),
        },
        "latest_usable_state": public_state(source.get("latest_usable_state")),
        "ptt_observation": observation(source["ptt_observation"]) if source.get("ptt_observation") else None,
    }
    # Catch identifiers in typed/text values too, not just known diagnostic fields.
    encoded = json.dumps(result)
    if PRIVATE.search(encoded):
        raise ValueError("private identifier remains in selected public fields; review required")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--valid", required=True, type=Path)
    parser.add_argument("--disconnect", required=True, type=Path)
    parser.add_argument("--final", type=Path, help="optional final hardware validation receipt")
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    try:
        result = {
            "schema_version": 1, "scope": "receive_only_CAT_characterization",
            "extractor_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            "extraction_parser_sha256": hashlib.sha256(Path(observe.__file__).read_bytes()).hexdigest(),
            "extraction_parser_scope": "current api_envelope parser dependency, not retrospective observer provenance",
            "runs": [extract(args.valid, "steady_hardware_readback"),
                     extract(args.disconnect, "backend_process_disconnect_recovery")],
            "limits": ["Server response age is not independently verified per-field hardware freshness.",
                       "No physical USB removal, independent interlock, RF output or PTT release qualification is implied.",
                       "RFPOWER and receive-mode meter values are not measured transmitter output.",
                       "VFO/PTT unsupported results and raw public-safe field/API errors are retained.",
                       "No raw RPC IDs, private host/device paths, endpoints or arbitrary metadata are published."],
        }
        if args.final:
            result["runs"].append(extract(args.final, "final_hardware_validation"))
        with args.output.open("x", encoding="utf-8") as stream:
            json.dump(result, stream, indent=2, sort_keys=True, allow_nan=False)
            stream.write("\n")
    except (ValueError, OSError, KeyError, TypeError) as error:
        parser.exit(2, "summarize-observations: {}\n".format(error))


if __name__ == "__main__":
    main()
