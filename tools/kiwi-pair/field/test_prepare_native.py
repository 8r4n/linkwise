"""Exercise packet boundaries, gaps and interpolation with a generated tone."""
import json
from pathlib import Path
import struct
import sys
from tempfile import TemporaryDirectory
import unittest

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import prepare_native as native


class TestNative(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.path = Path(scratch.name)
        rate, count = 12000, 180
        a = np.zeros(count, native.PACKET)
        a["tag"], a["size"], a["data"], a["bytes"] = b"kiwi", 10, b"data", 2048
        ns = np.rint(np.arange(count)*512e9/rate).astype(np.int64)
        a["sec"], a["ns"] = 100 + ns//10**9, ns % 10**9
        t = np.arange(count*512)/rate
        tone = 8192*np.exp(2j*np.pi*1234*t)
        iq = a["samples"]
        iq[:, :, 0] = np.rint(tone.real).reshape(count, 512)
        iq[:, :, 1] = np.rint(tone.imag).reshape(count, 512)
        header = struct.pack("<4sI4s4sIHHIIHH", b"RIFF", 28+a.nbytes, b"WAVE",
                             b"fmt ", 16, 1, 2, rate, 4*rate, 4, 16)
        (self.path / "iq.wav").write_bytes(header + a.tobytes())
        self.rows = [dict(seq=(i-20) % 2**32, flags=8, length=512,
                          gps=dict(last_gps_solution=0, gpssec=int(v["sec"]),
                                   gpsnsec=int(v["ns"]))) for i, v in enumerate(a)]

    def clip(self):
        (self.path / "packets.jsonl").write_text("\n".join(map(json.dumps, self.rows)))
        return native.sample(*native.packets(self.path), 104.)

    def test_recovery_and_sequence_wrap(self):
        t = (np.arange(native.WINDOW)-native.WINDOW//2)/native.FS
        np.testing.assert_allclose(self.clip(), .25*np.exp(2j*np.pi*1234*t), atol=1e-4)

    def test_interruption(self):
        for key, value in [("seq", 1000), ("flags", 10)]:
            old = self.rows[80][key]
            self.rows[80][key] = value
            with self.assertRaisesRegex(ValueError, "GPS coverage"):
                self.clip()
            self.rows[80][key] = old

    def test_inconsistent_evidence(self):
        self.rows[80]["gps"]["last_gps_solution"] = 1
        with self.assertRaisesRegex(ValueError, "inconsistent"):
            self.clip()


if __name__ == "__main__":
    unittest.main()
