"""Bounded offline input format for pre-alignment Level 1 clips."""
import ast
import hashlib
import json
from pathlib import Path
import stat
import struct

import numpy as np

from field_l1 import N, WINDOW

OFFSETS = [0, -28, -14, -21, -7, 7, 14, 21, 28]
FORMAT = "linkwise-bw500-l1-windows-v1"


def read_regular(path, cap):
    if path.is_symlink() or not stat.S_ISREG(path.stat().st_mode):
        raise ValueError("input must be a regular local file, not a symlink")
    with path.open("rb") as stream:
        data = stream.read(cap + 1)
    if not 0 < len(data) <= cap:
        raise ValueError(f"{path.name} is empty or exceeds {cap} bytes")
    return data


def unique(items):
    out = dict(items)
    if len(items) != len(out):
        raise ValueError("duplicate key in input manifest")
    return out


def digest(data):
    return hashlib.sha256(data).hexdigest()


def load_windows(data, receivers):
    # Fixed-size raw array only. Inspect the NPY v1 header before allocating.
    if not data.startswith(b"\x93NUMPY\x01\x00") or len(data) < 10:
        raise ValueError("expected an NPY v1 array")
    start = 10 + int.from_bytes(data[8:10], "little")
    shape = (len(OFFSETS), receivers, WINDOW)
    if start > 512 or len(data) != start + 8 * np.prod(shape):
        raise ValueError("unexpected size of windows.npy")
    try:
        header = ast.literal_eval(data[10:start].decode("ascii").strip())
    except (ValueError, SyntaxError) as exc:
        raise ValueError("bad NPY header") from exc
    if header != {"descr": "<c8", "fortran_order": False, "shape": shape}:
        raise ValueError("expected little-endian C-order complex64, shape " + str(shape))
    x = np.frombuffer(data, dtype="<c8", offset=start).reshape(shape)
    if not np.isfinite(x).all() or np.max(np.abs(x)) > 8:
        raise ValueError("invalid I/Q values, use full-scale units")
    seen = set()
    for clip in x.reshape(-1, WINDOW):
        fingerprint = digest(clip.tobytes())
        if fingerprint in seen or not np.any(clip):
            raise ValueError("empty or duplicate I/Q clip")
        seen.add(fingerprint)
    return x


def parse_wav(data):
    # Canonical PCM16. Reject variable chunks, other formats or extra samples.
    fmt = "<4sI4s4sIHHIIHH4sI"
    header = (b"RIFF", 36 + 16*N, b"WAVE", b"fmt ", 16, 1, 1,
              48000, 96000, 2, 16, b"data", 16*N)
    if len(data) != 44 + 16*N or struct.unpack_from(fmt, data) != header:
        raise ValueError("expected canonical mono 48 kHz PCM16 with 258048 samples")
    return np.frombuffer(data, dtype="<i2", offset=44).astype(np.float32) / 32768


def load_manifest(path):
    doc = json.loads(read_regular(path, 4096).decode("utf-8"), object_pairs_hook=unique)
    if not isinstance(doc, dict) or set(doc) != {
        "format", "kind", "receivers", "offsets_s", "sample_rate_hz", "sha256"
    }:
        raise ValueError("invalid manifest keys")
    count = doc["receivers"]
    if doc["format"] != FORMAT or doc["kind"] not in ("synthetic", "observed"):
        raise ValueError("unsupported manifest format or kind")
    if type(count) is not int or count not in (2, 3):
        raise ValueError("expected two or three receivers")
    if doc["sample_rate_hz"] != 6000 or doc["offsets_s"] != OFFSETS:
        raise ValueError("incorrect clip rate or control offsets")
    hashes = doc["sha256"]
    if not isinstance(hashes, dict) or set(hashes) != {"windows.npy", "reference.wav"}:
        raise ValueError("expected hashes for both fixed files")
    iq = read_regular(path.parent / "windows.npy", 9 * count * WINDOW * 8 + 512)
    ref = read_regular(path.parent / "reference.wav", 44 + 16 * N)
    if digest(iq) != hashes["windows.npy"] or digest(ref) != hashes["reference.wav"]:
        raise ValueError("input SHA-256 mismatch")
    return doc["kind"], load_windows(iq, count), ref


def write_manifest(root, count, kind):
    """Used by the synthetic fixture. The caller vouches for capture provenance."""
    files = ("windows.npy", "reference.wav")
    spec = dict(format=FORMAT, kind=kind, receivers=count, offsets_s=OFFSETS,
                sample_rate_hz=6000,
                sha256={name: digest(read_regular(root / name, 9_000_000)) for name in files})
    path = Path(root) / "manifest.json"
    with path.open("x", encoding="utf-8") as stream:
        json.dump(spec, stream, indent=2)
        stream.write("\n")
    return path
