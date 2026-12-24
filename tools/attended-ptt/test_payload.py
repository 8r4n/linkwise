"""Offline checks for optional attended 40 m text. No radio or audio devices."""

import hashlib
import os
import unittest
from unittest.mock import patch

import loopback
import station
from phone_run import start_on_hold, summary
from test_phone import manual_profile, nominal_forty, reduced_quarter


class Payload(unittest.TestCase):
    def test_separate_one_use_id(self):
        p = dict(nominal_forty(), payload_text="ABC123", max_forward_code=95)
        station.validate(p)
        self.assertEqual(station.payload_bytes(p), b"ABC123   ")
        self.assertIn("Payload ABC123", summary(p))
        self.assertIn(p["frame_id"], summary(p))
        self.assertEqual(station.payload_bytes(dict(p, payload_text="ABC123456")), b"ABC123456")
        with self.assertRaises(ValueError):
            station.validate(dict(p, frame_id="ABC123"))
        del p["payload_text"]
        self.assertEqual(station.payload_bytes(p), p["frame_id"].encode())

    def test_phone_hold_retains_text_and_limits(self):
        p = dict(nominal_forty(), payload_text="ABC123", max_forward_code=95)
        with patch("phone_run.live_capture") as live:
            bounded = start_on_hold(p, station.ROOT)
        live.assert_called_once_with(p, station.ROOT)
        self.assertEqual(bounded["until_s"] - bounded["from_s"], 30)
        for key in p.keys() - {"start"}:
            self.assertEqual(bounded[key], p[key])
        self.assertEqual(station.payload_bytes(bounded), b"ABC123   ")

    def test_other_profiles_and_invalid_text(self):
        for p in (manual_profile(), reduced_quarter(), dict(nominal_forty(), dial_hz=14113500),
                  dict(reduced_quarter(), dial_hz=7096500)):
            with self.assertRaises(ValueError):
                station.validate(dict(p, payload_text="TEST"))
        for value in ("", "abcdefgh", "1234567890", "É", "X ", "X\n", "X/Y", None, 1):
            with self.assertRaises(ValueError):
                station.validate(dict(nominal_forty(), payload_text=value))

    @unittest.skipUnless(os.getenv("ATTENDED_TEST_BINARY"), "set ATTENDED_TEST_BINARY")
    def test_scaled_waveform_matches_exact_padded_bytes(self):
        binary = os.environ["ATTENDED_TEST_BINARY"]
        p = dict(nominal_forty(), payload_text="ABC123", max_forward_code=95)
        with patch.object(loopback, "TOKEN", "ABC123   "):
            data = loopback.reference(binary)
        p.update(sha256=hashlib.sha256(data).hexdigest())
        station.validate(p)
        self.assertEqual(len(station.waveform(p, data, binary)), 516096)
        with self.assertRaisesRegex(ValueError, "decode mismatch"):
            station.waveform(dict(p, payload_text="ABC124"), data, binary)
