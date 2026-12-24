"""Synthetic PCM only."""

import unittest

from drive_audit import compare, levels


class DriveAudit(unittest.TestCase):
    def test_peak_and_rms(self):
        report = levels([819, 0, -819, 0], -10)
        self.assertEqual(report["pcm_peak_dbfs"], -32.043)
        self.assertEqual(report["pcm_rms_dbfs"], -35.054)
        self.assertEqual(report["estimated_peak_after_mixer_dbfs"], -42.043)

    def test_invalid_levels(self):
        for gain in (1, -129, float("nan")):
            with self.assertRaises(ValueError):
                levels([1], gain)
        with self.assertRaises(ValueError):
            levels([0], -10)

    def test_tail(self):
        pcm = bytes.fromhex("0000 0100 0001 0010")
        self.assertEqual(compare(pcm, bytes(4) + pcm[:-2]), {
            "leading_silence_samples": 2,
            "matching_samples": 3,
            "missing_tail_samples": 1,
            "trailing_silence_samples": 0,
        })
        self.assertEqual(compare(pcm, pcm + bytes(6))["trailing_silence_samples"], 3)

    def test_corruption(self):
        pcm = bytes.fromhex("0000 0100 0200")
        for bad in (pcm[2:], bytes(6), pcm + b"x", pcm + b"xx", pcm[:-2] + b"xx"):
            with self.assertRaises(ValueError):
                compare(pcm, bad)
