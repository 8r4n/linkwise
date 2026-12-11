"""Generate notices and check the RPM license field against the native linked crates."""
from pathlib import Path
import subprocess
import sys

from modem_licenses import notices


# These file-level grants supplement the enclosing crates' manifest licenses.
EMBEDDED_LICENSES = {
    "futures-channel/src/mpsc/queue.rs (concurrent queue)": "BSD-2-Clause-Views",
    "mail-builder/src/encoders/base64.rs (encoding table)": "BSD-3-Clause",
    "mail-parser/src/decoders/base64.rs (decoding table)": "BSD-3-Clause",
    "unicode-segmentation/src/tables.rs (Unicode Character Database 17.0.0 data)": "Unicode-3.0",
    "unicode-width/src/gen/tables.rs (Unicode Character Database 18.0.0 data)": "Unicode-3.0",
}


def normalized(expression):
    expression = expression.replace("/", " OR ")
    if " AND " in expression or "(" in expression:
        return expression
    return " OR ".join(sorted(expression.split(" OR ")))


def linked_licenses(target):
    rows = subprocess.check_output([
        "cargo", "tree", "--locked", "--offline", "--features", "audio-device",
        "--target", target, "--edges", "no-build,no-dev,no-proc-macro",
        "--prefix", "none", "--format", "{p}\t{l}",
    ], text=True)
    result = {}
    for line in rows.splitlines():
        package, expression = line.removesuffix(" (*)").split("\t")
        # Cargo includes an absolute build path for the workspace package.
        package = package.partition(" (")[0]
        result[package] = normalized(expression)
    return result


def supplemental_notices(vendor, galbreath, unicode_notice):
    queue = (vendor / "futures-channel/src/mpsc/queue.rs").read_text()
    queue_comment = queue.split("/*", 1)[1].split("*/", 1)[0]
    regex = (vendor / "schemars/src/_private/regex_syntax.rs").read_text()
    regex_comment = "\n".join(line[2:].strip() for line in regex.splitlines()
                              if line.startswith("//"))
    spin = (vendor / "tracing-core/src/spin/LICENSE").read_text()
    return [
        ("mail-builder and mail-parser base64 tables", galbreath.read_text()),
        ("futures-channel concurrent queue", queue_comment),
        ("tracing-core spin lock", spin),
        ("schemars regular-expression utility", regex_comment),
        ("Unicode Character Database data in unicode-segmentation (17.0.0) "
         "and unicode-width (18.0.0) lookup tables", unicode_notice.read_text()),
    ]


def main():
    target, expected, galbreath, unicode_notice = sys.argv[1:]
    licenses = linked_licenses(target)
    expressions = set(licenses.values()) | set(EMBEDDED_LICENSES.values())
    combined = " AND ".join(
        f"({item})" if " OR " in item or " AND " in item else item
        for item in sorted(expressions)
    )
    if combined != expected:
        raise ValueError(f"Review RPM License field for {target}: {combined}")
    manifest = "".join(
        f"{name}: {license}\n" for name, license in sorted(licenses.items())
    )
    components = "".join(
        f"{path}: {license}\n" for path, license in sorted(EMBEDDED_LICENSES.items())
    )
    Path("LICENSE.dependencies").write_text(manifest + "\nEmbedded code and data\n" + components)
    with Path("THIRD-PARTY-NOTICES.txt").open("w") as output:
        output.write(notices("cargo", target))
        for name, notice in supplemental_notices(Path("vendor"), Path(galbreath), Path(unicode_notice)):
            output.write(f"\n{name}\n\n{notice.strip()}\n")


if __name__ == "__main__":
    main()
