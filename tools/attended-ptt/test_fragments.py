"""Synthetic transport records. No keys, radio connection or device audio."""

import unittest
from unittest.mock import patch

import station
from fragments import CONTROL, LAYOUTS, digest
from phone_run import start_on_hold, summary
from test_phone import nominal_forty

RECORD = b"\x00\x0aHELLO TEST" + bytes(i % 251 for i in range(3309))
EXPECTED = digest(RECORD)


def trial(mode):
    layout = LAYOUTS[mode]
    body = RECORD if mode == "full" else RECORD[2:12]
    tag = bytes.fromhex(digest(body)[:4])
    frames = [dict(control=CONTROL, level=layout.level, payload_hex=b.hex())
              for b in layout.packets(body)]
    return layout, tag, frames


class Transport(unittest.TestCase):
    def test_detached(self):
        layout, tag, frames = trial("detached")
        self.assertEqual(layout.packet(RECORD, EXPECTED, 0)[4:], b"HELLO")
        self.assertEqual(layout.packet(RECORD, EXPECTED, 1)[4:], b" TEST")
        for lost in range(3):
            keep = frames[:lost] + frames[lost+1:]
            body, report = layout.recover(keep[::-1] + keep[:1], tag)
            self.assertEqual(body, RECORD[2:12])
            self.assertEqual(report["duplicates"], 1)
            self.assertEqual(report["repaired"], [lost] if lost < 2 else [])
        self.assertIsNone(layout.recover(frames[:1], tag)[0])

    def test_burst_and_selective_repeat(self):
        layout, tag, frames = trial("full")
        for i in range(100):
            body, report = layout.recover(frames[:i] + frames[i+12:], tag)
            self.assertEqual(body, RECORD)
            self.assertEqual(sorted(report["repaired"]), list(range(i, i+12)))
        lost = frames[1:12] + frames[13:]
        body, report = layout.recover(lost, tag)
        self.assertIsNone(body)
        self.assertEqual(report["request"], [0])
        self.assertEqual(layout.recover(lost + frames[:1], tag)[0], RECORD)
        self.assertEqual(layout.recover(frames[:111], tag)[0], RECORD)

    def test_corruption(self):
        layout, tag, frames = trial("full")

        def changed(frame):
            data = bytearray.fromhex(frame["payload_hex"])
            data[-1] ^= 1
            return dict(frame, payload_hex=data.hex())

        for bad in (frames + [changed(frames[0])], frames[:-1] + [changed(frames[-1])],
                    frames[:110] + [changed(frames[110])],
                    [dict(frames[0], payload_hex=tag.hex() + "ffff" + "00"*30)]):
            with self.assertRaises(ValueError):
                layout.recover(bad, tag)
        with self.assertRaises(ValueError):
            layout.packet(RECORD, "0"*64, 0)

    def test_policy(self):
        p = dict(nominal_forty(), fragment_mode="detached", fragment_index=2,
                 transfer_sha256=EXPECTED)
        station.validate(p)
        self.assertIn("repair slot 2", summary(p))
        with patch("phone_run.live_capture") as live:
            self.assertEqual(start_on_hold(p, station.ROOT)["fragment_index"], 2)
            live.assert_called_once_with(p, station.ROOT)
        for key, value in (("fragment_index", True), ("fragment_index", 3),
                           ("fragment_index", -1), ("payload_text", "TEST"),
                           ("transfer_sha256", "1"), ("fragment_mode", "bad"),
                           ("gain_permille", 600), ("max_forward_code", 96),
                           ("dial_hz", 14113500), ("power_code", 0)):
            with self.assertRaises(ValueError):
                station.validate(dict(p, **{key: value}))


class Signature(unittest.TestCase):
    def test_pinned_ml_dsa(self):
        import json
        import os
        from pathlib import Path
        import subprocess
        import sys
        import tempfile

        openssl = os.getenv("FRAGMENT_OPENSSL")
        if not openssl:
            self.skipTest("set FRAGMENT_OPENSSL to OpenSSL 3.5+")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            private, public, text, sig, log = (root / name for name in
                                               ("private", "public", "text", "sig", "log"))
            text.write_bytes(RECORD[2:12])
            subprocess.run([openssl, "genpkey", "-algorithm", "ML-DSA-65", "-out", private],
                           check=True)
            subprocess.run([openssl, "pkey", "-in", private, "-pubout", "-out", public], check=True)
            subprocess.run([openssl, "pkeyutl", "-sign", "-rawin", "-inkey", private,
                            "-in", text, "-out", sig], check=True)
            private.unlink()
            tool = Path(__file__).with_name("fragment_transfer.py")
            options = ["--mode", "detached", "--openssl", openssl, "--key", public,
                       "--key-sha256", digest(public.read_bytes()), "--signature", sig]
            plan = json.loads(subprocess.check_output(
                [sys.executable, "-B", tool, "plan", *options, "--message", text]))
            cmd = [sys.executable, "-B", tool, "recover", *options, "--tag", plan["tag"],
                   "--record-sha256", plan["record_sha256"], log]
            _, _, frames = trial("detached")
            log.write_text(json.dumps(dict(bw500_data_frames=frames[1:])))
            result = json.loads(subprocess.check_output(cmd))
            self.assertEqual(result["message"], "HELLO TEST")
            self.assertEqual(result["repaired"], [0])
            data = bytearray(sig.read_bytes())
            data[0] ^= 1
            sig.write_bytes(data)
            cmd[-2] = digest(RECORD[:12] + data)
            bad = subprocess.run(cmd, capture_output=True)
            self.assertEqual(bad.returncode, 1)
            self.assertFalse(bad.stdout)
