"""No hardware, receiver access or private audio needed."""

import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
import wave

try:
    import numpy as np
    from scipy import signal
except ImportError:
    np = None
else:
    import receiver_replay as replay


@unittest.skipIf(np is None, "optional NumPy and SciPy required")
class Replay(unittest.TestCase):
    def test_full_overlap_and_signed_offset(self):
        rng = np.random.RandomState(24)
        ref = rng.randn(replay.FRAME) + 1j * rng.randn(replay.FRAME)
        for pos, hz in ((0, -20.), (4000, 20.), (1539, -3.8)):
            x = np.zeros(replay.WINDOW, complex)
            x[pos:pos+len(ref)] = 2j * ref * np.exp(2j*np.pi*hz*np.arange(len(ref))/replay.RATE)
            result = replay.search(x, ref)
            self.assertEqual(result["lag_ms"], pos - replay.SPAN)
            self.assertEqual(result["offset_hz"], hz)
            self.assertAlmostEqual(result["score"], 1.)

    def test_reject_silence_and_partial_frames(self):
        for size in (replay.WINDOW, replay.WINDOW - 1):
            with self.assertRaises(ValueError):
                replay.search(np.zeros(size), np.ones(replay.FRAME))

    def test_capture_identity(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)
            buf = io.BytesIO()
            with wave.open(buf, "wb") as w:
                w.setparams((1, 2, 12000, 0, "NONE", ""))
                w.writeframes(bytes(24000))
            data = buf.getvalue()
            (p / "request.json").write_text(json.dumps(dict(center_hz=7098000)))
            (p / "target.wav").write_bytes(data)
            (p / "result.json").write_text(json.dumps(dict(audio_sha256=hashlib.sha256(data).hexdigest())))
            seen = set()
            self.assertEqual(len(replay.capture(p, seen)), 1000)
            with self.assertRaisesRegex(ValueError, "duplicate"):
                replay.capture(p, seen)
            (p / "request.json").write_text(json.dumps(dict(center_hz=14115000)))
            with self.assertRaisesRegex(ValueError, "wrong receive center"):
                replay.capture(p, set())
            self.assertEqual(len(replay.capture(p, set(), 14115000)), 1000)
            (p / "request.json").write_text(json.dumps(dict(center_hz=7098000)))
            with self.assertRaisesRegex(ValueError, "wrong receive center"):
                replay.capture(p, set(), 14115000)
            (p / "target.wav").write_bytes(data[:-1])
            with self.assertRaisesRegex(ValueError, "hash mismatch"):
                replay.capture(p, set())
