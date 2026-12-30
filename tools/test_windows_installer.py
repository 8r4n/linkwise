"""Exercise Windows packaging and console checks without a signing key or live console."""
import ctypes
from importlib.util import module_from_spec, spec_from_file_location
import hashlib
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, call, patch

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

    def test_storage_checks_use_the_exact_staged_provider(self):
        self.build(None)
        test_dir = self.work / "test-provider"
        self.dll.write_bytes(b"unrelated build output")
        packager.copy_test_provider(self.stage, self.dll, test_dir)
        self.assertEqual(list(test_dir.iterdir()), [test_dir / PROVIDER])
        self.assertEqual((test_dir / PROVIDER).read_bytes(), b"test crypto module")
        with self.assertRaises(FileExistsError):
            packager.copy_test_provider(self.stage, self.dll, test_dir)
        (self.stage / PROVIDER).write_bytes(b"replacement")
        with self.assertRaisesRegex(ValueError, "provider changed"):
            packager.copy_test_provider(self.stage, self.dll, self.work / "tampered")
        self.assertFalse((self.work / "tampered").exists())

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
        self.run.side_effect = [x64 + PROVIDER, x64]
        self.assertEqual(packager.windows_provider(cli, messages(), "x64os"), self.dll)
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

    def arm64_fixture(self):
        prefix = self.work.resolve() / "provider"
        stub = patch.object(packager, "ARM64_AWSLC", prefix)
        stub.start()
        self.addCleanup(stub.stop)
        files = {
            "aws-lc-revision.txt": packager.ARM64_AWSLC_REVISION + "\n",
            "aws-lc-LICENSE": "ARM64 test license",
            "include/openssl/base.h": ('#define AWSLC_VERSION_NUMBER_STRING "5.17.0"\n'
                                       '#define AWSLC_FIPS_VERSION_NUMBER 5\n'),
            "lib/crypto.lib": "import library",
            "bin/crypto.dll": "ARM64 crypto fixture",
            "share/rust/aws_lc_bindings.rs": "versioned bindings",
        }
        for name, data in files.items():
            path = prefix / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(data, encoding="utf-8")
        return prefix

    def test_arm64_build_requires_pinned_prefix(self):
        prefix = self.arm64_fixture()
        env = {
            "PATH": "tools",
            "AWS_LC_FIPS_SYS_USE_SYSTEM": "0",
            "AWS_LC_FIPS_SYS_STATIC": "1",
            "AWS_LC_FIPS_SYS_SYSTEM_SKIP_VERSION_CHECK": "1",
            "AWS_LC_FIPS_SYS_SYSTEM_DIR_aarch64_pc_windows_msvc": "other",
            "AWS_LC_FIPS_SYS_SYSTEM_BINDINGS": "other",
        }
        notice = packager.configure_windows_arm64(env)
        self.assertIn("AWS-LC v5.17.0", notice)
        self.assertIn("ARM64 test license", notice)
        self.assertEqual(env, {
            "PATH": str(prefix / "bin") + os.pathsep + "tools",
            "AWS_LC_FIPS_SYS_USE_SYSTEM": "1",
            "AWS_LC_FIPS_SYS_STATIC": "0",
            "AWS_LC_FIPS_SYS_SYSTEM_DIR": str(prefix),
            "AWS_LC_FIPS_SYS_SYSTEM_BINDINGS": str(prefix / "share/rust/aws_lc_bindings.rs"),
        })
        for name in ("aws-lc-revision.txt", "include/openssl/base.h", "lib/crypto.lib",
                     "bin/crypto.dll", "share/rust/aws_lc_bindings.rs", "aws-lc-LICENSE"):
            with self.subTest(name=name):
                path = prefix / name
                original = path.read_bytes()
                path.write_bytes(b"wrong" if name.endswith((".txt", ".h")) else b"")
                with self.assertRaises(ValueError):
                    packager.configure_windows_arm64(env)
                path.write_bytes(original)

    def test_arm64_cargo_binding_and_provider_provenance(self):
        prefix = self.arm64_fixture()
        cli = self.work / "linkwise.exe"
        out = self.work / "build"
        out.mkdir()
        (out / "bindings.rs").write_bytes((prefix / "share/rust/aws_lc_bindings.rs").read_bytes())
        (out / "fips_version.rs").write_text("5\n")
        source = {
            "reason": "build-script-executed",
            "package_id": "registry+https://github.com/rust-lang/crates.io-index#aws-lc-fips-sys@0.14.4",
            "linked_paths": [f"native={out}", f"native={prefix / 'lib'}"],
            "linked_libs": ["static:+whole-archive=aws_lc_fips_runtime_check", "dylib=crypto"],
            "out_dir": str(out),
        }

        def provider(**override):
            artifact = {"reason": "compiler-artifact", "target": {"name": "linkwise"},
                        "executable": str(cli)}
            messages = json.dumps(artifact) + "\n" + json.dumps(dict(source, **override))
            return packager.windows_provider(cli, messages, "arm64")

        arm = "   AA64 machine (ARM64)\n    KERNEL32.dll\n"
        x64 = "   8664 machine (x64)\n"
        self.run.side_effect = [arm + "crypto.dll", arm]
        self.assertEqual(provider(), prefix / "bin/crypto.dll")
        for reports in ([arm + PROVIDER, arm], [arm + "crypto.dll", x64],
                        [arm + "crypto.dll", arm + "libcrypto.dll"], [x64 + "crypto.dll", arm]):
            self.run.side_effect = reports
            with self.assertRaises(ValueError):
                provider()
        self.run.reset_mock()
        for override in ({"linked_libs": ["dylib=crypto"]},
                         {"linked_libs": [source["linked_libs"][0], "static=crypto"]},
                         {"linked_libs": [f"dylib={PROVIDER[:-4]}"]},
                         {"linked_paths": [f"native={out}", f"native={self.work}"]},
                         {"package_id": "wrong"}):
            with self.assertRaises(ValueError):
                provider(**override)
        (out / "crypto.lib").touch()
        with self.assertRaises(ValueError):
            provider()
        (out / "crypto.lib").unlink()
        for name in ("bindings.rs", "fips_version.rs"):
            data = (out / name).read_bytes()
            (out / name).write_bytes(b"stale")
            with self.assertRaises(ValueError):
                provider()
            (out / name).write_bytes(data)
        self.run.assert_not_called()

    def test_signed_arm64_manifest_pins_final_installed_bytes(self):
        prefix = self.arm64_fixture()

        def sign(*args, **kwargs):
            if args[:2] == ("signtool.exe", "sign"):
                args[-1].write_bytes(args[-1].read_bytes() + b" signed")
            return json.dumps(CAPABILITIES)

        self.run.side_effect = sign
        packager.build_exe(self.stage, self.work, "0.1.1", "arm64", self.output, "ISCC.exe",
                           "a" * 40, "Notices", prefix / "bin/crypto.dll")
        self.assertIn("/DProviderDLL=crypto.dll", self.run.call_args_list[-2].args)
        path = self.stage / "chat-provider.json"
        manifest = json.loads(path.read_text())
        self.assertEqual(manifest["aws_lc_revision"], packager.ARM64_AWSLC_REVISION)
        for key, name in (("provider_sha256", "crypto.dll"), ("cli_sha256", "linkwise.exe")):
            data = (self.stage / name).read_bytes()
            self.assertTrue(data.endswith(b" signed"))
            self.assertEqual(manifest[key], hashlib.sha256(data).hexdigest())
        with patch.object(smoke.platform, "machine", return_value="ARM64"):
            self.assertEqual(smoke.windows_chat_provider(self.stage, self.stage), self.stage / "crypto.dll")
            for key in ("aws_lc_revision", "provider_sha256", "cli_sha256", "architecture"):
                path.write_text(json.dumps(dict(manifest, **{key: "wrong"})))
                with self.assertRaisesRegex(RuntimeError, "does not match"):
                    smoke.windows_chat_provider(self.stage, self.stage)
            path.write_text(json.dumps(manifest))
            (self.stage / PROVIDER).touch()
            with self.assertRaisesRegex(RuntimeError, "locked private"):
                smoke.windows_chat_provider(self.stage, self.stage)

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


class ConsoleAttachmentTests(unittest.TestCase):
    def setUp(self):
        spec = spec_from_file_location("pq_console", Path(__file__).with_name("test-pq-console.py"))
        driver = self.driver = module_from_spec(spec)
        with patch.dict(sys.modules, msvcrt=Mock()), patch.object(ctypes, "WinDLL", create=True):
            spec.loader.exec_module(driver)
        driver.time, driver.os = Mock(), Mock()
        driver.time.monotonic.return_value = 0
        driver.attach, driver.detach, driver.snapshot = Mock(), Mock(), Mock()
        driver.mode, driver.write = Mock(), Mock()
        self.chat = driver.Chat.__new__(driver.Chat)
        self.chat.process = Mock(pid=123, returncode=17)
        self.chat.process.poll.return_value = None

    @staticmethod
    def error(code):
        exc = OSError()
        exc.winerror = code
        return exc

    def test_reattach_for_reply_does_not_resend_input(self):
        def written(handle, events, length, count):
            count._obj.value = length

        self.driver.write.side_effect = written
        self.driver.attach.side_effect = [None, self.error(1), self.error(6), None]
        self.driver.snapshot.return_value = "received"
        self.chat.enter("probe")
        self.chat.expect("received")
        self.assertEqual(self.driver.attach.call_args_list, [call(123)] * 4)
        self.assertEqual(self.driver.time.sleep.call_args_list, [call(0.05)] * 2)
        self.assertEqual(self.driver.detach.call_count, 2)
        self.driver.write.assert_called_once()

    def test_access_denied_stops_immediately(self):
        self.driver.attach.side_effect = self.error(5)
        with self.assertRaises(OSError):
            self.chat.enter("probe")
        self.driver.attach.assert_called_once_with(123)
        self.driver.time.sleep.assert_not_called()
        self.driver.detach.assert_not_called()
        self.driver.write.assert_not_called()

    def test_child_exit_stops_retry(self):
        self.chat.process.poll.side_effect = [None, 17]
        self.driver.attach.side_effect = self.error(1)
        with self.assertRaisesRegex(AssertionError, "chat exited early"):
            self.chat.enter("probe")
        self.driver.attach.assert_called_once_with(123)
        self.driver.write.assert_not_called()

    def test_no_retry_at_deadline(self):
        self.driver.attach.side_effect = self.error(6)
        self.driver.time.monotonic.side_effect = [0, 4.99, 5]
        with self.assertRaises(OSError):
            self.chat.enter("probe")
        self.driver.attach.assert_called_once_with(123)
        self.assertAlmostEqual(self.driver.time.sleep.call_args.args[0], 0.01)
        self.driver.write.assert_not_called()

    def test_write_failure_is_never_retried(self):
        self.driver.write.side_effect = self.error(1)
        with self.assertRaises(OSError):
            self.chat.enter("probe")
        self.driver.write.assert_called_once()
        self.driver.attach.assert_called_once_with(123)
        self.driver.detach.assert_called_once()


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
