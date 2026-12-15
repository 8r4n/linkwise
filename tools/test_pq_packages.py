"""Offline tests for the optional chat capability in native modem installers."""
from importlib.util import module_from_spec, spec_from_file_location
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import modem_licenses

spec = spec_from_file_location("package_modem", Path(__file__).with_name("package-modem.py"))
packager = module_from_spec(spec)
spec.loader.exec_module(packager)

CAPABILITIES = {
    "experimental_pq_chat": True,
    "encryption_default": False,
    "strict_profile_requires_encryption": True,
}
PROVIDER = "libaws_lc_fips_0_14_4_crypto.dylib"


class PackageTests(unittest.TestCase):
    def test_target_features_and_guide_links(self):
        for target in modem_licenses.TARGETS:
            with self.subTest(target=target):
                expected = "audio-device"
                if not target.endswith("-windows-msvc"):
                    expected += ",experimental-pq-chat"
                self.assertEqual(modem_licenses.package_features(target), expected)

        for platform in ("ubuntu", "fedora", "rocky-server", "macos", "windows"):
            with self.subTest(platform=platform), TemporaryDirectory() as tmp:
                docs = Path(tmp)
                packager.stage_guides(docs, platform, ())
                guide = docs / "encrypted-chat.md"
                if platform == "windows":
                    self.assertFalse(guide.exists())
                    continue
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
