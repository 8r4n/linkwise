"""Offline tests for the optional chat capability in native modem installers."""
from importlib.util import module_from_spec, spec_from_file_location
import json
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import modem_licenses

spec = spec_from_file_location("package_modem", Path(__file__).with_name("package-modem.py"))
packager = module_from_spec(spec)
spec.loader.exec_module(packager)
spec = spec_from_file_location("smoke_package", Path(__file__).with_name("smoke-test-package.py"))
smoke = module_from_spec(spec)
spec.loader.exec_module(smoke)

CAPABILITIES = {
    "experimental_pq_chat": True,
    "encryption_default": False,
    "strict_profile_requires_encryption": True,
}
PROVIDER = "libaws_lc_fips_0_14_4_crypto.dylib"


class PackageTests(unittest.TestCase):
    def test_installed_unix_chat_modes(self):
        cli = Path("/usr/bin/linkwise")
        fixture = Path("/opt/pq-openssl/apps/openssl")
        with patch.object(smoke, "run") as run, patch.dict(
                os.environ, LINKWISE_PQ_STATE="/not-a-test", DYLD_LIBRARY_PATH="/build",
                LD_PRELOAD="override"):
            smoke.smoke_unix_chat(cli, None)
            self.assertEqual(run.call_args.args[-3:], ("--cli", cli, "--plain-only"))
            for uid in (0, 1000):
                with self.subTest(uid=uid), patch.object(os, "geteuid", return_value=uid, create=True):
                    run.reset_mock()
                    smoke.smoke_unix_chat(cli, fixture)
                    self.assertEqual(run.call_count, 2)
                    args = run.call_args_list[0].args
                    prefix = ("sudo", "-n", "-H", "-u", "nobody", "--") if uid == 0 else ()
                    self.assertEqual(args, (*prefix, sys.executable, "-B",
                                            Path(__file__).resolve().with_name("test-pq-chat.py"),
                                            "--cli", cli, "--openssl", fixture, "--live-revocation"))
                    self.assertEqual(run.call_args.args, (*prefix, sys.executable, "-B",
                                      Path(__file__).resolve().with_name("test-pq-separated.py"),
                                      "--cli", cli, "--openssl", fixture, "--setup"))
                    env = run.call_args.kwargs["env"]
                    self.assertFalse({"LINKWISE_PQ_STATE", "DYLD_LIBRARY_PATH", "LD_PRELOAD"} & env.keys())
            run.reset_mock()
            run.side_effect = subprocess.CalledProcessError(1, "test-pq-chat.py")
            with patch.object(os, "geteuid", return_value=1000, create=True):
                with self.assertRaises(subprocess.CalledProcessError):
                    smoke.smoke_unix_chat(cli, fixture)
            run.assert_called_once()  # No fallback after a failed strict test.

    def test_target_features_and_guide_links(self):
        for target in modem_licenses.TARGETS:
            with self.subTest(target=target):
                expected = "audio-device,experimental-pq-chat"
                self.assertEqual(modem_licenses.package_features(target), expected)

        for platform in ("ubuntu", "fedora", "rocky-server", "macos", "windows"):
            with self.subTest(platform=platform), TemporaryDirectory() as tmp:
                docs = Path(tmp)
                packager.stage_guides(docs, platform, ())
                guide = docs / "encrypted-chat.md"
                self.assertIn("](encrypted-chat.md)", (docs / "Install.md").read_text())
                for source in packager.CHAT_GUIDES:
                    self.assertTrue((docs / Path(source).name).is_file())
                self.assertIn("](pq-enrollment.md)", guide.read_text())

    def test_capability_check_is_strict_and_does_not_use_loader_overrides(self):
        with patch.object(packager, "run") as run, patch.dict(
                os.environ, DYLD_LIBRARY_PATH="/tmp", LD_PRELOAD="/tmp/fake"):
            run.return_value = json.dumps(CAPABILITIES)
            packager.check_chat(Path("linkwise"))
            self.assertEqual(run.call_args.args[1:], ("pki", "capabilities"))
            env = run.call_args.kwargs["env"]
            self.assertNotIn("DYLD_LIBRARY_PATH", env)
            self.assertNotIn("LD_PRELOAD", env)
            for key, value in CAPABILITIES.items():
                run.return_value = json.dumps({**CAPABILITIES, key: not value})
                with self.assertRaises(ValueError):
                    packager.check_chat(Path("linkwise"))

    def test_only_current_cargo_provider_and_private_rpath(self):
        with TemporaryDirectory() as tmp, patch.object(packager, "run") as run:
            directory = Path(tmp)
            provider = directory / PROVIDER
            provider.write_bytes(b"test fixture")
            msg = json.dumps({
                "reason": "build-script-executed",
                "package_id": "registry+https://example.invalid/#aws-lc-fips-sys@0.14.4",
                "linked_paths": [f"native={directory}"],
            })
            reference = f"\t@rpath/{PROVIDER} (compatibility version 0.0.0)"
            rpath = "  cmd LC_RPATH\n  path @executable_path/../lib/linkwise (offset 12)"
            run.side_effect = [reference, rpath]
            self.assertEqual(packager.mac_provider("cli", msg), provider)
            run.side_effect = [reference, rpath]
            with self.assertRaises(ValueError):
                packager.mac_provider("cli", msg.replace("fips-sys", "unrelated"))
            run.side_effect = [reference, rpath + "\n  path /private/build (offset 12)"]
            with self.assertRaises(ValueError):
                packager.mac_provider("cli", msg)
            run.side_effect = [reference.replace("@rpath", "/private/build")]
            with self.assertRaises(ValueError):
                packager.mac_provider("cli", msg)

    def test_sign_and_verify_both_files_before_running_staged_client(self):
        for identity in (None, "Developer ID Application: Test"):
            with self.subTest(identity=identity), TemporaryDirectory() as tmp, \
                    patch.object(packager, "run", return_value=json.dumps(CAPABILITIES)) as run:
                work = Path(tmp)
                for filename in (*packager.PROGRAMS, PROVIDER):
                    (work / filename).write_bytes(b"test fixture")
                packager.build_pkg(work, work, "0.1.1", "arm64", work / "sample.pkg",
                                   None, identity, "test notices", work / PROVIDER)
                prefix = work / "payload/usr/local"
                cli = prefix / "bin/linkwise"
                provider = prefix / "lib/linkwise" / PROVIDER
                self.assertEqual(provider.read_bytes(), b"test fixture")
                self.assertTrue(os.access(cli, os.X_OK))
                calls = [item.args for item in run.call_args_list]
                check = calls.index((cli, "pki", "capabilities"))
                for path in (provider, cli):
                    signed = next(i for i, args in enumerate(calls)
                                  if args[0] == "codesign" and args[-2:] == (identity or "-", path))
                    verified = calls.index(("codesign", "--verify", "--strict", path))
                    self.assertLess(signed, verified)
                    self.assertLess(verified, check)


if __name__ == "__main__":
    unittest.main()
