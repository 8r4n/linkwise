"""Capture the Cargo build inventory for an experimental native chat client.

See pq-build-bom.md. Operate on a trusted, clean Rust tree on Linux.
"""
import argparse
import hashlib
import json
from pathlib import Path
import platform
import re
import subprocess
import sys
from urllib.parse import quote


def output(*args):
    return subprocess.check_output(args, text=True).strip()


def digest(path):
    value = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            value.update(block)
    return value.hexdigest()


def props(values):
    return [{"name": "linkwise:" + key, "value": str(value)}
            for key, value in sorted(values.items())]


def build(release):
    if platform.system() != "Linux":
        raise RuntimeError("only native Linux builds have been exercised")
    if output("git", "status", "--porcelain", "--", "rust"):
        raise RuntimeError("commit or isolate Rust tree changes before recording the build")
    source = output("git", "rev-parse", "HEAD:rust")
    toolchain = output("rustc", "-vV")
    host = next(line.split(": ")[1] for line in toolchain.splitlines()
                if line.startswith("host: "))
    common = ["--locked", "--offline", "--manifest-path", "rust/Cargo.toml",
              "--features", "experimental-pq-chat"]
    metadata = json.loads(output("cargo", "metadata", *common, "--format-version", "1",
                                 "--filter-platform", host))
    command = ["cargo", "build", *common, "--bin", "linkwise", "--message-format=json"]
    if release:
        command.append("--release")
    result = subprocess.run(command, capture_output=True, text=True)
    sys.stderr.write(result.stderr)
    messages = [json.loads(line) for line in result.stdout.splitlines()]
    for msg in messages:
        if msg["reason"] == "compiler-message":
            sys.stderr.write(msg["message"]["rendered"])
    result.check_returncode()
    packages = {p["id"]: p for p in metadata["packages"]}
    root = metadata["resolve"]["root"]
    used = {}
    binary = None
    features = None
    for artifact in messages:
        if artifact["reason"] != "compiler-artifact":
            continue
        name = artifact["package_id"]
        package = packages[name]
        if name == root:
            if artifact.get("executable") and artifact["target"]["name"] == "linkwise":
                binary = Path(artifact["executable"])
                features = artifact["features"]
            continue
        if package["source"] != "registry+https://github.com/rust-lang/crates.io-index":
            raise RuntimeError("unsupported package origin")
        used.setdefault(name, set()).update(artifact["target"]["kind"])
    if not binary or "experimental-pq-chat" not in features:
        raise RuntimeError("missing experimental CLI artifact")
    components = []
    snapshots = []
    for key, kinds in sorted(used.items()):
        item = packages[key]
        name, version = item["name"], item["version"]
        purl = "pkg:cargo/" + quote(name, safe="") + "@" + quote(version, safe="")
        properties = {"cargo-target-kinds": ",".join(sorted(kinds))}
        if name == "aws-lc-fips-sys":
            header = Path(item["manifest_path"]).parent / "aws-lc/include/openssl/base.h"
            match = re.search(r'^#define AWSLC_VERSION_NUMBER_STRING "([^"]+)"',
                              header.read_text(), re.MULTILINE)
            if not match:
                raise RuntimeError("unrecognized AWS-LC header")
            snapshots.append(match[1])
            properties.update({"aws-lc-header-version": match[1],
                               "aws-lc-header-sha256": digest(header)})
        components.append({"type": "library", "name": name, "version": version, "purl": purl,
                           "bom-ref": purl, "properties": props(properties)})
    if len(snapshots) != 1:
        raise RuntimeError("expected exactly one AWS-LC FIPS source version")
    dynamic = output("readelf", "-dW", binary)
    properties = {
        "cargo": output("cargo", "--version"),
        "rustc": toolchain,
        "cargo-build": " ".join(command),
        "cargo-features": ",".join(sorted(features)),
        "rust-tree": source,
        "cargo-lock-sha256": digest(Path("rust/Cargo.lock")),
        "kernel": platform.release(),
        "machine": platform.machine(),
        "elf-machine": next(line.split(":", 1)[1].strip() for line in
                            output("readelf", "-h", binary).splitlines() if "Machine:" in line),
        "elf-needed": ",".join(sorted(re.findall(r'\(NEEDED\).*?\[([^\]]+)\]', dynamic))),
        "scope": "Cargo build inputs including build scripts and proc macros",
        "module-validation": "unverified",
    }
    if (output("git", "status", "--porcelain", "--", "rust")
            or source != output("git", "rev-parse", "HEAD:rust")):
        raise RuntimeError("Rust tree changed during the build")
    return {
        "bomFormat": "CycloneDX", "specVersion": "1.6", "version": 1,
        "metadata": {
            "component": {"type": "application", "name": "linkwise",
                          "version": packages[root]["version"],
                          "hashes": [{"alg": "SHA-256", "content": digest(binary)}]},
            "properties": props(properties),
        },
        "components": components,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release", action="store_true", help="use the Cargo release profile")
    args = parser.parse_args()
    print(json.dumps(build(args.release), indent=2, sort_keys=True))
