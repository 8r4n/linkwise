"""Exercise the pinned KiwiClient audio handler and WAV writer on local synthetic packets."""
import argparse
import contextlib
import hashlib
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import wave

import numpy as np

from audit_stream import recorded_blocks

REVISION = "4eb733e6b6147f7fbeb97ced64cdac029b202d18"


def trial(recorder, folder, drop):
    opt = SimpleNamespace(frequency=7098.5, freq_offset=0, sq_thresh=None, scan_yaml=None,
                          camp_chan=-1, quiet=False, log_level="info", resample=0,
                          test_mode=False, dt=0, filename="raw", is_kiwi_wav=False,
                          is_kiwi_tdoa=False, station=None, multiple_connections=False,
                          dir=str(folder), modulation="usb", ADC_OV=False, S_meter=-1,
                          netcat=False, sound=True)
    client = recorder(opt)
    client._output_sample_rate = client._sample_rate = 12000
    client._compression = False
    expected = bytearray()
    logfile = folder / "capture.log"
    with logfile.open("w") as log, contextlib.redirect_stdout(log):
        for i in range(2821):
            if drop and i == 771:
                continue
            block = (np.arange(512, dtype=np.int16) + i).astype("<i2")
            expected.extend(block.tobytes())
            header = struct.pack("<BI", 0, i + 132) + struct.pack(">H", 320)
            client._process_aud(header + block.astype(">i2").tobytes())
    path = folder / "raw.wav"
    with wave.open(str(path), "rb") as src:
        actual = src.readframes(src.getnframes())
    if expected != actual:
        raise ValueError("saved PCM differs from supplied blocks")
    report = dict(samples=len(actual) // 2, pcm_sha256=hashlib.sha256(actual).hexdigest())
    try:
        blocks = recorded_blocks(path.read_bytes(), logfile.read_bytes())
    except ValueError as exc:
        if not drop or str(exc) != "nonconsecutive KiwiClient blocks 902 and 904":
            raise
        return dict(report, rejected=str(exc))
    if drop:
        raise ValueError("missing packet went undetected")
    return dict(report, verified=blocks)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("client", type=Path, help="trusted pinned KiwiClient checkout")
    repo = parser.parse_args().client.resolve()
    head = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True)
    if head.strip() != REVISION or subprocess.check_output(
            ["git", "-C", str(repo), "status", "--porcelain", "--untracked-files=no"]):
        parser.error("expected an unmodified pinned client")
    sys.path.insert(0, str(repo))
    from kiwirecorder import KiwiSoundRecorder
    report = dict(revision=REVISION)
    for name in ("clean", "drop"):
        with tempfile.TemporaryDirectory() as folder:
            report[name] = trial(KiwiSoundRecorder, Path(folder), name == "drop")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
