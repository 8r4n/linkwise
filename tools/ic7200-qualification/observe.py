#!/usr/bin/env python3
"""Observe an IC-7200 qualification backend only through Linkwise's read tools.

Python 3.8+ standard library; Linux/macOS. See observe.md for invocation and
limits. This client never starts rigctld, opens a serial/audio device, or calls
a write/PTT tool. Hardware mode is explicit and does not establish a physical
transmit interlock. The caller must establish the qualification boundary first.
"""
import argparse
import datetime as dt
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import queue
import re
import subprocess
import sys
import threading
import time

READ_TOOLS = frozenset(("radio_get_state", "radio_get_capabilities",
                        "radio_get_controls", "radio_get_control",
                        "radio_get_ptt_state"))
TARGETS = ("frequency_hz", "mode", "vfo", "rf_power_fraction", "ptt")
LIMIT = 4 * 1024 * 1024
UTC = dt.timezone.utc
MAX_FUTURE_SKEW_SECONDS = 2
RFC3339 = re.compile(
    r"(?P<date>[0-9]{4}-[0-9]{2}-[0-9]{2})[Tt]"
    r"(?P<clock>(?:[01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9])"
    r"(?:\.(?P<fraction>[0-9]+))?"
    r"(?P<offset>[Zz]|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])"
)


def utc_now():
    return dt.datetime.now(UTC).isoformat()


def file_sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as source:
        for part in iter(lambda: source.read(65536), b""):
            digest.update(part)
    return digest.hexdigest()


def parse_rfc3339(value):
    """Parse a timezone-bearing RFC3339 timestamp on Python 3.8.

    Rust chrono emits nanoseconds; Python 3.8 fromisoformat only accepts some
    fractional widths. Truncate excess precision (never round) and pad shorter
    fractions to microseconds. The caller retains the original response text.
    Calendar errors, missing offsets, leap seconds and malformed syntax fail.
    """
    if not isinstance(value, str) or len(value) > 128:
        raise ValueError("timestamp must be a bounded RFC3339 string")
    match = RFC3339.fullmatch(value)
    if match is None:
        raise ValueError("timestamp is not a supported RFC3339 value")
    fraction = match.group("fraction")
    fraction = "." + fraction[:6].ljust(6, "0") if fraction else ""
    offset = match.group("offset")
    offset = "+00:00" if offset.upper() == "Z" else offset
    normalized = match.group("date") + "T" + match.group("clock") + fraction + offset
    return dt.datetime.fromisoformat(normalized)


def controlled_environment(address):
    env = {key: value for key, value in os.environ.items()
           if not key.startswith("LINKWISE_")}
    env.update(LINKWISE_RADIO_BACKEND="rigctld", LINKWISE_RIGCTLD_ADDR=address,
               LINKWISE_RADIO_WRITES="false", LINKWISE_ENABLED_HAMLIB_CONTROLS="")
    return env


class TransportFailure(Exception):
    pass


class MCP:
    def __init__(self, executable, env, timeout):
        self.process = subprocess.Popen([str(executable)], env=env,
                                        stdin=subprocess.PIPE,
                                        stdout=subprocess.PIPE,
                                        stderr=subprocess.PIPE, bufsize=0)
        self.messages = queue.Queue(maxsize=100)
        self.stderr = bytearray()
        self.stderr_truncated = False
        self.timeout = timeout
        self.sequence = 0
        self.usable = True
        self.readers = [threading.Thread(target=self._stdout, daemon=True),
                        threading.Thread(target=self._stderr, daemon=True)]
        for thread in self.readers:
            thread.start()

    def _stdout(self):
        while True:
            line = self.process.stdout.readline(LIMIT + 1)
            if not line:
                self.messages.put(("error", "MCP process closed stdout"))
                return
            if len(line) > LIMIT:
                self.messages.put(("error", "MCP response exceeded size limit"))
                return
            try:
                value = json.loads(line)
            except (ValueError, UnicodeError):
                self.messages.put(("error", "MCP stdout contained invalid JSON"))
                return
            self.messages.put(("message", value))

    def _stderr(self):
        while True:
            part = self.process.stderr.read(4096)
            if not part:
                return
            remaining = 32768 - len(self.stderr)
            self.stderr.extend(part[:max(remaining, 0)])
            self.stderr_truncated |= len(part) > remaining

    def send(self, payload):
        if not self.usable:
            raise TransportFailure("MCP connection is no longer usable")
        try:
            self.process.stdin.write((json.dumps(payload) + "\n").encode())
            self.process.stdin.flush()
        except (BrokenPipeError, OSError):
            self.usable = False
            raise TransportFailure("MCP process input is unavailable")

    def request(self, method, params=None):
        if method not in ("initialize", "tools/list", "tools/call"):
            raise ValueError("RPC method is outside the observer allowlist")
        if method == "tools/call" and (params or {}).get("name") not in READ_TOOLS:
            raise ValueError("MCP tool is outside the read-only allowlist")
        self.sequence += 1
        request_id = self.sequence
        payload = {"jsonrpc": "2.0", "id": request_id, "method": method}
        if params is not None:
            payload["params"] = params
        self.send(payload)
        deadline = time.monotonic() + self.timeout
        for unused in range(200):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            try:
                kind, message = self.messages.get(timeout=remaining)
            except queue.Empty:
                break
            if kind == "error":
                self.usable = False
                raise TransportFailure(message)
            if not isinstance(message, dict):
                self.usable = False
                raise TransportFailure("MCP response was not an object")
            if message.get("id") == request_id:
                return message
            # Ignore bounded notifications; never answer server requests.
        self.usable = False
        raise TransportFailure("MCP response timed out or notification limit exceeded")

    def close(self):
        self.usable = False
        try:
            self.process.stdin.close()
        except OSError:
            pass
        try:
            self.process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            self.process.terminate()
            try:
                self.process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=2)
        for thread in self.readers:
            thread.join(timeout=0.2)
        self.process.stdout.close()
        self.process.stderr.close()


def api_envelope(response):
    if not isinstance(response, dict):
        return None
    result = response.get("result", {})
    if not isinstance(result, dict) or "error" in response:
        return None
    structured = result.get("structuredContent")
    if isinstance(structured, dict) and "status" in structured:
        return structured
    for content in result.get("content", []):
        if isinstance(content, dict) and content.get("type") == "text":
            try:
                value = json.loads(content.get("text", ""))
            except (ValueError, TypeError):
                continue
            if isinstance(value, dict) and "status" in value:
                return value
    return None


def envelope_assessment(envelope, ended, max_age_seconds):
    """Response-age check, deliberately not a hardware-field freshness claim."""
    if not envelope:
        return {"valid_for_use": False, "reason": "invalid_api_envelope",
                "response_age_ms": None, "usable_values": None}
    if envelope.get("status") != "ok":
        return {"valid_for_use": False, "reason": envelope.get("status", "unknown"),
                "response_age_ms": None, "usable_values": None}
    data = envelope.get("data")
    stamps = [envelope.get("observed_at_utc")]
    if isinstance(data, dict) and "observed_at_utc" in data:
        stamps.append(data["observed_at_utc"])
    try:
        times = [parse_rfc3339(value) for value in stamps]
        ages = [(ended - value).total_seconds() for value in times]
    except (AttributeError, TypeError, ValueError):
        return {"valid_for_use": False, "reason": "missing_or_invalid_timestamp",
                "response_age_ms": None, "usable_values": None}
    age = max(ages)
    valid = min(ages) >= -MAX_FUTURE_SKEW_SECONDS and age <= max_age_seconds
    return {"valid_for_use": valid,
            "reason": "response_timestamp_within_limit" if valid else "stale_or_future_response",
            "response_age_ms": round(age * 1000, 3),
            "usable_values": data if valid else None}


def observe_call(client, name, arguments, max_age):
    if name not in READ_TOOLS:
        raise ValueError("MCP tool is outside the read-only allowlist")
    started_utc, started_mono = utc_now(), time.monotonic()
    response, error = None, None
    try:
        response = client.request("tools/call", {"name": name, "arguments": arguments})
    except TransportFailure as failure:
        error = str(failure)
    ended = dt.datetime.now(UTC)
    envelope = api_envelope(response or {})
    assessment = envelope_assessment(envelope, ended, max_age)
    values = assessment["usable_values"]
    if name == "radio_get_state" and assessment["valid_for_use"]:
        if not isinstance(values, dict) or not (
                isinstance(values.get("frequency_hz"), int) or
                isinstance(values.get("mode"), str)):
            assessment.update(valid_for_use=False, reason="invalid_radio_state", usable_values=None)
    if error:
        assessment.update(valid_for_use=False, reason="transport_failure", usable_values=None)
    return dict(tool=name, arguments=arguments, request_started_utc=started_utc,
                response_ended_utc=ended.isoformat(),
                elapsed_ms=round((time.monotonic()-started_mono)*1000, 3),
                raw_response=response, transport_error=error, assessment=assessment,
                channel_clear_allowed=False, occupancy_outcome="unknown",
                occupancy_reason="observer_does_not_establish_channel_clear")


def catalog_assessment(record):
    """Failed discovery is unknown inventory, not evidence of missing support."""
    assessment = record.get("assessment", {})
    if not assessment.get("valid_for_use"):
        return None, assessment.get("reason", "catalog_tool_unavailable")
    catalog = assessment.get("usable_values")
    if not isinstance(catalog, list):
        return None, "catalog_shape_invalid"
    identities = set()
    for descriptor in catalog:
        if (not isinstance(descriptor, dict) or
                not isinstance(descriptor.get("control_id"), str) or
                not descriptor["control_id"] or
                any(not isinstance(descriptor.get(key), bool)
                    for key in ("supported", "readable", "writable")) or
                descriptor["control_id"] in identities):
            return None, "catalog_descriptor_invalid"
        identities.add(descriptor["control_id"])
    return catalog, "fresh_catalog_response"


def ptt_health_effect(record):
    """Separate absent PTT telemetry from evidence the backend became unusable.

    Older adapters map Hamlib's RIG_ENAVAIL (-11) to an exact error
    string. Prefer the structured classification. It means this PTT route
    cannot be observed, not that earlier frequency/mode reads failed. Never
    convert it into an observed false PTT value or suppress other failures.
    """
    if record["assessment"]["valid_for_use"]:
        return "none"
    envelope = api_envelope(record.get("raw_response") or {})
    if not record.get("transport_error") and isinstance(envelope, dict):
        if envelope.get("error_code") is not None:
            if (envelope.get("status") == "unavailable"
                    and envelope["error_code"] == "readback_unavailable"
                    and envelope.get("hamlib_status") == -11 and envelope.get("data") is None):
                return "ptt_readback_unavailable_rprt_minus_11"
            if envelope["error_code"] != "unsupported" or envelope.get("status") != "unsupported":
                return "invalidate_latest_state"
        if envelope.get("status") == "unsupported":
            return "ptt_readback_unsupported"
        if (envelope.get("status") == "failed" and
                envelope.get("errors") == ["invalid radio response: t: RPRT -11"]):
            return "ptt_readback_unavailable_rprt_minus_11"
    return "invalidate_latest_state"


def metadata_read(path, mode):
    if path.stat().st_size > 65536:
        raise ValueError("metadata exceeds size limit")
    value = json.loads(path.read_text())
    required = ("transceiver", "firmware", "hamlib_version", "audio_path",
                "hardware_transmit_inhibit")
    if not isinstance(value, dict) or value.get("evidence_kind") != mode:
        raise ValueError("metadata evidence_kind must match --mode")
    if mode == "hardware" and any(key not in value for key in required):
        raise ValueError("hardware metadata must record " + ", ".join(required))
    return value


def loopback_address(value):
    host, port = value.rsplit(":", 1)
    host = host.strip("[]")
    if not ipaddress.ip_address(host).is_loopback or not 1 <= int(port) <= 65535:
        raise ValueError("rigctld address must be a literal loopback address and port")
    return value


def run(args):
    os.umask(0o077)
    binary = args.linkwise.resolve(strict=True)
    digest = file_sha256(binary)
    if digest != args.expected_sha256.lower():
        raise ValueError("Linkwise binary SHA-256 differs from the supplied pin")
    if not os.access(str(binary), os.X_OK):
        raise ValueError("Linkwise path is not executable")
    metadata = metadata_read(args.metadata, args.mode)
    address = loopback_address(args.rigctld_address)
    if args.output.exists():
        raise ValueError("output exists; choose a new directory")
    args.output.mkdir(parents=True, mode=0o700)
    environment = controlled_environment(address)
    version = subprocess.run([str(binary), "--version"], env=environment,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             timeout=5, check=False)
    report = {"schema_version": 1, "started_utc": utc_now(), "mode": args.mode,
              "observer_sha256": file_sha256(__file__),
              "metadata": metadata, "binary": {"path": str(binary), "sha256": digest,
              "version_exit_code": version.returncode,
              "version_output": version.stdout.decode(errors="replace")[:4096]},
              "forced_environment": {key: environment[key] for key in sorted(environment)
                                     if key.startswith("LINKWISE_")},
              "read_tools_allowlist": sorted(READ_TOOLS), "discovery": {},
              "control_inventory": [], "samples": [], "latest_usable_state": None,
              "channel_clear_allowed": False, "occupancy_outcome": "unknown",
              "limits": ["No physical transmit interlock is established by this client.",
                         "Response age is not independent per-field hardware freshness.",
                         "State revision is Linkwise-local, not an external-change detector.",
                         "VFO may be cached/unobserved; RFPOWER is a setpoint, not RF output.",
                         "No serial/audio open, playback, CAT writes or PTT requests are made."]}
    client = None
    try:
        client = MCP(binary, environment, args.timeout_seconds)
        initialized = client.request("initialize", {
            "protocolVersion": "2025-06-18", "capabilities": {},
            "clientInfo": {"name": "linkwise-ic7200-observer", "version": "1"}})
        report["discovery"]["initialize"] = initialized
        if "error" in initialized:
            raise TransportFailure("MCP initialize returned an error")
        client.send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        tools, cursor = [], None
        for unused in range(5):
            listing = client.request("tools/list", {} if cursor is None else {"cursor": cursor})
            report["discovery"].setdefault("tools_list", []).append(listing)
            result = listing.get("result")
            if not isinstance(result, dict) or not isinstance(result.get("tools"), list):
                raise TransportFailure("MCP tool listing did not match the expected shape")
            for item in result["tools"]:
                if not isinstance(item, dict) or not isinstance(item.get("name"), str):
                    raise TransportFailure("MCP tool listing contained an invalid descriptor")
                tools.append(item["name"])
            cursor = result.get("nextCursor")
            if not cursor:
                break
        else:
            raise TransportFailure("MCP tool pagination exceeded limit")
        available = set(tools)
        for name in ("radio_get_capabilities", "radio_get_controls"):
            if name in available:
                report["discovery"][name] = observe_call(client, name, {}, args.max_age_seconds)
        catalog_record = report["discovery"].get("radio_get_controls", {})
        catalog, catalog_reason = catalog_assessment(catalog_record)
        report["control_catalog_assessment"] = {
            "valid_for_inventory": catalog is not None, "reason": catalog_reason}
        if any(item["writable"] for item in catalog or []):
            raise TransportFailure("backend advertised writable controls despite forced read-only configuration")
        controls = {item["control_id"]: item for item in catalog or []}
        targets = TARGETS + tuple(args.extra_control)
        if args.all_controls:
            targets += tuple(controls)
        for identity in dict.fromkeys(targets):
            descriptor = controls.get(identity)
            item = {"control_id": identity, "descriptor": descriptor,
                    "hardware_freshness_independently_verified": False}
            if catalog is None:
                item.update(status="inventory_unknown", read_attempted=False,
                            reason=catalog_reason)
            elif not descriptor or not descriptor.get("readable"):
                item.update(status="unsupported_or_unreadable", read_attempted=False)
            elif "radio_get_control" not in available:
                item.update(status="tool_unavailable", read_attempted=False)
            elif not client.usable:
                item.update(status="readback_unknown", read_attempted=False,
                            reason="mcp_transport_unusable")
            else:
                item.update(read_attempted=True, observation=observe_call(
                    client, "radio_get_control", {"control_id": identity}, args.max_age_seconds))
            report["control_inventory"].append(item)
        for index in range(args.samples):
            if not client.usable:
                break
            name = "radio_get_state"
            if name not in available:
                raise TransportFailure("radio_get_state is not available")
            sample = observe_call(client, name, {}, args.max_age_seconds)
            sample["sample_index"] = index
            report["samples"].append(sample)
            # Never fall back to an earlier success after an unavailable/stale sample.
            report["latest_usable_state"] = sample["assessment"]["usable_values"]
            if index + 1 < args.samples and client.usable:
                time.sleep(args.interval_seconds)
        if client.usable and "radio_get_ptt_state" in available:
            report["ptt_observation"] = observe_call(client, "radio_get_ptt_state", {}, args.max_age_seconds)
            effect = ptt_health_effect(report["ptt_observation"])
            report["ptt_observation"]["backend_health_effect"] = effect
            if effect == "invalidate_latest_state":
                report["latest_usable_state"] = None
                report["terminal_error"] = "Final PTT observation failed: " + str(
                    report["ptt_observation"]["assessment"]["reason"])
    except TransportFailure as failure:
        report["terminal_error"] = str(failure)
        report["latest_usable_state"] = None
    finally:
        if client:
            client.close()
            report["server_stderr"] = client.stderr.decode(errors="replace")
            report["server_stderr_truncated"] = client.stderr_truncated
            report["server_exit_code"] = client.process.returncode
        report["completed_utc"] = utc_now()
        (args.output/"observations.json").write_text(json.dumps(report, indent=2) + "\n")
    print(str(args.output/"observations.json"))
    return report


def parser():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--mode", choices=("fixture", "hardware"), required=True)
    p.add_argument("--linkwise", type=Path, required=True)
    p.add_argument("--expected-sha256", required=True)
    p.add_argument("--metadata", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--rigctld-address", default="127.0.0.1:4532")
    p.add_argument("--samples", type=int, default=5)
    p.add_argument("--interval-seconds", type=float, default=1)
    p.add_argument("--timeout-seconds", type=float, default=20)
    p.add_argument("--max-age-seconds", type=float, default=5)
    p.add_argument("--extra-control", action="append", default=[])
    p.add_argument("--all-controls", action="store_true",
                   help="Inventory every catalog entry and query each readable ID once")
    return p


def main():
    p = parser()
    args = p.parse_args()
    if not re.fullmatch(r"[0-9a-fA-F]{64}", args.expected_sha256):
        p.error("--expected-sha256 must contain 64 hex digits")
    if not (1 <= args.samples <= 100 and 0 <= args.interval_seconds <= 60
            and 0.1 <= args.timeout_seconds <= 60 and 0.1 <= args.max_age_seconds <= 3600
            and len(args.extra_control) <= 20):
        p.error("sample, interval, timeout, age or control bounds exceeded")
    try:
        run(args)
    except (OSError, ValueError, subprocess.SubprocessError) as failure:
        p.exit(2, type(failure).__name__ + ": " + str(failure) + "\n")


if __name__ == "__main__":
    main()
