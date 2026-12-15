#!/usr/bin/env python3
"""Test installed Windows chat and trust storage with temporary identities. See test-pq-windows.md."""

import argparse
import csv
import hashlib
import io
import os
from pathlib import Path
import platform
import runpy
import subprocess
import sys
import tarfile
import tempfile
from urllib.request import urlopen
import zipfile

# Test-only OpenSSL builds. Copy three files from a verified archive, never into Setup.
PACKAGES = {
    "AMD64": ("win-64", "hcddeb53", "x64",
              "9573f874b2873e225e42fff83afa3c37dadab6d4cdf7b511385dbcaef3248d61"),
    "ARM64": ("win-arm64", "h70a9d5d", "arm64",
              "043a4c3a1201900e46db1054a2988e89800faeb780e9d2f640d18d1ab662898e"),
}


def prepare(folder):
    target, build, arch, digest = PACKAGES[platform.machine().upper()]
    name = f"openssl-3.5.10-{build}_0"
    with urlopen(f"https://conda.anaconda.org/conda-forge/{target}/{name}.conda",
                 timeout=90) as response:
        data = response.read(32 << 20)
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError("unexpected OpenSSL fixture checksum")
    folder.mkdir()
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        payload = archive.read(f"pkg-{name}.tar.zst")
    with tarfile.open(fileobj=io.BytesIO(payload), mode="r:zst") as archive:
        for entry in ("openssl.exe", f"libcrypto-3-{arch}.dll", f"libssl-3-{arch}.dll"):
            member = archive.getmember("Library/bin/" + entry)
            if not member.isfile():
                raise ValueError("unexpected OpenSSL fixture member")
            with archive.extractfile(member) as source, (folder / entry).open("xb") as dest:
                dest.write(source.read())


def check(cli, folder):
    bench = runpy.run_path(str(Path(__file__).with_name("test-pq-chat.py")))
    bench["plain_default"](cli)
    binary = folder / "openssl.exe"
    sid = next(csv.reader(subprocess.check_output(
        ["whoami.exe", "/user", "/fo", "csv", "/nh"], text=True).splitlines()))[1]
    with tempfile.TemporaryDirectory(dir=folder) as temporary:
        base = Path(temporary)
        state = base / "state"
        state.mkdir()
        for flags in (["/setowner", "*" + sid], ["/inheritance:r", "/grant:r", f"*{sid}:(OI)(CI)F"]):
            subprocess.run(["icacls.exe", state, *flags], check=True, timeout=20)
        os.environ["LINKWISE_PQ_STATE"] = str(state)
        profiles = base / "profiles"
        bench["issue"](profiles, binary)
        pki = bench["pki"]
        calls = bench["CALLS"]
        for call in calls:
            profile = profiles / (call + ".json")
            pki(cli, "check", profile, reject=True)
            pin = bench["pin"](cli, profile)
            pki(cli, "pq-enroll", profile, "0" * 64, reject=True)
            pki(cli, "pq-enroll", profile, pin)
            pki(cli, "check", profile)
            pki(cli, "pq-enroll", profile, pin, reject=True)
        outgoing = bench["chat"](cli, binary, profiles, calls)
        incoming = bench["chat"](cli, binary, profiles, calls[::-1])
        assert outgoing != incoming, "strict sessions reused an identifier"
        bench["revoke"](cli, profiles, binary, True, False)


def main():
    if os.name != "nt" or not __debug__:
        raise SystemExit("Use native Windows Python 3.14 without -O")
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--prepare", action="store_true")
    mode.add_argument("--cli", type=Path)
    mode.add_argument("--detached", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    root = Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    folder = Path(os.environ["LINKWISE_TEST_PQ_FIXTURE"])
    if not folder.is_absolute() or folder.parent.resolve(strict=True) != root or folder.is_symlink():
        parser.error("choose a fresh fixture directory immediately under RUNNER_TEMP")
    if args.prepare:
        prepare(folder)
    else:
        if folder.resolve(strict=True).parent != root or folder.is_junction():
            parser.error("unsafe fixture directory")
        if args.detached:
            check(args.detached.resolve(strict=True), folder)
            return
        # AttachConsole needs an unattached process. Keep the caller's
        # console and standard handles intact, including on test failure.
        result = subprocess.run(
            [sys.executable, "-B", __file__, "--detached", args.cli.resolve(strict=True)],
            creationflags=subprocess.DETACHED_PROCESS, stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=360)
        sys.stdout.buffer.write(result.stdout)
        result.check_returncode()


if __name__ == "__main__":
    main()
