"""Offline Git fixtures for the single-purpose preview merge gate."""

import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from preview_request import preview_tag


class PreviewTest(unittest.TestCase):
    def git(self, *args):
        return subprocess.check_output(["git", *args], stderr=subprocess.STDOUT, text=True).strip()

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(temp.name)
        self.git("init", "-q")
        self.git("config", "user.name", "Test")
        self.git("config", "user.email", "test@example.invalid")
        self.git("config", "commit.gpgsign", "false")
        Path("rust").mkdir()
        Path("rust/Cargo.toml").write_text('[package]\nname = "demo"\nversion = "0.1.1"\n')
        self.commit()
        self.base = self.git("rev-parse", "HEAD")
        self.git("checkout", "-q", "-b", "candidate")
        Path("release-requests").mkdir()
        self.request = Path("release-requests/v0.1.1-preview.txt")
        self.data = f"Publish v0.1.1-preview from {self.base}\n"

    def commit(self):
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "fixture")

    def merge(self):
        self.commit()
        self.git("checkout", "-q", "--detach", self.base)
        self.git("merge", "--no-ff", "-m", "merge fixture", "candidate")

    def test_approved_request_and_no_replay(self):
        self.request.write_text(self.data)
        self.merge()
        self.assertEqual(preview_tag(self.base), "v0.1.1-preview")
        previous = self.git("rev-parse", "HEAD")
        Path("other").write_text("unrelated")
        self.commit()
        self.assertIsNone(preview_tag(previous))
        self.assertIsNone(preview_tag(self.base))

    def test_request_cannot_change_a_build(self):
        self.request.write_text(self.data)
        Path("other").write_text("extra")
        self.merge()
        with self.assertRaises(ValueError):
            preview_tag(self.base)

    def test_unreviewed_linear_push(self):
        self.request.write_text(self.data)
        self.commit()
        with self.assertRaises(ValueError):
            preview_tag(self.base)

    def test_wrong_source(self):
        self.request.write_text(self.data.replace(self.base, "0" * 40))
        self.merge()
        with self.assertRaises(ValueError):
            preview_tag(self.base)

    def test_wrong_version(self):
        self.request.with_name("v0.1.2-preview.txt").write_text(self.data.replace("0.1.1", "0.1.2"))
        self.merge()
        with self.assertRaises(ValueError):
            preview_tag(self.base)

    def test_stacked_branch(self):
        Path("other").write_text("extra")
        self.commit()
        Path("other").unlink()
        self.request.write_text(self.data)
        self.merge()
        with self.assertRaises(ValueError):
            preview_tag(self.base)

    def test_no_symlink(self):
        self.request.symlink_to("../rust/Cargo.toml")
        self.merge()
        with self.assertRaises(ValueError):
            preview_tag(self.base)


if __name__ == "__main__":
    unittest.main()
