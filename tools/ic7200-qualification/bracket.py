"""One attended input-only attempt with two MCP records. See bench.md."""
import argparse
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import uuid

import capture
import observe
from occupancy import timestamp

LEVELS = ("level:AF", "level:RF", "level:AGC", "level:SQL")
FIELDS = ("frequency_hz", "mode", "passband_hz")
MAX_SECONDS = 2.0


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read(client, name, **kwargs):
    result = observe.observe_call(client, name, kwargs, MAX_SECONDS)
    assessment = result["assessment"]
    require(assessment["valid_for_use"], name + ": " + assessment["reason"])
    return assessment["usable_values"], result["request_started_utc"]


def snapshot(client, panel):
    manual = json.loads(panel.read_text())
    for key in ("receiver_id", "route_id", "usb_level", "firmware", "inhibit_evidence"):
        require(isinstance(manual.get(key), str) and manual[key].strip(), "missing " + key)
    for key in ("inhibit_verified", "squelch_open", "path_verified", "unmuted"):
        require(manual.get(key) is True, "operator verification missing: " + key)
    require(manual["route_id"].startswith("hw:"), "expected a direct ALSA input")
    catalog, _ = read(client, "radio_get_controls")
    capabilities, _ = read(client, "radio_get_capabilities")
    require(catalog == capabilities["controls"], "catalog mismatch")
    dump = capabilities["backend_dump"].splitlines()
    require("Caps dump for model: 3061" in dump and any(
        line.split()[:4] == ["Hamlib", "version:", "Hamlib", "4.7.2"] for line in dump),
        "expected pinned IC-7200 backend")
    ids = {d["control_id"]: d for d in catalog}
    require(len(ids) == len(catalog) and all(d["writable"] is False for d in catalog),
            "invalid or writable catalog")
    require(ids["ptt"].get("read_reason") == "ptt_route_disabled", "PTT profile mismatch")
    require(all(ids[k]["readable"] is True for k in LEVELS + FIELDS),
            "required getter unavailable")
    values = {}
    times = []
    for key in LEVELS:
        tagged, started = read(client, "radio_get_control", control_id=key)
        value = tagged["value"]
        require(tagged["type"] == "number" and type(value) in (int, float)
                and math.isfinite(value), "invalid " + key)
        for bound, sign in (("minimum", 1), ("maximum", -1)):
            limit = ids[key].get(bound)
            require(limit is None or sign * (value - limit) >= 0, "outside " + bound)
        values[key] = value
        times.append(started)
    state, started = read(client, "radio_get_state")
    times.append(started)
    require(state["ptt_asserted"] is None and
            state["field_error_codes"]["ptt_asserted"] == "readback_unavailable"
            and state["state_revision"] == 0, "unexpected PTT or revision")
    require(type(state["frequency_hz"]) is int and state["frequency_hz"] > 0
            and type(state["passband_hz"]) is int and state["passband_hz"] > 0
            and state["mode"] in ids["mode"]["enum_values"], "invalid receiver state")
    values.update({k: state[k] for k in FIELDS})
    return dict(panel=manual, values=values, request_times=times, finished=observe.utc_now(),
                unsupported={k: d.get("read_reason", "unknown") for k, d in ids.items()
                             if not d["readable"]}, field_errors=state.get("field_errors", {}))


def context(record):
    pre, post, clip = record["before"], record["after"], record["clip"]
    require(clip["completed"] is True and clip["continuous"] is True, "recorder failure")
    require(set(pre["values"]) == set(LEVELS + FIELDS), "missing CAT fields")
    require(pre["values"] == post["values"] and pre["panel"] == post["panel"]
            and pre["unsupported"] == post["unsupported"], "receiver context changed")
    require(pre["panel"]["route_id"] == record["device"], "route mismatch")
    start, end = timestamp(clip["started_at_utc"]), timestamp(clip["ended_at_utc"])
    times = [timestamp(t) for t in pre["request_times"] + [pre["finished"]]]
    times += [start, end]
    times += [timestamp(t) for t in post["request_times"] + [post["finished"]]]
    require(len(pre["request_times"]) == len(post["request_times"]) == len(LEVELS) + 1
            and times == sorted(times), "invalid time order")
    ages = [(start - times[0]).total_seconds(), (times[-1] - end).total_seconds()]
    require(max(ages) <= MAX_SECONDS, "stale CAT bracket")
    return ages


def attempt(client, path, panel, seconds, record):
    record.update(channel_clear=False, valid=False)

    def save():
        temp = path / ".receipt"
        temp.write_text(json.dumps(record, indent=2) + "\n")
        temp.replace(path / "attempt.json")

    save()
    try:
        record["before"] = snapshot(client, panel)
        record["device"] = record["before"]["panel"]["route_id"]
        age = timestamp(observe.utc_now()) - timestamp(record["before"]["request_times"][0])
        require(0 <= age.total_seconds() <= MAX_SECONDS, "stale before capture")
        save()
        target = path / "input"
        recorder = subprocess.run([sys.executable, str(Path(capture.__file__).resolve()),
            "--output", str(target), "--seconds", str(seconds), "--clips", "1",
            "--device", record["device"]], stdin=subprocess.DEVNULL,
            timeout=seconds + 15, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        record["recorder_exit"] = recorder.returncode
        index = target / "capture-index.json"
        if index.exists():
            receipt = json.loads(index.read_text())
            record["clip"] = receipt["clips"][0]
            record["device"] = receipt["device"]
        record["after"] = snapshot(client, panel)
        require(recorder.returncode == 0, "capture failed")
        record["bracket_seconds"] = context(record)
        record["valid"] = True
    except (OSError, ValueError, TypeError, KeyError, IndexError, subprocess.SubprocessError,
            observe.TransportFailure) as error:
        record["failure"] = str(error)
    finally:
        record["finished"] = observe.utc_now()
        save()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--attended-inhibited", action="store_true", required=True)
    for key in ("linkwise", "panel", "output"):
        p.add_argument("--" + key, type=Path, required=True)
    p.add_argument("--expected-sha256", required=True)
    p.add_argument("--seconds", type=int, choices=range(1, 31), default=5)
    p.add_argument("--rigctld-address", default="127.0.0.1:4532")
    p.add_argument("--session", required=True)
    p.add_argument("--condition", required=True)
    args = p.parse_args()
    os.umask(0o077)
    binary = args.linkwise.resolve(strict=True)
    if observe.file_sha256(binary) != args.expected_sha256:
        p.error("binary pin mismatch")
    env = observe.controlled_environment(observe.loopback_address(args.rigctld_address))
    args.output.mkdir(mode=0o700)
    record = dict(session=args.session, condition=args.condition, capture_id=str(uuid.uuid4()),
                  evidence_kind="physical_receive", linkwise_sha256=args.expected_sha256,
                  tool_sha256={Path(f).name: observe.file_sha256(f)
                               for f in (__file__, observe.__file__, capture.__file__)})
    client = observe.MCP(binary, env, 6)
    try:
        init = client.request("initialize", dict(protocolVersion="2025-06-18", capabilities={},
                              clientInfo=dict(name="bracket", version="1")))
        require("result" in init, "MCP initialization failed")
        client.send(dict(jsonrpc="2.0", method="notifications/initialized"))
        attempt(client, args.output, args.panel, args.seconds, record)
    finally:
        client.close()
    print(args.output / "attempt.json")
    return 0 if record["valid"] else 1


if __name__ == "__main__":
    sys.exit(main())
