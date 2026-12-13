#!/usr/bin/env python3
"""Run WinGet lifecycle tests against an unpacked native CI installer before tagging."""

import argparse
import json
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import re
from shutil import copyfile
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
    parser.add_argument("--cleanup-empty-test-station-directory", action="store_true",
                        help="On a disposable host, remove the verified empty test station directory between trials")
    parser.add_argument("--suite", choices=("all", "direct", "validate", "winget", "winget-default", "winget-silent"),
                        default="all", help="Run all trials or select independent Setup or WinGet trials")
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
    evidence = args.evidence_dir.resolve()
    evidence.mkdir(parents=True, exist_ok=True)
    results = {}
    summary = evidence / "suite-results.json"
    if summary.exists():
        parser.error("Use a new evidence directory for each suite")

    def trial(label, manifest, extra):
        command = ["pwsh", "-NoProfile", "-NonInteractive", "-File",
                   str(Path(__file__).with_name("test-winget-lifecycle.ps1")),
                   "-ManifestDirectory", str(manifest), "-ExpectedArchitecture", args.arch,
                   "-PreviousInstaller", str(old), "-PreviousInstallerSha256", match[1],
                   "-EvidenceDirectory", str(evidence / label), *extra]
        if args.require_signed:
            command.append("-RequireSigned")
        if args.cleanup_empty_test_station_directory:
            command.append("-CleanupEmptyTestStationDirectory")
        result = subprocess.run(command, check=False)
        results[label] = {"exitCode": result.returncode,
                          "status": "passed" if result.returncode == 0 else "failed"}
        summary.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")

    with tempfile.TemporaryDirectory() as temp:
        temp = Path(temp)
        if args.suite in ("all", "direct"):
            # This manifest supplies reference hashes only. Direct mode calls
            # the original, locally built Setup and never invokes WinGet.
            reference = generate(version[1], temp / "direct", fixture_dir=assets,
                                 fixture_base_url="http://127.0.0.1", fixture_arch=args.arch)
            trial("direct-setup", reference, ["-DirectInstaller", str(candidates[0])])
        if args.suite in ("all", "validate", "winget", "winget-default", "winget-silent"):
            # Serve only the candidate and checksum on a transient loopback port.
            served = temp / "assets"
            served.mkdir()
            for path in (candidates[0], candidates[0].with_suffix(".exe.sha256")):
                copyfile(path, served / path.name)
            handler = partial(SimpleHTTPRequestHandler, directory=str(served))
            with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
                base = f"http://127.0.0.1:{server.server_port}"
                manifest = generate(version[1], temp / "winget", fixture_dir=served,
                                    fixture_base_url=base, fixture_arch=args.arch)
                worker = Thread(target=server.serve_forever, daemon=True)
                worker.start()
                try:
                    if args.suite == "validate":
                        # Validate and download only; this is not installation qualification.
                        trial("winget-validation", manifest, ["-ValidateOnly"])
                    # Each process requires a clean host and restores local manifest settings.
                    # A failure remains a failure, even if another install mode succeeds.
                    # The default fresh trial never seeds an older station, so a blocked
                    # pre-install prompt usually leaves a clean host for the silent trial.
                    if args.suite in ("all", "winget", "winget-default"):
                        trial("winget-default", manifest, ["-RunMode", "DefaultProgress"])
                    if args.suite in ("all", "winget", "winget-silent"):
                        trial("winget-silent", manifest, ["-RunMode", "Silent"])
                finally:
                    server.shutdown()
                    worker.join()
    if any(result["exitCode"] != 0 for result in results.values()):
        parser.exit(1, f"At least one lifecycle trial failed. See {summary}\n")


if __name__ == "__main__":
    main()
