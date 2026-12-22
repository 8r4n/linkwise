"""Receive-only admission, packet timing and unknown-start alignment fixtures."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from contextlib import redirect_stdout
from io import StringIO

import numpy as np

import bracket
import reception
import wwvb_time
import wwvb_visit
from sounder import load_json
from test_wwvb_time import fixture, T


class Reception(unittest.TestCase):
    def test_failed_word(self):
        trace = fixture()
        trace['code'] = []
        with self.assertRaisesRegex(ValueError, "phasors"):
            bracket.first_word(trace, T-120, False)
        self.assertIsNone(bracket.first_word(trace, T-120, True)["decoded_utc"])
        trace["reception_only"] = True
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)/"unscored"
            pcm = bytes([2, 0]) * (bracket.BLOCKS * bracket.BLOCK)
            with patch("bracket.acquire", return_value=(trace, pcm)), \
                    patch("time.time", return_value=T-170), redirect_stdout(StringIO()):
                self.assertFalse(wwvb_visit.run(folder, T, 7100000, reception_only=True))
            result = load_json(folder/"result.json")
            self.assertFalse(result["field_eligible"])
            self.assertFalse(result["interval_ok"])
            self.assertIn("phasors", result["timing_error"])
            self.assertTrue((folder/"target.wav").exists())

    def test_never_scored(self):
        trace = fixture()
        trace["reception_only"] = True
        self.assertTrue(wwvb_time.measure(trace)["interval_ok"])
        with self.assertRaisesRegex(ValueError, "unscored"):
            wwvb_time.field_result(trace, T, 7100000, 10)

    def test_progress(self):
        trace = fixture()
        rows, target, _ = bracket.check_packets(trace, 59000)
        trace["packets"] = rows[:target[0][-1]+150]
        self.assertEqual(len(bracket.check_packets(trace, 59000, partial=True)[1]), 150)
        with self.assertRaisesRegex(ValueError, "incomplete"):
            bracket.check_packets(trace, 59000)
        trace["packets"].pop(-10)
        with self.assertRaisesRegex(ValueError, "discontinuity"):
            bracket.check_packets(trace, 59000, partial=True)

    def test_pacing(self):
        rows, target, _ = bracket.check_packets(fixture(), 59000)
        for row in rows[target[0][-1]+300:]:
            row[0] += 60
        audio = np.ones((bracket.BLOCKS, bracket.BLOCK), dtype="<i2")
        audio[311] *= 100
        result = reception.pacing(rows, target, audio.tobytes())
        self.assertEqual(result["shift_ms"], 60)
        self.assertLessEqual(abs(result["boundary_relative_to_target"]-300), 13)
        self.assertEqual(result["loudest_target_block"], 311)

    def test_overlap(self):
        expected = dict(level=1, control=153, payload_hex="0102")
        oracle = dict(expected=expected, samples=2*48000)
        x = np.zeros(120*48000, dtype=np.float32)
        start = 40*48000
        x[start] = 0.5

        def decode(_, raw, count):
            samples = np.frombuffer(raw[-count*2:], dtype="<i2")
            matches = [dict(expected, samples=dict(start=int(i), end=int(i)+1000))
                       for i in np.nonzero(samples)[0]]
            return dict(bw500_data_frames=matches)

        with patch("reception.decode", side_effect=decode):
            self.assertEqual(reception.decode_all(None, x, oracle),
                             [dict(start_sample=start, end_sample=start+1000)])

    def test_search(self):
        rng = np.random.RandomState(17)
        template = rng.randn(3*48000).astype(np.float32)
        x = np.zeros(6*48000, dtype=np.float32)
        start = 1732*48
        x[start:start+len(template)] = template
        self.assertEqual(reception.search(x, template)["relative_ms"], 1732)
        expected = dict(level=1, control=153, payload_hex="0102")
        frame = dict(expected, samples=dict(start=1, end=100))
        report = dict(bw500_data_frames=[frame, dict(frame, payload_hex="0201")])
        self.assertEqual(reception.exact_frames(report, expected),
                         [dict(start_sample=1, end_sample=100)])
