"""No network, audio, radio or station clock access."""
from datetime import datetime, timezone
import unittest

import bracket
from wwv_epoch import decode, evaluate, symbols


def frame_bits(minute):
    # 2026-12-22, day 356 at 17:16 or 17:20. Hard-coded NIST bit positions.
    bits = ["0"] * 60
    bits[0] = "-"
    for i in (9, 19, 29, 39, 49, 59):
        bits[i] = "P"
    for i in (5, 6, 20, 21, 22, 25, 31, 32, 35, 37, 40, 41, 52):
        bits[i] = "1"
    for i in ((11, 12, 15) if minute == 16 else (16,)):
        bits[i] = "1"
    return "".join(bits)


def trace():
    ref = datetime(2026, 12, 22, 17, 16, tzinfo=timezone.utc)
    first = int(ref.timestamp())
    onset = first + 150
    packets, code, levels = [], [], []
    for i in range(7500):
        elapsed = (i + 1) * 512 / 12
        phase = ("before" if i < 1840 else "transition" if i < 2460 else
                 "target" if i < 5320 else "transition" if i < 5460 else "after")
        freq = 7098500 if 1840 <= i < 5320 else 9999000
        packets.append([elapsed, first * 1000 - 5120 + 150 + elapsed, i,
                        132 if i in (1840, 5320) else 128, 1034, 12000,
                        phase, freq, 0, True, i])
    for phase, minute in (("before", 16), ("after", 20)):
        group = [r for r in packets if r[6] == phase]
        sample = ((minute - 16) * 60 * 12000 + 61440) - group[0][-1] * 512
        bits = frame_bits(minute)
        for i in range(len(group) * 512 // 120):
            sec, tick = divmod(i - round(sample / 120), 100)
            duration = {"0": 20, "1": 50, "P": 80, "-": 0}[bits[sec % 60]]
            value = 40 if 3 <= tick < duration else 30
            code.append([phase, value, 53, value])
        for i in range(len(group) * 512 // 60):
            sec, tick = divmod(i - round(sample / 60), 200)
            pulse = tick < 160 if sec % 60 == 0 else tick == 0 and sec % 60 not in (29, 59)
            levels.append([phase, 50 if pulse else 15, 15, 30])
    def clock(t):
        return dict(peer=bracket.PEER, stratum=1, offset_ms=-1, delay_ms=3,
                    utc_ms=first * 1000 + t, monotonic_ms=100000 + t)
    return dict(onset=onset, center_hz=7100000, packets=packets, code=code,
                levels=levels, reference_hz=9999000, clocks=[clock(-5150), clock(315100)],
                extra_clocks=[clock(73000), clock(228000)])


class Epoch(unittest.TestCase):
    def test_date_and_invalid_fields(self):
        self.assertEqual(decode(frame_bits(16)), 1797959760)
        for start, bad in [(0, "0"), (49, "1"), (4, "1111"), (35, "?"), (20, "1111"),
                           (30, "000000000000")]:
            frame = frame_bits(16)
            with self.assertRaises(ValueError):
                decode(frame[:start] + bad + frame[start + len(bad):])

    def test_synthetic_epoch(self):
        t = trace()
        report = evaluate(t)
        self.assertTrue(report["utc_labels_match"])
        self.assertTrue(report["marker_packets_within_250_ms"])
        self.assertTrue(report["scenario"]["within_250_ms_under_assumptions"])
        self.assertEqual(report["held_out_ms"], [0, 0])
        self.assertFalse(report["absolute_adc_timing_verified"])
        self.assertFalse(report["field_eligible"])
        with self.assertRaisesRegex(ValueError, "reference profile"):
            bracket.calibrate(t)

    def test_wrong_minute_even_if_spacing_passes(self):
        t = trace()
        for r in t["packets"]:
            r[1] += 60000
        t["onset"] += 60
        for c in t["clocks"] + t["extra_clocks"]:
            c["utc_ms"] += 60000
        with self.assertRaisesRegex(ValueError, "disagrees"):
            evaluate(t)

    def test_no_repair(self):
        with self.assertRaisesRegex(ValueError, "weak"):
            symbols([[3, 14, 3]] * 6000, 0, 720000)
        t = trace()
        t["code"].pop()
        with self.assertRaisesRegex(ValueError, "missing sideband"):
            evaluate(t)
        t = trace()
        t["extra_clocks"][0]["peer"] = "other"
        with self.assertRaisesRegex(ValueError, "Starlink"):
            evaluate(t)

    def test_queue_bound_and_retention(self):
        t = trace()
        # A long-lasting backlog across the entire target gives no tight
        # arrival upper bound, even with good UTC codes at either end.
        for row in t["packets"]:
            if 2460 <= row[-1] < 5350:
                shift = min(500, 30 * (5350 - row[-1]))
                row[0] += shift
                row[1] += shift
        result = evaluate(t)
        self.assertFalse(result["scenario"]["within_250_ms_under_assumptions"])
        self.assertGreater(result["first_target_packet_lag_ms"], 500)
        with self.assertRaisesRegex(ValueError, "metadata only"):
            bracket.observe(None, t["onset"], 7100000, retain=True, coded=True)

    def test_independent_control(self):
        from wwv_epoch import control
        t = trace()
        t.update(reference_only=True, clocks=[t["clocks"][0], t["extra_clocks"][0]])
        t["packets"] = [r for r in t["packets"] if r[6]=="before"]
        t["clocks"][1].update(utc_ms=1797959834000, monotonic_ms=174000)
        for r in t["code"]:
            r[2] = 70 - r[2]
        self.assertTrue(control(t)["utc_labels_match"])
        t["packets"][5][2] = 4
        with self.assertRaisesRegex(ValueError, "bad control"):
            control(t)

    def test_partial_calendar(self):
        from wwv_epoch import joint_epochs
        def erase(s, i):
            return s[:i] + "?" + s[i+1:]
        a, b = frame_bits(16), frame_bits(20)
        self.assertEqual(joint_epochs(erase(a, 52), erase(b, 30)), [decode(a), decode(b)])
        for x, y in ((erase(a, 52), erase(b, 52)), (erase(a, 11), b),
                     (a, b[:52] + "0" + b[53:])):
            with self.assertRaises(ValueError):
                joint_epochs(x, y)
