# Reproduce coherent BW500 reception

Can two separately clocked receivers recover a weaker message? On the
digital bench the joint HF receiver reduced the input required for 95%
exact frames by 2.5 dB. The two California field frames already decoded
at each contributing site. Their SNR gains do not establish delivery of
weaker frames. Field WWVB assistance remains unmeasured.

Start with the [claim index](EVIDENCE.md), [data decisions](DATA.md) and
[proposal for an independent trial](REPLICATION.md). The [versioned
download](https://github.com/8r4n/linkwise/releases/tag/research-bw500-1.0)
includes an illustrated report in `report/index.html`. Open the extracted file
in a browser. The receiver is offline and has no hardware interface.

## Quick check with Python alone

Run from the repository or extracted package root. These checks read
published aggregates. They cannot recover timing, waveforms or frame decisions.

```sh
make -C tools/kiwi-pair verify
make -C tools/kiwi-pair report
```

Open `tools/kiwi-pair/build/report/index.html`. Its companion
`figure-data.json` contains plot data, pooled calculations and input hashes.
Compare both files with the bundled report after extracting the release.
The report uses a local terrain image. No live map service is needed.

## Build the receiver

Use Linux x86-64 or ARM64, Bash, GNU Make, a C linker, rustup and CPython
3.11 with venv and pip. Install the tools in a trusted environment. Fetch
the compiler and the two wheels for your architecture before
disconnecting the network. Use an unmodified source tree with LF endings.

```sh
python3.11 -m venv .venv
. .venv/bin/activate
python -m pip install --only-binary=:all: --require-hashes -r tools/kiwi-pair/requirements.lock
export RUSTUP_TOOLCHAIN=1.100.1
rustup toolchain install "$RUSTUP_TOOLCHAIN" --profile minimal
rustc --version
python -c 'import numpy, scipy; print(numpy.__version__, scipy.__version__)'
```

The compiler builds a shared library from the included modem modules.
The adapter needs no third-party Rust crates or Cargo downloads.
The lock targets NumPy 1.26.4 and SciPy 1.12.0. The archival run used
Linux ARM64, rustc 1.100.1, Python 3.8.10, NumPy 1.17.4 and SciPy 1.3.3.
Preserve discrepancies across arithmetic libraries and platforms. Use
the archival versions only in a suitably isolated environment.

## Run the checks

```sh
make -C tools/kiwi-pair smoke
make -C tools/kiwi-pair bench-modern JOBS=2
JOBS=2 bash tools/kiwi-pair/archive.sh
```

- **smoke** builds the adapter, runs the nine prototype tests, the extended
  22-test suite (which includes those nine) and nine field and packet tests.
  It checks the public tables and creates synthetic examples. Expect a
  successful combined decode when both singles fail, quarantine on conflicting
  candidates, and the same HF decision when the timing arrays are absent.
  The three-site demo should show about +2.63 dB after blanking. A lone
  CRC-valid wrong result can still pass the experimental candidate policy.
- **archive.sh** needs Docker and a network connection to build the original
  numerical environment. It runs the three studies offline, each with
  100 paired events. Allow tens of minutes on a small system. The ARM64
  reference requires all 97 rows to match, including one wrong output.
  With the historical packages on x86-64 the separate check requires
  exactly the three documented single-site differences. See
  `build/archive/studies/comparison.diff`. See [sweeps](SWEEPS.md), [signal model](METHODS.md)
  and [independent clocks](CLOCKS.md) for seeds, controls and optional analyses.
- **bench-modern** checks the separate Python 3.11 results. Three individual
  decode decisions differed across four rows. All combined counts, errors and
  thresholds matched. See [numerical reproducibility](PORTABILITY.md) before
  interpreting a mismatch. Running **bench** directly in that newer environment
  will report these differences and exit with a failure.
- **field** accepts only a local manifest. Try the generated example below.
  The result should match the saved demo. See the [I/Q specification](field/README.md)
  for converting authorized native recordings and supplying the reference.
- **package** stages the reviewed [file list](FILES), builds an offline report,
  and writes a deterministic ZIP and SHA-256 digest in `build/release`.
  It excludes all locally generated observations, logs and compiled code.

```sh
cd tools/kiwi-pair
make field MANIFEST="$PWD/build/demo/manifest.json"
cmp build/demo/results.json build/field.json
make package
```

Targets use separate subdirectories under `tools/kiwi-pair/build`.
For repeats set `OUT="$(mktemp -d)"` on the make command and adjust paths.
Use paths without spaces. Keep original inputs and results immutable.
The Python examples use one numerical thread per worker. Only run the
library and tools from a trusted build. A digest checks consistency with a
known copy and cannot establish who collected a recording.
