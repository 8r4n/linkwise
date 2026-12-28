# Numerical reproducibility across processors and libraries

The original ARM64 run used Python 3.8.10, NumPy 1.17.4, SciPy 1.3.3
and reference BLAS 3.9.0 on Ubuntu 20.04. Rebuilding the historical kit
in that environment reproduced all nine event, rate and summary files
byte for byte. The published 97-row CSV has SHA-256
`f5ca7627dfc096f8c4f81b7cdd29eb16d483ac5f83569c152528a35f437a0abc`.
It remains the reference for the paper.

| Configuration | Matching rows out of 97 | Combined, wrong and threshold results |
|---|---:|---|
| Ubuntu 20.04 ARM64, original packages | 97 | All matched |
| Ubuntu 20.04 x86-64, same package versions | 94 | All matched |
| Python 3.11 wheel lock, either architecture | 93 | All matched |

Each comparison keeps the original CSV unchanged. `make bench` always
requires an exact archival match. The two additional comparisons require
the entire observed difference file to match, line by line. They also
check the combined and wrong counts at every level, and the best single
and combined threshold for each method. Run the matching profile for your
machine. Keep a new deviation for investigation.

## Historical packages

On a Linux computer with Docker Engine, rustup, the pinned compiler
and the usual Debian or Ubuntu CA bundle, run this from the package root.
Only the toolchain and the container build require network access.

```sh
export RUSTUP_TOOLCHAIN=1.100.1
rustup toolchain install "$RUSTUP_TOOLCHAIN" --profile minimal
JOBS=4 bash tools/kiwi-pair/archive.sh
```

[archive.sh](archive.sh) builds [the reference environment](Archive.Dockerfile)
for the native CPU, mounts the toolchain and sources read-only, disconnects
networking and uses a fresh output directory. Set `OUT` to a new absolute
directory to rerun. Inspect `build/archive/studies/comparison.diff` under
`tools/kiwi-pair`. On ARM64 this runs `make bench` and requires an empty diff.
On x86-64 this runs `make bench-x86-focal` and checks the [three observed
differences](x86-focal.diff) from the [first container builds](https://github.com/8r4n/linkwise/actions/runs/52201480305).
All three are in the follow-up at −14 and −13 dB. The flat study matched
the archive on that build. The ARM64 event diagnosis below does not
identify the differing event indices on x86-64.

The OS
and packages are historical. Use this only for trusted offline work.
The recipe depends on continued availability of the base image and Ubuntu
packages. The image and compiler are separate from the research ZIP.

## Cross-version check

With the [current wheel lock](requirements.lock), run
`make -C tools/kiwi-pair bench-modern JOBS=4` in a fresh tree. Both the
[x86-64 and ARM64 runs](https://github.com/8r4n/linkwise/actions/runs/52200691603)
originally failed the strict archival comparison in exactly the same
way. Both completed the simulations. The complete [observed diff](modern.diff)
records every differing row, including the shared single-site result
reported under two follow-up methods. This separate check requires an
exact match to that diff. It neither changes the archival test nor
allows a tolerance. Missing, additional or different changes fail it.
Inspect `build/studies/comparison.diff` even when it succeeds.

| Study, mode | SNR | Receiver and zero-based event | Exact per 100, archive → newer |
|---|---:|---|---:|
| Equal paths | −13 dB | A, 53 | 61 → 62 |
| Follow-up separate and joint HF | −13 dB | A, 51 | 66 → 67 in both rows |
| Follow-up known clocks | −14 dB | B, 60 | 6 → 5 |

These are three distinct single-site decisions in four rows. All combined
counts, wrong-output totals and threshold crossings agreed. The same
follow-up singles are scored once for the separate and joint comparisons.

To investigate, we replayed the three settings above for all 100 events
on one ARM64 system using both runtimes and the same native library.
All 300 affected-branch I/Q input hashes agreed. The estimated starts for
the three differing decisions shifted by about 0.0000102, −0.0000015
and 0.0000084 samples respectively. With the archival fits held fixed,
the flat and known-clock decisions reverted to their original outcomes.
For follow-up event 51 the rotated complex samples agreed exactly under
the fixed fit. Changing the SciPy FFT implementation changed the native
decoder decision even then. The largest change in a real audio sample was
about 6 × 10⁻⁸. This is evidence of numerical sensitivity near decoding
boundaries. It gives no basis for replacing the original observations.
