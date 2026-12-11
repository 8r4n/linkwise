"""Generate notices and check the RPM license field against the native linked crates."""
from pathlib import Path
import subprocess
import sys

from modem_licenses import notices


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


def supplemental_notices(vendor, galbreath):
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
    ]


def main():
    target, expected, galbreath = sys.argv[1:]
    licenses = linked_licenses(target)
    # These terms for embedded code are missing from the enclosing crate metadata.
    expressions = set(licenses.values()) | {"BSD-2-Clause-Views", "BSD-3-Clause"}
    combined = " AND ".join(
        f"({item})" if " OR " in item or " AND " in item else item
        for item in sorted(expressions)
    )
    if combined != expected:
        raise ValueError(f"Review RPM License field for {target}: {combined}")
    Path("LICENSE.dependencies").write_text("".join(
        f"{name}: {license}\n" for name, license in sorted(licenses.items())
    ))
    with Path("THIRD-PARTY-NOTICES.txt").open("w") as output:
        output.write(notices("cargo", target))
        for name, notice in supplemental_notices(Path("vendor"), Path(galbreath)):
            output.write(f"\n{name}\n\n{notice.strip()}\n")


if __name__ == "__main__":
    main()
