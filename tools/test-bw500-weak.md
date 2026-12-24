# Compare Level 1 weak-signal receivers

The [offline comparison](test-bw500-weak.py) sends identical synthetic
PCM to two Linkwise builds. It runs only `encode-frame` and `receive-pcm`.
It uses no radio, audio device, station profile, private WAV or live service.

## Prerequisites and usage

Use Linux or macOS with Python 3.9+, NumPy and SciPy. Build the baseline
and candidate with the same Rust toolchain, target and release settings.
The constant-offset baseline for [issue 208](https://github.com/8r4n/linkwise/issues/208)
is commit `1e3bd26d9f1d2578762a0e344a12e9b5c329fafa`. Both builds
must support BW500 Level 1 and its nine-byte payload. From each checkout
run `cargo build --locked --release --manifest-path rust/Cargo.toml --bin linkwise`.
Keep the binaries in separate locations.

Run from the candidate repository root, substituting the two paths.

```sh
python3 tools/test-bw500-weak.py /path/to/baseline/linkwise /path/to/new/linkwise > weak.csv
```

The default is 12 examples per condition, using seeds 208000 through
208059. Use `--seed` and `--count` for an independent set. A quick
smoke check can use `--seed 1200 --count 1`. The default set was held
out during receiver development. Keep a new seed range in reserve if
you tune the algorithm using these results.

## Conditions and output

Each trial generates a payload and control byte and renders the baseline
waveform. The script adds a random leading gap, an initial offset of
either sign between 5 and 15 Hz, random phase, and 300–2600 Hz Gaussian
noise. The clean sinusoid peaks at 0.5 before channel effects. Noise
RMS varies from 1.30 to 1.68 before common scaling to 16-bit PCM.

- Fading applies a Gaussian amplitude dip up to 83% deep.
- Drift changes offset linearly by ±0.10 to ±0.32 Hz per second.
- Interference adds a continuous tone between 1280 and 1720 Hz.
- Combined applies all three impairments.
- Control retains noise and an interfering tone with no frame.

The receiver gets only the PCM stream. The script compares the returned
level, control byte and whole payload after decoding. CSV rows alternate
execution order across trials. For each signal condition, divide the sum
of `exact` by the number of trials for that build. A control should have
zero exact matches and zero unexpected frames. The `unexpected` count
also includes duplicates or wrong decodes in signal trials. Sum `cpu_s`
and divide by total `audio_s` for CPU seconds per second of input. This
includes receiver process startup, excludes rendering and uses the
operating system's child CPU accounting. Exit status reflects script
execution. A missed frame is recorded in the CSV.

These synthetic conditions are repeatable stress tests. They cannot
establish a field success rate, RF power, propagation mechanism or a
false-alarm rate on arbitrary audio. Use the same dependency versions
and machine for comparisons. Latency of a single receiver callback
requires separate measurement.
