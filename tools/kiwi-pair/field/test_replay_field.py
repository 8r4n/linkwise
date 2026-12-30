"""Regression tests with generated Level 1 samples and no station data."""
import io
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import replay_field as rf
from inputs import load_windows, parse_wav


class TestField(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.m = rf.LevelOne(os.environ["PAIR_LIB"])
        cls.scratch = TemporaryDirectory()
        cls.addClassCleanup(cls.scratch.cleanup)
        cls.root = Path(cls.scratch.name)
        cls.manifest = rf.generate_demo(cls.root / "example", cls.m)

    def test_reference(self):
        original = (self.manifest.parent / "reference.wav").read_bytes()
        self.assertEqual(parse_wav(original).shape, (258048,))
        with self.assertRaises(ValueError):
            parse_wav(original[:-2])

    def test_untrusted_manifest(self):
        spec = json.loads(self.manifest.read_text())
        path = self.root / "invalid.json"
        for key, replacement in [("receivers", 1), ("offsets_s", [0]),
                                 ("sample_rate_hz", 12000), ("path", "../outside")]:
            path.write_text(json.dumps({**spec, key: replacement}))
            with self.assertRaises(ValueError):
                rf.load_manifest(path)
        path.write_text('{"kind":"observed","kind":"synthetic"}')
        with self.assertRaisesRegex(ValueError, "duplicate key"):
            rf.load_manifest(path)

    def test_tamper(self):
        spec = json.loads(self.manifest.read_text())
        spec["sha256"]["windows.npy"] = "0" * 64
        path = self.manifest.with_name("invalid.json")
        path.write_text(json.dumps(spec))
        with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
            rf.load_manifest(path)

    def test_bad_windows(self):
        _, clips, _ = rf.load_manifest(self.manifest)
        for defect in ("duplicate", "nonfinite", "silent"):
            x = clips.copy()
            if defect == "duplicate":
                x[0, 1] = x[0, 0]
            elif defect == "nonfinite":
                x[0, 1, 42] = np.nan
            else:
                x[0, 1] = 0
            buffer = io.BytesIO()
            np.save(buffer, x, allow_pickle=False)
            with self.assertRaises(ValueError):
                load_windows(buffer.getvalue(), 3)

    def test_two_receivers(self):
        path = rf.generate_demo(self.root / "two", self.m, count=2)
        result = rf.replay(path, self.m)
        self.assertEqual(list(result["scores"]), ["raw"])
        self.assertEqual(result["scores"]["raw"]["rows"]["mrc/A+B"]["decode"], "exact")
        self.assertEqual(result["acquisition"]["raw"]["caf"]["A+B"]["lobes"], [0, 0])

    def test_synthetic_replay(self):
        result = rf.replay(self.manifest, self.m)
        self.assertEqual(result["kind"], "synthetic")
        self.assertEqual(result["data_samples"], 22400)
        fits = result["acquisition"]["raw"]["fits"]
        for fit, delay, hz, slope in zip(fits, [5, -8, 12], [-1.4, 1., 2.], [.04, -.06, .02]):
            self.assertAlmostEqual(fit["start"], rf.PAD + delay, delta=.3)
            self.assertAlmostEqual(fit["slope"], slope, delta=.008)
            self.assertAlmostEqual(fit["hz"], hz + slope * fit["start"] / rf.FS, delta=.03)
        mask = np.asarray(result["acquisition"]["blank"]["removed_ms"])
        self.assertEqual(np.count_nonzero(mask), 1)
        self.assertEqual(mask[3, 1], 70)
        scores = result["scores"]
        row = "mrc/A+B+C"
        self.assertEqual(scores["blank"]["rows"][row]["decode"], "exact")
        gain = scores["blank"]["rows"][row]["gain_db"]
        self.assertAlmostEqual(gain["pooled"], 2.62541, delta=.01)
        self.assertAlmostEqual(gain["post"], scores["raw"]["rows"][row]["gain_db"]["post"])
        self.assertAlmostEqual(gain["pooled"],
                               scores["common_support"]["rows"][row]["gain_db"]["pooled"],
                               delta=.01)
        self.assertEqual(len(scores["blank"]["rows"]), 26)


if __name__ == "__main__":
    unittest.main()
