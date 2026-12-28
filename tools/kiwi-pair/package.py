"""Create a deterministic source/data release from a fixed allowlist only."""
import argparse
import hashlib
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
from zipfile import ZipFile, ZipInfo, ZIP_STORED

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
NAME = "linkwise-bw500-research-1.0"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def sources():
    items = {}
    for name in (HERE / "FILES").read_text(encoding="utf-8").splitlines():
        rel = Path(name)
        path = ROOT / rel
        if (not name or rel.is_absolute() or ".." in rel.parts or
                rel.as_posix() != name or path.resolve() != path or
                not path.is_file() or name in items or path.stat().st_size > 3000000):
            raise ValueError("invalid or duplicate source: " + name)
        items[name] = path.read_bytes()
    return items


def build(dest):
    files = sources()
    # Render in a clean tree. Unlisted logs and user-supplied files cannot enter.
    with tempfile.TemporaryDirectory() as directory:
        stage = Path(directory)
        for name, content in files.items():
            path = stage / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
        subprocess.run([sys.executable, "-I", "-B", "tools/kiwi-pair/paper.py", "report"],
                       cwd=stage, check=True)
        for artifact in ("report/index.html", "report/figure-data.json"):
            path = stage / artifact
            if path.resolve() != path or artifact in files:
                raise ValueError("unexpected report output")
            files[artifact] = path.read_bytes()
    for name in ("README.md", "CITATION.cff"):
        files[name] = files["tools/kiwi-pair/" + ("START.md" if name == "README.md" else name)]
    files["SHA256SUMS"] = "".join(
        f"{digest(content)}  {name}\n" for name, content in sorted(files.items())
    ).encode("utf-8")
    dest.mkdir(exist_ok=False, parents=True)
    archive = dest / (NAME + ".zip")
    with ZipFile(archive, "x", compression=ZIP_STORED) as out:
        for name, content in sorted(files.items()):
            info = ZipInfo(NAME + "/" + name, date_time=(2026, 12, 27, 0, 0, 0))
            info.create_system = 3
            info.external_attr = (stat.S_IFREG | 0o644) << 16
            out.writestr(info, content)
    with ZipFile(archive) as built:
        if built.testzip() is not None or len(built.namelist()) != len(files):
            raise ValueError("archive integrity check failed")
    line = f"{digest(archive.read_bytes())}  {archive.name}\n"
    (dest / "SHA256SUMS").write_bytes(line.encode("ascii"))
    print(line, end="")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dest", type=Path, help="new release directory")
    build(parser.parse_args().dest)
