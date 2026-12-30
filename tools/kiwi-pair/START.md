# Linkwise BW500 reproducibility package

**Start here.** This release contains the source, bundled public measurements and an offline technical report on coherent reception using KiwiSDRs. It runs without a radio. All included signal examples are generated locally from simulations. This package contains no captured I/Q, audio or transmitter interface.

- [Read the illustrated study](report/index.html) in a browser after extracting the ZIP.
- [Build and reproduce](tools/kiwi-pair/README.md) the digital bench and test the receiver.
- [Review the evidence index](tools/kiwi-pair/EVIDENCE.md) to see which claims the public data support.
- [Plan an independent comparison](tools/kiwi-pair/REPLICATION.md) with fresh observations.

On Linux, after installing the dependencies listed in the build guide, run these commands from the extracted directory.

    sha256sum --check --quiet SHA256SUMS
    make -C tools/kiwi-pair smoke
    make -C tools/kiwi-pair report
    make -C tools/kiwi-pair bench-modern JOBS=2
    JOBS=2 bash tools/kiwi-pair/archive.sh

The last command uses Docker to build the archival environment, then runs offline. The historical ARM64 environment matched all 97 rows. Three rows differed on historical x86-64 and four with the Python 3.11 wheels. All changes were in individual receiver counts. Combined counts and thresholds agreed. See [the exact comparisons](tools/kiwi-pair/PORTABILITY.md).

The short test and full sweep write to different directories under tools/kiwi-pair/build. For a repeated run, use a fresh directory with OUT=/absolute/path. The report recomputes public summary arithmetic. Only the simulation sweeps regenerate the digital signals and their decode counts. The field input guide describes how to score separately authorized observations.

The code license, source acknowledgements and data limitations are given in [LICENSE](LICENSE) and [DATA.md](tools/kiwi-pair/DATA.md).
