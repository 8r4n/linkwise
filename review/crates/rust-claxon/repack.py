#!/usr/bin/env python3
"""Reproduce the approved, recording-free Claxon Source0 with Python and GNU gzip."""
import argparse
import hashlib
from pathlib import Path
import subprocess
import tarfile
from tempfile import TemporaryDirectory

NAME = "claxon-0.4.3"
UPSTREAM = "4bfbf56724aa9eca8afa4fcfadeb479e722935bb2a0900c2d37e0cc477af0688"
APPROVED = "870bfec662b7030313754479149914b9e0b04d837a9fab4c9619e1ad5b49d28e"


def approved_header(member):
    member.uid = member.gid = member.mtime = 0
    member.uname = member.gname = ""
    block = bytearray(member.tobuf(format=tarfile.GNU_FORMAT))
    if len(block) != tarfile.BLOCKSIZE:
        raise ValueError("Unexpected extended header")
    # Older Python wrote octal zero for both device fields of regular files.
    # Newer Python writes NULs. Match the reviewed GNU tar and its header sum.
    block[329:345] = b"0000000\0" * 2
    block[148:156] = b" " * 8
    block[148:156] = b"%06o\0 " % sum(block)
    return block


def repack(source, directory):
    if source.parent.resolve() == directory.resolve():
        raise ValueError("Keep the original archive outside the RPM sources directory")
    directory.mkdir(parents=True, exist_ok=True)
    dest = directory / (NAME + "-clean.tar.gz")
    with TemporaryDirectory(dir=directory) as tmp:
        plain = Path(tmp) / "clean.tar"
        compressed = Path(tmp) / dest.name
        with source.open("rb") as data:
            if hashlib.sha256(data.read()).hexdigest() != UPSTREAM:
                raise ValueError("Unexpected upstream Claxon checksum")
            data.seek(0)
            with tarfile.open(fileobj=data, mode="r:gz") as src, plain.open("wb") as out:
                for member in src:
                    parts = Path(member.name).parts
                    if len(parts) < 2 or parts[0] != NAME or ".." in parts or not member.isfile():
                        raise ValueError(member.name)
                    if parts[1] == "testsamples":
                        continue
                    out.write(approved_header(member))
                    with src.extractfile(member) as f:
                        out.write(f.read())
                    out.write(bytes(-member.size % tarfile.BLOCKSIZE))
                out.write(bytes(2 * tarfile.BLOCKSIZE))
                out.write(bytes(-out.tell() % tarfile.RECORDSIZE))
        with compressed.open("wb") as out:
            subprocess.run(["gzip", "-n", "-9", "-c", plain], stdout=out, check=True)
        if hashlib.sha256(compressed.read_bytes()).hexdigest() != APPROVED:
            raise ValueError("Clean archive differs from the approved Source0")
        compressed.replace(dest)
    print(f"{dest.name} matches the approved Source0")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("original", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    repack(args.original, args.output)
