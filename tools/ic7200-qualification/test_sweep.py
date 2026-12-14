"""Replay the December IC-7200 sweep through the real MCP server on loopback."""
import csv
import json
import os
from pathlib import Path
import socketserver
import tempfile
import threading
import unittest

import check_sweep
import observe


def replies():
    result = {
        "+1": ("dump_caps", (check_sweep.BASE / "caps.txt").read_text()),
        "+f": ("get_freq", "Frequency: 15000000"),
        "+m": ("get_mode", "Mode: USB\nPassband: 2400"),
        "+i": ("get_split_freq", "TX Frequency: 0"),
        "+x": ("get_split_mode", "TX Mode: \nTX Passband: 0"),
        "+t": ("get_ptt", -11),
        "+\\get_info": ("get_info", "Info: None"),
    }
    with (check_sweep.BASE / "controls.csv").open() as source:
        rows = list(csv.DictReader(source))
    for kind, verb, header in [("level", "l", "get_level"), ("function", "u", "get_func"),
                               ("parameter", "p", "get_parm")]:
        group = {r["control_id"].split(":")[1]: r for r in rows
                 if r["control_id"].startswith(kind + ":")}
        result["+" + verb + " ?"] = (header, " ".join(group))
        for name, row in group.items():
            if row["error"]:
                value = int(row["error"].split()[-1])
            else:
                v = json.loads(row["value_json"])
                value = "Value: " + str(int(v) if type(v) is bool else v)
            result["+" + verb + " " + name] = (header, value)
    return result


class Fixture(socketserver.StreamRequestHandler):
    def handle(self):
        for line in self.rfile:
            cmd = line.decode().rstrip("\n")
            self.server.trace.append(cmd)
            if cmd not in self.server.responses:
                return
            header, value = self.server.responses[cmd]
            payload, status = ("", value) if isinstance(value, int) else (value + "\n", 0)
            self.wfile.write(f"{header}:\n{payload}RPRT {status}\n".encode())


class SweepTests(unittest.TestCase):
    def test_bounds(self):
        for kind, value in [("number", float("nan")), ("number", 1.1), ("boolean", 0),
                            ("frequency_hz", 0), ("mode_passband", {"mode": "", "passband_hz": 0})]:
            with self.assertRaises(ValueError):
                check_sweep.validate_value(dict(control_id="test", value_type=kind, minimum=0,
                                                maximum=1), dict(type=kind, value=value))

    @unittest.skipUnless(os.environ.get("LINKWISE_TEST_BINARY"), "set LINKWISE_TEST_BINARY")
    def test_real_mcp(self):
        binary = Path(os.environ["LINKWISE_TEST_BINARY"]).resolve()
        with tempfile.TemporaryDirectory() as tmp, socketserver.TCPServer(("127.0.0.1", 0), Fixture) as server:
            server.trace = []
            server.responses = replies()
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                root = Path(tmp)
                meta = root / "meta.json"
                meta.write_text('{"evidence_kind":"fixture"}')
                args = observe.parser().parse_args([
                    "--linkwise", str(binary), "--expected-sha256", observe.file_sha256(binary),
                    "--rigctld-address", "127.0.0.1:" + str(server.server_address[1]),
                    "--mode", "fixture", "--metadata", str(meta), "--all-controls",
                    "--output", str(root / "run"), "--samples", "2", "--interval-seconds", "0"])
                report = observe.run(args)
                sweep_trace = list(server.trace)
                # Exercise legacy direct queries only on the fixture. The sweep
                # must continue skipping getters known to be unavailable.
                client = observe.MCP(binary, observe.controlled_environment(args.rigctld_address), 10)
                try:
                    client.request("initialize", {
                        "protocolVersion": "2025-06-18", "capabilities": {},
                        "clientInfo": {"name": "direct-read-fixture", "version": "1"}})
                    client.send({"jsonrpc": "2.0", "method": "notifications/initialized"})
                    for key in ["ptt", "function:ARO", "parameter:ANN", "parameter:APO",
                                "parameter:BACKLIGHT", "parameter:BEEP", "parameter:TIME"]:
                        record = observe.observe_call(client, "radio_get_control",
                                                      {"control_id": key}, 5)
                        error = observe.api_envelope(record["raw_response"])
                        self.assertIsNone(error["data"])
                        expected = (-1, "invalid_argument") if key == "function:ARO" else (
                            -11, "readback_unavailable")
                        self.assertEqual((error["hamlib_status"], error["error_code"]), expected)
                finally:
                    client.close()
            finally:
                server.shutdown()
                thread.join()
        self.assertFalse(set(server.trace) - set(server.responses))
        self.assertFalse(any(cmd.startswith("+p ") or cmd == "+u ARO" for cmd in sweep_trace))
        outcomes = check_sweep.check(report)
        self.assertEqual(list(outcomes.values()).count("returned"), 40)
        self.assertEqual(outcomes["ptt"], "ptt_route_disabled")
        self.assertEqual(outcomes["split_mode"], "missing_value")
        self.assertIsNone(report["latest_usable_state"]["radio_info"])
        report["control_inventory"].pop()
        with self.assertRaises(ValueError):
            check_sweep.check(report)
