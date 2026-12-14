#!/usr/bin/env python3
"""Regression tests for tools/check-platform-evidence.py. Standard library only."""
from pathlib import Path
import runpy
import unittest

checker = runpy.run_path(str(Path(__file__).with_name("check-platform-evidence.py")))
document = checker["MATRIX"].read_text(encoding="utf-8")


class PlatformEvidenceTests(unittest.TestCase):
    def test_current_inventory(self):
        checker["check"](document)

    def test_incomplete_or_duplicate_inventory(self):
        for row in document.splitlines(keepends=True):
            if row.startswith(("| aarch64-", "| x86_64-")):
                for count in (0, 2):
                    with self.subTest(row=row, count=count), self.assertRaises(ValueError):
                        checker["check"](document.replace(row, row * count))

    def test_bad_claims(self):
        for before, after in (
            ("unqualified |", "qualified |"),
            ("WASAPI |", "ALSA |"),
            ("docs/install/windows.md", "docs/install/windows-wsl.md"),
            ("lab-notes/lab-notes.tex", "lab-notes/missing.tex"),
            ("6c1e070835aa9d0d", "6c1e070835aa9d0e"),
            ("— |", f"`{'0' * 64}` |"),
        ):
            with self.subTest(change=before):
                self.assertIn(before, document)
                with self.assertRaises(ValueError):
                    checker["check"](document.replace(before, after, 1))

    def test_missing_gap(self):
        row = next(line for line in document.splitlines() if line.startswith("| aarch64-"))
        gap = row.split("|")[5]
        with self.assertRaises(ValueError):
            checker["check"](document.replace(gap, " ", 1))


if __name__ == "__main__":
    unittest.main()
