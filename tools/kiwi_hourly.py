#!/usr/bin/env python3
"""Join a completed KK6UC survey to the Linkwise December prediction model.

Python 3.8+, standard library. See kiwi_hourly.md for input and quality rules.
No network access. Times are UTC in the source and PST in the model.
"""
import argparse
import csv
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path

SCENARIOS = (25, 75, 125)
CENTER = 7100000
UTC = '%Y-%m-%dT%H:%M:%SZ'


def signals(rows):
    power = {}
    for row in rows:
        if Decimal(row['MHz']) != Decimal('7.1'):
            continue
        key = int(row['hour_PST']), int(row['SSN'])
        level = Decimal(row['median_dBm'])
        if key in power or not level.is_finite():
            raise ValueError('invalid or duplicate modeled signal')
        power[key] = level
    if set(power) != {(h, s) for h in range(24) for s in SCENARIOS}:
        raise ValueError('expected 24 PST hours and SSN 25, 75 and 125')
    return power


def quality(row, slot, *, duration=30):
    """Check the primary on its own if only a comparison block failed."""
    if not row['first_utc']:
        return 'missing'
    if row['status'] not in ('complete', 'partial', 'tuning-error') and not row['status'].startswith('error-'):
        return 'excluded'
    start = datetime.strptime(row['first_utc'], UTC)
    end = datetime.strptime(row['last_utc'], UTC)
    gap = Decimal(row['max_gap_s'])
    if not (slot <= start <= end < slot + timedelta(minutes=6)
            and duration - 1 <= (end - start).total_seconds() <= duration + 1
            and duration <= int(row['valid']) <= int(row['sampled'])
            and gap.is_finite() and 0 <= gap <= 1):
        return 'excluded'
    levels = [Decimal(row[k]) for k in ('p10_dbm', 'median_dbm', 'p90_dbm')]
    if not all(v.is_finite() for v in levels) or not levels[0] <= levels[1] <= levels[2]:
        return 'excluded'
    return 'used'


def revise(rows, power, *, interim=False):
    primary = {}
    for row in rows:
        if int(row['center_hz']) != CENTER:
            continue
        slot = datetime.strptime(row['scheduled_utc'], UTC)
        if slot in primary:
            raise ValueError('duplicate primary window')
        primary[slot] = row
    slots = sorted(primary)
    if len(slots) != 24 or any(b-a != timedelta(hours=1) for a, b in zip(slots, slots[1:])):
        raise ValueError('expected 24 consecutive hourly primary windows')
    if interim:
        while slots and primary[slots[-1]]['status'] == 'pending':
            slots.pop()
        if not slots:
            raise ValueError('no finished windows')
    if any(primary[t]['status'] == 'pending' for t in slots):
        raise ValueError('pending primary window')
    results = []
    for slot in slots:
        row = primary[slot]
        local = slot - timedelta(hours=8)
        flag = quality(row, slot)
        result = dict(scheduled_utc=row['scheduled_utc'], slot_pst=local.isoformat(),
                      visit=row['status'], quality=flag)
        for key in ('first_utc', 'last_utc', 'sampled', 'valid', 'max_gap_s',
                    'p10_dbm', 'median_dbm', 'p90_dbm'):
            result[key] = row[key]
        for ssn in SCENARIOS:
            dbm = power[local.hour, ssn]
            result[f'signal_{ssn}_dbm'] = dbm
            result[f'snr_{ssn}_db'] = (dbm - Decimal(row['median_dbm'])
                                       if flag == 'used' else '')
        results.append(result)
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('hourly', type=Path)
    parser.add_argument('model', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--interim', action='store_true',
                        help='omit consecutive pending slots at the end of a live survey')
    args = parser.parse_args()
    with args.hourly.open(newline='') as visits, args.model.open(newline='') as model:
        rows = revise(csv.DictReader(visits), signals(csv.DictReader(model)), interim=args.interim)
    with args.output.open('x', newline='') as out:
        writer = csv.DictWriter(out, list(rows[0]), lineterminator='\n')
        writer.writeheader()
        writer.writerows(rows)
    print(sum(r['quality'] == 'used' for r in rows), 'of', len(rows), 'elapsed primary windows usable')


if __name__ == '__main__':
    main()
