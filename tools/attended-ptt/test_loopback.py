"""Offline loopback checks. The optional full test never enables the mixer watch."""

import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

import loopback


class Digital(unittest.TestCase):
    def test_missing_tail_extra_and_wrong_values(self):
        data = struct.pack("<hhh", 12, -13, 19)
        for changed, count, index in [(data[:-2], 1, 2), (data + bytes(4), 2, 3),
                                      (bytes(6), 3, 0), (data[:2] + bytes(2) + data[4:], 1, 1)]:
            result = loopback.compare(data, changed)
            self.assertEqual((result["mismatches"], result["first_mismatch"]), (count, index))
        with self.assertRaises(TypeError):
            loopback.compare(data, data[:-1])

    def test_levels_and_silence(self):
        data = struct.pack("<hh", -16384, 16384)
        result = loopback.compare(data, data)
        self.assertEqual(result["peak_dbfs"], -6.0206)
        self.assertEqual(result["rms_dbfs"], -6.0206)
        self.assertEqual(result["correlation"], 1)
        self.assertEqual(loopback.compare(data, data[2:] + data[:2])["correlation"], -1)
        self.assertEqual(loopback.compare(data, struct.pack("<hh", -32768, 32767))["clips"], 2)
        silence = loopback.compare(bytes(10), bytes(10))
        for key in ("rms_dbfs", "peak_dbfs", "correlation"):
            self.assertIsNone(silence[key])

    def test_mixer_scale(self):
        text = ("  : values=off\n  ; values=2,min=0,max=128,step=0\n"
                "  : values=108,118\n  | dBminmax-min=-128.00dB,max=0.00dB")
        self.assertEqual(loopback.mixer_values(text), (-20, -10, True))
        for bad in (text.replace("108", "129"), text.replace("-128.00", "-64.00"), ""):
            with self.assertRaises(ValueError):
                loopback.mixer_values(bad)

    def test_missing_or_ambiguous_card(self):
        with patch.object(Path, "glob", return_value=[]):
            self.assertEqual(loopback.observe(), (None, None, None, "unknown"))
        with patch.object(Path, "glob", return_value=[Path("a"), Path("b")]), \
                patch.object(Path, "exists", return_value=True), \
                patch.object(Path, "read_text", return_value="08bb:2901"), \
                patch.object(subprocess, "run") as run:
            self.assertEqual(loopback.observe(), (None, None, None, "unknown"))
            run.assert_not_called()

    def test_watch(self):
        watch = {}
        a = (-20, -20, False, "closed")
        b = (0, 0, False, "pulseaudio")
        for i, item in enumerate([a, a, b, (None, None, None, "unknown"), a]):
            loopback.record(watch, i, item)
        self.assertEqual(watch["gain_changes"], 1)
        self.assertEqual(watch["zero_db_polls"], 1)
        self.assertEqual(watch["missing"], 1)
        self.assertEqual(len(watch["events"]), 4)
        for i in range(40):
            loopback.record(watch, i + 5, b if i % 2 == 0 else a)
        self.assertEqual(len(watch["events"]), 32)
        self.assertEqual(watch["events"][0]["elapsed_ms"], 0)
        self.assertEqual(watch["latest"]["elapsed_ms"], 44)
        self.assertEqual(watch["dropped_events"], 12)


@unittest.skipUnless(os.environ.get("LOOPBACK_TEST_BINARY"), "set LOOPBACK_TEST_BINARY")
class Stdio(unittest.TestCase):
    def test_player_and_observer(self):
        binary = Path(os.environ["LOOPBACK_TEST_BINARY"]).resolve()
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "results.json"
            subprocess.run(
                [sys.executable, "-B", "-E", "-s", loopback.__file__, "--modem", binary,
                 "--out", path], check=True, timeout=300
            )
            original = json.loads(path.read_text())
            self.assertIsNone(original["mixer"])
            self.assertEqual([t["peak_counts"] for t in original["trials"]], [0, 819, 1638, 3277, 6554])
            env = {"LINKWISE_RADIO_BACKEND": "attended", "LINKWISE_OLM_CONFIG": "/absent"}
            with subprocess.Popen([binary, "audio-loopback", path], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, text=True, env=env) as p:
                def send(method, params, seq=None):
                    msg = dict(jsonrpc="2.0", method=method, params=params)
                    if seq:
                        msg["id"] = seq
                    print(json.dumps(msg), file=p.stdin, flush=True)
                    if seq:
                        return json.loads(p.stdout.readline())["result"]

                def read():
                    result = send("tools/call", dict(name="radio_get_loopback_telemetry", arguments={}), 3)
                    return result.get("structuredContent") or json.loads(result["content"][0]["text"])

                send("initialize", dict(protocolVersion="2025-06-18", capabilities={},
                                        clientInfo=dict(name="check", version="1")), 1)
                send("notifications/initialized", {})
                tools = send("tools/list", {}, 2)["tools"]
                self.assertEqual([t["name"] for t in tools], ["radio_get_loopback_telemetry"])
                self.assertTrue(read()["data"]["digital_pass"])
                original["trials"][1]["mismatches"] = 1
                path.write_text(json.dumps(original))
                self.assertFalse(read()["data"]["digital_pass"])
                original["observed_utc_ms"] = int(time.time() * 1000) + 60000
                path.write_text(json.dumps(original))
                self.assertEqual(read()["status"], "unavailable")
                for invalid in ("{}", " " * 32769, "broken"):
                    path.write_text(invalid)
                    self.assertEqual(read()["status"], "unavailable")
                path.unlink()
                self.assertEqual(read()["status"], "unavailable")
                p.stdin.close()
                self.assertEqual(p.wait(5), 0)
