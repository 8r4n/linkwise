"""Collect license texts for the locked modem package build."""
import json
from pathlib import Path
import re
import subprocess

ROOT = Path(__file__).resolve().parents[1]
TARGETS = (
    "aarch64-apple-darwin", "x86_64-apple-darwin",
    "aarch64-pc-windows-msvc", "x86_64-pc-windows-msvc",
    "aarch64-unknown-linux-gnu", "x86_64-unknown-linux-gnu",
)
REVIEWED = {
    "(MIT OR Apache-2.0) AND Unicode-3.0",
    "0BSD OR MIT OR Apache-2.0",
    "Apache-2.0", "Apache-2.0 AND ISC", "Apache-2.0 OR ISC OR MIT", "Apache-2.0 OR MIT", "Apache-2.0/MIT",
    "Apache-2.0 WITH LLVM-exception OR Apache-2.0 OR MIT",
    "Apache-2.0 OR BSL-1.0",
    "BSD-2-Clause OR MIT OR Apache-2.0", "BSD-3-Clause", "ISC",
    "BSD-3-Clause OR Apache-2.0", "CC0-1.0 OR MIT-0 OR Apache-2.0",
    "ISC AND (Apache-2.0 OR ISC)", "ISC AND (Apache-2.0 OR ISC) AND OpenSSL",
    "ISC AND (Apache-2.0 OR ISC) AND Apache-2.0 AND MIT AND BSD-3-Clause AND "
    "(Apache-2.0 OR ISC OR MIT) AND (Apache-2.0 OR ISC OR MIT-0)",
    "MIT AND BSD-3-Clause", "(MIT OR Apache-2.0) AND ISC",
    "MIT OR Apache-2.0 OR Zlib", "Zlib OR Apache-2.0 OR MIT",
    "MIT", "MIT OR Apache-2.0", "MIT OR Zlib OR Apache-2.0", "MIT/Apache-2.0", "Unlicense OR MIT",
    "Zlib",
}


# Crate manifests describe the outer project. These files carry additional
# terms for copied code and generated data in the Windows preview.
WINDOWS_NOTICE_FILES = {
    "futures-channel": "src/mpsc/queue.rs",
    "mail-builder": "src/encoders/base64.rs",
    "mail-parser": "src/decoders/base64.rs",
    "schemars": "src/_private/regex_syntax.rs",
    "tracing-core": "src/spin/LICENSE",
    "unicode-segmentation": "src/tables.rs",
    "unicode-width": "src/gen/tables.rs",
}


def windows_file_notice(crate, directory):
    source = WINDOWS_NOTICE_FILES.get(crate)
    if source is None:
        return None
    text = (directory / source).read_text(encoding="utf-8")
    title = f"{crate}/{source}"
    if crate in ("mail-builder", "mail-parser"):
        if "Nick Galbreath" not in text:
            raise ValueError(f"Review the base64 table attribution in {title}")
        notice = (ROOT / "packaging/fedora/Nick-Galbreath-BSD-3-Clause.txt").read_text(encoding="utf-8")
    elif crate.startswith("unicode-"):
        version = re.search(r"pub const UNICODE_VERSION:[^=]+=[ ]*\((\d+), (\d+), (\d+)\)", text)
        if not version:
            raise ValueError(f"Review the Unicode data version in {title}")
        title += " (Unicode Character Database " + ".".join(version.groups()) + ")"
        notice = (ROOT / "packaging/fedora/Unicode-3.0.txt").read_text(encoding="utf-8")
    elif crate == "futures-channel":
        comment = re.match(r"/\*(.*?Dmitry Vyukov\..*?)\*/", text, re.DOTALL)
        if not comment or "Redistributions in binary form" not in comment[1]:
            raise ValueError(f"Review the source notice in {title}")
        notice = re.sub(r"^ *\* ?", "", comment[1], flags=re.MULTILINE)
    elif crate == "schemars":
        comment = re.search(r"^// Copyright[^\n]*(?:\n//[^\n]*)*", text, re.MULTILINE)
        if not comment or "SOFTWARE." not in comment[0]:
            raise ValueError(f"Review the source notice in {title}")
        notice = re.sub(r"^// ?", "", comment[0], flags=re.MULTILINE)
    else:
        notice = text
    return f"Additional notice for {title}\n\n{notice.strip()}"


def package_features(target):
    """Match the opt-in chat capability to the native installer platform."""
    if target not in TARGETS:
        raise ValueError(f"unsupported installer target: {target}")
    return "audio-device,experimental-pq-chat"


def notices(cargo, target, features="audio-device"):
    metadata = json.loads(subprocess.check_output([
        cargo, "metadata", "--locked", "--format-version", "1",
        "--manifest-path", ROOT / "rust/Cargo.toml",
        "--filter-platform", target, "--features", features,
    ]))
    resolve = metadata["resolve"]
    nodes = {node["id"]: node for node in resolve["nodes"]}
    pending = [resolve["root"]]
    seen = set()
    while pending:
        package_id = pending.pop()
        if package_id in seen:
            continue
        seen.add(package_id)
        pending.extend(
            dep["pkg"] for dep in nodes[package_id]["deps"]
            if any(kind["kind"] != "dev" for kind in dep["dep_kinds"])
        )

    strict = "experimental-pq-chat" in features.split(",")
    if strict:
        resolved = {p["name"] for p in metadata["packages"] if p["id"] in seen}
        if not {"aws-lc-fips-sys", "aws-lc-rs", "rustls"} <= resolved:
            raise ValueError(f"{target}: missing experimental chat provider dependencies")
    sections = ["Third-party notices for Linkwise modem\nTarget: " + target]
    for package in sorted(metadata["packages"], key=lambda p: (p["name"], p["version"])):
        if package["id"] not in seen or package["id"] == resolve["root"]:
            continue
        name = f'{package["name"]}-{package["version"]}'
        if package["license"] not in REVIEWED:
            raise ValueError(f'{target}: review license for {name}: {package["license"]}')
        directory = Path(package["manifest_path"]).parent
        files = {
            path for path in directory.iterdir() if path.is_file()
            and path.name.lower().startswith(("license", "notice", "copying", "copyright", "unlicense"))
        }
        license_directory = directory / "LICENSES"
        if license_directory.is_dir():
            files.update(path for path in license_directory.iterdir() if path.is_file())
        if package["license_file"]:
            files.add(directory / package["license_file"])
        if not files:
            fallback = ROOT / "packaging/licenses" / f"{name}.txt"
            if not fallback.is_file():
                raise ValueError(f"{target}: no license text for {name}")
            files.add(fallback)
        texts = "\n\n".join(path.read_text(encoding="utf-8").strip() for path in sorted(files))
        sections.append(f'{name} ({package["license"]})\n\n{texts}')
        if strict or target.endswith("-windows-msvc"):
            # These source-level attributions also apply on the Unix builds.
            extra = windows_file_notice(package["name"], directory)
            if extra:
                sections.append(extra)
    if target.endswith("-windows-msvc"):
        inno = (ROOT / "packaging/licenses/Inno-Setup-6.7.3.txt").read_text(encoding="utf-8")
        sections.append("Inno Setup 6.7.3 installer engine\n\n" + inno.strip())
    return "\n\n".join(sections) + "\n"


if __name__ == "__main__":
    for triple in TARGETS:
        notices("cargo", triple, package_features(triple))
        print(f"Reviewed dependency licenses: {triple}")
