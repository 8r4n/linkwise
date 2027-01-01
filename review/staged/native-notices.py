"""Check the RPM license and attribute the crates Cargo actually resolved."""
import csv
import json
from pathlib import Path
import subprocess
import sys

from modem_licenses import REVIEWED, notices, windows_file_notice

# These additional grants apply to code/data inside the linked Rust crates.
EMBEDDED = {
    "futures-channel": "BSD-2-Clause-Views",
    "mail-builder": "BSD-3-Clause",
    "mail-parser": "BSD-3-Clause",
    "unicode-segmentation": "Unicode-3.0",
    "unicode-width": "Unicode-3.0",
}


def normalize(expression):
    expression = expression.replace("/", " OR ")
    if " AND " in expression or "(" in expression:
        return expression
    return " OR ".join(sorted(expression.split(" OR ")))


def main(target, expected, registry):
    flags = ["--locked", "--offline", "--features", "audio-device"]
    metadata = json.loads(subprocess.check_output([
        "cargo", "metadata", *flags, "--format-version", "1", "--filter-platform", target,
    ]))
    rows = subprocess.check_output([
        "cargo", "tree", *flags, "--target", target, "--edges", "no-build,no-dev,no-proc-macro",
        "--prefix", "none", "--format", "{p}\t{l}",
    ], text=True)
    linked = {}
    for line in rows.splitlines():
        package, expression = line.removesuffix(" (*)").split("\t")
        linked[package.partition(" (")[0]] = normalize(expression)
    # The review candidates declare the embedded grant in Cargo.toml too.
    # Keep the full per-crate declarations. Count the embedded BSD term once
    # in the aggregate, where the file-level checks already require it.
    mail = {"mail-parser v0.11.4", "mail-builder v0.4.4"}
    combined_mail = "(Apache-2.0 OR MIT) AND BSD-3-Clause"
    for package in metadata["packages"]:
        if package["license"] == combined_mail:
            key = f"{package['name']} v{package['version']}"
            if key not in mail:
                raise ValueError(f"Review unexpected license change for {key}")
    expressions = {
        "Apache-2.0 OR MIT" if key in mail and value == combined_mail else value
        for key, value in linked.items()
    } | set(EMBEDDED.values())
    combined = " AND ".join(
        f"({item})" if " OR " in item or " AND " in item else item
        for item in sorted(expressions)
    )
    if combined != expected:
        raise ValueError(f"Review RPM License field for {target}: {combined}")

    # The pinned helper predates the expanded mail license declarations.
    # Limit additional acceptance to this invocation and the packages above.
    already_reviewed = combined_mail in REVIEWED
    REVIEWED.add(combined_mail)
    try:
        texts = [notices("cargo", target)]
    finally:
        if not already_reviewed:
            REVIEWED.remove(combined_mail)
    seen = set()
    extra = set()
    with Path("LICENSE.sources.tsv").open("w", newline="") as output:
        writer = csv.writer(output, delimiter="\t", lineterminator="\n")
        writer.writerow(["crate", "version", "manifest", "manifest_license", "linked"])
        for package in sorted(metadata["packages"], key=lambda p: p["id"]):
            name, version = package["name"], package["version"]
            key = f"{name} v{version}"
            seen.add(key)
            if package["id"] == metadata["resolve"]["root"]:
                continue
            manifest = Path(package["manifest_path"]).resolve()
            if not manifest.is_relative_to(Path(registry).resolve()):
                raise ValueError(f"Non-Fedora dependency {manifest}")
            writer.writerow([name, version, manifest, package["license"], int(key in linked)])
            if key in linked:
                if f"\n{name}-{version} (" not in texts[0]:
                    raise ValueError(f"Missing notice for {key}")
                # The pinned helper checks file-level grants on all platforms.
                notice = windows_file_notice(name, manifest.parent)
                if notice:
                    texts.append(notice)
                    extra.add(name)
    if linked.keys() - seen or EMBEDDED.keys() - extra:
        raise ValueError("Review missing linked crates or embedded source notices")
    Path("LICENSE.dependencies").write_text(
        "".join(f"{k}: {v}\n" for k, v in sorted(linked.items()))
        + "\nEmbedded code and data\n"
        + "".join(f"{k}: {v}\n" for k, v in sorted(EMBEDDED.items()))
    )
    Path("THIRD-PARTY-NOTICES.txt").write_text("\n\n".join(texts) + "\n")


if __name__ == "__main__":
    main(*sys.argv[1:])
