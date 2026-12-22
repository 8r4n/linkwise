"""Offline tests for passive watchdog observations."""
import unittest
from unittest.mock import patch

import watchdog_observe as w


class WatchdogObservation(unittest.TestCase):
    def test_sum_only_cpu_counts(self):
        table = (" CPU0 CPU1 CPU2 CPU3\n"
                 " 20: 500 0 0 0 GICv2 99 Level other\n"
                 " 197: 10 1 2 3 GICv2 39 Level 30c0000.watchdog\n")
        self.assertEqual(w.irq_total(table), 16)

    def test_missing_duplicate_or_invalid_data(self):
        row = " 197: 10 20 GICv2 39 Level 30c0000.watchdog\n"
        for data in ("", "CPU0\n", "CPU0 CPU1\n" + row * 2,
                     "CPU0 CPU1 CPU2\n" + row, "CPU0 CPU1\n" + row.replace("20", "bad")):
            with self.subTest(data=data), self.assertRaises(ValueError):
                w.irq_total(data)

    @patch.object(w.time, "sleep")
    @patch.object(w.time, "monotonic", side_effect=[0, 0.1, 0.6, 1.1])
    @patch.object(w.Path, "resolve", return_value=w.Path("tegra_wdt_t18x"))
    @patch.object(w.Path, "read_bytes", side_effect=[b"\0\0\0x", b"\0\0\0\5"])
    @patch.object(w.Path, "read_text", side_effect=[
        "CPU0\n197: %d GICv2 39 Level 30c0000.watchdog" % n for n in (5, 5, 6, 8)])
    def test_gaps_and_multiple_irqs_are_reported(self, *_):
        result = w.observe(1)
        self.assertEqual(result["changes"], [{"elapsed_s": 0.6, "increment": 1},
                                             {"elapsed_s": 1.1, "increment": 2}])
        self.assertEqual(result["max_poll_gap_ms"], 500)
        self.assertEqual(result["device_tree_timeout_s"], 120)
        self.assertEqual(result["expiry_count"], 5)
        self.assertFalse(result["reset_tested"])


if __name__ == "__main__":
    unittest.main()
