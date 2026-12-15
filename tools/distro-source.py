#!/usr/bin/env python3
"""Export the native modem source from a Git commit (Python 3.11+)."""
import argparse
import gzip
import hashlib
import io
import os
from pathlib import Path
import re
import subprocess
import tempfile
import tomllib


ROOT = Path(__file__).resolve().parents[1]
FILES = (
    "LICENSE", "README.md", "rust/README.md", "rust/Cargo.toml", "rust/Cargo.lock",
    "docs/man/linkwise.1", "docs/man/linkwise-station.5", "docs/man/linkwise-modemd.8",
    "docs/install/fedora.md", "docs/install/ubuntu.md",
    "rust/docs/modem-setup.md", "rust/docs/modem-runtime.md", "rust/docs/pki.md",
    "packaging/systemd/linkwise-modem.service",
    "packaging/systemd/linkwise-modem-user.service",
    "packaging/systemd/80-linkwise-modem.preset",
    "packaging/selinux/linkwise_modem.te", "packaging/selinux/linkwise_modem.fc",
    "packaging/selinux/linkwise_modem_ports.cil",
    "tools/test-modem-cli.py", "tools/modem_licenses.py",
    "packaging/licenses/dasp_sample-0.11.0.txt",
)

# The independent 0.1.0 distribution snapshots predate the three section 1 additions.
COMPANION_PAGES = (
    "docs/man/linkwise-chat.1", "docs/man/linkwise-mail.1", "docs/man/linkwise-pki.1",
)


def git(*args):
    return subprocess.check_output(["git", "-C", ROOT, *args])


def publish(path, content):
    """Concurrent runs may share an identical archive, never overwrite another revision."""
    with tempfile.NamedTemporaryFile(dir=path.parent) as temp:
        temp.write(content)
        temp.flush()
        os.chmod(temp.name, 0o644)
        try:
            os.link(temp.name, path)
        except FileExistsError:
            if path.read_bytes() != content:
                raise SystemExit(f"{path} already contains different data; choose another output directory")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--revision", required=True, help="upstream commit, branch or tag")
    parser.add_argument("--output-dir", required=True, type=Path)
    args = parser.parse_args()

    commit = git("rev-parse", "--verify", "--end-of-options", f"{args.revision}^{{commit}}").decode().strip()
    manifest = tomllib.loads(git("show", f"{commit}:rust/Cargo.toml").decode())
    version = manifest["package"]["version"]
    if manifest["package"]["name"] != "linkwise" or not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version):
        parser.error("expected the linkwise modem manifest with a numeric release version")
    name = f"linkwise-{version}"
    # Restrict these trees to Rust source. A future recording, generated binary
    # or local measurement file cannot silently enter a distribution tarball.
    paths = git("ls-tree", "-r", "-z", "--name-only", commit, "--",
                "rust/src", "rust/tests", "rust/examples").decode().split("\0")
    sources = sorted(path for path in paths if path.endswith(".rs"))
    # Match the requested revision, even when the working tree is newer.
    companions = git("ls-tree", "--name-only", commit, "--", *COMPANION_PAGES).decode().splitlines()
    if companions and set(companions) != set(COMPANION_PAGES):
        parser.error("incomplete set of companion manual pages in the selected revision")
    archive = git("-c", "tar.umask=0022", "archive", "--format=tar", f"--prefix={name}/",
                  commit, "--", *FILES, *companions, *sources)
    compressed = io.BytesIO()
    with gzip.GzipFile(fileobj=compressed, mode="wb", compresslevel=9, mtime=0, filename="") as stream:
        stream.write(archive)
    data = compressed.getvalue()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    output = args.output_dir / f"{name}.tar.gz"
    checksum = f"{hashlib.sha256(data).hexdigest()}  {output.name}\n"
    publish(output, data)
    publish(output.with_suffix(".gz.sha256"), checksum.encode("ascii"))
    print(f"{commit} -> {output}\n{checksum}", end="")


if __name__ == "__main__":
    main()
