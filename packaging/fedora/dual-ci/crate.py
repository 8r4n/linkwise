"""Check each independent build against its reviewed test and subpackage set."""
import csv
from pathlib import Path
import re
import subprocess
import sys

name = sys.argv[1]
qa = Path(__file__).parent / "qa"
with (qa / "audit.tsv").open() as stream:
    entry, = [row for row in csv.DictReader(stream, delimiter="\t") if row["crate"] == name]
text = Path("rpms/build.log").read_text(errors="replace")
rows = re.findall(r"^test result: ok\. (\d+) passed; (\d+) failed; (\d+) ignored; "
                  r"\d+ measured; (\d+) filtered out;", text, re.M)
counts = [sum(map(int, col)) for col in zip(*rows)]
expected = [int(entry[k]) for k in ("passed", "failed", "ignored", "filtered")]
if counts != expected or "test result: FAILED" in text:
    sys.exit(f"{name}: {counts} vs expected {expected}")
files = sorted(Path("rpms").glob("*.noarch.rpm"))
source, = Path("rpms").glob("*.src.rpm")
wanted = "rust-{}-{}-{}.fc46.src.rpm".format(name, entry["version"], entry["release"])
if (source.name != wanted or len(files) != int(entry["RPMs"])
        or len(list(Path("rpms").glob("*.rpm"))) != 1 + len(files)):
    sys.exit(f"Unexpected binary or source set for {name}")
approved = set((qa / "expected.txt").read_text().splitlines())
for rpm in files:
    owner = subprocess.check_output(["rpm", "-qp", "--qf", "%{SOURCERPM}", rpm], text=True)
    if rpm.name not in approved or owner != wanted:
        sys.exit(f"Unexpected subpackage {rpm} from {owner}")
print(f"{name} | {len(files)} binary RPMs | {counts[0]} passed, {counts[1]} failed, "
      f"{counts[2]} ignored, {counts[3]} filtered")
