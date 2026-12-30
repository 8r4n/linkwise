#!/usr/bin/env python3
"""Model the Tree A sloper. See nvis.md for assumptions and reproduction."""
import argparse
import csv
import math
from pathlib import Path
import subprocess

FT = 0.3048
SOILS = {'poor': (4, 0.001), 'medium': (13, 0.005), 'good': (25, 0.02)}


def geometry(lift, density):
    """Coordinates in meters, x east, y north. Source tag 1 on the downlead."""
    feed = 2.5 * FT
    top = 25 * FT
    run = 68 * FT
    n = 12

    def radiator(sag):
        points = []
        for i in range(n + 1):
            t = i / n
            a = run * t / math.sqrt(2)
            points.append((a, a, feed + (top - feed)*t - 4*sag*t*(1-t)))
        return points

    low, high = 0., 3.
    for _ in range(45):
        mid = (low + high) / 2
        pts = radiator(mid)
        if sum(math.dist(a, b) for a, b in zip(pts, pts[1:])) < 73*FT:
            low = mid
        else:
            high = mid
    remaining = 25*FT - (feed - lift)
    az = math.radians(15)
    end = (remaining * math.sin(az), remaining * math.cos(az), lift)
    wires = [(1, 1, (0, 0, feed - .18), pts[0]),
             (2, 2*density, (0, 0, lift), (0, 0, feed - .18)),
             (3, 28*density, end, (0, 0, lift))]
    wires.extend((4+i, 6*density, a, b) for i, (a, b) in enumerate(zip(pts, pts[1:])))
    return wires


def deck(freq, soil, lift, density, bearing, full):
    eps, sigma = SOILS[soil]
    cards = ['CM Tree A sloper over finite ground', 'CE']
    for tag, seg, a, b in geometry(lift, density):
        xyz = ' '.join(f'{v:.7f}' for v in a+b)
        cards.append(f'GW {tag} {seg} {xyz} 0.0008')
    cards += ['GE 1', 'LD 5 0 0 0 5.8E7', f'GN 2 0 0 0 {eps} {sigma}',
              f'FR 0 1 0 0 {freq} 0', 'EX 0 1 1 0 1 0',
              f'RP 0 90 {72 if full else 1} 1000 0 {(90-bearing)%360:.2f} 1 5', 'EN']
    return '\n'.join(cards)+'\n'


def solve(args, name, params, full):
    inp = args.output / (name + '.nec')
    out = args.output / (name + '.out')
    inp.write_text(deck(*params, args.bearing, full))
    subprocess.run([args.nec, '-i', inp, '-o', out], check=True, timeout=90)
    lines = out.read_text().split('RADIATION PATTERNS')[-1].splitlines()
    rows = []
    for line in lines:
        fields = line.split()
        if len(fields) == 12 and fields[7] in ('LINEAR', 'RIGHT', 'LEFT'):
            theta, phi, gain = map(float, (fields[0], fields[1], fields[4]))
            if not math.isfinite(gain):
                raise ValueError(name)
            rows.append((round((90-phi) % 360, 2), 90-theta, gain))
    if len(rows) != 90 * (72 if full else 1):
        raise ValueError(f'{name}: incomplete pattern, inspect {out}')
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    parser.add_argument('--nec', default='nec2c')
    parser.add_argument('--bearing', type=float, default=249.7)
    parser.add_argument('--reports', nargs=3, type=Path, metavar=('SSN25','SSN75','SSN125'))
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    with (args.output / 'pattern.csv').open('w', newline='') as f:
        writer = csv.writer(f)
        writer.writerow(['MHz', 'soil', 'lift_m', 'density', 'bearing_deg', 'elevation_deg', 'gain_dBi'])
        for freq in (7.10, 3.55):
            for soil in SOILS:
                for lift in (.03, .10, .25):
                    base = soil == 'medium' and lift == .10
                    for density in ([1, 2] if base else [1]):
                        params = (freq, soil, lift, density)
                        name = '-'.join(map(str, params))
                        rows = solve(args, name, params, base and density == 1)
                        writer.writerows(params+row for row in rows)
                        print(name, '83 deg', rows[7][2], 'dBi, peak', max(rows, key=lambda x:x[2]))


    if args.reports:
        budget(args.output, zip((25, 75, 125), args.reports))


def budget(directory, reports):
    with (directory / 'pattern.csv').open() as f:
        gains = {}
        for row in csv.DictReader(f):
            if (row['soil'], row['lift_m'], row['density'], row['elevation_deg']) == ('medium', '0.1', '1', '83.0'):
                gains.setdefault(float(row['MHz']), float(row['gain_dBi']))
    rows = []
    for ssn, report in reports:
        with report.open() as f:
            seen = set()
            for r in csv.DictReader(f):
                hour, freq = int(r['hour']), float(r['frequency'])
                if r['month'] != '12' or not 1 <= hour <= 24 or (hour, freq) in seen:
                    raise ValueError(report)
                seen.add((hour, freq))
                offset = gains[freq] - 3.
                dbm = float(r['PR']) + 30 + offset
                snr = float(r['SNR']) + offset
                if not all(map(math.isfinite, [dbm, snr])):
                    raise ValueError(report)
                rows.append([ssn, (hour-8) % 24, freq, r['BMUF'], r['DMidx'], r['ele'],
                             gains[freq], round(dbm, 2), round(snr, 2),
                             round(snr-float(r['DlSN']), 2), round(snr+float(r['DuSN']), 2)])
            if len(seen) != 48:
                raise ValueError(report)
    with (directory / 'december.csv').open('x', newline='') as f:
        writer = csv.writer(f)
        writer.writerow(['SSN', 'hour_PST', 'MHz', 'basic_MUF_MHz', 'mode', 'elevation_deg',
                         'fixed_gain_dBi', 'median_dBm', 'median_SNR_dB', 'lower_decile_dB', 'upper_decile_dB'])
        writer.writerows(sorted(rows))


if __name__ == '__main__':
    main()
