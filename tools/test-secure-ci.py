#!/usr/bin/env python3
"""Offline checks for .github/workflows/secure-transfer.yml.

From the repository root run python3 tools/test-secure-ci.py with Python 3.8+,
PyYAML 5+, Bash, tar and shasum on Linux or macOS. The test runs the workflow's
shell fragments on temporary stand-ins. It expects seven independent outcomes
including two injected failures, and rejects missing receipts and corrupt data.
It does not emulate GitHub scheduling or exercise Apple binaries or crypto.
"""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

import yaml


ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github/workflows/secure-transfer.yml"
SCENARIOS = ["file", "stdio", "pin", "dns", "untrusted", "limit", "collision"]


class SecureBench(unittest.TestCase):
    def test_isolation_and_failure_visibility(self):
        workflow = yaml.safe_load(WORKFLOW.read_text())
        build = workflow["jobs"]["build-secure-transfer"]
        bench = workflow["jobs"]["macos-arm64-bench"]
        self.assertEqual(bench["needs"], "build-secure-transfer")
        self.assertEqual(bench["if"], "${{ !cancelled() }}")
        self.assertFalse(bench["strategy"]["fail-fast"])
        scenarios = bench["strategy"]["matrix"]["scenario"]
        self.assertEqual(scenarios, SCENARIOS)
        for job in [build, bench]:
            self.assertEqual(job["runs-on"], "macos-15")
            self.assertEqual(job["timeout-minutes"], 30)
            for step in job["steps"]:
                self.assertFalse(step.get("continue-on-error"))
                if "run" in step:
                    subprocess.run(["bash", "-n", "-c", step["run"]], check=True)
        compile_step = next(step["run"] for step in build["steps"] if "cargo build" in step.get("run", ""))
        self.assertIn("for bin in linkwise linkwise-modemd", compile_step)
        self.assertIn(' --bin "$bin" -- -C link-arg=-Wl,-rpath,@loader_path', compile_step)
        self.assertIn("cargo test --locked", build["steps"][-1]["run"])
        self.assertIn("--features audio-device,secure-transfer", build["steps"][-1]["run"])
        bundle = next(s["run"] for s in build["steps"] if s.get("id") == "bundle")
        receipt, download, verify, gate = bench["steps"][-4:]
        self.assertEqual(download["with"]["artifact-ids"], "${{ needs.build-secure-transfer.outputs.artifact }}")
        self.assertNotIn("github-token", download["with"])
        self.assertIn("matrix.scenario == 'file'", gate["if"])
        self.assertEqual(gate["run"], "exit 1")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / "rust/target/debug"
            (target / "build").mkdir(parents=True)
            env = dict(os.environ, PATH=tmp + os.pathsep + os.environ["PATH"],
                       GITHUB_OUTPUT=str(root / "output"), RUNNER_TEMP=tmp, TMPDIR=tmp)

            def stub(path, body):
                path.write_text("#!/bin/bash\n" + body + "\n")
                path.chmod(0o755)

            def run(script, **values):
                return subprocess.run(["bash", "-ec", script], cwd=root,
                                      env={**env, **values}).returncode

            stub(root / "uname", "echo arm64")
            stub(root / "lipo", 'test -f "$1"')
            stub(target / "linkwise", 'test "$1" = --help')
            stub(target / "linkwise-modemd", 'test "$1" = --help')
            stub(root / "python3", """
if [[ $1 == tools/fetch-modem-profile.py ]]; then exit 0; fi
[[ $1 == tools/test-secure-transfer.py && $5 == "$SCENARIO" ]] || exit 2
echo "$5" >> attempts
[[ $5 != file && $5 != pin ]]
""")
            self.assertNotEqual(run(bundle), 0)
            (target / "build/libaws_lc_fips_test_crypto.dylib").touch()
            self.assertEqual(run(bundle), 0)
            digest = (root / "output").read_text().strip().split("=")[1]
            self.assertNotEqual(run(receipt["run"], ARTIFACT="", SHA256=digest), 0)
            self.assertNotEqual(run(receipt["run"], ARTIFACT="42", SHA256=""), 0)
            self.assertEqual(run(receipt["run"], ARTIFACT="42", SHA256=digest), 0)
            outcomes = [run(verify["run"], SCENARIO=s, SHA256=digest) for s in scenarios]
            self.assertEqual(outcomes, [1, 0, 1, 0, 0, 0, 0])
            with (root / "secure.tar").open("ab") as tar:
                tar.write(b"changed")
            self.assertNotEqual(run(verify["run"], SCENARIO="dns", SHA256=digest), 0)
            self.assertEqual((root / "attempts").read_text().splitlines(), SCENARIOS)


if __name__ == "__main__":
    unittest.main()
