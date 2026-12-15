"""Offline tests for the public installer verifier."""

import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import verify_modem_preview as preview


class VerifyTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dest = Path(temp.name) / "checked"
        self.tag = "v0.1.1-preview"
        self.commit = "a" * 40
        self.release = dict(id=1, tag_name=self.tag, html_url=f"{preview.REPO}/releases/tag/{self.tag}",
                            draft=False, prerelease=True, published_at="2026-12-15T12:00:00Z", assets=[])
        self.contents = {}
        self.on_recheck = None
        self.reads = 0
        self.sha = [self.commit, self.commit]
        for filename in preview.names("0.1.1"):
            content = b"fake installer " + filename.encode()
            digest = hashlib.sha256(content).hexdigest()
            self.add(filename, content)
            self.add(filename + ".sha256", f"{digest}  {filename}\r\n".encode())

    def add(self, name, data):
        url = f"{preview.REPO}/releases/download/{self.tag}/{name}"
        self.contents[url] = data
        self.release["assets"].append(dict(id=len(self.release["assets"])+2, name=name, browser_download_url=url, state="uploaded",
                                           digest="sha256:" + hashlib.sha256(data).hexdigest(),
                                           size=len(data)))

    def fetch(self, url, limit):
        if url == f"{preview.API}/commits/refs/tags/{self.tag}":
            return json.dumps({"sha": self.sha.pop(0)}).encode()
        if url == f"{preview.API}/releases/tags/{self.tag}":
            self.reads += 1
            if self.reads == 2 and self.on_recheck:
                self.on_recheck()
            return json.dumps(self.release).encode()
        return self.contents[url]

    def check(self):
        with patch.object(preview, "fetch", self.fetch):
            return preview.verify(self.tag, self.commit, self.dest)

    def test_complete_set_and_no_overwrite(self):
        self.assertEqual(len(self.check()["sha256"]), 16)
        self.assertEqual(len(list(self.dest.iterdir())), 18)
        with self.assertRaises(FileExistsError):
            self.check()

    def fail_closed(self):
        with self.assertRaises((ValueError, KeyError)):
            self.check()
        self.assertEqual(list(self.dest.parent.iterdir()), [])

    def test_altered_binary(self):
        self.contents[self.release["assets"][0]["browser_download_url"]] = b"tampered"
        self.fail_closed()

    def test_rehashed_invalid_sidecar(self):
        asset = self.release["assets"].pop()
        self.add(asset["name"], b"0" * 64 + b"  incorrect.exe\n")
        self.fail_closed()

    def test_missing_asset(self):
        self.release["assets"].pop()
        self.fail_closed()

    def test_changed_origin(self):
        self.release["assets"][0]["browser_download_url"] = "https://example.invalid/installer"
        self.fail_closed()

    def test_moved_tag(self):
        self.sha[1] = "f" * 40
        self.fail_closed()

    def test_draft(self):
        self.release["draft"] = True
        self.fail_closed()

    def test_missing_publication_date(self):
        self.release["published_at"] = None
        self.fail_closed()

    def test_replaced_release(self):
        self.on_recheck = lambda: self.release.update(id=99)
        self.fail_closed()

    def test_withdrawn_release(self):
        self.on_recheck = lambda: self.release.update(draft=True)
        self.fail_closed()

    def test_deleted_sidecar(self):
        self.on_recheck = lambda: self.release["assets"].pop()
        self.fail_closed()

    def test_replaced_installer(self):
        self.on_recheck = lambda: self.release["assets"][0].update(id=99)
        self.fail_closed()

    def test_same_id_changed_digest(self):
        self.on_recheck = lambda: self.release["assets"][0].update(digest="sha256:" + "0"*64)
        self.fail_closed()

    def test_duplicate_asset_id(self):
        self.release["assets"][1]["id"] = self.release["assets"][0]["id"]
        self.fail_closed()

    def test_download_count_may_change(self):
        self.on_recheck = lambda: self.release["assets"][0].update(download_count=9)
        self.assertEqual(self.check()["release_id"], 1)
        self.assertEqual(self.reads, 2)

    def test_unsafe_redirect(self):
        for url in ("http://github.com/test", "https://example.invalid/test"):
            with self.assertRaises(ValueError):
                preview.GitHubRedirects().redirect_request(None, None, 302, "", {}, url)


if __name__ == "__main__":
    unittest.main()
