"""Blind WWVB phase time-word decoder for 100 complex tone sums per second.

NIST Enhanced WWVB Broadcast Format v1.01, Table 1 and sections 4.2–4.3.
This module accepts no host timestamps, WWV data or candidate UTC ranges.
"""
import argparse
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path

import numpy as np

ORIGIN = datetime(2000, 1, 1, tzinfo=timezone.utc)
SYNC = '0011101101000'
MARKERS = (0, 9, 19, 29, 39, 49, 59)
DATA = [18, *range(20, 29), *range(30, 39), *range(40, 47)]
PARITY = (
    (23, 21, 20, 17, 16, 15, 14, 13, 9, 8, 6, 5, 4, 2, 0),
    (24, 22, 21, 18, 17, 16, 15, 14, 10, 9, 7, 6, 5, 3, 1),
    (25, 23, 22, 19, 18, 17, 16, 15, 11, 10, 8, 7, 6, 4, 2),
    (24, 21, 19, 18, 15, 14, 13, 12, 11, 7, 6, 4, 3, 2, 0),
    (25, 22, 20, 19, 16, 15, 14, 13, 12, 8, 7, 5, 4, 3, 1),
)


def parity(value):
    return ''.join(str(sum((value >> i) & 1 for i in row) % 2) for row in reversed(PARITY))


def decode(bits):
    """Reject any failed sync, parity, range or repeated low bit. No repairs."""
    if len(bits) != 60 or set(bits) - {'0', '1'}:
        raise ValueError('incomplete symbol sequence')
    if bits[:13] != SYNC:
        raise ValueError('sync mismatch')
    count = int(''.join(bits[i] for i in DATA), 2)
    if parity(count) != bits[13:18]:
        raise ValueError('parity mismatch')
    if bits[19] != bits[46]:
        raise ValueError('duplicate low bit mismatch')
    dt = ORIGIN + timedelta(minutes=count)
    if dt.year >= 2100:
        raise ValueError('time outside assumed century')
    return dt.strftime('%Y-%m-%dT%H:%M:00Z')


def timing(z):
    """Find one-second carrier drops and residual frequency without UTC."""
    smooth = np.convolve(z, np.ones(10)/10, 'same')
    # Squaring removes BPSK inversions. Search near the nominal carrier.
    n = 1 << (len(z)*4-1).bit_length()
    f = np.fft.fftfreq(n, 0.01)
    p = np.abs(np.fft.fft(smooth**2, n))
    p[np.abs(f) > 4] = 0
    freq = f[np.argmax(p)]/2
    y = z * np.exp(-2j*np.pi*freq*0.01*np.arange(len(z)))
    # 100 ms smoothed amplitudes folded at one nominal second. Keep the
    # trained edge fixed across the second half, even if the clock drifts.
    m = len(y)//100
    folded = abs(np.convolve(y, np.ones(10)/10, 'same')[:100*m]).reshape(m, 100)
    def onset(rows):
        profile = np.mean(rows, axis=0)
        differences = [np.roll(profile, -j)[85:95].mean() -
                       np.roll(profile, -j)[5:15].mean() for j in range(100)]
        return int(np.argmax(differences))
    edge = onset(folded[:m//2])
    check_edge = onset(folded[m//2:])
    test = np.roll(folded[m//2:], -edge, axis=1)
    diff = test[:,85:95].mean(axis=1) - test[:,5:15].mean(axis=1)
    metrics = dict(carrier_offset_hz=round(float(freq),6), phase_ms=edge*10,
                   check_phase_ms=check_edge*10, test_edges=len(diff),
                   test_positive=int(np.sum(diff>0)))
    return y, edge, metrics


def coherent(y, edge):
    """Track phase modulo pi. Resolve the unknown sign using the sync pattern."""
    x = y[edge:edge+((len(y)-edge)//100)*100].reshape(-1,100)
    tail = x[:,52:99].mean(axis=1)
    # Estimate carrier orientation over a short window without using bit values.
    orientation = np.convolve(tail**2, np.ones(11), 'same')
    rotation = np.exp(-0.5j*np.unwrap(np.angle(orientation)))
    return (x * rotation[:,None]).real


def demodulate(z):
    z = np.asarray(z)
    if z.ndim != 1 or not np.iscomplexobj(z) or not np.all(np.isfinite(z)):
        raise ValueError('expected finite complex 10 ms bins')
    if not 6100 <= len(z) <= 100000 or not np.any(z):
        raise ValueError('need 61–1000 s with nonzero samples')
    y, edge, metrics = timing(z)
    x = coherent(y, edge)
    # Markers have only 200 ms at high power. The rest have at least 500 ms.
    normal = x[:,52:99].mean(axis=1)
    marker = x[:,82:99].mean(axis=1)
    sync_sign = np.array([1 if b == '0' else -1 for b in SYNC])
    scores = []
    for shift in range(60):
        starts = range(shift, len(x)-59, 60)
        # Use exact matches first, then total word correlation. No clock prior.
        hits = [int(np.dot(np.sign(normal[i:i+13]), sync_sign)) for i in starts]
        scores.append((sum(abs(h) == 13 for h in hits), sum(abs(h) for h in hits)))
    shift = max(range(60), key=scores.__getitem__)
    if scores.count(scores[shift]) != 1 or scores[shift][0] < 1:
        raise ValueError('no unique exact time sync')
    frames = []
    for start in range(shift, len(x)-59, 60):
        values = normal[start:start+60].copy()
        for i in MARKERS:
            values[i] = marker[start+i]
        sign = 1 if np.dot(values[:13], sync_sign) >= 0 else -1
        bits = ''.join('0' if v*sign > 0 else '1' for v in values)
        result = dict(bin_index=edge+100*start, bits=bits, utc=None)
        try:
            result['utc'] = decode(bits)
        except ValueError as e:
            result['reject'] = str(e)
        frames.append(result)
    return dict(metrics, first_second=shift, frames=frames,
                passed=sum(r['utc'] is not None for r in frames))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('bins', type=Path, help='one complex NumPy .npy vector at 100 Hz')
    args = parser.parse_args()
    print(json.dumps(demodulate(np.load(args.bins, allow_pickle=False)), indent=2))
