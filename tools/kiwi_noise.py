#!/usr/bin/env python3
"""Summarize an offline KiwiSDR 500 Hz S-meter survey.

Requires Python 3.8+ and the standard library. No network or radio access.
Usage: python3 tools/kiwi_noise.py readings.csv > summary.csv

Input is a CSV with headers with one row per distinct sampled browser meter
sequence. Required fields are utc (ISO UTC ending in Z), elapsed_s (monotonic
seconds since starting this tuning), center_hz, carrier_hz, low_hz, high_hz,
mode (usb), dbm (indicated, receiver offset already applied), seq
(nonnegative integer), overload and buffering (0 or 1). Use a new center
or reset elapsed_s for each block. Exclude tuning and settling time upstream.

Writes one summary row per contiguous tuning block, in input order. Rejects
malformed data, inconsistent RF centers, non-500 Hz settings, and repeated
or reversed sequence numbers within a block. Flagged readings are counted
but excluded from statistics. Quantiles use linear interpolation of sorted
dBm readings. A blank quantile means no valid samples. Time gaps and sample
counts describe polling only. Quantiles weight
samples equally. These are receiver-reported levels, without independent
calibration, noise bandwidth correction or automatic signal rejection.
"""
import argparse
import csv
from datetime import datetime
import math
import statistics
import sys


def summarize(rows):
    valid = [r['dbm'] for r in rows if not (r['overload'] or r['buffering'])]
    gaps = [b['elapsed_s'] - a['elapsed_s'] for a, b in zip(rows, rows[1:])]
    stats = ['', '', '']
    if valid:
        if len(valid) == 1:
            stats = valid * 3
        else:
            deciles = statistics.quantiles(valid, n=10, method='inclusive')
            stats = [deciles[0], statistics.median(valid), deciles[8]]
        stats = [f'{v:.2f}' for v in stats]
    return [rows[0]['center_hz'], rows[0]['utc'], rows[-1]['utc'],
            len(rows), len(valid), f'{max(gaps, default=0):.3f}', *stats]


def blocks(reader):
    group = []
    for line, row in enumerate(reader, start=2):
        for key in ('center_hz', 'carrier_hz', 'low_hz', 'high_hz', 'seq',
                    'overload', 'buffering'):
            row[key] = int(row[key])
        elapsed = row['elapsed_s'] = float(row['elapsed_s'])
        level = row['dbm'] = float(row['dbm'])
        datetime.strptime(row['utc'], '%Y-%m-%dT%H:%M:%SZ')
        if (row['mode'] != 'usb' or row['high_hz'] - row['low_hz'] != 500
                or row['carrier_hz'] + row['low_hz'] + 250 != row['center_hz']
                or not math.isfinite(elapsed) or elapsed < 0 or not math.isfinite(level)
                or row['seq'] < 0 or row['overload'] not in (0, 1)
                or row['buffering'] not in (0, 1)):
            raise ValueError(f'line {line}: invalid reading or passband')
        if group and (row['center_hz'] != group[-1]['center_hz']
                      or elapsed < group[-1]['elapsed_s']):
            yield summarize(group)
            group = []
        if group and (row['seq'] <= group[-1]['seq'] or row['utc'] < group[-1]['utc']):
            raise ValueError(f'line {line}: inconsistent time or sequence')
        group.append(row)
    if group:
        yield summarize(group)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('readings')
    args = parser.parse_args()
    with open(args.readings, newline='', encoding='utf-8') as source:
        results = list(blocks(csv.DictReader(source)))
    if not results:
        parser.error('empty input')
    writer = csv.writer(sys.stdout, lineterminator='\n')
    writer.writerow('center_hz first_utc last_utc sampled valid max_gap_s p10_dbm median_dbm p90_dbm'.split())
    writer.writerows(results)
