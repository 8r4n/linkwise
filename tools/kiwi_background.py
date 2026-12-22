#!/usr/bin/env python3
"""Check three-channel KK6UC surveys without a propagation model.

Usage: python3 tools/kiwi_background.py hourly.csv background.csv
Requires Python 3.8+ and the standard library. No network or station access.
See kiwi_hourly.md for the CSV schema and quality limits. The input must
contain all 24 consecutive hourly visits, one row per center per visit.
The 20 m plan is a 30 s primary at 14.1065 MHz and 15 s comparisons at
±2 kHz. Allow one second of timestamp rounding. The output has a row per
visit, civil time in PST (UTC−8), and independent quality for each block.
Only an eligible block contributes statistics. Pending, missing and excluded
blocks stay blank. Keep the original summary to audit excluded measurements.
Use only for winter dates in PST. The meter can include traffic. No absolute
calibration, noise bandwidth correction or transmitted signal is inferred.
"""
import argparse
import csv
from datetime import datetime, timedelta
from pathlib import Path

from kiwi_hourly import UTC, quality

CHANNELS = {'primary': (14106500, 30), 'lower': (14104500, 15), 'upper': (14108500, 15)}


def summarize(rows):
    visits = {}
    for row in rows:
        t = datetime.strptime(row['scheduled_utc'], UTC)
        hz = int(row['center_hz'])
        visit = visits.setdefault(t, {})
        if hz in visit:
            raise ValueError('duplicate channel')
        visit[hz] = row
    slots = sorted(visits)
    if len(slots) != 24 or any(b-a != timedelta(hours=1) for a, b in zip(slots, slots[1:])):
        raise ValueError('expected 24 consecutive visits')
    result = []
    pending = False
    for t in slots:
        visit = visits[t]
        if set(visit) != {hz for hz, _ in CHANNELS.values()}:
            raise ValueError('wrong or missing center frequency')
        states = {r['status'] for r in visit.values()}
        if len(states) != 1:
            raise ValueError('inconsistent visit status')
        status = states.pop()
        if pending and status != 'pending':
            raise ValueError('pending visit before a finished visit')
        pending = status == 'pending'
        out = dict(scheduled_utc=t.strftime(UTC), slot_pst=(t-timedelta(hours=8)).isoformat(),
                   visit=status)
        for name, (hz, duration) in CHANNELS.items():
            row = visit[hz]
            if pending and (row['first_utc'] or row['median_dbm']):
                raise ValueError('pending visit with readings')
            flag = 'pending' if pending else quality(row, t, duration=duration)
            out[name+'_quality'] = flag
            for key in ('valid', 'p10_dbm', 'median_dbm', 'p90_dbm'):
                out[name+'_'+key] = row[key] if flag == 'used' else ''
        result.append(out)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('hourly', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    with args.hourly.open(newline='') as source:
        rows = summarize(csv.DictReader(source))
    with args.output.open('x', newline='') as out:
        writer = csv.DictWriter(out, list(rows[0]), lineterminator='\n')
        writer.writeheader()
        writer.writerows(rows)
    print(sum(r['primary_quality'] == 'used' for r in rows), 'usable primary windows,',
          sum(r['visit'] == 'pending' for r in rows), 'pending')


if __name__ == '__main__':
    main()
