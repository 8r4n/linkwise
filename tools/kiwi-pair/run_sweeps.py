#!/usr/bin/env python3
"""Replay the three seeded, simulated BW500 studies and check published counts."""
import argparse
import csv
import difflib
import os
from pathlib import Path
import subprocess
import sys


TOOLS = Path(__file__).resolve().parent
REFERENCE = TOOLS.parents[1] / 'lab-notes/evidence/2026-12-27-bw500/bench.csv'
FIELDS = ('study', 'method', 'input_db', 'events', 'a_exact', 'b_exact', 'combined_exact', 'wrong')
FLAT_GRID = tuple(str(i / 2) for i in range(-33, -20))
CLOCK_GRID = FLAT_GRID[:-1] + ('-10.0', '-8.0')
# Keep all controls in rates.csv, then project only the methods published in the ledger.
STUDIES = (
    ('flat', 'bench.py', 6122701, 'flat', ('coherent',)),
    ('main-study', 'clockbench.py', 6122720, 'clocks', ('chirp', 'wwvb')),
    ('joint', 'jointbench.py', 6122722, 'followup', ('chirp', 'joint', 'wwvb', 'perfect')),
)


def environment():
    env = os.environ.copy()
    for key in ('OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS', 'OMP_NUM_THREADS', 'NUMEXPR_NUM_THREADS'):
        env[key] = '1'
    for key in ('PYTHONPATH', 'PYTHONHOME', 'PYTHONOPTIMIZE', 'LINKWISE_BW500_PROFILE',
                'LINKWISE_BW500_TONE_PROFILE', 'LINKWISE_TONE_PROFILE'):
        env.pop(key, None)
    return env


def execute(output, script, *args):
    subprocess.run([sys.executable, '-B', str(TOOLS / script), *args],
                   check=True, cwd=output, env=environment())


def generate(output, lib, jobs):
    for folder, script, seed, _, _ in STUDIES:
        print(f'Running {folder}, seed {seed}', flush=True)
        extra = ['--kind', 'flat', '--grid', *FLAT_GRID] if folder == 'flat' else []
        execute(output, script, str(lib), folder, '--count', '100', '--seed', str(seed),
                '--jobs', str(jobs), *extra)


def summarize(output):
    for folder, _, _, _, _ in STUDIES:
        # The scorers check the event digest and ordered grid before calculating rates.
        execute(output, 'report.py' if folder == 'flat' else 'clockstats.py', folder)


def projection(output):
    for folder, _, _, study, methods in STUDIES:
        rows = {}
        with (output / folder / 'rates.csv').open(encoding='utf-8', newline='') as stream:
            for row in csv.DictReader(stream):
                method = row.get('method', 'coherent')
                if method not in methods:
                    continue
                key = row['db'], method
                if key in rows or int(row['n']) != 100:
                    raise ValueError(f'Unexpected or repeated count for {study} {key}')
                rows[key] = [int(row[k]) for k in ('n', 'a', 'b', 'm', 'wrong')]
        grid = FLAT_GRID if folder == 'flat' else CLOCK_GRID
        for db in grid:
            for method in methods:
                if (db, method) not in rows:
                    raise ValueError(f'Missing rate for {study} {method} at {db} dB')
                yield [study, method, db, *rows.pop((db, method))]
        if rows:
            raise ValueError(f'Unexpected grid for {study}: {list(rows)}')


def same_scientific_results(reference, result):
    # Check combined successes, wrong outputs and each threshold independently
    # of the recorded single-site differences between numerical environments.
    from paper import bench
    def metrics(path):
        with path.open(encoding='utf-8', newline='') as stream:
            groups = bench(list(csv.DictReader(stream)))
        return {key: (data['single_db'], data['combined_db'],
                      {db: (counts['combined_exact'], counts['wrong'])
                       for db, counts in data['levels'].items()})
                for key, data in groups.items()}
    return metrics(reference) == metrics(result)


def compare(output, reference, modern=False, x86_focal=False):
    result = output / 'bench.csv'
    with result.open('x', encoding='utf-8', newline='') as stream:
        writer = csv.writer(stream, lineterminator='\n')
        writer.writerow(FIELDS)
        writer.writerows(projection(output))
    # Only read published counts after computing the new scores. Ignore line endings.
    delta = list(difflib.unified_diff(
        reference.read_text(encoding='utf-8').splitlines(),
        result.read_text(encoding='utf-8').splitlines(),
        fromfile='published/bench.csv', tofile='regenerated/bench.csv', lineterm=''))
    with (output / 'comparison.diff').open('x', encoding='utf-8') as stream:
        for line in delta:
            print(line, file=stream)
    if modern or x86_focal:
        profile = 'modern' if modern else 'x86-focal'
        expected = (TOOLS / (profile + '.diff')).read_text(encoding='utf-8').splitlines()
        if not expected or delta != expected or not same_scientific_results(reference, result):
            print(f'Unexpected {profile} results. Inspect comparison.diff.', file=sys.stderr)
            return 1
        print(f'Matched the {profile} run. Single-site counts differ from the '
              'ARM64 archive. See comparison.diff and PORTABILITY.md.')
        return 0
    if delta:
        print('Counts differ. Inspect comparison.diff and per-study outputs.', file=sys.stderr)
        return 1
    print('All 97 published rows reproduced, including wrong outputs.')
    return 0


def main():
    parser = argparse.ArgumentParser(
        description=__doc__,
        epilog='Build the library first and set PAIR_LIB. Exit 0 on exact counts, '
               '1 on a mismatch or execution error, 2 on invalid arguments.')
    parser.add_argument('output', type=Path, help='New directory for event logs, scores and the diff')
    parser.add_argument('--jobs', type=int, default=2, help='Worker processes per study (default 2)')
    parser.add_argument('--reference', type=Path, default=REFERENCE,
                        help='Ledger bench.csv to compare after scoring (default: in this checkout)')
    profiles = parser.add_mutually_exclusive_group()
    profiles.add_argument('--x86-focal', action='store_true',
                          help='Compare against the measured x86-64 Ubuntu 20.04 differences')
    profiles.add_argument('--modern', action='store_true',
                        help='Check the observed Python 3.11 differences against modern.diff')
    args = parser.parse_args()
    if args.jobs < 1:
        parser.error('--jobs must be positive')
    lib = os.environ.get('PAIR_LIB')
    if not lib or not Path(lib).is_file():
        parser.error('Set PAIR_LIB to the native library built with build.sh')
    if not args.reference.is_file():
        parser.error('Published bench.csv unavailable. Provide the ledger file with --reference.')
    output = args.output.resolve()
    try:
        output.mkdir(parents=True, exist_ok=False)
    except FileExistsError:
        parser.error('Output already exists. Use a fresh directory to preserve previous runs.')
    generate(output, Path(lib).resolve(), args.jobs)
    summarize(output)
    return compare(output, args.reference, args.modern, args.x86_focal)


if __name__ == '__main__':
    sys.exit(main())
