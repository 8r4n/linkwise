"""Offline tests. No real audio or radio devices."""
from datetime import datetime, timedelta, timezone
import io
import json
import math
import os
from pathlib import Path
import random
import socketserver
import struct
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
import wave

import bracket
import fault_trial
import observe
import study
from test_sweep import Fixture, replies


def audio(tones=(), noise=0):
    rng = random.Random(48)
    raw = io.BytesIO()
    with wave.open(raw, "wb") as stream:
        stream.setparams((2, 2, 48000, 0, "NONE", ""))
        def sample(i):
            return int(sum(a*math.sin(i*f*math.pi/24000) for a, f in tones)) + rng.randint(-noise, noise)
        stream.writeframes(b"".join(struct.pack("<hh", sample(i), 0) for i in range(48000)))
    return raw.getvalue()


PANEL = dict(receiver_id="fake", route_id="hw:FIXTURE", usb_level="recorded",
             firmware="unknown", inhibit_evidence="simulation only", inhibit_verified=True,
             squelch_open=True, path_verified=True, unmuted=True)


def stamp(t):
    return (datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(seconds=t)).isoformat()


def record():
    def side(t):
        return dict(panel=PANEL.copy(), values=dict.fromkeys(bracket.LEVELS + bracket.FIELDS, 1),
                    request_times=[stamp(t)]*5, finished=stamp(t), unsupported={"ptt": "disabled"})
    return dict(session="test", condition="weak", capture_id="one", valid=True,
                evidence_kind="physical_receive", before=side(0), after=side(2),
                finished=stamp(2), device=PANEL["route_id"],
                clip=dict(completed=True, continuous=True, started_at_utc=stamp(0.5),
                          ended_at_utc=stamp(1.5)))


class Bench(unittest.TestCase):
    def test_faults(self):
        self.assertEqual(len(fault_trial.run()["results"]), 6)
        self.assertEqual(fault_trial.monitor(dict(audio=True, cat=True, heartbeat=14,
                                                  read_at=14), 14), "healthy")

    def test_incomplete_and_changed_brackets(self):
        self.assertEqual(bracket.context(record()), [0.5, 0.5])
        for field in bracket.LEVELS:
            r = record()
            r["after"]["values"][field] = 0
            with self.assertRaises(ValueError):
                bracket.context(r)
        for change in (dict(panel=dict(PANEL, route_id="other")), dict(finished=stamp(4)),
                       dict(unsupported={}), dict(request_times=[])):
            r = record()
            r["after"].update(change)
            with self.assertRaises(ValueError):
                bracket.context(r)

    def test_faulty_telemetry_withholds_input(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            panel = path / "panel"
            panel.write_text(json.dumps(PANEL))
            for reason in ("unsupported", "stale_or_future_response", "transport_failure"):
                response = dict(assessment=dict(valid_for_use=False, reason=reason))
                with patch.object(observe, "observe_call", return_value=response), patch.object(
                        subprocess, "run") as run:
                    r = {}
                    bracket.attempt(None, path, panel, 1, r)
                    run.assert_not_called()
                    self.assertIn(reason, r["failure"])
                    self.assertFalse(r["valid"] or r["channel_clear"])

    def test_tones_and_interference(self):
        for tones in ([(60, 800)], [(45, 900), (30, 1400)]):
            raw = audio(tones, noise=5)
            level = study.occ.signal_metrics(raw, study.FORMAT)["rms_dbfs"]
            self.assertLess(level, -50)
            self.assertEqual(study.predict(raw, level, dict(clear_below_dbfs=-50,
                             busy_above_dbfs=-30)), ("unknown", "periodic_signal"))
        result = study.synthetic()
        self.assertEqual(result["baseline"]["false_clear_count"], 1)
        self.assertEqual(result["candidate"]["false_clear_count"], 0)
        self.assertEqual([c["id"] for c in result["changes"]], ["weak-tone-false-clear"])

    def test_unknown_and_abstentions_count(self):
        rows = [dict(label=dict(value=truth), state=prediction, session=i,
                     capture_valid=valid, reasons=[]) for i, (truth, prediction, valid) in
                enumerate([("busy", "unknown", False), ("unknown", "clear", True),
                           ("clear", "busy", True), ("busy", "busy", True)])]
        result = study.summary(rows)
        self.assertEqual(result["busy_sessions"], 1)
        self.assertEqual(result["false_clear_count"], 1)
        self.assertEqual(result["false_busy_count"], 1)
        self.assertIsNone(result["zero_event_upper_bound"])
        self.assertEqual(result["correct_fraction"]["busy"], 0.5)

    def test_bound_uses_sessions(self):
        rows = [dict(label=dict(value="busy"), state="busy", session=i,
                     capture_valid=True, reasons=[]) for i in range(299)]
        self.assertGreater(study.summary(rows[:298]*2)["zero_event_upper_bound"], 0.01)
        self.assertLess(study.summary(rows)["zero_event_upper_bound"], 0.01)

    def test_blind_score_and_reuse(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "input"
            path.mkdir()
            raw = audio([(65, 1000)])
            wav = path / "receive-01.wav"
            wav.write_bytes(raw)
            r = record()
            r["clip"]["sha256"] = study.digest(raw)
            (root / "attempt.json").write_text(json.dumps(r))
            records = study.load([root])
            profile = study.freeze(records, -50, -30)
            with self.assertRaisesRegex(ValueError, "overlap"):
                study.score(records, profile, study.blind(records))
            r.update(capture_id="two", session="other")
            (root / "attempt.json").write_text(json.dumps(r))
            records = study.load([root])
            labels = study.blind(records)
            self.assertIsNone(labels["two"]["value"])
            labels["two"].update(value="busy", independent_of_estimator=True, basis="fixture")
            with self.assertRaisesRegex(ValueError, "duplicate audio"):
                study.score(records, profile, labels)
            raw = audio([(62, 1000)])
            wav.write_bytes(raw)
            r["clip"]["sha256"] = study.digest(raw)
            (root / "attempt.json").write_text(json.dumps(r))
            records = study.load([root])
            labels = study.blind(records)
            labels["two"].update(value="busy", independent_of_estimator=True, basis="fixture")
            result = study.score(records, profile, labels)
            self.assertFalse(result["eligible_for_manual_review"] or result["clear_assessment_supported"])
            self.assertEqual(result["results"][0]["reasons"], ["periodic_signal"])
            self.assertFalse(result["results"][0]["channel_clear"])
            labels["two"]["value"] = "clear"
            self.assertEqual(study.score(records, profile, labels)["results"][0]["state"], "unknown")
            wav.write_bytes(b"changed")
            self.assertFalse(study.score(records, profile, labels)["results"][0]["capture_valid"])
            wav.unlink()
            self.assertFalse(study.score(records, profile, labels)["results"][0]["capture_valid"])
            labels["two"]["attempt_sha256"] = "altered"
            with self.assertRaisesRegex(ValueError, "binding"):
                study.score(records, profile, labels)

    @unittest.skipUnless(os.environ.get("LINKWISE_TEST_BINARY"), "set LINKWISE_TEST_BINARY")
    def test_stdio_bracket(self):
        binary = Path(os.environ["LINKWISE_TEST_BINARY"]).resolve()
        with tempfile.TemporaryDirectory() as tmp, socketserver.TCPServer(("127.0.0.1", 0), Fixture) as server:
            server.responses, server.trace = replies(), []
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                root = Path(tmp)
                panel = root / "panel.json"
                panel.write_text(json.dumps(PANEL))
                (root / "test.wav").write_bytes(audio(noise=45))
                recorder = root / "arecord"
                recorder.write_text(f"#!{sys.executable}\nimport shutil,sys,time\n"
                                    f"time.sleep(1)\nshutil.copy({str(root / 'test.wav')!r},sys.argv[-1])\n")
                recorder.chmod(0o700)
                out = root / "output"
                args = [sys.executable, bracket.__file__, "--session", "fixture", "--condition",
                        "quiet", "--linkwise", str(binary), "--expected-sha256",
                        observe.file_sha256(binary), "--attended-inhibited", "--seconds", "1",
                        "--panel", str(panel), "--output", str(out), "--rigctld-address",
                        "127.0.0.1:" + str(server.server_address[1])]
                # Isolate PATH so a real arecord cannot be selected.
                run = subprocess.run(args, env=dict(os.environ, PATH=tmp), capture_output=True, timeout=30)
                self.assertEqual(run.returncode, 0, run.stderr or (out / "attempt.json").read_text())
                result = json.loads((out / "attempt.json").read_text())
                self.assertTrue(result["valid"])
                self.assertFalse(result["channel_clear"])
                self.assertEqual(server.trace.count("+l AF"), 2)
                self.assertFalse(set(server.trace) - set(server.responses))
            finally:
                server.shutdown()
                thread.join()
