#!/usr/bin/env python3
"""Build a native Linkwise modem preview installer."""
import argparse
import gzip
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import tempfile
from urllib.parse import quote, unquote, urlsplit
import xml.etree.ElementTree as ET

from modem_licenses import notices, package_features

ROOT = Path(__file__).resolve().parents[1]
PACKAGE_ID = "io.github.8r4n.linkwise.modem"
PROGRAMS = ("linkwise", "linkwise-modemd")
MAC_RPATH = "@executable_path/../lib/linkwise"
ARM64_AWSLC = ROOT / "rust/target/linkwise-aws-lc-arm64"
ARM64_AWSLC_REVISION = "3368c472b359e47089b28c3d66937eb55bcbe75e"
CHAT_GUIDES = (
    "docs/install/encrypted-chat.md",
    "docs/install/pki-issuer.md",
    "docs/architecture/experimental-pq-chat.md",
    "docs/architecture/pq-enrollment.md",
    "docs/architecture/pq-proof-history.md",
    "rust/docs/chat.md", "rust/docs/pki.md", "rust/docs/secure-transfer.md",
)
FORMATS = {"Darwin": ("pkg",), "Windows": ("exe",), "Linux": ("deb", "rpm")}
ARCHITECTURES = {
    "arm64": ("arm64", "aarch64", "arm64"),
    "x86_64": ("amd64", "x86_64", "x64os"),
}


def run(*args, cwd=ROOT, capture=False, env=None):
    return subprocess.run(
        args, cwd=cwd, env=env, check=True, text=True, stdout=subprocess.PIPE if capture else None
    ).stdout


def stage_guides(docs, guide, extra_guides):
    guides = {
        ROOT / "docs/install" / f"{guide}.md": "Install.md",
        ROOT / "rust/docs/modem-setup.md": "Station-setup.md",
    }
    if guide == "windows":
        guides[ROOT / "docs/install/winlink-quick-start.md"] = "Winlink-Quick-Start.md"
    guides.update({ROOT / path: Path(path).name for path in CHAT_GUIDES})
    guides.update({ROOT / "rust/docs" / name: name for name in extra_guides})

    for source, name in guides.items():
        def installed_link(match):
            destination = match[1]
            link = urlsplit(destination)
            if link.scheme or link.netloc or not link.path:
                return destination
            target = (source.parent / unquote(link.path)).resolve(strict=True)
            if target in guides:
                return link._replace(path=guides[target]).geturl()
            relative = quote(target.relative_to(ROOT).as_posix())
            return link._replace(scheme="https", netloc="github.com",
                                 path=f"/8r4n/linkwise/blob/main/{relative}").geturl()

        content = source.read_text(encoding="utf-8")
        # The installed guides share one directory and some have new filenames.
        content = re.sub(r"(?<=\]\()([^()\s]+)(?=\))", installed_link, content)
        (docs / name).write_text(content, encoding="utf-8")
        (docs / name).chmod(0o644)


def stage(binaries, docs, binary_dir, suffix, guide, third_party, extra_guides=()):
    binaries.mkdir(parents=True, exist_ok=True)
    docs.mkdir(parents=True, exist_ok=True)
    for program in PROGRAMS:
        name = program + suffix
        shutil.copyfile(binary_dir / name, binaries / name)
        (binaries / name).chmod(0o755)
    stage_guides(docs, guide, extra_guides)
    shutil.copyfile(ROOT / "LICENSE", docs / "LICENSE")
    (docs / "LICENSE").chmod(0o644)
    notices_file = docs / "THIRD-PARTY-NOTICES.txt"
    notices_file.write_text(third_party, encoding="utf-8")
    notices_file.chmod(0o644)


def check_chat(cli):
    # Resolve the staged provider without help from the build environment.
    env = {k: v for k, v in os.environ.items() if not k.startswith(("DYLD_", "LD_"))}
    if cli.suffix == ".exe":
        env["PATH"] = str(Path(os.environ["SystemRoot"]) / "System32")
    info = json.loads(run(cli, "pki", "capabilities", cwd=cli.parent, capture=True, env=env))
    if (info.get("experimental_pq_chat") is not True
            or info.get("encryption_default") is not False
            or info.get("strict_profile_requires_encryption") is not True):
        raise ValueError("staged CLI lacks the expected opt-in encrypted chat policy")


def stage_man_pages(directory, *, compress=False):
    for name in ("linkwise.1", "linkwise-chat.1", "linkwise-mail.1",
                 "linkwise-pki.1", "linkwise-modemd.8", "linkwise-station.5"):
        source = ROOT / "docs/man" / name
        section = directory / ("man" + source.suffix[1:])
        section.mkdir(parents=True, exist_ok=True)
        destination = section / (name + ".gz" if compress else name)
        if compress:
            destination.write_bytes(gzip.compress(source.read_bytes(), mtime=0))
        else:
            shutil.copyfile(source, destination)
        destination.chmod(0o644)


def stage_linux_units(payload):
    for scope, source in (("system", "linkwise-modem.service"), ("user", "linkwise-modem-user.service")):
        directory = payload / "usr/lib/systemd" / scope
        directory.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / "packaging/systemd" / source, directory / "linkwise-modem.service")


def build_deb(work, binary_dir, version, architecture, output, third_party):
    debian = work / "debian"
    payload = debian / "linkwise-modem"
    stage(payload / "usr/bin", payload / "usr/share/doc/linkwise-modem", binary_dir, "", "ubuntu", third_party)
    check_chat(payload / "usr/bin/linkwise")
    stage_man_pages(payload / "usr/share/man", compress=True)
    stage_linux_units(payload)
    (debian / "control").write_text(
        "Source: linkwise-modem\n\nPackage: linkwise-modem\nArchitecture: any\n",
        encoding="utf-8",
    )
    control = payload / "DEBIAN"
    control.mkdir()
    dependencies = run(
        "dpkg-shlibdeps", "-O", *((payload / "usr/bin" / name).relative_to(work) for name in PROGRAMS),
        cwd=work, capture=True,
    ).strip().removeprefix("shlibs:Depends=")
    if not dependencies or dependencies.startswith("shlibs:"):
        raise RuntimeError("dpkg-shlibdeps did not report shared-library dependencies")
    (control / "control").write_text(
        f"Package: linkwise-modem\nVersion: {version}\nArchitecture: {architecture}\n"
        "Maintainer: Linkwise project\n"
        "Section: hamradio\nPriority: optional\n"
        f"Depends: init-system-helpers, {dependencies}\n"
        "Homepage: https://github.com/8r4n/linkwise\n"
        "Description: Linkwise modem preview\n"
        " Station diagnostics and local modem simulations for amateur radio.\n",
        encoding="utf-8",
    )
    (debian / "changelog").write_text(
        f"linkwise-modem ({version}) unstable; urgency=medium\n\n"
        "  * Build Linkwise modem.\n\n"
        " -- Linkwise project <noreply@github.com>  Thu, 12 Nov 2026 00:00:00 +0000\n",
        encoding="utf-8",
    )
    (debian / "compat").write_text("13\n", encoding="ascii")
    env = dict(os.environ, DEB_RULES_REQUIRES_ROOT="no")
    # --no-start suppresses debhelper's stop script as well. Stop only on
    # removal and restart only an already running service on upgrade.
    (debian / "linkwise-modem.prerm").write_text(
        '#!/bin/sh\nset -e\n'
        'if [ "$1" = remove ] && [ -d /run/systemd/system ]; then\n'
        '    deb-systemd-invoke stop linkwise-modem.service >/dev/null\n'
        'fi\n#DEBHELPER#\n', encoding="ascii",
    )
    (debian / "linkwise-modem.postinst").write_text(
        '#!/bin/sh\nset -e\n#DEBHELPER#\n'
        'if [ "$1" = configure ] && [ -n "$2" ] && [ -d /run/systemd/system ]; then\n'
        '    systemctl try-restart linkwise-modem.service\n'
        'fi\n', encoding="ascii",
    )
    run("dh_installsystemd", "--no-enable", "--no-start", cwd=work, env=env)
    run("dh_installsystemduser", "--no-enable", cwd=work, env=env)
    run("dh_installdeb", cwd=work, env=env)
    run("dpkg-deb", "--root-owner-group", "--build", payload, output)


def build_rpm(work, binary_dir, version, architecture, output, third_party, release="1"):
    payload = work / "payload"
    full = release == "3.rockyfull"
    mail = full or release == "1.rockymail"
    docs = payload / "usr/share/doc/linkwise-modem"
    extra_guides = ("modem-demo.md",) if full else ()
    stage(payload / "usr/bin", docs, binary_dir, "", "rocky-server" if mail else "fedora",
          third_party, extra_guides)
    check_chat(payload / "usr/bin/linkwise")
    stage_man_pages(payload / "usr/share/man")
    stage_linux_units(payload)
    if full:
        shutil.copy2(binary_dir / "modem-demo", payload / "usr/bin/modem-demo")
    if mail:
        for protocol in ("smtp", "imap"):
            name = f"linkwise-mail-{protocol}.service"
            shutil.copyfile(ROOT / "packaging/systemd" / name, payload / "usr/lib/systemd/system" / name)
    shutil.copytree(ROOT / "packaging/selinux", work / "selinux")
    shutil.copyfile(ROOT / "packaging/systemd/80-linkwise-modem.preset", work / "80-linkwise-modem.preset")
    run(
        "rpmbuild", "-bb", "--define", f"_topdir {work}", "--define",
        f"linkwise_version {version}", "--define", f"linkwise_release {release}",
        "--target", architecture,
        ROOT / "packaging/linkwise-modem.spec",
    )
    shutil.copyfile(next((work / "RPMS" / architecture).glob("*.rpm")), output)


def mac_provider(cli, messages):
    """Use this build's reported native link directory, never a stale dylib glob."""
    libraries = run("otool", "-L", cli, capture=True)
    names = re.findall(r"^\s+@rpath/(libaws_lc_fips_[A-Za-z0-9_]+_crypto\.dylib)\s",
                       libraries, re.MULTILINE)
    if len(names) != 1:
        raise ValueError("expected one @rpath AWS-LC provider in the packaged CLI")
    paths = re.findall(r"^\s*path (.+?) \(offset \d+\)", run("otool", "-l", cli, capture=True),
                       re.MULTILINE)
    if paths != [MAC_RPATH]:
        raise ValueError(f"unexpected CLI runtime search paths: {paths}")
    candidates = set()
    for line in messages.splitlines():
        item = json.loads(line)
        if (item["reason"] == "build-script-executed"
                and "#aws-lc-fips-sys@" in item["package_id"]):
            for entry in item["linked_paths"]:
                if entry.startswith("native="):
                    path = Path(entry[7:]) / names[0]
                    if path.is_file():
                        candidates.add(path)
    if len(candidates) != 1:
        raise ValueError("expected one matching AWS-LC dylib in the Cargo build outputs")
    return candidates.pop()


def build_pkg(work, binary_dir, version, architecture, output, identity, application_identity,
              third_party, provider):
    payload = work / "payload"
    stage(
        payload / "usr/local/bin", payload / "usr/local/share/doc/linkwise-modem",
        binary_dir, "", "macos", third_party,
    )
    private = payload / "usr/local/lib/linkwise" / provider.name
    private.parent.mkdir(parents=True)
    shutil.copyfile(provider, private)
    private.chmod(0o755)
    # Developer ID builds sign the provider and its consumer with the same
    # identity. Development builds use explicit ad hoc signatures.
    cli = payload / "usr/local/bin/linkwise"
    signing = ("--options", "runtime", "--timestamp") if application_identity else ()
    for path in (private, cli):
        run("codesign", "--force", *signing, "--sign", application_identity or "-", path)
        run("codesign", "--verify", "--strict", path)
    check_chat(cli)
    stage_man_pages(payload / "usr/local/share/man")
    macos = ROOT / "packaging/macos"
    app = payload / "Applications/Linkwise Station.app"
    contents = app / "Contents"
    executables = contents / "MacOS"
    agents = contents / "Library/LaunchAgents"
    executables.mkdir(parents=True)
    agents.mkdir(parents=True)
    shutil.copyfile(macos / "Info.plist", contents / "Info.plist")
    agent = "io.github.8r4n.linkwise.modem.station.plist"
    shutil.copyfile(macos / agent, agents / agent)
    shutil.copy2(payload / "usr/local/bin/linkwise-modemd", executables)
    cpu = "arm64" if architecture == "arm64" else "x86_64"
    run("swiftc", "-target", f"{cpu}-apple-macos13", macos / "Station.swift",
        "-o", executables / "LinkwiseStation")
    if application_identity:
        sign = ("codesign", "--force", "--options", "runtime", "--timestamp",
                "--sign", application_identity)
        for item in (executables / "linkwise-modemd", payload / "usr/local/bin/linkwise-modemd", app):
            run(*sign, "--entitlements", macos / "Station.entitlements", item)
        run("codesign", "--verify", "--deep", "--strict", app)
    component = work / "linkwise-modem-component.pkg"
    run(
        "pkgbuild", "--root", payload, "--ownership", "recommended", "--identifier",
        PACKAGE_ID, "--version", version, "--install-location", "/", component,
    )
    distribution = ET.Element("installer-gui-script", {"minSpecVersion": "2"})
    ET.SubElement(distribution, "title").text = "Linkwise Modem Preview"
    ET.SubElement(distribution, "options", {"hostArchitectures": architecture, "customize": "never"})
    ET.SubElement(distribution, "domains", {"enable_localSystem": "true"})
    ET.SubElement(distribution, "welcome", {"file": "welcome.html"})
    outline = ET.SubElement(distribution, "choices-outline")
    ET.SubElement(outline, "line", {"choice": "linkwise-modem"})
    choice = ET.SubElement(distribution, "choice", {"id": "linkwise-modem", "visible": "false"})
    ET.SubElement(choice, "pkg-ref", {"id": PACKAGE_ID})
    ET.SubElement(distribution, "pkg-ref", {"id": PACKAGE_ID, "version": version}).text = component.name
    xml = work / "distribution.xml"
    ET.ElementTree(distribution).write(xml, encoding="utf-8", xml_declaration=True)
    signing = ("--sign", identity) if identity else ()
    run(
        "productbuild", "--distribution", xml, "--package-path", work, "--resources",
        ROOT / "packaging/macos", *signing, output,
    )


def windows_arm64_prefix():
    """Accept only the local installation prepared from the pinned AWS-LC release."""
    prefix = ARM64_AWSLC
    for name in ("aws-lc-revision.txt", "aws-lc-LICENSE", "bin/crypto.dll", "lib/crypto.lib",
                 "include/openssl/base.h", "share/rust/aws_lc_bindings.rs"):
        path = prefix / name
        if not path.is_file() or not path.stat().st_size or path.resolve(strict=True) != path:
            raise ValueError(f"missing or redirected ARM64 provider artifact: {name}")
    revision = (prefix / "aws-lc-revision.txt").read_text(encoding="ascii").strip()
    header = (prefix / "include/openssl/base.h").read_text(encoding="utf-8").splitlines()
    if (revision != ARM64_AWSLC_REVISION or '#define AWSLC_VERSION_NUMBER_STRING "5.17.0"' not in header
            or "#define AWSLC_FIPS_VERSION_NUMBER 5" not in header):
        raise ValueError("expected the pinned ARM64 AWS-LC v5.17.0 FIPS build")
    return prefix


def configure_windows_arm64(env):
    prefix = windows_arm64_prefix()
    # Target-specific crate overrides take precedence over the generic settings.
    # Discard inherited overrides, including alternate prefixes and binding files.
    for key in list(env):
        if key.upper().startswith("AWS_LC_FIPS_SYS_"):
            del env[key]
    env.update(
        AWS_LC_FIPS_SYS_USE_SYSTEM="1",
        AWS_LC_FIPS_SYS_STATIC="0",
        AWS_LC_FIPS_SYS_SYSTEM_DIR=str(prefix),
        AWS_LC_FIPS_SYS_SYSTEM_BINDINGS=str(prefix / "share/rust/aws_lc_bindings.rs"),
    )
    # The build-time FIPS probe is a native executable in Cargo's OUT_DIR.
    # Only the build needs this search path. Staging uses the adjacent DLL.
    env["PATH"] = str(prefix / "bin") + os.pathsep + env["PATH"]
    return ("\n\nAWS-LC v5.17.0 (Windows ARM64)\n"
            + (prefix / "aws-lc-LICENSE").read_text(encoding="utf-8") + "\n")


def windows_arm64_provider(item):
    prefix = windows_arm64_prefix()
    out = Path(item["out_dir"]).resolve(strict=True)
    # aws-lc-fips-sys links its startup FIPS_mode check from OUT_DIR and
    # imports the unprefixed shared library from the explicit installation.
    required = ["static:+whole-archive=aws_lc_fips_runtime_check", "dylib=crypto"]
    paths = [Path(p[7:]).resolve(strict=True) for p in item["linked_paths"] if p.startswith("native=")]
    if (sorted(item["linked_libs"]) != sorted(required) or paths != [out, prefix / "lib"]
            or (out / "crypto.lib").exists()):
        raise ValueError("expected the pinned ARM64 import library and FIPS startup check")
    if ((out / "bindings.rs").read_bytes() != (prefix / "share/rust/aws_lc_bindings.rs").read_bytes()
            or (out / "fips_version.rs").read_text(encoding="ascii").strip() != "5"):
        raise ValueError("ARM64 provider bindings or FIPS module version mismatch")
    return prefix / "bin/crypto.dll"


def windows_provider(cli, messages, architecture):
    """Find the exact native DLL imported by this Cargo release."""
    lock = (ROOT / "rust/Cargo.lock").read_text(encoding="utf-8")
    (version, source), = re.findall(
        r'^name = "aws-lc-fips-sys"\s+version = "(\d+\.\d+\.\d+)"\s+source = "([^"]+)"',
        lock, re.MULTILINE)
    if source != "registry+https://github.com/rust-lang/crates.io-index":
        raise ValueError("expected the locked crates.io provider")
    name = "aws_lc_fips_" + version.replace(".", "_") + "_crypto"
    candidates = []
    clients = []
    for line in messages.splitlines():
        item = json.loads(line)
        if (item["reason"] == "compiler-artifact" and item["target"]["name"] == "linkwise"
                and item.get("executable")):
            clients.append(Path(item["executable"]).resolve(strict=True))
        if (item["reason"] != "build-script-executed"
                or item["package_id"] != f"{source}#aws-lc-fips-sys@{version}"):
            continue
        if architecture == "arm64":
            candidates.append(windows_arm64_provider(item))
            continue
        if f"dylib={name}" not in item["linked_libs"]:
            raise ValueError("expected a dynamic AWS-LC build")
        for entry in item["linked_paths"]:
            if entry.startswith("native="):
                dll = Path(entry[7:]) / (name + ".dll")
                if dll.is_file() and not dll.is_symlink():
                    dll.resolve(strict=True).relative_to(Path(item["out_dir"]).resolve(strict=True))
                    candidates.append(dll)
    if cli.is_symlink() or clients != [cli.resolve(strict=True)] or len(candidates) != 1:
        raise ValueError("expected one CLI and one native provider from this Cargo build")
    provider, = candidates
    machine = {"x64os": "8664", "arm64": "aa64"}[architecture]
    for path in (cli, provider):
        report = run("dumpbin.exe", "/nologo", "/headers", "/dependents", path,
                     env=dict(os.environ, VSLANG="1033"), capture=True)
        machines = re.findall(r"^\s*([a-f0-9]+) machine \(", report.lower(), re.MULTILINE)
        if machines != [machine]:
            raise ValueError(f"incorrect Windows machine for {path.name}: {machines}")
        crypto = {line.strip().lower() for line in report.splitlines()
                  if re.fullmatch(r"(?:lib)?(?:aws[_-]lc\S*|crypto(?:[-_.0-9]\S*)?)\.dll",
                                  line.strip(), re.I)}
        if crypto != ({provider.name} if path == cli else set()):
            raise ValueError(f"unexpected provider imports for {path.name}: {crypto}")
    return provider


def copy_test_provider(work, provider, directory):
    """Give native tests only the final module that was staged for Setup."""
    manifest = json.loads((work / "chat-provider.json").read_text(encoding="utf-8"))
    data = (work / provider.name).read_bytes()
    if (manifest["provider"] != provider.name
            or hashlib.sha256(data).hexdigest() != manifest["provider_sha256"]):
        raise ValueError("staged provider changed before native storage checks")
    directory.mkdir(mode=0o700)
    with (directory / provider.name).open("xb") as copy:
        copy.write(data)


def build_exe(work, binary_dir, version, architecture, output, compiler, thumbprint, third_party,
              provider):
    sign_options = ()
    if thumbprint:
        if not re.fullmatch(r"[0-9a-fA-F]{40}", thumbprint):
            raise ValueError("expected a 40-digit hexadecimal Windows certificate thumbprint")
        # ISCC expands $f to the quoted file path. Signing inside Inno also
        # signs its child Setup process and the uninstaller embedded in Setup.
        sign_options = (
            "/DLinkwiseSigning=1",
            "/SLinkwiseRelease=" + " ".join((*windows_signing_command(thumbprint), "$f")),
        )
    stage(work, work, binary_dir, ".exe", "windows", third_party)
    shutil.copy2(ROOT / "packaging/windows/Configure-Winlink.ps1", work)
    module = work / provider.name
    shutil.copyfile(provider, module)
    if thumbprint:
        for path in [*(work / (program + ".exe") for program in PROGRAMS), module]:
            run(*windows_signing_command(thumbprint), path)
            run("signtool", "verify", "/pa", "/tw", path)
    cli = work / "linkwise.exe"
    check_chat(cli)
    # Hash the final files, including Authenticode signatures when present.
    manifest = {
        "version": 1, "architecture": architecture, "provider": module.name,
        "provider_sha256": hashlib.sha256(module.read_bytes()).hexdigest(),
        "cli_sha256": hashlib.sha256(cli.read_bytes()).hexdigest(),
        "cargo_lock_sha256": hashlib.sha256((ROOT / "rust/Cargo.lock").read_bytes()).hexdigest(),
    }
    if architecture == "arm64":
        manifest["aws_lc_revision"] = ARM64_AWSLC_REVISION
    (work / "chat-provider.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    run(
        compiler, f"/DAppVersion={version}", f"/DAppArchitecture={architecture}",
        f"/DProviderDLL={module.name}", *sign_options,
        f"/DStageDir={work}", f"/O{output.parent}", f"/F{output.stem}",
        ROOT / "packaging/linkwise-modem.iss",
    )
    if thumbprint:
        run("signtool", "verify", "/pa", "/tw", output)


def windows_signing_command(thumbprint):
    return ("signtool.exe", "sign", "/sha1", thumbprint, "/fd", "SHA256",
            "/tr", "http://timestamp.digicert.com", "/td", "SHA256")



def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("format", choices=("pkg", "exe", "deb", "rpm"))
    parser.add_argument("--output-dir", type=Path, default=ROOT / "dist")
    parser.add_argument("--cargo", default="cargo")
    parser.add_argument("--mail-tls", action="store_true", help="include system OpenSSL FIPS SMTP and IMAP TLS in a Rocky RPM")
    parser.add_argument("--full", action="store_true", help="build the Rocky runtime with PKI, hybrid PQC chat, TLS mail, and the local modem demo")
    parser.add_argument("--iscc", default="ISCC.exe", help="path to the Inno Setup 6 compiler")
    parser.add_argument("--macos-installer-identity", help="Developer ID Installer certificate")
    parser.add_argument("--macos-application-identity", help="Developer ID Application certificate")
    parser.add_argument("--windows-test-provider-dir", type=Path,
                        help="copy the final provider into a new private directory for native tests")
    parser.add_argument("--windows-signing-thumbprint", help="Authenticode certificate thumbprint")
    parser.add_argument("--macos-notary-profile", help="notarytool keychain profile")
    args = parser.parse_args()
    if args.windows_test_provider_dir and args.format != "exe":
        parser.error("--windows-test-provider-dir requires exe")
    if (args.mail_tls or args.full) and args.format != "rpm":
        parser.error("--mail-tls and --full are supported for RPM builds")
    if args.macos_notary_profile and not (args.macos_application_identity and args.macos_installer_identity):
        parser.error("macOS notarization requires both Developer ID signing identities")
    system = platform.system()
    if args.format not in FORMATS.get(system, ()):
        parser.error(f"{args.format} packaging requires its native build platform")
    machine = platform.machine().lower()
    architecture = {"aarch64": "arm64", "amd64": "x86_64"}.get(machine, machine)
    if architecture not in ARCHITECTURES:
        parser.error(f"unsupported architecture: {machine}")

    target_suffix = {"Darwin": "apple-darwin", "Windows": "pc-windows-msvc",
                     "Linux": "unknown-linux-gnu"}[system]
    target_cpu = "aarch64" if architecture == "arm64" else "x86_64"
    target = f"{target_cpu}-{target_suffix}"
    cargo_manifest = ROOT / "rust/Cargo.toml"
    metadata = json.loads(run(args.cargo, "metadata", "--locked", "--no-deps", "--format-version=1",
                              "--manifest-path", cargo_manifest, capture=True))
    version = next(item["version"] for item in metadata["packages"] if item["name"] == "linkwise")
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        parser.error(f"expected a three-part numeric Cargo version, got {version}")
    features = package_features(target)
    programs = PROGRAMS
    if args.mail_tls or args.full:
        features += ",rocky-mail-tls"
    if args.full:
        features += ",pqc-chat,demo"
        programs += ("modem-demo",)
    third_party = notices(args.cargo, target, features)
    build_env = os.environ.copy()
    if system == "Windows":
        # Statically link the Rust executables’ CRT. The ARM64 provider imports VCRUNTIME140.
        encoded = build_env.get("CARGO_ENCODED_RUSTFLAGS")
        if encoded is None:
            build_env["RUSTFLAGS"] = (
                build_env.get("RUSTFLAGS", "") + " -C target-feature=+crt-static"
            ).strip()
        else:
            build_env["CARGO_ENCODED_RUSTFLAGS"] = "\x1f".join(
                flag for flag in (encoded, "-C", "target-feature=+crt-static") if flag
            )
        build_env["CMAKE_GENERATOR"] = "Ninja"
    if system == "Windows" and architecture == "arm64":
        third_party += configure_windows_arm64(build_env)
    else:
        build_env["AWS_LC_FIPS_SYS_USE_SYSTEM"] = "0"
        build_env["AWS_LC_FIPS_SYS_STATIC"] = "1" if system == "Linux" else "0"
    common = ("--locked", "--release", "--target", target, "--manifest-path", cargo_manifest)
    if system in ("Darwin", "Windows"):
        # Keep the service executable independent of the private CLI provider.
        run(args.cargo, "build", *common, "--features", "audio-device", "--bin",
            "linkwise-modemd", env=build_env)
        linker = ("--", "-C", f"link-arg=-Wl,-rpath,{MAC_RPATH}") if system == "Darwin" else ()
        messages = run(args.cargo, "rustc", *common, "--features", features, "--bin",
                       "linkwise", "--message-format=json-render-diagnostics", *linker,
                       capture=True, env=build_env)
    else:
        run(args.cargo, "build", *common, "--features", features,
            *(arg for program in programs for arg in ("--bin", program)), env=build_env)
    binary_dir = Path(metadata["target_directory"]) / target / "release"
    suffix = ".exe" if system == "Windows" else ""
    reported = run(binary_dir / ("linkwise-modemd" + suffix), "--version", capture=True).strip()
    if reported != f"linkwise-modemd {version}":
        parser.error(f"built modem reports an unexpected version: {reported}")

    output_dir = args.output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    deb_arch, rpm_arch, windows_arch = ARCHITECTURES[architecture]
    rpm_release = "3.rockyfull" if args.full else "1.rockymail" if args.mail_tls else "1"
    filenames = {
        "deb": f"linkwise-modem_{version}_{deb_arch}.deb",
        "rpm": f"linkwise-modem-{version}-{rpm_release}.{rpm_arch}.rpm",
        "pkg": f"linkwise-modem-{version}-macos-{architecture}.pkg",
        "exe": f"linkwise-modem-{version}-windows-{architecture}.exe",
    }
    filename = filenames[args.format]
    with tempfile.TemporaryDirectory(prefix=".linkwise-", dir=output_dir) as directory:
        work = Path(directory)
        output = work / filename
        if args.format == "deb":
            build_deb(work, binary_dir, version, deb_arch, output, third_party)
        elif args.format == "rpm":
            build_rpm(work, binary_dir, version, rpm_arch, output, third_party, rpm_release)
        elif args.format == "pkg":
            provider = mac_provider(binary_dir / "linkwise", messages)
            build_pkg(work, binary_dir, version, architecture, output,
                      args.macos_installer_identity, args.macos_application_identity,
                      third_party, provider)
        else:
            provider = windows_provider(binary_dir / "linkwise.exe", messages, windows_arch)
            build_exe(work, binary_dir, version, windows_arch, output, args.iscc,
                      args.windows_signing_thumbprint, third_party, provider)
            if args.windows_test_provider_dir:
                copy_test_provider(work, provider, args.windows_test_provider_dir)
        if args.format == "pkg" and args.macos_notary_profile:
            run("xcrun", "notarytool", "submit", output, "--keychain-profile", args.macos_notary_profile, "--wait")
            run("xcrun", "stapler", "staple", output)
            run("xcrun", "stapler", "validate", output)
        checksum = hashlib.sha256(output.read_bytes()).hexdigest()
        manifest = work / f"{filename}.sha256"
        manifest.write_text(f"{checksum}  {filename}\n", encoding="ascii")
        os.replace(output, output_dir / filename)
        os.replace(manifest, output_dir / manifest.name)
    print(output_dir / filename)


if __name__ == "__main__":
    main()
