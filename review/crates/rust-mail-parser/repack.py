#!/usr/bin/env python3
"""Make the mail-parser Source0 with GNU gzip, preserving upstream file headers."""
import argparse
import gzip
import hashlib
from pathlib import Path
import subprocess
import tarfile
from tempfile import TemporaryDirectory

NAME = "mail-parser-0.11.4"
SHA256 = "f2c0e7e0704500930be5b6c629f30d23fd1dde4d1800e138e04b3fa302e64d51"


def repack(source, output):
    if source.parent.resolve() == output.resolve():
        raise ValueError("Keep the original crate outside the RPM sources directory")
    output.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output) as tmp:
        archive = Path(tmp) / "clean.tar"
        result = Path(tmp) / (NAME + "-clean.tar.gz")
        with source.open("rb") as data:
            if hashlib.sha256(data.read()).hexdigest() != SHA256:
                raise ValueError("Unexpected upstream crate checksum")
            data.seek(0)
            # Keep complete upstream tar records so Python's tar writer cannot
            # change the bytes of file headers between interpreter versions.
            with gzip.GzipFile(fileobj=data) as raw, archive.open("wb") as dst:
                with tarfile.open(fileobj=raw, mode="r:") as original:
                    members = original.getmembers()
                    keep = []
                    for item in members:
                        if not item.isfile() or not item.name.startswith(NAME + "/"):
                            raise ValueError(item.name)
                        if item.name.startswith(NAME + "/resources/"):
                            continue
                        keep.append(item.name)
                        raw.seek(item.offset)
                        size = item.offset_data - item.offset + (item.size + 511) // 512 * 512
                        chunk = raw.read(size)
                        if len(chunk) != size:
                            raise ValueError("Truncated tar record")
                        dst.write(chunk)
                dst.write(bytes(1024))
        if len(keep) != 54 or len(members) != 388:
            raise ValueError("Unexpected upstream member count")
        with tarfile.open(archive) as clean:
            if clean.getnames() != keep:
                raise ValueError("Incorrect cleaned archive contents")
        with result.open("wb") as dst:
            subprocess.run(["gzip", "-n", "-9", "-c", archive], stdout=dst, check=True)
        result.replace(output / result.name)
        print(f"{result.name} excluded {len(members) - len(keep)} entries under resources/")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("original", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    repack(args.original, args.output)
