#!/usr/bin/env python3
"""Produce a fixture-free Source0 from one checksum-pinned crates.io archive."""
import argparse
import gzip
import hashlib
from pathlib import Path
import subprocess
import tarfile
from tempfile import TemporaryDirectory

PIN = {
    "hound-3.5.1": ("testsamples", "62adaabb884c94955b19907d60019f4e145d091c75345379e70d1ee696f7854f"),
    "claxon-0.4.3": ("testsamples", "4bfbf56724aa9eca8afa4fcfadeb479e722935bb2a0900c2d37e0cc477af0688"),
    "mail-parser-0.11.4": ("resources", "f2c0e7e0704500930be5b6c629f30d23fd1dde4d1800e138e04b3fa302e64d51"),
}


def repack(source, directory):
    name = source.stem
    omit, digest = PIN[name]
    if source.suffix != ".crate" or hashlib.sha256(source.read_bytes()).hexdigest() != digest:
        raise ValueError(f"Unverified archive {source}")
    if source.parent.resolve() == directory.resolve():
        raise ValueError("Keep the private cache separate from SOURCES")
    directory.mkdir(parents=True, exist_ok=True)
    dest = directory / (name + "-clean.tar.gz")
    removed = 0
    with TemporaryDirectory(dir=directory) as tmp:
        plain = Path(tmp) / "clean.tar"
        compressed = Path(tmp) / "clean.tar.gz"
        with tarfile.open(source) as src, tarfile.open(plain, "w", format=tarfile.GNU_FORMAT) as out:
            for m in src:
                parts = Path(m.name).parts
                if len(parts) < 2 or parts[0] != name or ".." in parts or not m.isfile():
                    raise ValueError(m.name)
                if parts[1] == omit:
                    removed += 1
                    continue
                m.uid = m.gid = m.mtime = 0
                m.uname = m.gname = ""
                out.addfile(m, src.extractfile(m))
        if not removed:
            raise ValueError(f"Expected {omit} in the original archive")
        with compressed.open("wb") as output:
            if omit == "resources":
                with gzip.GzipFile(filename="", mode="wb", fileobj=output, mtime=0) as stream:
                    stream.write(plain.read_bytes())
            else:
                subprocess.run(["gzip", "-n", "-9", "-c", plain], stdout=output, check=True)
        compressed.replace(dest)
    print(f"{dest.name} excluded {removed} entries under {omit}/")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("original", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    repack(args.original, args.output)
