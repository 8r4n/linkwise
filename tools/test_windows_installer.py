"""Exercise Windows packager command construction without a signing key."""
from importlib.util import module_from_spec, spec_from_file_location
import json
import os
from pathlib import Path
import sys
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

PROVIDER = "aws_lc_fips_0_14_4_crypto.dll"
CAPABILITIES = {
    "experimental_pq_chat": True,
    "encryption_default": False,
    "strict_profile_requires_encryption": True,
}


class WindowsInstallerTests(unittest.TestCase):
    def setUp(self):
        fixture = TemporaryDirectory()
        self.addCleanup(fixture.cleanup)
        self.work = Path(fixture.name)
        for name in packager.PROGRAMS:
            (self.work / f"{name}.exe").write_bytes(b"package test fixture")
        self.dll = self.work / PROVIDER
        self.dll.write_bytes(b"test crypto module")
        self.stage = self.work / "stage"
        self.output = self.work / "out" / "linkwise-modem-0.1.1-windows-x86_64.exe"
        stub = patch.object(packager, "run")
        self.run = stub.start()
        self.addCleanup(stub.stop)
        self.run.return_value = json.dumps(CAPABILITIES)
        env = patch.dict(os.environ, SystemRoot=r"C:\Windows")
        env.start()
        self.addCleanup(env.stop)

    def build(self, thumbprint):
        packager.build_exe(self.stage, self.work, "0.1.1", "x64os", self.output,
                           "ISCC.exe", thumbprint, "Notices fixture\n", self.dll)

    def test_signed_uses_inno_for_setup_and_embedded_uninstaller(self):
        thumbprint = "0123456789abcdef" * 2 + "01234567"
        self.build(thumbprint)
        commands = [call.args for call in self.run.call_args_list]
        for index, name in enumerate([*(f"{name}.exe" for name in packager.PROGRAMS), PROVIDER]):
            payload = self.stage / name
            self.assertEqual(commands[2 * index], (*packager.windows_signing_command(thumbprint), payload))
            self.assertEqual(commands[2 * index + 1], ("signtool", "verify", "/pa", "/tw", payload))
        self.assertEqual(commands[-3], (self.stage / "linkwise.exe", "pki", "capabilities"))
        compiler = commands[-2]
        self.assertIn(f"/DProviderDLL={PROVIDER}", compiler)
        self.assertEqual(compiler[0], "ISCC.exe")
        self.assertIn("/DLinkwiseSigning=1", compiler)
        self.assertIn("/SLinkwiseRelease=" + " ".join((*packager.windows_signing_command(thumbprint), "$f")), compiler)
        self.assertEqual(commands[-1], ("signtool", "verify", "/pa", "/tw", self.output))
        setup = Path(compiler[-1]).read_text(encoding="utf-8")
        self.assertIn("VersionInfoVersion={#AppVersion}", setup)
        for name in ("{#ProviderDLL}", "chat-provider.json", *(Path(s).name for s in packager.CHAT_GUIDES)):
            self.assertIn('{#StageDir}\\' + name + '"', setup)
        self.assertIn("#ifdef LinkwiseSigning\nSignTool=LinkwiseRelease\nSignedUninstaller=yes\n#endif", setup)

    def test_unsigned_build_checks_cli_before_compiler(self):
        self.build(None)
        probe, _ = self.run.call_args_list
        self.assertEqual(probe.args, (self.stage / "linkwise.exe", "pki", "capabilities"))
        self.assertEqual(probe.kwargs["cwd"], self.stage)
        self.assertEqual(Path(probe.kwargs["env"]["PATH"]), Path(os.environ["SystemRoot"]) / "System32")
        self.assertEqual(self.run.call_args.args[0], "ISCC.exe")
        self.assertFalse(any(str(arg).startswith(("/DLinkwiseSigning", "/SLinkwiseRelease"))
                             for arg in self.run.call_args.args))

    def test_capability_mismatch_stops_before_compiler(self):
        self.run.return_value = json.dumps(dict(CAPABILITIES, encryption_default=True))
        with self.assertRaisesRegex(ValueError, "opt-in"):
            self.build(None)
        self.run.assert_called_once()

    def test_installed_provider_and_cli_integrity(self):
        self.build(None)
        with patch.object(smoke.platform, "machine", return_value="AMD64"):
            dll = smoke.windows_chat_provider(self.stage, self.stage)
            self.assertEqual(dll, self.stage / PROVIDER)
            for path in (dll, self.stage / "linkwise.exe"):
                data = path.read_bytes()
                path.write_bytes(b"wrong file")
                with self.assertRaisesRegex(RuntimeError, "does not match"):
                    smoke.windows_chat_provider(self.stage, self.stage)
                path.write_bytes(data)
            (self.stage / "stale.dll").touch()
            with self.assertRaisesRegex(RuntimeError, "locked private"):
                smoke.windows_chat_provider(self.stage, self.stage)

    def test_cargo_artifact_and_imports_match(self):
        cli = self.work / "linkwise.exe"
        source = {
            "reason": "build-script-executed",
            "package_id": "registry+https://github.com/rust-lang/crates.io-index#aws-lc-fips-sys@0.14.4",
            "linked_paths": [f"native={self.work}"],
            "linked_libs": [f"dylib={self.dll.stem}"],
            "out_dir": str(self.work),
        }

        def messages(**override):
            artifact = {"reason": "compiler-artifact", "target": {"name": "linkwise"},
                        "executable": str(cli)}
            return json.dumps(artifact) + "\n" + json.dumps(dict(source, **override))

        with self.assertRaisesRegex(ValueError, "one CLI"):
            packager.windows_provider(cli, json.dumps(source), "x64os")
        x64 = "   8664 machine (x64)\n    KERNEL32.dll\n"
        arm = "   AA64 machine (ARM64)\n    KERNEL32.dll\n"
        for architecture, machine in (("x64os", x64), ("arm64", arm)):
            self.run.side_effect = [machine + PROVIDER, machine]
            self.assertEqual(packager.windows_provider(cli, messages(), architecture), self.dll)
        for override in ({"package_id": "unrelated"}, {"linked_libs": ["static=crypto"]},
                         {"package_id": source["package_id"].replace("0.14.4", "0.14.3")},
                         {"out_dir": str(self.stage)}, {"linked_paths": []}):
            with self.assertRaises((ValueError, FileNotFoundError)):
                packager.windows_provider(cli, messages(**override), "x64os")
        for reports in ([x64, x64], [x64 + PROVIDER, arm], [arm + PROVIDER, x64],
                        [x64 + PROVIDER, x64 + "libcrypto.dll"], [x64 + "crypto.dll", x64]):
            self.run.side_effect = reports
            with self.assertRaises(ValueError):
                packager.windows_provider(cli, messages(), "x64os")

    def test_installed_trust_requires_disposable_ci_fixture(self):
        cli = self.work / "linkwise.exe"
        fixture = self.work / "fixture"
        fixture.mkdir()
        with patch.object(smoke, "run") as run, patch.dict(
                os.environ, GITHUB_ACTIONS="true", RUNNER_TEMP=str(self.work)):
            for unsafe in ("", str(self.work), str(self.work.parent)):
                os.environ["LINKWISE_TEST_PQ_FIXTURE"] = unsafe
                with self.assertRaises(RuntimeError):
                    smoke.smoke_windows_chat(cli)
            run.assert_not_called()
            os.environ["LINKWISE_TEST_PQ_FIXTURE"] = str(fixture)
            smoke.smoke_windows_chat(cli)
            self.assertEqual(run.call_args.args,
                             (sys.executable, "-B", Path(smoke.__file__).with_name("test-pq-windows.py"),
                              "--cli", cli))

    def test_invalid_thumbprint_never_runs_compiler(self):
        with self.assertRaisesRegex(ValueError, "hexadecimal"):
            self.build("not a SHA1 thumbprint")
        self.run.assert_not_called()
        self.assertFalse(self.stage.exists())


class FileNoticeTests(unittest.TestCase):
    def notice_for(self, crate, source_text):
        with TemporaryDirectory() as fixture:
            directory = Path(fixture)
            path = directory / modem_licenses.WINDOWS_NOTICE_FILES[crate]
            path.parent.mkdir(parents=True)
            path.write_text(source_text, encoding="utf-8")
            return modem_licenses.windows_file_notice(crate, directory)

    def test_unicode_version_comes_from_resolved_dependency(self):
        for crate in ("unicode-segmentation", "unicode-width"):
            value = self.notice_for(crate, "pub const UNICODE_VERSION: (u8, u8, u8) = (18, 2, 3);")
            self.assertIn("Unicode Character Database 18.2.3", value)
            self.assertIn("UNICODE LICENSE V3", value)
            self.assertIn("1991-2026 Unicode, Inc.", value)

    def test_changed_table_format_requires_license_review(self):
        with self.assertRaisesRegex(ValueError, "Unicode data version"):
            self.notice_for("unicode-width", "// Generated table without version")

    def test_base64_tables_carry_original_bsd_license(self):
        for crate in ("mail-builder", "mail-parser"):
            value = self.notice_for(crate, "/* Table adapted from Nick Galbreath */")
            self.assertIn("Nick Galbreath", value)
            self.assertIn("THIS SOFTWARE IS PROVIDED", value)


if __name__ == "__main__":
    unittest.main()
