# Level 2 receiver and optional controls

The Rust adapter compiles three modem files in a temporary directory and
adds an entry point in the same module as the aligned decoder. It omits
the unrelated scanner and command-line application. The study tests
isolated bursts with 22 payload bytes and one control byte.
Run `make -C tools/kiwi-pair smoke` from the project root first, then
set the following shell variables from that root.

    export T="$PWD/tools/kiwi-pair"
    export PAIR_LIB="$T/build/libpair.so"
    export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
    cd "$(mktemp -d)"

## Replay one burst

    python3 -B "$T/pair.py" "$PAIR_LIB" "$T/build/examples/flat.npz" --wav fitted.wav

The generated flat.npz is from the flat experiment. It contains two finite, equal-length 1-D complex arrays named a and b. Use 6000 complex samples/s centered at the 1500 Hz audio reference. A positive phase slope means increasing audio frequency. Supply one complete burst including its four leading tones. The burst is 29696 samples. Total guard can be 0 to 12000 samples. For each branch the start is searched throughout the available guard. Each frequency estimate searches about ±2 Hz. Do not supply arbitrary Kiwi WAVs or real mono audio as complex I/Q. Check continuity, calibrate time, translate frequency and resample first. The demo accepts only complete snippets and assumes negligible sample-rate skew and comparable noise power. No signal or alignment truth is read from the example file.

The output lists the fitted start in samples, rate in Hz, initial phase in radians, pilot amplitude, coherence diagnostic and each decoded body as hex with its control byte last. Null means a failed CRC or decode. Keep independent decodes. The unique list contains the union of decoded candidates. Any conflict requires review. The coherence number is descriptive and has no qualified rejection threshold. The optional WAV is the combined real 48 kHz waveform padded with silence. A separate continuous decoder has its own acquisition policy and may not find the same frames. Use a new filename.

## Reproduce the paired sweep and controls

    python3 -B "$T/bench.py" "$PAIR_LIB" flat --seed 6122701 --count 100 --grid $(seq -16.5 0.5 -10.5) --jobs 3
    python3 -B "$T/report.py" flat
    python3 -B "$T/voltage.py" "$PAIR_LIB" flat
    python3 -B "$T/fading.py" "$PAIR_LIB" fading --jobs 3 | tee fading.log

Use a fresh name for each bench directory. The separate fading stress test requires tools/hf-live/watterson.py in the checkout. Run the other controls with the bench arguments below, then use report.py on each directory.

    for spec in "duplicate 12 6122702 -14 -13 -12" "unequal 20 6122703 -15 -13 -12" "drift 20 6122704 -15 -13 -12" "negative 100 6122705 -13" "erased 100 6122706 -13"; do
        set -- $spec
        kind=$1
        count=$2
        seed=$3
        shift 3
        python3 -B "$T/bench.py" "$PAIR_LIB" "$kind" --kind "$kind" --count "$count" --seed "$seed" --grid "$@" --jobs 1 || break
        python3 -B "$T/report.py" "$kind"
    done
    python3 -B "$T/voltage.py" "$PAIR_LIB" duplicate --db -13

The control grids are diagnostics. Use the primary flat grid for the sensitivity claim. The script report.py writes derived rates.csv and summary.json, replacing those two derivatives when run again. Raw events.jsonl, setup.json and complete.json remain unchanged. Supply the identical source and runtime to reproduce input hashes. Float rounding and compiler versions can change marginal decisions.

## Optional cross-check in a complete repository checkout

Skip this section and the cli-check step below in the standalone ZIP.

    cargo build --manifest-path "$T/../../rust/Cargo.toml" --release --locked --bin linkwise
    python3 -B "$T/verify.py" "$PAIR_LIB" /absolute/path/to/linkwise flat cli-check --count 20

This confirms native PCM bytes on 20 sources and independently measures signal and noise RMS after conversion to real 48 kHz. It checks the input hashes, recreates the fitted waveform with noisy guards and runs unmodified decode-wav on raw A, raw B and the combination at −15, −13 and −12 dB. No expected bytes or known channel parameters enter its acquisition. The CLI uses wider mode search and separate acquisition thresholds. It is a supplementary comparison, not the source of the main sensitivity curve.

## Model and interpretation

The source waveform is resampled to complex baseband by retaining positive frequencies below 4500 Hz. The channel applies a fractional sample delay, constant phase and linear phase rate. Noise is independent, circular Gaussian and shaped by the 513-tap 300–3300 Hz reference FIR magnitude. SNR is calibrated over the 228 DATA symbols including reference tones through the same response, excluding lead and guard. The 100 payloads and channel/noise pairs repeat across the grid. Report.py resamples those paired units jointly across all levels and arms. Its T95 is the first level with at least 95% exact recovery and all higher levels passing. A response reaching the left boundary or never reaching the target is censored. Percentiles are conditional on a bracketed threshold.

The primary arms share the same per-site pilot acquisition and native aligned decoder. A and B are separate, M is an amplitude-weighted voltage sum under the equal-noise assumption, soft averages the two coded metric arrays, and oracle uses injected delay, phase and rate for comparison only. Scores require exact control and payload. The union of the two singles and the union with M are reported separately. voltage.py reapplies the frozen noisy-input fits to the independent signal and noise components for a post-hoc in-band ratio estimate. That power metric alone does not measure distortion or successful decoding.

The drift test uses a signed 0.12 Hz/s chirp per branch. The fading test uses independent path keys, two equal-average-power Rayleigh taps separated by 1 ms, Gaussian spread 0.5 Hz (two sigma) and the same pre-fade noise calibration. Its horizontal axis is nominal, not instantaneous SNR. The tracked arm estimates one complex coefficient per symbol by Gaussian smoothing the sparse pilot phasors over time (0.16 s standard deviation), then combines with conjugate weights normalized for unit noise gain. It can use later pilots, so it is an offline diagnostic. It does not resolve frequency-dependent fading within the signal. Neither test validates a live two-site receiver, absolute RF sensitivity, WWVB clock correction or a field false-accept rate.

## Additional diagnostics

    python3 -B "$T/replay.py" "$PAIR_LIB" "$T/build/examples/flat.npz" --save demonstration
    python3 -B "$T/fading.py" "$PAIR_LIB" hf --seed 6122708 --count 100 --grid -14 -13 -12 -11 -10 -9 -8 -7 -6 --jobs 3
    python3 -B "$T/followup.py" hf hf
    python3 -B "$T/followup.py" cli cli-check

The replay command adds the pilot-tracked arm and saves two original site WAVs, two fitted WAVs and the exact decoder outputs in a new directory. It expects lengths divisible by four when exporting the raw site WAVs. The HF follow-up is separate from the first 40-case fading screen. The two-path gain reflects fading diversity as well as coherent addition and uses a 1 dB grid. Read all recovery curves, including independent union and soft controls. The full CLI comparison is supplementary and bypasses the adapter for final acquisition and decoding.

## Conflict regression

The frozen fading sweep produced a CRC-valid wrong soft result at event 90 (zero-based), −10 dB, seed 6122708. This is a development blocker for autonomous acceptance. The post-study replay wrapper preserves every result, returns decision=quarantine and sets candidate=null on any disagreement. It never selects by majority. A lone output is only a candidate. This rule cannot detect a lone incorrect result. It does not change the scored methods or their historical counts. Treat a changed platform that no longer reproduces the failure as requiring investigation.

    PAIR_LIB="$PAIR_LIB" python3 -B "$T/test_conflict.py" conflict
    python3 -B "$T/replay.py" "$PAIR_LIB" conflict/inputs.npz
    PAIR_LIB="$PAIR_LIB" python3 -B -m unittest discover -s "$T" -v

The raw per-arm scores use each arm separately. For delivery under the added conflict rule, count every disagreement as withheld even if an arm recovered the expected bytes. This regression is not an independent validation of the rule.
