#!/usr/bin/env python3
"""Offline tests for WinGet artifact verification and manifest generation."""

import hashlib
from pathlib import Path
import re
import tempfile
import unittest
from unittest.mock import patch

import winget_manifest as wm


class WinGetManifestTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.assets = Path(temporary.name) / "assets"
        self.out = Path(temporary.name) / "out"
        self.assets.mkdir()
        self.version = "0.1.1"
        self.reported = {}
        for arch, suffix in wm.ARCHITECTURES.items():
            name = f"linkwise-modem-{self.version}-windows-{suffix}.exe"
            data = b"MZ" + (arch.encode() * 1031)
            (self.assets / name).write_bytes(data)
            self.reported[arch] = hashlib.sha256(data).hexdigest()
            (self.assets / (name + ".sha256")).write_bytes(
                f"{self.reported[arch]}  {name}\r\n".encode()
            )
        self.url = "http://127.0.0.1:8192/assets"

    def fixture(self, **kwargs):
        return wm.generate(self.version, self.out, fixture_dir=self.assets,
                           fixture_base_url=self.url, **kwargs)

    def test_release_downloads_sidecars_and_hashes_both_final_installers(self):
        expected_base = wm.REPO + "/releases/download/v0.1.1-preview/"
        requested = []

        def serve(url):
            requested.append(url)
            self.assertTrue(url.startswith(expected_base))
            return (self.assets / url[len(expected_base):]).open("rb")

        with patch.object(wm, "release_stream", side_effect=serve):
            dest = wm.generate(self.version, self.out)
            self.assertEqual(len(requested), 4)
            self.assertEqual(set(requested), {expected_base + p.name for p in self.assets.iterdir()})
            self.assertEqual(dest, self.out / "manifests/l/Linkwise/Modem/Preview/0.1.1")
            self.assertEqual(wm.generate(self.version, self.out), dest)
        self.assertEqual({p.name for p in dest.iterdir()}, {
            wm.PACKAGE + suffix for suffix in (".yaml", ".installer.yaml", ".locale.en-US.yaml")
        })
        for manifest in dest.iterdir():
            contents = manifest.read_text()
            self.assertTrue(contents.startswith("# yaml-language-server: $schema=https://aka.ms/"))
            self.assertIn("ManifestVersion: " + wm.SCHEMA, contents)
            self.assertNotIn("fixture", contents.lower())
            self.assertNotIn("127.0.0.1", contents)
        installer = (dest / (wm.PACKAGE + ".installer.yaml")).read_text()
        for arch, suffix in wm.ARCHITECTURES.items():
            self.assertIn(
                f'  - Architecture: {arch}\n    InstallerUrl: "{expected_base}'
                f'linkwise-modem-0.1.1-windows-{suffix}.exe"\n'
                f'    InstallerSha256: "{self.reported[arch].upper()}"\n', installer
            )
        spec = (Path(__file__).resolve().parents[1] / "packaging/linkwise-modem.iss").read_text()

        def app(key):
            return re.search(r"^" + key + r"=(.+)$", spec, re.MULTILINE).group(1)

        for field, value in [("ProductCode", app("AppId") + "_is1"), ("Publisher", app("AppPublisher")),
                             ("DisplayName", app("UninstallDisplayName")),
                             ("MinimumOSVersion", app("MinVersion") + ".0")]:
            self.assertIn(f"{field}: {value}\n", installer)
        self.assertIn("Scope: machine", installer)
        self.assertIn("InstallerType: inno", installer)
        self.assertIn("UpgradeBehavior: install", installer)

    def test_preview_discloses_opt_in_and_runtime_only_for_tested_version(self):
        key = wm.PACKAGE + ".locale.en-US.yaml"
        locale = wm.render("0.1.1", [], False)[key]
        self.assertIn("Experimental native encrypted chat", locale)
        self.assertIn("Encryption is off by default", locale)
        self.assertIn("ARM64 requires the Microsoft Visual C++ Redistributable", locale)
        self.assertNotIn("encrypted chat", wm.render("0.1.0", [], False)[key])

    def test_fixture_is_separate_single_arch_and_never_downloads(self):
        with patch.object(wm, "release_stream", side_effect=AssertionError("network used")):
            dest = self.fixture(fixture_arch="arm64")
        self.assertEqual(dest, self.out / "fixtures/Linkwise.Modem.Preview/0.1.1")
        self.assertFalse((self.out / "manifests").exists())
        for p in dest.iterdir():
            self.assertIn("Test fixture only.", p.read_text())
        installer = (dest / (wm.PACKAGE + ".installer.yaml")).read_text()
        self.assertIn(self.url + "/linkwise-modem-0.1.1-windows-arm64.exe", installer)
        self.assertNotIn("x64", installer)

    def test_missing_second_artifact_does_not_write_a_partial_manifest(self):
        next(self.assets.glob("*-arm64.exe")).unlink()
        with self.assertRaises(FileNotFoundError):
            self.fixture()
        self.assertFalse(self.out.exists())

    def test_rejects_changed_bytes_wrong_filename_and_extra_checksum_lines(self):
        exe = next(self.assets.glob("*x86_64.exe"))
        sidecar = self.assets / (exe.name + ".sha256")
        good = sidecar.read_bytes()
        for value, error in [
            (b"0" * 64 + b"  " + exe.name.encode(), "mismatch"),
            (good.replace(b"x86_64", b"arm64"), "filename"),
            (good + good, "Malformed"), (b"", "Malformed"),
        ]:
            with self.subTest(error=error):
                sidecar.write_bytes(value)
                with self.assertRaisesRegex(ValueError, error):
                    self.fixture()
                self.assertFalse(self.out.exists())
        sidecar.write_bytes(good)
        exe.write_bytes(b"MZtampered")
        with self.assertRaisesRegex(ValueError, "mismatch"):
            self.fixture()

    def test_rejects_non_executable_and_accidental_copy_across_targets(self):
        files = sorted(self.assets.glob("*.exe"))
        for data, error in [(b"404 page", "header"), (files[0].read_bytes(), "identical")]:
            files[1].write_bytes(data)
            (self.assets / (files[1].name + ".sha256")).write_text(
                f"{hashlib.sha256(data).hexdigest()} *{files[1].name}"
            )
            with self.assertRaisesRegex(ValueError, error):
                self.fixture()
            self.assertFalse(self.out.exists())

    def test_rejects_misnamed_versions_and_unsafe_fixture_inputs(self):
        for version in ("../1.2.3", "v0.1.1-preview", "0.1.1+7", "01.02.03", "0.65536.0"):
            with self.subTest(version=version), self.assertRaisesRegex(ValueError, "version"):
                wm.generate(version, self.out)
        for override in ({"fixture_dir": self.assets}, {"fixture_base_url": self.url},
                         {"fixture_arch": "arm64"}):
            with self.assertRaisesRegex(ValueError, "Fixture mode"):
                wm.generate(self.version, self.out, **override)
        for url in ("file:///etc", "https://user:password@host/a", "http://host/a?x=1",
                    "http://", "https://host/\nyaml"):
            with self.assertRaisesRegex(ValueError, "base URL"):
                wm.generate(self.version, self.out, fixture_dir=self.assets, fixture_base_url=url)

    def test_does_not_clobber_existing_output(self):
        dest = self.fixture()
        (dest / "keep").write_text("operator notes")
        with self.assertRaisesRegex(ValueError, "different contents"):
            self.fixture()
        self.assertEqual((dest / "keep").read_text(), "operator notes")

    def test_release_downloader_rejects_insecure_redirect(self):
        with self.assertRaisesRegex(ValueError, "HTTPS"):
            wm.HTTPSRedirects().redirect_request(None, None, 302, "", {}, "http://host/asset")


if __name__ == "__main__":
    unittest.main()
