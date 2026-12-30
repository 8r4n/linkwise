"""Check recorded byte counts, fallback and per-line dual DEFLATE without native libraries."""
import csv
import pathlib
import sys

if not __debug__:
    raise SystemExit("Run with assertions enabled")
folder = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else ".")
lines = (folder / "results.txt").read_text().splitlines()
with (folder / "lengths.csv").open() as stream:
    header, *rows = csv.reader(stream)
assert len(rows) == 38
assert header[3:] == lines[1].split()[3:]
names = ["demo", "short", "prose", "repeated", "ML-DSA-65", "Base64-signature"]
totals = []
for group, count in zip(names, [2, 12, 4, 4, 8, 8]):
    group_rows = [r for r in rows if r[0] == group]
    assert [int(r[1]) for r in group_rows] == list(range(1, count + 1))
    plain = group in names[:4]
    selected = [0] * 9
    hits = [0] * 7
    for row in group_rows:
        original, *sizes = map(int, row[2:])
        assert len(sizes) == 7 and min(sizes) > 0
        if plain:
            assert 0 < original <= 1024
        else:
            assert original == (3309 if group == names[4] else 4412)
        options = [original, *sizes, min(sizes[:2])]
        for i, size in enumerate(options):
            use = size < original and (not plain or original > 4)
            if use and 0 < i < 8:
                hits[i-1] += 1
            n = size if use else original
            if plain:
                n += 21
                n += 1 + len(str(n))
            selected[i] += n
    expected = [group, count, *selected[:-1], "compressed", "records", *hits]
    assert " ".join(map(str, expected)) in lines
    if plain:
        totals.append(selected)
        print(group, "smaller of raw, DEFLATE 1 or 6", selected[-1])
sums = [sum(col) for col in zip(*totals)]
assert "total 22 " + " ".join(map(str, sums[:-1])) in lines
print("total dual DEFLATE", sums[-1], "bytes")
print("PASS all archived counts and checks")
