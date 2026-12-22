"""Offline LF visit, anti-replay and sample-conversion checks."""
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
from scipy.io import wavfile

import bracket
import wwvb_time as lf
from analysis import read_audio
from listen import bounds, eligible, listen
from sounder import load_json, save, verify_timing

EPOCH = datetime(2026, 12, 22, 18, 48)
T = bracket.epoch_seconds(EPOCH)
SLOT = dict(utc="2026-12-22T18:48:00Z", band="40m", token="HTEST0088",
            receivers=["R00"], center_hz=7100000)
CONFIG = dict(host="kiwisdr.kk6uc.org", port=443, wwvb_browser=True, gain_db=50,
              from_utc="2026-12-22T18:45:10Z", until_utc="2026-12-22T18:51:20Z",
              max_visits=1, authorized=True, agreement_id="synthetic", receiver="R00",
              centers_hz=[60000, 7100000], residual_bound_ms=100)
PLAN = dict(kind="field", slots=[SLOT])


def phasors(epoch, size, index):
    spec = lf.wwvb_decode
    minutes = int((datetime.fromtimestamp(epoch, timezone.utc) - spec.ORIGIN).total_seconds()/60)
    bits = list("0"*60)
    bits[:13] = spec.SYNC
    bits[13:18] = spec.parity(minutes)
    for pos, bit in zip(spec.DATA, format(minutes, "026b")):
        bits[pos] = bit
    bits[19] = bits[46]
    t = np.arange(size) - index
    second = (t//100) % 60
    width = np.where(np.isin(second, spec.MARKERS), 80, 20)
    amplitude = np.where(t % 100 < width, 0.14, 1.0)
    signs = np.ones(size)
    for i, bit in enumerate(bits):
        if bit == "1":
            signs[(t >= 100*i + 10) & (t < 100*i + 110)] = -1
    return signs * amplitude * np.exp(0.012j*t)


def fixture(slip=0, skew=0):
    pre, post = lf.windows(T)
    origin = pre - 25
    rows, bins, clocks = [], [], []
    for i in range(int((post + 65 - origin) * 12000 / 512)):
        elapsed = (i+1) * 512/12
        rel = origin + elapsed/1000 - T
        phase = ("before" if rel < -56 else "transition" if rel < -50 else
                 "target" if rel < 72 else "transition" if rel < 78 else "after")
        dial = 7098500 if -56 <= rel < 72 else 59000
        flag = 132 if rows and dial != rows[-1][7] else 128
        rows.append([elapsed, origin*1000 + elapsed + 150, i, flag, 1034, 12000,
                     phase, dial, 0, True, i])
    for phase, epoch in (("before", pre), ("after", post)):
        group = [p for p in rows if p[6] == phase]
        index = round((epoch-origin)*100 - group[0][-1]*512/120)
        if phase == "after":
            index += slip
        z = phasors(epoch + skew, len(group)*512//120, index)
        bins.extend([phase, float(v.real), float(v.imag)] for v in z)
    for t in list(range(origin, post+65, 60)) + [post+66]:
        clocks.append(dict(utc_ms=t*1000, monotonic_ms=(t-origin)*1000,
                           offset_ms=2, delay_ms=3, peer=bracket.PEER, stratum=1))
    return dict(onset=T, center_hz=7100000, timing="WWVB", reference_hz=59000,
                packets=rows, clocks=clocks, code=bins)


class WWVB(unittest.TestCase):
    def test_visit(self):
        trace = fixture()
        result = lf.measure(trace)
        self.assertTrue(result["interval_ok"])
        self.assertFalse(result["absolute_timing_verified"])
        self.assertLess(abs(result["sample_slip_ms"]), 10)
        with self.assertRaisesRegex(ValueError, "residual"):
            lf.field_result(trace, T, 7100000, None)
        with self.assertRaisesRegex(ValueError, "budget"):
            lf.field_result(trace, T, 7100000, 249)

    def test_hold(self):
        trace = fixture(slip=-7)
        result = lf.measure(trace)
        self.assertFalse(result["interval_ok"])
        self.assertNotIn("start_utc", result)
        with self.assertRaisesRegex(ValueError, "disagree"):
            lf.field_result(trace, T, 7100000, 1)
        with self.assertRaisesRegex(ValueError, "epoch"):
            lf.measure(fixture(skew=60))

    def test_corruption(self):
        for key, change in [
            ("packet", lambda t: t["packets"][20].__setitem__(2, 4)),
            ("clock", lambda t: t["clocks"].pop(2)),
            ("phasors", lambda t: t["code"].pop()),
            ("reference", lambda t: t.update(reference_hz=10000000)),
        ]:
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, key):
                trace = fixture()
                change(trace)
                lf.measure(trace)

    def test_authorization(self):
        self.assertEqual(eligible(PLAN, CONFIG), [SLOT])
        for changes in (dict(wwv_browser=True), dict(centers_hz=[7100000]),
                        dict(from_utc="2026-12-22T18:45:11Z"),
                        dict(until_utc="2026-12-22T18:51:19Z")):
            with self.assertRaises(ValueError):
                eligible(PLAN, dict(CONFIG, **changes))
        with self.assertRaisesRegex(ValueError, "extended"):
            lf.windows(T-300)

    def test_replay(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            save(root/"plan.json", PLAN)
            pcm = bytes([1,0]) * (bracket.BLOCKS*512)
            with patch("bracket.acquire", return_value=(fixture(), pcm)) as acquire:
                listen(root, CONFIG, clock=lambda: bounds(SLOT, CONFIG)[0])
                acquire.assert_called_once_with(T, 7100000, wwvb=True)
            receipt = load_json(root/"listening/R00/HTEST0088.json")
            self.assertEqual(receipt["state"], "recorded", receipt)
            directory = root/"visits/HTEST0088/R00"
            meta = load_json(directory/"capture.json")
            self.assertEqual(verify_timing(directory, receipt, meta, SLOT)["timing"], "WWVB")
            with self.assertRaises(ValueError):
                verify_timing(directory, receipt, dict(meta, timing="WWV-Starlink"), SLOT)
            save(directory/"trace.json", {})
            with self.assertRaisesRegex(ValueError, "changed"):
                verify_timing(directory, receipt, meta, SLOT)

    def test_headroom(self):
        def wav(amplitude):
            output = BytesIO()
            wavfile.write(output, 12000, np.tile(np.array(
                [amplitude, amplitude, -amplitude, -amplitude], dtype=np.int16), 500))
            return output.getvalue()
        raw = wav(32000)
        with self.assertRaisesRegex(ValueError, "conversion overload"):
            read_audio(raw)
        self.assertLess(abs(read_audio(raw, headroom=True)[1]).max(), 1.0)
        with self.assertRaisesRegex(ValueError, "full-scale"):
            read_audio(wav(32767), headroom=True)
