"""Check public UCSD visit totals and rebuild the grouped TikZ plots.

Use Python 3.8+ with the standard library. See docs/testing/julian-ucsd.md
for the CSV format, commands, output and limits. No audio or radio access.
"""
import argparse
import csv
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "docs" / "testing"
START = "% BEGIN GROUPED UCSD PLOTS\n"
END = "% END GROUPED UCSD PLOTS\n"


def rows(name):
    with (ROOT / "data" / name).open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def check_visits():
    visits = rows("ucsd-20261224-visits.csv")
    expected = {"1825": "exact", "1859": "partial", "1914": "partial",
                "1922": "miss", "1931": "miss", "1946": "exact"}
    if [row["utc"] for row in visits] != list(expected):
        raise ValueError("Unexpected visit sequence")
    for row in visits:
        samples = int(row["player_samples"])
        if not 0 < samples <= 258048 or row["live_exact"] not in ("True", "False"):
            raise ValueError("Invalid sample count or result")
        complete = samples == 258048
        if row["live_exact"] == "True":
            if not complete or row["clip_free"] != "True" or float(row["center_mhz"]) != 7.098:
                raise ValueError("Inconsistent reception record")
            result = "exact"
        else:
            result = "miss" if complete else "partial"
        if result != expected[row["utc"]]:
            raise ValueError("Visit result differs from the report")
        print(row["utc"], result)


def cell_color(value):
    if not math.isfinite(value):
        raise ValueError("Non-finite power")
    # One stop per dB, clipped to the displayed range.
    palette = ("ink", "umber", "hair", "wash", "field")
    value = min(4.0, max(0.0, value))
    lo = min(3, int(value))
    return f"{palette[lo]}!{round(100 * (lo + 1 - value))}!{palette[lo+1]}"


def diagram(name, group):
    """Emit rectangles in a grid with increasing frequency from bottom to top."""
    lines = [r"\newcommand{\%s}{" % name]
    for x, row in enumerate(group):
        for y in range(7):
            color = cell_color(float(row[f"band{y+1}_db"]))
            lines.append(r"\fill[%s] (%d,%d) rectangle ++(1,1);" % (color, x, y))
    return "\n".join(lines + ["}"]) + "\n"


def plots(brief):
    data = rows("ucsd-40m-groups.csv")
    if len(data) != 100:
        raise ValueError("Expected 100 groups")
    block = START
    for utc, label, total in [("18:25", "first", 96), ("19:46", "text", 80)]:
        group = [r for r in data if r["utc"] == utc]
        if [int(r["group"]) for r in group] != list(range(50)):
            raise ValueError("Missing or unordered time groups")
        if any(r["matches"] for r in group[:16] + group[34:]):
            raise ValueError("Unexpected background match count")
        matches = [int(r["matches"]) for r in group[16:34]]
        if sum(matches) != total or not all(0 <= n <= 7 for n in matches):
            raise ValueError("Invalid reference counts")
        block += diagram(label + "zoom", group[16:34])
        if not brief:
            block += diagram(label + "all", group)
            values = ",".join(f"{i}/{n}" for i, n in enumerate(matches))
            block += r"\newcommand{\%scounts}{%s}" % (label, values) + "\n"
        print(utc, total, "of 126 reference matches")
    return block + END


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--summary", action="store_true", help="use the one-page source")
    parser.add_argument("--output", type=Path, help="write regenerated source to a new file")
    args = parser.parse_args()
    check_visits()
    src = ROOT / ("julian-ucsd-summary.tex" if args.summary else "julian-ucsd.tex")
    before, section = src.read_text(encoding="utf-8").split(START)
    current, after = section.split(END)
    generated = plots(args.summary)
    if args.output:
        with args.output.open("x", encoding="utf-8") as out:
            out.write(before + generated + after)
    elif START + current + END != generated:
        raise SystemExit("Plot data differ from the embedded source")
    else:
        print(src.name, "plots verified")


if __name__ == "__main__":
    main()
