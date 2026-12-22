"""No network or receiver needed."""
import copy
import unittest

from audit_stream import inspect


class PacketAudit(unittest.TestCase):
    def setUp(self):
        self.packets = [[i * 512 / 12, 1_700_000_000_000 + i * 512 / 12,
                         (2**32 - 10 + i) % 2**32, 128, 1034, 12000]
                        for i in range(24)]
        self.stats = dict(count=24, clip=0, zero=0)
        self.setup = [dict(carrier=7098500, passband_center=7100000),
                      dict(low=1000, high=2000), "usb", 12000, False, 0, 50, 1]

    def check(self, settings=None):
        return inspect(self.packets, self.stats, self.setup, settings or self.setup, 1)

    def test_wraparound_and_delayed_packets(self):
        for row in self.packets[12:]:
            row[0] += 420
            row[1] += 420
        report = self.check()
        self.assertEqual(report["packet_check"], "pass")
        self.assertGreater(report["max_spacing_ms"], 450)
        self.assertEqual(report["samples"], 24 * 512)
        self.assertIsNone(report["sample_origin_utc"])
        self.assertFalse(report["recording_qualified"])

    def test_missing_packet_and_incomplete_log(self):
        del self.packets[8]
        self.assertEqual(self.check()["errors"],
                         dict(short_window=1, missing_packets=1, incomplete_log=1))

    def test_duplicate_reversal_and_rate(self):
        self.packets[10][2] = self.packets[9][2]
        self.packets[15], self.packets[16] = self.packets[16], self.packets[15]
        self.packets[2][-1] = 24000
        reasons = self.check()["errors"]
        self.assertTrue({"duplicate", "reversal", "rate"} <= reasons.keys())

    def test_quality_faults(self):
        self.packets[-1][3:5] = [127, 1032]
        self.stats.update(clip=3, zero=2)
        changed = copy.deepcopy(self.setup)
        changed[5] = 1
        r = self.check(changed)
        self.assertIsNone(r["samples"])
        self.assertEqual(set(r["errors"]), {"length", "filter", "overload", "retune",
                                             "restart", "iq", "compressed", "squelch",
                                             "clip", "zero", "settings"})

    def test_bad_header(self):
        for value in (-1, 2**32, 7.5, float("nan"), True):
            self.packets[0][2] = value
            with self.assertRaises(ValueError):
                self.check()


class RecordingAudit(unittest.TestCase):
    def test_marker_pair_and_weak_control(self):
        from marker_timing import measure
        packets = [[0, 1797957055120 + (i + 1) * 512 / 12] for i in range(2813)]
        bins = [[0, 0, 0] for _ in range(2813 * 512 // 60)]
        self.assertFalse(measure(packets, bins)["repeated_markers"])
        for start in (1000, 13000):
            bins[start:start+160] = [[30, 0, 30]] * 160
        result = measure(packets, bins)
        self.assertEqual(result["repeated_markers"][0]["separation_samples"], 720000)
        self.assertEqual(result["candidates"][0]["apparent_delay_ms"], 120)
        self.assertFalse(result["absolute_timing_verified"])

    def test_drop_duplicate_truncation_and_missing_trace(self):
        import io
        import wave
        from audit_stream import recorded_blocks
        output = io.BytesIO()
        with wave.open(output, "wb") as wav:
            wav.setparams((1, 2, 12000, 0, "NONE", ""))
            wav.writeframes(b"\x01\x00" * 1024)
        audio = output.getvalue()

        def trace(nums):
            return "".join(f"\rBlock: {i:08x}, RSSI: -95.0 " for i in nums).encode()

        self.assertEqual(recorded_blocks(audio, trace([2**32 - 1, 0]))["samples"], 1024)
        for sequence in ([], [1], [1, 3], [2, 2], [4, 3], [5, 6, 7]):
            with self.assertRaises(ValueError):
                recorded_blocks(audio, trace(sequence))
        with self.assertRaises(ValueError):
            recorded_blocks(audio[:-1], trace([1, 2]))
