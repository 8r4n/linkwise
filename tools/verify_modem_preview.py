"""Verify eight public modem installers without executing them. See verify-modem-preview.md."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
from urllib.parse import urlsplit
from urllib.request import build_opener, HTTPRedirectHandler

REPO = "https://github.com/8r4n/linkwise"
API = "https://api.github.com/repos/8r4n/linkwise"
MAX_INSTALLER = 256 * 1024 * 1024


class GitHubRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        url = urlsplit(newurl)
        if url.scheme != "https" or url.netloc not in {
            "github.com", "objects.githubusercontent.com", "release-assets.githubusercontent.com"
        }:
            raise ValueError("unexpected asset redirect")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch(url, limit):
    with build_opener(GitHubRedirects()).open(url, timeout=90) as handle:
        data = handle.read(limit + 1)
    if not data or len(data) > limit:
        raise ValueError("empty or oversized GitHub response")
    return data


def names(version):
    for arch in ("x86_64", "arm64"):
        for os_name, ext in (("windows", "exe"), ("macos", "pkg")):
            yield f"linkwise-modem-{version}-{os_name}-{arch}.{ext}"
    for arch in ("amd64", "arm64"):
        yield f"linkwise-modem_{version}_{arch}.deb"
    for arch in ("x86_64", "aarch64"):
        yield f"linkwise-modem-{version}-1.{arch}.rpm"


def release_snapshot(tag, version):
    release = json.loads(fetch(f"{API}/releases/tags/{tag}", 2_097_152))
    if (type(release["id"]) is not int or release["id"] <= 0
            or not isinstance(release["published_at"], str) or not release["published_at"].strip()
            or release["draft"] is not False or release["prerelease"] is not True
            or release["tag_name"] != tag or release["html_url"] != f"{REPO}/releases/tag/{tag}"):
        raise ValueError("expected a published Linkwise prerelease")
    assets = {item["name"]: item for item in release["assets"]}
    if len(assets) != len(release["assets"]):
        raise ValueError("duplicate asset names")
    # Download counts are expected to change during this check.
    required = {}
    ids = set()
    for name in names(version):
        for filename in (name, name + ".sha256"):
            item = assets[filename]
            asset_id = item["id"]
            if (type(asset_id) is not int or asset_id <= 0 or asset_id in ids
                    or type(item["size"]) is not int):
                raise ValueError("invalid or duplicate GitHub asset identity or size")
            ids.add(asset_id)
            required[filename] = {key: item[key] for key in
                                  ("id", "name", "size", "digest", "state", "browser_download_url")}
    return dict(id=release["id"], published_at=release["published_at"],
                html_url=release["html_url"], assets=required)


def verify(tag, sha, dest):
    match = re.fullmatch(r"v([0-9]+\.[0-9]+\.[0-9]+)-preview", tag)
    if not match or not re.fullmatch(r"[a-f0-9]{40}", sha):
        raise ValueError("expected vX.Y.Z-preview and a full lowercase commit SHA")
    if dest.exists() or dest.is_symlink():
        raise FileExistsError(dest)
    ref = f"{API}/commits/refs/tags/{tag}"
    if json.loads(fetch(ref, 4_194_304))["sha"] != sha:
        raise ValueError("unexpected tag target")
    release = release_snapshot(tag, match[1])
    assets = release["assets"]
    checks = {}
    with tempfile.TemporaryDirectory(dir=dest.parent) as scratch:
        root = Path(scratch)
        for name in names(match[1]):
            for suffix, limit in ((".sha256", 512), ("", MAX_INSTALLER)):
                filename = name + suffix
                url = f"{REPO}/releases/download/{tag}/{filename}"
                asset = assets[filename]
                if (asset["state"] != "uploaded" or asset["browser_download_url"] != url
                        or not 0 < asset["size"] <= limit):
                    raise ValueError(f"unexpected metadata for {filename}")
                content = fetch(url, asset["size"])
                digest = hashlib.sha256(content).hexdigest()
                if len(content) != asset["size"] or asset["digest"] != "sha256:" + digest:
                    raise ValueError(f"asset digest or size mismatch for {filename}")
                (root / filename).write_bytes(content)
                checks[filename] = digest
                del content
            sidecar = (root / (name + ".sha256")).read_bytes()
            if not re.fullmatch(digest.encode() + b"  " + re.escape(name.encode()) + rb"(?:\r?\n)?", sidecar):
                raise ValueError(f"sidecar mismatch for {name}")
        if release_snapshot(tag, match[1]) != release:
            raise ValueError("public release or required asset changed during verification")
        if json.loads(fetch(ref, 4_194_304))["sha"] != sha:
            raise ValueError("tag target changed during verification")
        result = dict(tag=tag, source_sha=sha, url=release["html_url"],
                      release_id=release["id"], published_at=release["published_at"],
                      asset_ids={k: v["id"] for k, v in assets.items()}, sha256=checks)
        (root / "preview.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
        (root / "SHA256SUMS").write_text("".join(f"{d}  {n}\n" for n, d in sorted(checks.items())))
        if dest.exists() or dest.is_symlink():
            raise FileExistsError(dest)
        root.rename(dest)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tag")
    parser.add_argument("commit")
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    evidence = verify(args.tag, args.commit, args.directory)
    print("Verified 8 installers and 8 checksum files for", evidence["url"])
