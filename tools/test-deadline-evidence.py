#!/usr/bin/env python3
"""Exercise compact evidence verification with Python 3.9+ and the standard library.

Run python3 tools/test-deadline-evidence.py from the repository root. The tests
copy only the synthetic development evidence to temporary directories. A pass
means the verifier accepted the retained development run and rejected selected
corruptions even after the affected trace and file checksums were regenerated.
It does not exercise the Rust selector, a real gateway or any hardware.
"""
import gzip
from pathlib import Path
import runpy
import shutil
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

TOOLS = Path(__file__).resolve().parent
SOURCE = TOOLS.parent / "docs/testing/data/deadline-2026-12-14/development"
verifier = runpy.run_path(str(TOOLS / "verify-station-policy-evidence.py"))
read, parse, encode, digest = (verifier[k] for k in ("read", "parse", "encoded", "digest"))


class DeadlineEvidenceTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "development"
        shutil.copytree(SOURCE, self.path)
        self.summary = read(self.path / "summary.json")
        self.args = SimpleNamespace(directory=self.path, source_root=None, executable=None)

    def change(self, name, mutate):
        path = self.path / (name + ".jsonl")
        if not path.exists():
            compressed = path.with_suffix(".jsonl.gz")
            path.write_bytes(gzip.decompress(compressed.read_bytes()))
            compressed.unlink()
        rows = [parse(line) for line in path.read_text(encoding="utf-8").splitlines()]
        mutate(rows)
        if name == "cases":
            for row in rows:
                row["trace_sha256"] = digest(encode(row["trace"]))
        data = b"".join(encode(row) + b"\n" for row in rows)
        path.write_bytes(data)
        self.summary["evidence_hashes"][name] = digest(data)

    def reject(self, reason):
        (self.path / "summary.json").write_bytes(encode(self.summary))
        with self.assertRaisesRegex(ValueError, reason):
            verifier["verify"](self.args)

    def test_original(self):
        self.assertEqual(verifier["verify"](self.args)["policy_runs"], 12)

    def test_private_rate(self):
        def edit(rows):
            rows[0]["channels"][0]["duration_ms"] += 1
        self.change("worlds", edit)
        self.reject("world generation")

    def test_edited_queue(self):
        def edit(rows):
            rows[0]["trace"][0]["queue"]["object_bytes"] += 1
        self.change("cases", edit)
        self.reject("operator estimate")

    def test_unauthorized_choice(self):
        def edit(rows):
            case = next(row for row in rows if row["policy"] == "deadline-reserve-v1")
            case["trace"][0]["policy_selected"] = None
        self.change("cases", edit)
        self.reject("policy selection")

    def test_leaked_state(self):
        def edit(rows):
            rows[0]["trace"][0]["seed"] = 71001
        self.change("cases", edit)
        self.reject("unexpected deadline observation")

    def test_interval(self):
        self.summary["candidate_minus_baseline_deadline_rate_per_offer"]["production-rank-v1"]["ci95_lower"] += 0.01
        self.reject("paired bootstrap")


if __name__ == "__main__":
    unittest.main()
