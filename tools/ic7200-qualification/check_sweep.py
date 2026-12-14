"""Compare one full IC-7200 observation with the retained baseline. See observe.md."""
import argparse
import csv
import json
import math
from pathlib import Path

import observe

BASE = Path(__file__).resolve().parents[2] / "docs/testing/data/ic7200-receive-2026-12-14"
CONDITIONAL = {"function:MON", "function:TONE", "function:TSQL"}
SPLIT = {"split_frequency_hz", "split_mode"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def checked(record):
    assessment = record["assessment"]
    envelope = observe.api_envelope(record["raw_response"])
    require(assessment["valid_for_use"] and envelope and envelope["status"] == "ok"
            and assessment["usable_values"] == envelope["data"], record["tool"])
    return envelope["data"]


def validate_value(desc, tagged):
    key = desc["control_id"]
    kind, value = tagged["type"], tagged["value"]
    require(kind == desc["value_type"], key + " type mismatch")
    if kind == "boolean":
        require(type(value) is bool, key)
    elif kind == "mode":
        require(value and value in desc["enum_values"], key)
    elif kind == "mode_passband":
        require(isinstance(value["mode"], str) and value["mode"].strip()
                and value["mode"].lower() != "none"
                and type(value["passband_hz"]) is int and value["passband_hz"] > 0, key)
    else:
        require(type(value) in (float, int) and math.isfinite(value), key)
        if kind in ("frequency_hz", "passband_hz"):
            require(type(value) is int and value > 0, key)
        if key in ("rf_power_fraction", "level:RFPOWER"):
            require(0 <= value <= 1, key)
        for bound, sign in (("minimum", 1), ("maximum", -1)):
            limit = desc[bound]
            require(limit is None or sign * (value - limit) >= 0, key + " outside " + bound)


def check(report):
    with (BASE / "controls.csv").open() as source:
        baseline = {row["control_id"]: row for row in csv.DictReader(source)}
    require(not report.get("terminal_error") and report["server_exit_code"] == 0, "server failure")
    require(report["forced_environment"]["LINKWISE_RADIO_WRITES"] == "false"
            and report["forced_environment"]["LINKWISE_ENABLED_HAMLIB_CONTROLS"] == "",
            "writes enabled")
    discovery = report["discovery"]
    radio_reads = {tool["name"] for page in discovery["tools_list"]
                   for tool in page["result"]["tools"] if tool["name"].startswith("radio_")
                   and tool.get("annotations", {}).get("readOnlyHint")}
    require(radio_reads == observe.READ_TOOLS, "unexpected radio tool set")
    catalog = checked(discovery["radio_get_controls"])
    require(catalog == checked(discovery["radio_get_capabilities"])["controls"], "catalog mismatch")
    by_id = {d["control_id"]: d for d in catalog}
    require(len(catalog) == len(by_id) and set(by_id) == set(baseline),
            "duplicate or changed catalog: " + str(sorted(set(by_id) ^ set(baseline))))
    results = {}
    for item in report["control_inventory"]:
        key = item["control_id"]
        desc = by_id[key]
        require(key not in results and desc == item["descriptor"] and not desc["writable"], key)
        require(desc["readable"] == item["read_attempted"], key + " coverage")
        if not desc["readable"]:
            reason = ("ptt_route_disabled" if key == "ptt" else
                      "backend_getter_missing" if key == "function:ARO" or key.startswith("parameter:")
                      else "not_advertised" if baseline[key]["assessment"] == "unreadable" else None)
            require(reason and desc.get("read_reason") == reason, key + " lost coverage")
            results[key] = desc["read_reason"]
            continue
        record = item["observation"]
        require(record["arguments"] == {"control_id": key}, key)
        if record["assessment"]["valid_for_use"]:
            tagged = checked(record)
            if baseline[key]["type"]:
                require(tagged["type"] == baseline[key]["type"], key + " changed type")
            validate_value(desc, tagged)
            results[key] = "returned"
        else:
            envelope = observe.api_envelope(record["raw_response"])
            require(envelope and envelope["data"] is None and (
                (key in CONDITIONAL and envelope["status"] == "failed"
                 and envelope.get("error_code") == "command_rejected"
                 and envelope.get("hamlib_status") == -9)
                or (key in SPLIT and envelope["status"] == "unavailable"
                    and envelope.get("error_code") == "missing_value")), key + " unexpected failure")
            results[key] = envelope["error_code"]
    require(set(results) == set(by_id), "incomplete sweep")
    require(report["samples"] and report["latest_usable_state"] == checked(report["samples"][-1]),
            "no current state")
    for sample in report["samples"]:
        state = checked(sample)
        require(state["ptt_asserted"] is None
                and state["field_error_codes"]["ptt_asserted"] == "readback_unavailable"
                and state["state_revision"] == 0, "PTT or revision")
        for key in ("frequency_hz", "mode", "passband_hz", "rf_power_fraction"):
            validate_value(by_id[key], {"type": by_id[key]["value_type"], "value": state[key]})
    require(observe.ptt_health_effect(report["ptt_observation"]) ==
            "ptt_readback_unavailable_rprt_minus_11", "unexpected PTT result")
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(check(json.loads(args.report.read_text())), indent=2, sort_keys=True))
    except (KeyError, TypeError, ValueError, OSError) as error:
        parser.exit(1, "Sweep failed: " + str(error) + "\n")
