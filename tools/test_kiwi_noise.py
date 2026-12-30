"""Run with python3 -m unittest discover -s tools -p test_kiwi_noise.py."""
import unittest

from kiwi_noise import blocks


def sample(n, **extra):
    row = dict(utc='2026-12-22T04:26:19Z', elapsed_s=n/5, center_hz=7100000,
               carrier_hz=7098500, low_hz=1250, high_hz=1750, mode='usb',
               dbm=-100 + n, seq=n, overload=0, buffering=0)
    row.update(extra)
    return {key: str(value) for key, value in row.items()}


class NoiseTest(unittest.TestCase):
    def test_flags_and_deciles(self):
        rows = [sample(i) for i in range(11)]
        rows += [sample(11, overload=1), sample(12, buffering=1)]
        self.assertEqual(list(blocks(rows))[0][3:], [13, 11, '0.200', '-99.00', '-95.00', '-91.00'])

    def test_retune_and_reset(self):
        rows = [sample(0), sample(1), sample(0, overload=1),
                sample(1, center_hz=3550000, carrier_hz=3548500)]
        result = list(blocks(rows))
        self.assertEqual([r[4] for r in result], [2, 0, 1])
        self.assertEqual(result[1][-3:], ['', '', ''])
        self.assertEqual(result[2][-3:], ['-99.00']*3)

    def test_reject_bad_input(self):
        for override in (dict(low_hz=1249), dict(center_hz=7100001),
                         dict(seq=0), dict(dbm='nan'), dict(mode='lsb')):
            with self.subTest(override=override), self.assertRaises(ValueError):
                list(blocks([sample(0), sample(1, **override)]))
