#!/usr/bin/env python3
"""Generate WinGet manifests from the final, anonymously downloadable Linkwise preview."""

import argparse
import hashlib
import json
from pathlib import Path
import re
import tempfile
from urllib.parse import urlsplit
from urllib.request import build_opener, HTTPRedirectHandler

REPO = "https://github.com/8r4n/linkwise"
PACKAGE = "Linkwise.Modem.Preview"
SCHEMA = "1.28.0"
PRODUCT_CODE = "io.github.8r4n.linkwise.modem_is1"
ARCHITECTURES = {"x64": "x86_64", "arm64": "arm64"}


class HTTPSRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urlsplit(newurl).scheme != "https":
            raise ValueError("Release assets must use HTTPS throughout the download")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def release_stream(url):
    return build_opener(HTTPSRedirects()).open(url, timeout=60)


def verified_hash(open_asset, filename):
    """Check GNU-style SHA-256 sidecar and hash the downloaded installer itself."""
    with open_asset(filename + ".sha256") as sidecar:
        data = sidecar.read(513)
    expected = re.fullmatch(
        rb"([0-9A-Fa-f]{64}) [ *]" + re.escape(filename.encode("ascii")) + rb"(?:\r?\n)?", data
    )
    if not expected:
        raise ValueError(f"Malformed or incorrect filename in {filename}.sha256")

    with open_asset(filename) as installer:
        magic = installer.read(2)
        if magic != b"MZ":
            raise ValueError(f"Missing Windows executable header in {filename}")
        digest = hashlib.sha256(magic)
        for chunk in iter(lambda: installer.read(1024 * 1024), b""):
            digest.update(chunk)
    actual = digest.hexdigest().upper()
    if actual != expected.group(1).decode("ascii").upper():
        raise ValueError(f"SHA-256 mismatch for {filename}")
    return actual


def render(version, installers, fixture):
    """Use plain YAML templates. Quote dynamic URLs and hashes as YAML strings."""
    def document(kind, body):
        schema = f"https://aka.ms/winget-manifest.{kind}.{SCHEMA}.schema.json"
        text = f"# yaml-language-server: $schema={schema}\n"
        if fixture:
            text += "# Test fixture only. Do not submit to the WinGet community repository.\n"
        text += f"\nPackageIdentifier: {PACKAGE}\nPackageVersion: {json.dumps(version)}\n"
        return text + body + f"ManifestType: {kind}\nManifestVersion: {SCHEMA}\n"

    installer = f"""InstallerType: inno
Scope: machine
MinimumOSVersion: 10.0.22000.0
ElevationRequirement: elevatesSelf
UpgradeBehavior: install
ProductCode: {PRODUCT_CODE}
AppsAndFeaturesEntries:
  - DisplayName: Linkwise Modem Preview
    Publisher: Linkwise project
    ProductCode: {PRODUCT_CODE}
Installers:
"""
    for arch, url, digest in installers:
        installer += (f"  - Architecture: {arch}\n"
                      f"    InstallerUrl: {json.dumps(url)}\n"
                      f"    InstallerSha256: {json.dumps(digest)}\n")
    chat = ""
    if version == "0.1.1":
        chat = (" Experimental native encrypted chat is included for isolated testing."
                " Encryption is off by default. ARM64 requires the Microsoft Visual C++ Redistributable.")
    locale = f"""PackageLocale: en-US
Publisher: Linkwise project
PublisherUrl: {REPO}
PublisherSupportUrl: {REPO}/issues
PackageName: Linkwise Modem Preview
PackageUrl: https://8r4n.github.io/linkwise/
License: Apache-2.0
LicenseUrl: {REPO}/blob/v{version}-preview/LICENSE
ShortDescription: HF software modem with native Windows audio and a radio-free simulator.
Description: This preview includes station diagnostics, a configuration wizard and a Windows service.{chat}
Tags:
  - amateur-radio
  - modem
  - radio
ReleaseNotesUrl: {REPO}/releases/tag/v{version}-preview
"""
    return {
        f"{PACKAGE}.yaml": document("version", "DefaultLocale: en-US\n"),
        f"{PACKAGE}.installer.yaml": document("installer", installer),
        f"{PACKAGE}.locale.en-US.yaml": document("defaultLocale", locale),
    }


def generate(version, output_dir, *, fixture_dir=None, fixture_base_url=None, fixture_arch=None):
    if not re.fullmatch(r"(?:0|[1-9][0-9]{0,4})(?:\.(?:0|[1-9][0-9]{0,4})){2}", version) or any(
        int(n) > 65535 for n in version.split(".")
    ):
        raise ValueError("Expected a three-part numeric Windows release version")
    if (fixture_dir is None) != (fixture_base_url is None) or (fixture_arch and fixture_dir is None):
        raise ValueError("Fixture mode requires both --fixture-dir and --fixture-base-url")
    if fixture_arch and fixture_arch not in ARCHITECTURES:
        raise ValueError(f"Unsupported fixture architecture: {fixture_arch}")

    fixture = fixture_dir is not None
    if fixture:
        parsed = urlsplit(fixture_base_url)
        if (parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username is not None
                or parsed.password is not None or parsed.query or parsed.fragment
                or any(c.isspace() or ord(c) < 32 for c in fixture_base_url)):
            raise ValueError("Expected an HTTP(S) fixture base URL without credentials, query or fragment")
        base = fixture_base_url.rstrip("/")
        dest = Path(output_dir) / "fixtures" / PACKAGE / version

        def open_asset(name):
            return (Path(fixture_dir) / name).open("rb")
    else:
        base = f"{REPO}/releases/download/v{version}-preview"
        dest = Path(output_dir) / "manifests" / "l" / Path(*PACKAGE.split(".")) / version

        def open_asset(name):
            return release_stream(f"{base}/{name}")

    installers = []
    for arch in ([fixture_arch] if fixture_arch else ARCHITECTURES):
        name = f"linkwise-modem-{version}-windows-{ARCHITECTURES[arch]}.exe"
        digest = verified_hash(open_asset, name)
        if any(found == digest for _, _, found in installers):
            raise ValueError("Both architecture-specific installers have identical bytes")
        installers.append((arch, f"{base}/{name}", digest))
    documents = render(version, installers, fixture)

    if dest.exists():
        if (set(p.name for p in dest.iterdir()) == set(documents)
                and all((dest / name).read_bytes() == doc.encode("utf-8") for name, doc in documents.items())):
            return dest
        raise ValueError(f"{dest} already exists with different contents; choose a fresh output directory")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as work:
        staged = Path(work) / version
        staged.mkdir()
        for name, doc in documents.items():
            (staged / name).write_bytes(doc.encode("utf-8"))
        staged.rename(dest)
    return dest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", required=True, help="numeric version in v<V>-preview")
    parser.add_argument("--output-dir", required=True, type=Path, help="root of the output tree")
    parser.add_argument("--fixture-dir", type=Path, help="test only: local installers and checksum files")
    parser.add_argument("--fixture-base-url", help="test only: URL serving the fixture directory to Windows")
    parser.add_argument("--fixture-arch", choices=ARCHITECTURES, help="test only: generate one installer entry")
    args = parser.parse_args()
    try:
        print(generate(**vars(args)))
    except (OSError, ValueError) as exc:
        parser.exit(1, f"{parser.prog}: {exc}\n")


if __name__ == "__main__":
    main()
