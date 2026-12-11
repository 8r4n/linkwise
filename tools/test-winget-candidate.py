#!/usr/bin/env python3
"""Run WinGet lifecycle tests against an unpacked native CI installer before tagging."""

import argparse
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import re
import subprocess
import tempfile
from threading import Thread

from winget_manifest import ARCHITECTURES, generate


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--asset-dir", required=True, type=Path)
    parser.add_argument("--arch", required=True, choices=ARCHITECTURES)
    parser.add_argument("--previous-installer", required=True, type=Path)
    parser.add_argument("--evidence-dir", required=True, type=Path)
    parser.add_argument("--require-signed", action="store_true")
    args = parser.parse_args()
    old = args.previous_installer.resolve(strict=True)
    checksum = old.with_name(old.name + ".sha256").read_text(encoding="ascii").strip()
    match = re.fullmatch(r"([0-9a-fA-F]{64}) [ *]" + re.escape(old.name), checksum)
    if not match:
        parser.error("Older installer checksum must identify the supplied file")
    assets = args.asset_dir.resolve(strict=True)
    candidates = list(assets.glob(f"linkwise-modem-*-windows-{ARCHITECTURES[args.arch]}.exe"))
    if len(candidates) != 1:
        parser.error("Expected one candidate installer for the requested architecture")
    version = re.fullmatch(r"linkwise-modem-(\d+\.\d+\.\d+)-windows-.+\.exe", candidates[0].name)
    if not version:
        parser.error("Expected a numeric installer version")
    # Expose only the candidate and checksum, on loopback for this test's lifetime.
    with tempfile.TemporaryDirectory() as temp:
        from shutil import copyfile
        served = Path(temp) / "assets"
        served.mkdir()
        for path in (candidates[0], candidates[0].with_suffix(".exe.sha256")):
            copyfile(path, served / path.name)
        handler = partial(SimpleHTTPRequestHandler, directory=str(served))
        with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
            base = f"http://127.0.0.1:{server.server_port}"
            manifest = generate(version[1], Path(temp), fixture_dir=served,
                                fixture_base_url=base, fixture_arch=args.arch)
            worker = Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                command = ["pwsh", "-NoProfile", "-NonInteractive", "-File",
                           str(Path(__file__).with_name("test-winget-lifecycle.ps1")),
                           "-ManifestDirectory", str(manifest), "-ExpectedArchitecture", args.arch,
                           "-PreviousInstaller", str(old), "-PreviousInstallerSha256", match[1],
                           "-EvidenceDirectory", str(args.evidence_dir.resolve())]
                if args.require_signed:
                    command.append("-RequireSigned")
                subprocess.run(command, check=True)
            finally:
                server.shutdown()
                worker.join()


if __name__ == "__main__":
    main()
