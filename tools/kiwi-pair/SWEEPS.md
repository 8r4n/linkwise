# Replay all three simulated BW500 studies

For the archival test use [the pinned environment](PORTABILITY.md).
The direct commands below assume those numerical libraries. With the
Python 3.11 wheels add `--modern` to check the published cross-version
differences. On x86-64 with the historical Ubuntu packages use
`--x86-focal` for the measured three-row comparison. Each mode keeps the
full diff from the archive.

Run from the repository root on Linux. Install the documented Rust
toolchain, linker, Bash, Python, NumPy and SciPy dependencies first.
The studies use the local Level 2 waveform generator and decoder.
They need no receiver, audio device, station login or network.

    work=$(mktemp -d)
    export PAIR_LIB="$work/libpair.so"
    bash tools/kiwi-pair/build.sh "$PAIR_LIB"
    python3 -B tools/kiwi-pair/run_sweeps.py "$work/studies" --jobs 2

Use a new output directory for each run. Keep the entire output, including
any failed attempt. The driver runs one study at a time, fixes the numeric
libraries to one thread per worker, and records event hashes and scores.
Allow tens of minutes for the complete sweeps on a small ARM host.

| Directory | Seed | Events | Input grid in dB per site |
| --- | ---: | ---: | --- |
| flat | 6122701 | 100 | −16.5 through −10.5 in 0.5 dB steps |
| main-study | 6122720 | 100 | −16.5 through −11 in 0.5 dB steps, then −10 and −8 |
| joint | 6122722 | 100 | Same 14 levels as main-study, fresh events |

The reference band is 300–3,300 Hz. Each grid reuses the same paired
draws across levels. The full rates tables include additional controls.
The driver projects the published subset of each table into
`$work/studies/bench.csv` and compares all 97 rows, including the
incorrect decode in the perfect-clock control. This is a simulation
with a synthetic timing signal. A wrong CRC-valid candidate is a
recorded experimental failure.

By default the expected file is
`lab-notes/evidence/2026-12-27-bw500/bench.csv`. Use
`--reference /path/to/bench.csv` for a separately checked copy.
The driver checks the file exists before starting, then reads the
counts only after generating and scoring the event logs.

Without profile flags exit status 0 requires matching published counts and an empty
`comparison.diff`. Status 1 means a discrepancy or execution failure.
Status 2 means invalid arguments. Check the diff and each study's
`setup.json`, `events.jsonl`, `complete.json`, `rates.csv` and
`summary.json` before interpreting a mismatch. A new compiler, processor
or numerical library may shift borderline decisions. Preserve discrepancies
and keep the reference unchanged. Inspect generated metadata for
local paths before sharing any logs.
