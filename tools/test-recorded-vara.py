#!/usr/bin/env python3
"""Replay a local 48 kHz mono WAV of N4EAC's complete VARA HF modem audio samples.

Source: https://www.youtube.com/watch?v=i3yrqm0G-74
Bench: https://github.com/N4EAC/VARA-Modem-Tester (two original VARA HF processes).
The expected wire hashes were cross-checked with Kestrel at
f6b6cf4e07eac6f5d33b631b94b048847bac3658. Timestamps are seconds from the
start of the published soundtrack. This test reads local audio only.
"""

import argparse
import binascii
import hashlib
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]

# Bandwidth, host level, first prefix (seconds), GENIBUS CRC and SHA-256 over
# the entire wire frame (payload, control and big-endian CRC). One example
# of each OFDM row recovered through L14 from this recording.
VECTORS = [
    (500, 8, 21.570, "b283", "96e9cd9fd9388bcbbe72ebf84360c6023125344c5a278f42aaecc93e686bac13"),
    (500, 12, 26.050, "0a85", "16b24b4a5de3d5c328a59e64e11c1b782d5b06f724dce38f655d8db290c8d17f"),
    (500, 13, 30.700, "9088", "67a1d9b8de9dda8e4f250891d484283e9f91abfb87507c718ddc2d81fd6267fe"),
    (500, 10, 70.225, "f447", "5619c24e8393123cbd6fb16a462160475c2ec702a5dee4d621ad7c4697660325"),
    (2300, 12, 145.600, "40f2", "890be3540980e89dd686f77c121c62246a8998ed8887c6cd06597b46a689d64f"),
    (2300, 14, 150.130, "9443", "f6b1427c767c3ad7d505e924f0a3d82a3b840821122bfded3a9eeeb0d58b484a"),
    (2300, 13, 154.660, "f769", "3f47862519e05aaf48e43a94929888f78631762d75285d420ca70d9c7cdd52ab"),
    (2750, 12, 218.190, "650a", "28ac6e3db9b3641aade48d6b9637f9f1e4bd9026629b599051ab9759480c54a4"),
    (2750, 14, 222.720, "2b28", "255c00b3c87170b3856fa41eaf2e96693b4bd53f094f6350c518b59fbf095de2"),
    (2750, 13, 227.240, "154c", "a0292ca773a7bfac301f654ebf8eb6cbc618ebc432917f6743045ec8c45e5605"),
]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wav", type=Path, help="complete soundtrack, starting at video time zero")
    parser.add_argument("--binary", type=Path, help="prebuilt linkwise executable (default: cargo run --release)")
    args = parser.parse_args()
    if not args.wav.is_file():
        parser.error(f"audio file does not exist: {args.wav}")
    command = (
        [str(args.binary.resolve())] if args.binary else
        ["cargo", "run", "--quiet", "--locked", "--release", "--bin", "linkwise", "--"]
    )
    for bandwidth in sorted({row[0] for row in VECTORS}):
        output = subprocess.check_output(
            [*command, "decode-wav", "--bandwidth", str(bandwidth), str(args.wav.resolve())], cwd=ROOT / "rust"
        )
        report = json.loads(output)
        frames = report["bw500_data_frames" if bandwidth == 500 else "wide_data_frames"]
        for bw, level, seconds, expected_crc, expected_digest in VECTORS:
            if bw != bandwidth:
                continue
            # Different audio codecs introduce a small leading delay.
            matches = [f for f in frames if f["level"] == level and
                       abs(f["samples"]["start"] / report["sample_rate_hz"] - seconds) < 0.1]
            if len(matches) != 1:
                sys.exit(f"BW{bw} L{level} at {seconds:.3f}s: expected one frame, found {len(matches)}")
            frame = matches[0]
            body = bytes.fromhex(frame["payload_hex"]) + bytes([frame["control"]])
            crc = (binascii.crc_hqx(body, 0xffff) ^ 0xffff).to_bytes(2, "big")
            digest = hashlib.sha256(body + crc).hexdigest()
            if crc.hex() != expected_crc or digest != expected_digest:
                sys.exit(f"BW{bw} L{level} at {seconds:.3f}s: CRC {crc.hex()}, wire SHA-256 {digest}")
            print(f"BW{bw} L{level} at {seconds:.3f}s: {len(body)+2} wire bytes, CRC {crc.hex()}")


if __name__ == "__main__":
    main()
