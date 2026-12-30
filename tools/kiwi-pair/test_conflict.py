"""Replay a CRC-valid disagreement from the independent fading sweep."""
import argparse
import hashlib
import os
import unittest
from pathlib import Path

import numpy as np

from bench import scenario, observed
from fading import channel
from pair import Modem
from replay import replay

SEED, INDEX, DB = 6122708, 90, -10


def case(modem):
    body, _, branches = scenario(modem, SEED, INDEX, 'flat')
    pair = [(channel(x, SEED, INDEX, i), noise, fit)
            for i, (x, noise, fit) in enumerate(branches)]
    return body.hex(), observed(pair, DB)


class ConflictRegression(unittest.TestCase):
    def test_quarantine(self):
        modem = Modem(os.environ['PAIR_LIB'])
        expected, signals = case(modem)
        actual = replay(modem, *signals)
        self.assertEqual(actual['outputs']['a'], expected)
        self.assertEqual(actual['outputs']['m'], expected)
        self.assertEqual(actual['outputs']['tracked'], expected)
        self.assertIsNotNone(actual['outputs']['soft'])
        self.assertNotEqual(actual['outputs']['soft'], expected)
        self.assertEqual(actual['decision'], 'quarantine')
        self.assertIsNone(actual['candidate'])
        self.assertEqual(len(actual['unique']), 2)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    args = parser.parse_args()
    m = Modem(os.environ['PAIR_LIB'])
    truth, (a, b) = case(m)
    args.directory.mkdir(exist_ok=False)
    np.savez_compressed(args.directory/'inputs.npz', a=a, b=b)
    (args.directory/'expected.txt').write_text(truth+'\n')
    for x in (a, b):
        print(hashlib.sha256(x.tobytes()).hexdigest())
    print(replay(m, a, b))
