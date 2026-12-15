"""Validate a single reviewed release request. See preview-request.md."""

import argparse
import re
import subprocess
import sys


def git(*args):
    return subprocess.check_output(["git", *args])


def preview_tag(before):
    """Return a validated tag or None for an unrelated push."""
    if not re.fullmatch(r"[0-9a-f]{40}", before):
        raise ValueError("Expected the full previous main commit")
    parents = git("show", "-s", "--format=%P", "HEAD").decode().split()
    if not parents or parents[0] != before:
        return None
    changes = git("diff", "--no-renames", "--name-status", "-z", before, "HEAD")
    if b"\0release-requests/" not in changes:
        return None

    if len(parents) != 2 or git("show", "-s", "--format=%P", parents[1]).strip() != before.encode():
        raise ValueError("Use a merge commit for a single request based on the reviewed main commit")
    if git("rev-parse", "HEAD^{tree}") != git("rev-parse", "HEAD^2^{tree}"):
        raise ValueError("The merge must preserve the reviewed request tree")

    manifest = git("show", "HEAD:rust/Cargo.toml")
    package = re.search(rb"(?ms)^\[package\]\s*(.*?)(?=^\[|\Z)", manifest)
    version = package and re.search(rb'(?m)^version = "(\d+\.\d+\.\d+)"$', package[1])
    if not version:
        raise ValueError("Expected one three-part package version in rust/Cargo.toml")
    tag = "v" + version[1].decode("ascii") + "-preview"
    path = "release-requests/" + tag + ".txt"
    if changes != b"A\0" + path.encode() + b"\0":
        raise ValueError("The only change must be the addition of " + path)
    if not git("ls-tree", "HEAD", "--", path).startswith(b"100644 blob "):
        raise ValueError("The request must be a regular, non-executable file")
    expected = f"Publish {tag} from {before}\n".encode()
    if git("show", "HEAD:" + path) != expected:
        raise ValueError("The request must name the current preview tag and reviewed base commit")
    return tag


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--before", required=True, help="full prior main SHA")
    parser.add_argument("--require", action="store_true", help="fail on missing or outdated request")
    args = parser.parse_args()
    try:
        tag = preview_tag(args.before)
    except (ValueError, subprocess.CalledProcessError) as error:
        sys.exit(str(error))
    if tag:
        print("tag=" + tag)
    elif args.require:
        sys.exit("No release request for this commit")


if __name__ == "__main__":
    main()
