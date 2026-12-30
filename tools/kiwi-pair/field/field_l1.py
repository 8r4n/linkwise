"""Native BW500 Level 1 acquisition using 26 known pilot symbols only."""
import ctypes as ct
from pathlib import Path

import numpy as np

from clockrx import ClockModem
from pair import FS, TAU, phase, vec

WINDOW = 38400  # 6.4 seconds at 6 kHz, 512 ms guard at either end
N = 126 * 256


class LevelOne:
    """Shape-checked native Level 1 ABI. The model has no expected bytes."""

    symbol = 256
    length = N
    alias_hz = FS / symbol * 8 / 41
    kernel = ClockModem.kernel
    max_hz = 20.

    def __init__(self, library):
        self.dll = ct.CDLL(str(Path(library).resolve(strict=True)))
        wire = vec(np.uint8, 10)
        for name, result, args in [
            ("render_l1", None, [wire, vec(np.float32, 258048)]),
            ("references_l1", None, [vec(np.int32, 126)]),
            ("recover_l1", ct.c_int, [vec(np.float32, 253952), wire]),
        ]:
            fn = getattr(self.dll, name)
            fn.restype, fn.argtypes = result, args
        bins = np.empty(126, np.int32)
        self.dll.references_l1(bins)
        self.symbols = np.flatnonzero(bins >= 0)
        self.offsets = bins[self.symbols] - 64
        if len(self.symbols) != 26:
            raise ValueError("unexpected Level 1 geometry")
        self.mid = (self.symbols + .5) * self.symbol / FS
        self.t = self.mid - N / (2 * FS)
        self.rates = np.arange(-100, 101) * .04
        self.slopes = np.arange(-4, 5) * .04
        self.sweep = self.kernel(self.rates, self.slopes)
        self.constant = self.kernel(self.rates, np.zeros(1))

    def search(self, x):
        # Mix before integration to avoid the single-symbol sinc loss.
        t = np.arange(len(x)) / FS
        options = []
        for center in (-16., -8., 0., 8., 16.):
            trial = ClockModem.search(self, x * phase(-TAU * center * t), True)
            trial["hz"] += center
            trial["phi"] += TAU * center * trial["start"] / FS
            options.append(trial)
        return max(options, key=lambda f: f["amp"])

    def encode(self, body):
        x = np.empty(258048, np.float32)
        self.dll.render_l1(np.frombuffer(body, dtype=np.uint8), x)
        return x

    def decode(self, x):
        raw = np.empty(10, np.uint8)
        if self.dll.recover_l1(x, raw):
            return raw.tobytes()
        return None
