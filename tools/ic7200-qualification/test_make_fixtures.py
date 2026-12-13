"""Reproduction/integrity tests for generated SYNTHETIC retained evidence."""

import importlib.util
from pathlib import Path
import tempfile
import unittest

SOURCE = Path(__file__).with_name("make-fixtures.py")
SPEC = importlib.util.spec_from_file_location("make_fixtures", SOURCE)
fixtures = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(fixtures)


class FixtureEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def test_generation_is_byte_reproducible_and_refuses_overwrite(self):
        first, second = self.root / "first", self.root / "second"
        fixtures.generate(first)
        fixtures.generate(second)
        for source in sorted(first.rglob("*")):
            if source.is_file():
                self.assertEqual(source.read_bytes(), (second / source.relative_to(first)).read_bytes())
        fixtures.verify(first)
        with self.assertRaises(FileExistsError):
            fixtures.generate(first)

    def test_retained_report_exposes_weak_signal_error_and_no_physical_evidence(self):
        path = self.root / "generated"
        fixtures.generate(path)
        report = fixtures.verify(path)
        self.assertEqual(report["by_evidence_kind"]["physical_receive"]["captures"], 0)
        weak = next(row for row in report["results"] if row["capture_id"] == "weak-tone-false-clear")
        self.assertEqual(weak["label"]["value"], "busy")
        self.assertEqual(weak["state"], "clear")
        self.assertEqual(report["by_evidence_kind"]["synthetic_fixture"]["false_clear_count"], 1)
        self.assertTrue(all(not row["channel_clear"] for row in report["results"] if row["state"] == "unknown"))

    def test_verification_detects_modified_input_and_modified_table(self):
        path = self.root / "generated"
        fixtures.generate(path)
        table = path / "cases.csv"
        original = table.read_bytes()
        table.write_bytes(original + b"invented,result\n")
        with self.assertRaisesRegex(ValueError, "checksum mismatch"):
            fixtures.verify(path)
        table.write_bytes(original)
        wav = path / "inputs/noise-only.wav"
        changed = bytearray(wav.read_bytes())
        changed[-1] ^= 1
        wav.write_bytes(changed)
        with self.assertRaisesRegex(ValueError, "fresh evaluation"):
            fixtures.verify(path)

    def test_verification_detects_missing_checksum_manifest(self):
        path = self.root / "generated"
        fixtures.generate(path)
        (path / "SHA256SUMS").unlink()
        with self.assertRaises(FileNotFoundError):
            fixtures.verify(path)


if __name__ == "__main__":
    unittest.main()
