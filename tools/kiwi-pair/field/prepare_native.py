"""Convert approved, GPS-stamped native I/Q recordings into unaligned windows.

Run next to replay_field.py with the same Python dependencies.

    python3 -I -B prepare_native.py --timing timing.json --reference reference.wav \
        --output NEW_PRIVATE_FOLDER A B C

Provide two or three distinct receiver folders, each with iq.wav and
packets.jsonl. Use the original filenames. Supply an independent estimate of
the frame midpoint in GPS seconds of week in timing.json under the numeric
key expected_center_gps_sow. Use the full original precision. Confirm week,
tuning, receiver identity, signal-free control windows and permissions
separately. The converter checks packet continuity within each window only.
Keep the source, timing, reference and resulting windows private until
cleared for release. Never use this converter to label simulations as observed.
"""
import argparse
import io
import json
from pathlib import Path
import struct
import sys

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]

from inputs import (OFFSETS, WINDOW, load_windows, parse_wav, read_regular,
                    unique, write_manifest)
from pair import FS

PACKET = np.dtype([
    ("tag", "S4"), ("size", "<u4"), ("age", "u1"), ("pad", "u1"),
    ("sec", "<u4"), ("ns", "<u4"), ("data", "S4"), ("bytes", "<u4"),
    ("samples", "<i2", (512, 2))
])


def packets(folder):
    """Validate fixed-format stereo PCM16 chunks and independent packet log."""
    raw = read_regular(folder / "iq.wav", 32 << 20)
    if len(raw) <= 36 or (len(raw)-36) % PACKET.itemsize:
        raise ValueError("truncated native I/Q stream")
    header = struct.unpack_from("<4sI4s4sIHHIIHH", raw)
    rate = header[7]
    if not 11000 <= rate <= 22000 or header != (
        b"RIFF", len(raw)-8, b"WAVE", b"fmt ", 16, 1, 2, rate, 4*rate, 4, 16
    ):
        raise ValueError("expected native stereo PCM16 I/Q")
    a = np.frombuffer(raw, dtype=PACKET, offset=36)
    if not np.all((a["tag"] == b"kiwi") & (a["size"] == 10) &
                  (a["data"] == b"data") & (a["bytes"] == 2048)):
        raise ValueError("invalid Kiwi chunks")
    bad = ((a["age"] >= 5) | (a["ns"] >= 10**9) | (a["sec"] >= 604800) |
           ((a["sec"] == 0) & (a["ns"] == 0)))
    bad |= (abs(a["samples"].astype(np.int32)) >= 32767).any(axis=(1, 2))
    rows = read_regular(folder / "packets.jsonl", 8 << 20).splitlines()
    if len(rows) != len(a):
        raise ValueError("packet count mismatch")
    seq = np.empty(len(a), np.int64)
    for i, line in enumerate(rows):
        row = json.loads(line, object_pairs_hook=unique)
        gps = row["gps"]
        stamp = (gps["last_gps_solution"], gps["gpssec"], gps["gpsnsec"])
        if (not all(type(v) is int for v in (*stamp, row["flags"], row["seq"])) or
                stamp != (a["age"][i], a["sec"][i], a["ns"][i]) or
                row["length"] != 512 or not 0 <= row["seq"] < 2**32 or
                not 0 <= row["flags"] < 256 or row["flags"] & 24 != 8):
            raise ValueError("unsupported packet or inconsistent evidence")
        if row["flags"] & 2:
            bad[i] = True
        seq[i] = row["seq"]
    times = a["sec"].astype(float) + a["ns"] * 1.e-9
    cuts = ((np.diff(seq) % 2**32 != 1) |
            (abs(np.diff(times)*rate-512) > .5) | bad[1:] | bad[:-1])
    indices = np.r_[0, 1 + np.flatnonzero(cuts), len(a)]
    segments = [(i, j) for i, j in zip(indices[:-1], indices[1:])
                if j-i >= 3 and not bad[i:j].any()]
    data = a["samples"].reshape(-1, 2)
    return times, (data[:, 0] + 1j*data[:, 1]) / 32768., segments


def sample(times, z, segments, center):
    """Interpolate timestamps, then low-pass and resample on the common grid."""
    u = center + (np.arange(WINDOW)-WINDOW//2)/FS
    valid = [(i, j) for i, j in segments
             if u[0] >= times[i]+.01 and u[-1] <= times[j-1]-.01]
    if len(valid) != 1:
        raise ValueError("missing, interrupted or ambiguous GPS coverage")
    first, end = valid[0]
    rate = (end-first-1)*512/(times[end-1]-times[first])
    pos = np.interp(u, times[first:end], np.arange(first, end)*512.)
    y = np.empty(WINDOW, complex)
    window = np.kaiser(80, 8.)
    for lo in range(0, WINDOW, 1024):
        sub = pos[lo:lo+1024, None]
        ix = np.floor(sub).astype(int) + np.arange(-39, 41)
        coeff = window*np.sinc((sub-ix)*(FS/rate)*.83)
        y[lo:lo+len(sub)] = (z[ix]*coeff).sum(axis=1)/coeff.sum(axis=1)
    return y


def prepare(args):
    count = len(args.receivers)
    if count not in (2, 3) or len({p.resolve() for p in args.receivers}) != count:
        raise ValueError("supply two or three distinct receiver folders")
    if args.output.exists():
        raise ValueError("choose a new private output folder")
    ref = read_regular(args.reference, 1 << 20)
    parse_wav(ref)
    meta = json.loads(read_regular(args.timing, 4096), object_pairs_hook=unique)
    center = meta["expected_center_gps_sow"]
    if type(center) not in (int, float) or not 0 <= center < 604800:
        raise ValueError("invalid GPS seconds of week")
    x = np.empty((len(OFFSETS), count, WINDOW), dtype="<c8")
    for k, folder in enumerate(args.receivers):
        stream = packets(folder)
        for j, offset in enumerate(OFFSETS):
            x[j, k] = sample(*stream, center + offset)
        del stream
    out = io.BytesIO()
    np.save(out, x, allow_pickle=False)
    load_windows(out.getvalue(), count)
    args.output.mkdir(mode=0o700)
    for name, data in (("windows.npy", out.getvalue()), ("reference.wav", ref)):
        with (args.output / name).open("xb") as file:
            file.write(data)
    write_manifest(args.output, count, "observed")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cli.add_argument("--timing", type=Path, required=True)
    cli.add_argument("--reference", type=Path, required=True)
    cli.add_argument("--output", type=Path, required=True)
    cli.add_argument("receivers", type=Path, nargs="+")
    try:
        prepare(cli.parse_args())
    except (KeyError, TypeError, ValueError, RecursionError, OSError) as exc:
        cli.error(str(exc))
    print("Prepared private unaligned windows and reference. Use manifest.json for replay.")
