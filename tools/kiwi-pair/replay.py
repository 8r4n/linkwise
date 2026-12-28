#!/usr/bin/env python3
"""Decode one pair with both fixed and slowly varying pilot estimates."""
from pathlib import Path
import argparse
import json

import numpy as np
from scipy.io import wavfile

from fading import track
from pair import Modem, receive, data_audio, to_audio


def replay(modem, a, b, destination=None):
    result, fitted = receive(modem, a, b, keep=True)
    adaptive = track(modem, [a, b], result['fits'])
    outputs = result['outputs']
    outputs['tracked'] = modem.decode(data_audio(adaptive))
    result['unique'] = sorted({body for body in outputs.values() if body})
    result['conflict'] = len(result['unique']) > 1
    # Keep every observation for audit. A CRC alone does not identify truth.
    result['decision'] = ('quarantine' if result['conflict'] else
                          'candidate' if result['unique'] else 'no_decode')
    result['candidate'] = result['unique'][0] if result['decision'] == 'candidate' else None
    if destination is not None:
        destination.mkdir(exist_ok=False)
        for name, stream in [('a', a), ('b', b), ('coherent', np.pad(fitted, (1536, 1536))),
                             ('tracked', np.pad(adaptive, (1536, 1536)))]:
            audio = to_audio(stream)
            wavfile.write(str(destination / (name+'.wav')), 48000, audio)
        (destination/'report.json').write_text(json.dumps(result, indent=2)+'\n')
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('library')
    parser.add_argument('pair', help='Complex a/b arrays, 6 ksample/s centered on 1500 Hz')
    parser.add_argument('--save', type=Path, help='New directory for WAVs and results')
    args = parser.parse_args()
    with np.load(args.pair, allow_pickle=False) as f:
        result = replay(Modem(args.library), f['a'], f['b'], args.save)
    print(json.dumps(result, indent=2))
