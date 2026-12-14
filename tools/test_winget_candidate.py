"""Verify separation, ordering, input selection and failure propagation of Windows trials."""
import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location("test_winget_candidate_driver",
                                              Path(__file__).with_name("test-winget-candidate.py"))
driver = importlib.util.module_from_spec(spec)
spec.loader.exec_module(driver)


class CandidateTrialTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.assets = self.root / "assets"
        self.assets.mkdir()
        self.old = self.root / "old.exe"
        self.new = self.assets / "linkwise-modem-0.1.1-windows-x86_64.exe"
        for path in (self.old, self.new):
            path.write_bytes(b"MZ" + path.name.encode("ascii"))
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            path.with_suffix(".exe.sha256").write_text(f"{digest}  {path.name}\r\n", encoding="ascii")

    def run_trials(self, suite, fail=None, cleanup=False):
        evidence = self.root / suite
        commands = []
        def invoke(command, *, check):
            self.assertFalse(check)
            self.assertTrue(Path(command[command.index("-ManifestDirectory") + 1]).is_dir())
            label = Path(command[command.index("-EvidenceDirectory") + 1]).name
            commands.append((label, command[:]))
            return subprocess.CompletedProcess(command, int(label == fail))

        argv = ["candidate", "--suite", suite, "--asset-dir", str(self.assets), "--arch", "x64",
                "--previous-installer", str(self.old), "--evidence-dir", str(evidence)]
        if cleanup:
            argv.append("--cleanup-empty-test-station-directory")
        with patch.object(sys, "argv", argv), patch.object(driver.subprocess, "run", side_effect=invoke):
            if fail:
                with self.assertRaises(SystemExit) as context:
                    driver.main()
                self.assertEqual(context.exception.code, 1)
            else:
                driver.main()
        return commands, json.loads((evidence / "suite-results.json").read_text())

    def test_direct_uses_original_installer_and_no_http_or_winget(self):
        with patch.object(driver, "ThreadingHTTPServer", side_effect=AssertionError("network setup used")):
            commands, results = self.run_trials("direct")
        self.assertEqual(list(results), ["direct-setup"])
        argv = commands[0][1]
        self.assertEqual(argv[argv.index("-DirectInstaller") + 1], str(self.new.resolve()))

    def test_validation_only_is_separate_and_propagates_failures(self):
        commands, results = self.run_trials("validate", "winget-validation")
        self.assertEqual(list(results), ["winget-validation"])
        self.assertEqual(results["winget-validation"]["status"], "failed")
        self.assertIn("-ValidateOnly", commands[0][1])
        self.assertNotIn("-DirectInstaller", commands[0][1])
        self.assertNotIn("-RunMode", commands[0][1])

    def test_true_winget_attempts_both_modes_even_if_first_fails(self):
        commands, results = self.run_trials("winget", "winget-default")
        self.assertEqual(list(results), ["winget-default", "winget-silent"])
        self.assertEqual(results["winget-default"]["status"], "failed")
        self.assertEqual(results["winget-silent"]["status"], "passed")
        for _, argv in commands:
            self.assertNotIn("-DirectInstaller", argv)
        self.assertEqual([a[a.index("-RunMode") + 1] for _, a in commands], ["DefaultProgress", "Silent"])

    def test_full_suite_does_not_mask_a_direct_failure(self):
        _, results = self.run_trials("all", "direct-setup")
        self.assertEqual(list(results), ["direct-setup", "winget-default", "winget-silent"])
        self.assertEqual(results["direct-setup"]["exitCode"], 1)

    def test_cleanup_requires_explicit_opt_in_and_is_forwarded_to_all_trials(self):
        commands, _ = self.run_trials("all")
        self.assertTrue(all("-CleanupEmptyTestStationDirectory" not in argv for _, argv in commands))
        commands, _ = self.run_trials("winget", cleanup=True)
        self.assertTrue(all("-CleanupEmptyTestStationDirectory" in argv for _, argv in commands))

    def test_isolated_winget_modes_propagate_failures(self):
        for suite, mode in (("winget-default", "DefaultProgress"), ("winget-silent", "Silent")):
            with self.subTest(suite=suite):
                commands, results = self.run_trials(suite, suite)
                self.assertEqual(list(results), [suite])
                self.assertEqual(results[suite]["exitCode"], 1)
                argv = commands[0][1]
                self.assertEqual(argv[argv.index("-RunMode") + 1], mode)
                self.assertNotIn("-DirectInstaller", argv)


if __name__ == "__main__":
    unittest.main()
