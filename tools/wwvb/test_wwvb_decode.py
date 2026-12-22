"""Offline receiver checks. No station clock or network access."""
import unittest
from datetime import datetime, timezone

import numpy as np

import wwvb_decode as lf


def encode(count):
    bits = list('0'*60)
    bits[:13] = lf.SYNC
    bits[13:18] = lf.parity(count)
    for pos, value in zip(lf.DATA, format(count, '026b')):
        bits[pos] = value
    bits[19] = bits[46]
    return ''.join(bits)


def flip(text, index):
    return text[:index] + str(1-int(text[index])) + text[index+1:]


def simulated(words):
    rng = np.random.RandomState(115)
    timebits = ''.join(words)
    signs = np.repeat([1-2*int(bit) for bit in timebits], 100)
    # Inversions occur 0.1 second after carrier reductions.
    signal = np.roll(signs, 10).astype(float)
    for i in range(len(timebits)):
        width = 80 if i % 60 in lf.MARKERS else rng.choice([20,50])
        signal[i*100:i*100+width] *= 10**(-17/20)
    signal = np.pad(signal, (531,243))
    t = np.arange(len(signal))/100
    carrier = np.exp(1j*(2*np.pi*0.193*t+1.9))
    noise = rng.normal(size=len(t))+1j*rng.normal(size=len(t))
    return signal*carrier + noise*.26


class TestWWVB(unittest.TestCase):
    def test_nist_example(self):
        # NIST v1.01 table 10. The parity and time fields are fixed here,
        # independently of encode(). Positions 19, 29, 39 are interspersed.
        bits = ('0011101101000' '10010' '0' '0' '001100100' '0'
                '011000110' '0' '0011010')
        # Left-to-right fields must span 47 seconds before unused trailing bits.
        self.assertEqual(len(bits),47)
        self.assertEqual(lf.decode(bits+'0'*13),'2012-07-04T17:30:00Z')

    def test_single_bit_faults(self):
        word = encode(8717610)
        self.assertEqual(lf.decode(word),'2016-07-28T21:30:00Z')
        for pos in range(47):
            if pos not in (29,39):
                with self.assertRaises(ValueError):
                    lf.decode(flip(word,pos))

    def test_bad_frames(self):
        for word in (encode(2**26-1), '0'*60, encode(0)[:-1], encode(500)+'1'):
            with self.assertRaises(ValueError):
                lf.decode(word)

    def test_time_rollover(self):
        first = datetime(2031,12,31,23,59,tzinfo=timezone.utc)
        count = int((first-lf.ORIGIN).total_seconds()/60)
        z = simulated([encode(count+i) for i in range(3)])
        for carrier in (z,-z):
            out = lf.demodulate(carrier)
            self.assertEqual([r['utc'] for r in out['frames']],
                             ['2031-12-31T23:59:00Z','2032-01-01T00:00:00Z',
                              '2032-01-01T00:01:00Z'])

    def test_no_repair_of_middle_minute(self):
        z = simulated([encode(17),flip(encode(18),35),encode(19)])
        frames = lf.demodulate(z)['frames']
        self.assertIsNone(frames[1]['utc'])
        self.assertEqual(frames[1]['reject'],'parity mismatch')

    def test_invalid_input(self):
        for z in (np.ones(100,dtype=complex),np.zeros(8000,dtype=complex),
                  np.full(8000,complex(np.nan,2)),np.ones(8000)):
            with self.assertRaises(ValueError):
                lf.demodulate(z)


if __name__=='__main__':
    unittest.main()
