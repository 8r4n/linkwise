"""Exercise Windows packager command construction without a signing key."""
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import modem_licenses

spec = spec_from_file_location("package_modem", Path(__file__).with_name("package-modem.py"))
packager = module_from_spec(spec)
spec.loader.exec_module(packager)


class WindowsInstallerTests(unittest.TestCase):
    def setUp(self):
        fixture = TemporaryDirectory()
        self.addCleanup(fixture.cleanup)
        self.work = Path(fixture.name)
        for name in packager.PROGRAMS:
            (self.work / f"{name}.exe").write_bytes(b"package test fixture")
        self.stage = self.work / "stage"
        self.output = self.work / "out" / "linkwise-modem-0.1.1-windows-x86_64.exe"
        stub = patch.object(packager, "run")
        self.run = stub.start()
        self.addCleanup(stub.stop)

    def build(self, thumbprint):
        packager.build_exe(self.stage, self.work, "0.1.1", "x64os", self.output,
                           "ISCC.exe", thumbprint, "Notices fixture\n")

    def test_signed_uses_inno_for_setup_and_embedded_uninstaller(self):
        thumbprint = "0123456789abcdef" * 2 + "01234567"
        self.build(thumbprint)
        commands = [call.args for call in self.run.call_args_list]
        for index, name in enumerate(packager.PROGRAMS):
            payload = self.stage / f"{name}.exe"
            self.assertEqual(commands[2 * index], (*packager.windows_signing_command(thumbprint), payload))
            self.assertEqual(commands[2 * index + 1], ("signtool", "verify", "/pa", "/tw", payload))
        compiler = commands[-2]
        self.assertEqual(compiler[0], "ISCC.exe")
        self.assertIn("/DLinkwiseSigning=1", compiler)
        self.assertIn("/SLinkwiseRelease=" + " ".join((*packager.windows_signing_command(thumbprint), "$f")), compiler)
        self.assertEqual(commands[-1], ("signtool", "verify", "/pa", "/tw", self.output))
        setup = Path(compiler[-1]).read_text(encoding="utf-8")
        self.assertIn("VersionInfoVersion={#AppVersion}", setup)
        self.assertIn("#ifdef LinkwiseSigning\nSignTool=LinkwiseRelease\nSignedUninstaller=yes\n#endif", setup)

    def test_unsigned_build_only_calls_compiler(self):
        self.build(None)
        self.run.assert_called_once()
        self.assertEqual(self.run.call_args.args[0], "ISCC.exe")
        self.assertFalse(any(str(arg).startswith(("/DLinkwiseSigning", "/SLinkwiseRelease"))
                             for arg in self.run.call_args.args))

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
