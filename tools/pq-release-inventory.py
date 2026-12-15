#!/usr/bin/env python3
"""Inventory locked source dependencies for eight modem previews. See pq-release-inventory.md."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import subprocess
import tarfile

REGISTRY = "registry+https://github.com/rust-lang/crates.io-index"
FEATURES = "audio-device,experimental-pq-chat"
PACKAGER = "tools/package-modem.py"
LICENSES = "tools/modem_licenses.py"
WINDOWS = "tools/build-windows-arm64-provider.ps1"
INPUTS = ("rust/Cargo.toml", "rust/Cargo.lock", PACKAGER, LICENSES, WINDOWS)
PROVIDER_FEATURES = {"aws-lc-fips-sys": "fips", "aws-lc-rs": "fips",
                     "rustls": "fips", "rustls-webpki": "aws-lc-rs-fips"}


def require(test, message):
    if not test:
        raise ValueError(message)


def output(root, *args):
    return subprocess.check_output(args, cwd=root, text=True).strip()


def digest(path):
    sha = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            sha.update(block)
    return sha.hexdigest()


def source(root):
    status = output(root, "git", "--no-optional-locks", "status", "--porcelain",
                    "--untracked-files=all", "--", "rust", PACKAGER, LICENSES, WINDOWS)
    require(not status, "use a clean Rust tree and clean packaging inputs")
    return {"revision": output(root, "git", "rev-parse", "HEAD"),
            "rust_tree": output(root, "git", "rev-parse", "HEAD:rust"),
            "sha256": {name: digest(root / name) for name in INPUTS}}


def lock_digests(root):
    # Cargo parses and validates the TOML. Format 1 metadata has no checksum.
    # Accept only the generated v4 registry package headers from this lockfile.
    lock = (root / "rust/Cargo.lock").read_text(encoding="utf-8")
    require(re.search(r"^version = 4$", lock, re.MULTILINE), "expected Cargo.lock v4")
    entries = {}
    for block in lock.split("\n[[package]]\n")[1:]:
        if '\nsource = ' not in block:
            require(block.startswith('name = "linkwise"\n'), "unexpected local dependency")
            continue
        match = re.match(
            r'name = "([A-Za-z0-9_-]+)"\nversion = "([A-Za-z0-9.+_-]+)"\n'
            r'source = "([^"\n]+)"\nchecksum = "([a-f0-9]{64})"\n', block)
        require(match, "unrecognized Cargo.lock package header")
        name, version, origin, checksum = match.groups()
        key = name + "@" + version
        require(origin == REGISTRY and key not in entries, "unexpected source for " + key)
        entries[key] = checksum
    return entries


def provider_header(archive, member, revision=None):
    # Read only the indicated header from the digest-verified archive.
    with tarfile.open(archive, "r|gz") as tar:
        if revision:
            require(tar.pax_headers.get("comment") == revision, "unexpected AWS-LC Git revision")
        for entry in tar:
            if entry.name == member:
                require(entry.isfile() and entry.size <= 1024 * 1024, "invalid AWS-LC header")
                data = tar.extractfile(entry).read()
                match = re.search(rb'^#define AWSLC_VERSION_NUMBER_STRING "([0-9.]+)"$',
                                  data, re.MULTILINE)
                require(match, "unknown AWS-LC header format")
                return {"header_sha256": hashlib.sha256(data).hexdigest(),
                        "version": match[1].decode("ascii")}
    raise ValueError("missing AWS-LC header")


def arm64_exception(root, archive):
    script = (root / WINDOWS).read_text(encoding="utf-8")
    packager = (root / PACKAGER).read_text(encoding="utf-8")

    def field(pattern):
        values = re.findall(pattern, script)
        require(len(values) == 1, "review Windows ARM64 provider pins")
        return values[0]

    version = field(r"\$archive = Join-Path \$work 'v([0-9.]+)\.tar\.gz'")
    url = "https://codeload.github.com/aws/aws-lc/tar.gz/refs/tags/v" + version
    size = int(field(r"\(Get-Item \$archive\)\.Length -ne (\d+)"))
    sha = field(r"\(Get-FileHash -LiteralPath \$archive -Algorithm SHA256\)\.Hash -ne\s+'([a-f0-9]{64})'")
    revision = field(r"\$revision = '([0-9a-f]{40})'")
    bindgen = field(r"cargo install --locked --version '=([0-9.]+)' --root \$tools bindgen-cli")
    require(f"$uri = '{url}'" in script and f'ARM64_AWSLC_REVISION = "{revision}"' in packager,
            "inconsistent Windows ARM64 provider pins")
    require(archive.stat().st_size == size and digest(archive) == sha,
            "unexpected Windows ARM64 provider archive")
    header = provider_header(archive, f"aws-lc-{version}/include/openssl/base.h", revision)
    require(header["version"] == version, "unexpected Windows ARM64 provider version")
    return dict(header, url=url, revision=revision, sha256=sha, bytes=size, bindgen_cli=bindgen)


def closure(root, target, checksums, components, providers):
    metadata = json.loads(output(root, "cargo", "metadata", "--offline", "--locked",
                                 "--manifest-path", "rust/Cargo.toml", "--format-version", "1",
                                 "--filter-platform", target, "--features", FEATURES))
    packages = {p["id"]: p for p in metadata["packages"]}
    nodes = {n["id"]: n for n in metadata["resolve"]["nodes"]}
    app = metadata["resolve"]["root"]
    require(packages[app]["name"] == "linkwise" and packages[app]["source"] is None,
            "unexpected Cargo root")
    features = sorted(nodes[app]["features"])
    require(features == ["audio-device", "experimental-pq-chat", "secure-transfer"],
            "unexpected CLI features on " + target)
    # Match the non-development graph traversal used for installer notices.
    pending, seen = [app], set()
    while pending:
        key = pending.pop()
        if key in seen:
            continue
        seen.add(key)
        for dep in nodes[key]["deps"]:
            if any(kind["kind"] != "dev" for kind in dep["dep_kinds"]):
                pending.append(dep["pkg"])

    dependencies, flags = [], {}
    for key in sorted(seen - {app}):
        package = packages[key]
        name, version = package["name"], package["version"]
        ref = name + "@" + version
        require(package["source"] == REGISTRY and ref in checksums, "unlocked source " + ref)
        if ref not in components:
            src = Path(package["manifest_path"]).parent
            require(src.name == name + "-" + version and src.parents[1].name == "src",
                    "expected Cargo registry source for " + ref)
            archive = src.parents[2] / "cache" / src.parent.name / (src.name + ".crate")
            require(digest(archive) == checksums[ref], "crate digest mismatch for " + ref)
            components[ref] = {"sha256": checksums[ref], "license": package["license"]}
            if name == "aws-lc-fips-sys":
                require("vendored" not in providers, "multiple AWS-LC FIPS crate versions")
                header = provider_header(archive, src.name + "/aws-lc/include/openssl/base.h")
                providers["vendored"] = dict(header, crate=ref)
        if name in PROVIDER_FEATURES:
            active = sorted(nodes[key]["features"])
            require(name not in flags and PROVIDER_FEATURES[name] in active,
                    "unexpected provider feature resolution for " + ref)
            flags[name] = {"crate": ref, "features": active}
        dependencies.append(ref)
    require(flags.keys() == PROVIDER_FEATURES.keys(), "incomplete provider chain for " + target)
    special = target == "aarch64-pc-windows-msvc"
    linux = target.endswith("linux-gnu")
    settings = {"AWS_LC_FIPS_SYS_USE_SYSTEM": "1" if special else "0",
                "AWS_LC_FIPS_SYS_STATIC": "1" if linux else "0",
                "modemd_features": FEATURES if linux else "audio-device"}
    if special:
        prefix = "rust/target/linkwise-aws-lc-arm64"
        settings["AWS_LC_FIPS_SYS_SYSTEM_DIR"] = prefix
        settings["AWS_LC_FIPS_SYS_SYSTEM_BINDINGS"] = prefix + "/share/rust/aws_lc_bindings.rs"
    return packages[app]["version"], {
        "resolved_root_features": features, "provider_features": flags,
        "aws_lc_source": "windows_arm64" if special else "vendored",
        "expected_packager_settings": settings,
        "dependencies": sorted(dependencies),
    }


def variants(version):
    rows = {}
    for cpu, arch, deb in (("aarch64", "arm64", "arm64"), ("x86_64", "x86_64", "amd64")):
        rows[f"linkwise-modem_{version}_{deb}.deb"] = cpu + "-unknown-linux-gnu"
        rows[f"linkwise-modem-{version}-1.{cpu}.rpm"] = cpu + "-unknown-linux-gnu"
        rows[f"linkwise-modem-{version}-macos-{arch}.pkg"] = cpu + "-apple-darwin"
        rows[f"linkwise-modem-{version}-windows-{arch}.exe"] = cpu + "-pc-windows-msvc"
    return rows


def inventory(root, archive):
    before = source(root)
    checksums = lock_digests(root)
    licenses = runpy.run_path(str(root / LICENSES))
    providers = {"windows_arm64": arm64_exception(root, archive)}
    targets, components, versions = {}, {}, set()
    for target in sorted(licenses["TARGETS"]):
        require(licenses["package_features"](target) == FEATURES, "review installer features")
        version, targets[target] = closure(root, target, checksums, components, providers)
        versions.add(version)
    require(len(versions) == 1, "inconsistent package versions")
    version = versions.pop()
    assets = variants(version)
    require(set(assets.values()) == targets.keys(), "review native installer target set")
    require(before == source(root), "source changed during inventory")
    return {
        "schema": "linkwise/pq-release-inventory/1", "source": before,
        "generator_sha256": digest(Path(__file__)), "cargo": output(root, "cargo", "--version"),
        "rustc": output(root, "rustc", "-vV").splitlines(), "version": version,
        "registry": REGISTRY, "requested_cli_features": FEATURES, "expected_assets": assets,
        "components": components, "targets": targets, "aws_lc_sources": providers,
        "scope": "Offline Cargo metadata, normal and build edges, development-only edges excluded",
        "limits": ["Metadata can unify optional features differently from a native build.",
                   "The inventory checks archives, not extracted source trees or compiled artifacts.",
                   "Target filtering does not establish the native build host dependency set."],
        "verification": {"registry_archives": "checked against Cargo.lock",
                         "windows_arm64_archive": "checked against builder size, SHA-256 and Git revision",
                         "compiled_inputs": "unknown", "installed_binaries": "unknown",
                         "approved_services": "unknown", "module_validation": "unknown"},
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1],
                        help="trusted Git checkout of the candidate source")
    parser.add_argument("--windows-arm64-archive", type=Path, required=True,
                        help="local AWS-LC source archive pinned by the native builder")
    args = parser.parse_args()
    os.environ.update(CARGO_NET_OFFLINE="true", RUSTUP_AUTO_INSTALL="0")
    print(json.dumps(inventory(args.root.resolve(), args.windows_arm64_archive), indent=2,
                     sort_keys=True))
