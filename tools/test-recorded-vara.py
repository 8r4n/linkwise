#!/usr/bin/env python3
"""Check decoded wire frames from complete, locally supplied 48 kHz mono soundtracks.

N4EAC demonstrated two original VARA HF processes on a virtual cable.
https://www.youtube.com/watch?v=i3yrqm0G-74
https://github.com/N4EAC/VARA-Modem-Tester

HamDigitalradio published a shortened SM6USU–HB9JAQ contact on 2024-01-09.
https://www.youtube.com/watch?v=RvZ39ouDrlM

Kestrel (f6b6cf4e07eac6f5d33b631b94b048847bac3658) independently decoded each
expected wire frame. Times are relative to the start of the published videos.
"""

import argparse
import binascii
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]

# Bandwidth, host level, first prefix (seconds), GENIBUS CRC and SHA-256 over
# the entire wire frame (payload, control and big-endian CRC). One example
# of each OFDM row recovered through L14 from the N4EAC recording.
N4EAC = [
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

# Four BW500 L5 wire frames in HamDigitalradio's shortened contact. The
# independent receiver measured 37, 0, 0 and 89 raw channel bit errors.
VARAC_QSO = [
    (500, 5, 120.568, "7f87", "a62ce9db0d98a22fb6a6c99ad76a7a47cb7c13b93c3c386bb42b7a7abf5bd1cf"),
    (500, 5, 135.878, "5e04", "9d8636c52d87b7b34bbb0a583e573f4805583bb02668cbcb12574a706ba88996"),
    (500, 5, 169.676, "3d73", "a2ab44c075cddf87b7fea345092a328428cc6401043f09c6d3da46632d823d46"),
    (500, 5, 198.009, "9628", "a484d18c9708e1c240cc264db51c8b1dd3c8a582e4036de030d9e019f6e937d6"),
]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", choices=["n4eac", "varac-qso"], default="n4eac")
    parser.add_argument("wav", type=Path, help="complete soundtrack, starting at video time zero")
    parser.add_argument("--binary", type=Path, help="prebuilt linkwise executable (default: cargo run --release)")
    args = parser.parse_args()
    if not args.wav.is_file():
        parser.error(f"audio file does not exist: {args.wav}")
    command = (
        [str(args.binary.resolve())] if args.binary else
        ["cargo", "run", "--quiet", "--locked", "--release", "--bin", "linkwise", "--"]
    )
    vectors = N4EAC if args.source == "n4eac" else VARAC_QSO
    env = os.environ.copy()
    if args.source == "varac-qso":
        path = env.get("LINKWISE_TONE_PROFILE") or env.get("LINKWISE_BW500_TONE_PROFILE")
        profile = Path(path) if path else ROOT / "reference/vara/fixtures/tone/bw500-tone.json"
        if not profile.is_file():
            parser.error("BW500 L5 requires the profile from python3 tools/fetch-modem-profile.py --bw500-tone")
        env["LINKWISE_TONE_PROFILE"] = str(profile.resolve())
    for bandwidth in sorted({row[0] for row in vectors}):
        output = subprocess.check_output(
            [*command, "decode-wav", "--bandwidth", str(bandwidth), str(args.wav.resolve())], cwd=ROOT / "rust", env=env
        )
        report = json.loads(output)
        frames = report["bw500_data_frames" if bandwidth == 500 else "wide_data_frames"]
        for bw, level, seconds, expected_crc, expected_digest in vectors:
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
