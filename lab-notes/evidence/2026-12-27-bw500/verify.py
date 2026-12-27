"""Recompute the published BW500 comparisons from counts and power summaries."""

import csv
import math
from collections import defaultdict
from pathlib import Path


HERE = Path(__file__).resolve().parent
PAIR = ("mrc", "PARC+KPH3")
TRIO = ("mrc", "PARC+KPH3+W6REK")
BEFORE = (-21, -7)
AFTER = (7, 14, 21, 28)
ALL = BEFORE + AFTER


def read(path):
    with path.open(encoding="utf-8", newline="") as stream:
        yield from csv.DictReader(stream)


def check(actual, expected):
    if actual != expected:
        raise ValueError(f"Expected {expected}, got {actual}")


def ucsd():
    path = HERE.parents[2] / "docs/testing/data/ucsd-20261224-visits.csv"
    rows = list(read(path))
    check(len(rows), 6)
    hits = [(r["utc"], r["center_mhz"], r["recorded_seconds"])
            for r in rows if r["live_exact"] == "True"]
    check(hits, [("1825", "7.098000", "88.533"), ("1946", "7.098000", "88.704")])
    print("24 December: two exact UCSD receptions in the six comparison visits")


def threshold(rows, key):
    # A successful point must also pass at every stronger input level.
    passing = None
    for row in sorted(rows, key=lambda r: float(r["input_db"]), reverse=True):
        if 100 * int(row[key]) < 95 * int(row["events"]):
            break
        passing = float(row["input_db"])
    if passing is None:
        raise ValueError(f"No 95% crossing for {key}")
    return passing


def bench():
    trials = defaultdict(list)
    for r in read(HERE / "bench.csv"):
        check(int(r["events"]), 100)
        trials[r["study"], r["method"]].append(r)
    expected = {("flat", "coherent"): 3.0, ("clocks", "chirp"): -1.5,
                ("clocks", "wwvb"): 2.5, ("followup", "chirp"): -1.5,
                ("followup", "joint"): 2.5, ("followup", "wwvb"): 2.5,
                ("followup", "perfect"): 2.5}
    check(set(trials), set(expected))
    for (study, method), rows in trials.items():
        check(len({float(r["input_db"]) for r in rows}), len(rows))
        check(len(rows), 13 if study == "flat" else 14)
        a, b, pair = (threshold(rows, k) for k in ("a_exact", "b_exact", "combined_exact"))
        gain = min(a, b) - pair
        check(gain, expected[study, method])
        wrong = sum(int(r["wrong"]) for r in rows)
        check(wrong, int(method == "perfect"))
        print(f"{study:8} {method:8} best {min(a,b):5.1f} pair {pair:5.1f} "
              f"gain {gain:+.1f} dB, {wrong} wrong")


def field():
    power = defaultdict(dict)
    fidelity = {}
    for r in read(HERE / "field.csv"):
        group = r["utc"], r["treatment"]
        output = r["method"], r["sites"]
        offset = int(r["offset_s"])
        samples = power[group, output]
        if offset in samples:
            raise ValueError(f"Duplicate control for {group}, {output}, {offset}")
        values = float(r["net_power"]), float(r["background_power"])
        if not all(math.isfinite(x) and x > 0 for x in values):
            raise ValueError("Invalid power")
        samples[offset] = values
        if r["utc"] == "22:35":
            sndr = -20 * math.log10(float(r["rms_error_pct"]) / 100)
            check(sndr, fidelity.setdefault(output, sndr))
    early = ("18:21", "raw")
    raw = ("22:35", "raw")
    clean = ("22:35", "blank")
    common = ("22:35", "common_support")
    for group, output in power:
        check(set(power[group, output]), set(ALL))
    check({group for group, _ in power}, {early, raw, clean, common})
    check([sum(g == k for g, _ in power) for k in (early, raw, clean, common)], [3, 11, 11, 11])

    def gain(group, output, offsets):
        def score(key):
            rows = power[group, key]
            signal, noise = zip(*(rows[t] for t in offsets))
            return 10 * math.log10(sum(signal) / sum(noise))

        best = max(score(k) for g, k in power if g == group and k[0] == "single")
        return score(output) - best

    for group, output, window, expected in [
        (early, PAIR, BEFORE, 0.343), (early, PAIR, AFTER, 0.325),
        (raw, TRIO, BEFORE, -4.46), (raw, TRIO, ALL, -0.20),
        (raw, TRIO, AFTER, 1.23), (clean, TRIO, BEFORE, 1.20),
        (clean, PAIR, ALL, 1.03), (clean, TRIO, ALL, 1.22), (common, TRIO, ALL, 1.22)
    ]:
        value = gain(group, output, window)
        check(round(value, 3 if group == early else 2), expected)
        print(f"{group[0]} {group[1]:14} {output[1]:17} {len(window)} windows  {value:+.4f} dB")
    difference = gain(clean, TRIO, ALL) - gain(clean, PAIR, ALL)
    check(round(difference, 2), 0.19)
    by_window = [gain(clean, TRIO, (t,)) for t in ALL]
    check((round(min(by_window), 2), round(max(by_window), 2)), (1.09, 1.34))
    best_single = max(v for (method, _), v in fidelity.items() if method == "single")
    delta = fidelity["reliability", TRIO[1]] - best_single
    check(round(delta, 2), 0.89)
    print(f"Third site {difference:+.2f} dB SNR, pilot stability {delta:+.2f} dB SNDR")


if __name__ == "__main__":
    ucsd()
    bench()
    field()
