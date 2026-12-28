# Offline replay from unaligned BW500 Level 1 samples

This tool starts with nine disjoint windows of complex I/Q from **two or
three independent receivers**. It searches for pilots, checks neighboring
frequency ambiguities across sites and scores the resulting waveforms.
The input contains no saved alignment fits, weights or expected gains.
The tool has no capture, network, radio or transmission interface.

## Quick start

Run from the root of the trusted source tree with Bash, a Rust compiler
supporting edition 2024 and a linker. Use the [bench environment](../README.md)
with NumPy and SciPy. The [dependency lock](../requirements.lock) targets
CPython 3.11 on Linux arm64 and x86-64. Choose a fresh work directory
for every run.

```sh
export OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 OMP_NUM_THREADS=1
work=$(mktemp -d)
export PAIR_LIB="$work/libpair.so"
F=tools/kiwi-pair/field
bash tools/kiwi-pair/build.sh "$PAIR_LIB"
python3 -I -B "$F/test_prepare_native.py" -v
python3 -I -B "$F/test_replay_field.py" -v
python3 -I -B "$F/replay_field.py" --demo "$work/demo"
python3 -I -B "$F/replay_field.py" "$work/demo/manifest.json" --output "$work/repeated.json"
cmp "$work/demo/results.json" "$work/repeated.json"
```

The synthetic example uses native Level 1 modulation, known offsets in
delay, frequency and drift, independent Gaussian noise and a pulse in
receiver B's first evaluation window. The blanked three-way maximum-ratio
sum should recover the frame with about +2.63 dB pooled SNR gain. This
is a deterministic software control. **It contains no field samples.**

## Supplying an authorized observation

Keep originals, timing, references and prepared windows private unless
cleared for release. Verify original checksums and receiver order before
conversion. Never execute binaries or Python modules supplied with a
dataset. Use your own trusted adapter in `PAIR_LIB`.

### From native Kiwi recordings

Use the quick-start environment and replace the example input directory
below. Supply two receiver folders in order, adding a third argument
`"$src/C"` for a triple. Each folder needs both of these files.

* `iq.wav` contains native stereo PCM16 I/Q at 11–22 kHz, with a
  10-byte `kiwi` timestamp chunk before each block of 512 complex
  samples. The file limit is 32 MiB.
* `packets.jsonl` has one JSON object per block in order, with integer
  fields `seq`, `flags`, `length` (512) and a `gps` object containing
  `last_gps_solution`, `gpssec` and `gpsnsec`. The limit is 8 MiB.

Place the isolated `reference.wav` described below and a `timing.json`
file beside the receiver folders. Set the numeric JSON field
`expected_center_gps_sow` to the independently estimated frame midpoint
in GPS seconds of week, retaining fractional precision. Confirm all
recordings share the same GPS week and cover at least 32 seconds on
each side. The converter checks continuity within each requested window
and fails on missing or ambiguous coverage.

```sh
src=/path/to/approved-observation
python3 -I -B "$F/prepare_native.py" --timing "$src/timing.json" \
    --reference "$src/reference.wav" --output "$work/clips" "$src/A" "$src/B"
python3 -I -B "$F/replay_field.py" "$work/clips/manifest.json" --output "$work/native.json"
```

The converter creates a new private folder with the three files below.
It labels them as observed. Use it only for field observations.

### From prepared windows

For a separate export, use the demo manifest as a schema example.
Place these three files in a fresh local folder.

* `windows.npy` is a NumPy v1 C-order little-endian complex64 array of
  shape `(9, receivers, 38400)`, in full-scale units. Its last axis is
  6.4 s at 6,000 complex samples/s. A positive rotating sinusoid is above
  the received center. Preserve guard-band energy through ±2,200 Hz.
  No demodulation, pulse blanking, pilot normalization or alignment should
  precede the replay. Preserve the same receiver order in every window.
* `reference.wav` is the isolated transmitted Level 1 modem waveform
  at a 1,500 Hz audio center with no padding. Supply exactly 258,048
  mono PCM16 samples at 48 kHz with a canonical 44-byte RIFF header.
  The file is hashed when opening the dataset. Its contents are decoded
  and checked against a regenerated frame only **after** receiver fitting,
  combination and all receiver decoding decisions. No decoded bytes are
  included in the output. Treat this input as sensitive.
* `manifest.json` declares the format, provenance category, rate,
  receiver count, offsets and SHA-256 digests. An approved data curator
  can create it using the following example from the repository root.
  Replace the directory and receiver count as appropriate.

```sh
python3 -I -B - /path/to/approved-clips 3 <<'PY'
from pathlib import Path
import sys
sys.path[:0] = ["tools/kiwi-pair/field", "tools/kiwi-pair"]
from inputs import write_manifest
print(write_manifest(Path(sys.argv[1]), int(sys.argv[2]), "observed"))
PY
python3 -I -B "$F/replay_field.py" /path/to/approved-clips/manifest.json --output "$work/field.json"
```

Compute the two hashes from the original approved export and distribute
the manifest with a trusted checksum. Recreating the manifest after
transferring unverified data would hide changes. The tool rejects invalid
headers, symlinks to input files, missing inputs, reused windows, nonfinite
values and digest mismatches. The manifest cannot establish the authenticity
or independence of its sources.

### Window preparation

Index | Offset from expected frame midpoint | Role
---|---|---
0 | 0 s | One 5.376 s event with 512 ms of margin on each side
1, 2 | −28, −14 s | Per-site noise calibration
3, 4 | −21, −7 s | Pre-event evaluation
5–8 | +7, +14, +21, +28 s | Post-event check

Use a common time grid before pilot fitting. Check receiver identity,
tuning, uninterrupted GPS support, sequence continuity, gain changes
and clipping in the original observations before exporting. Reject gaps
instead of interpolating across them. For the original Kiwi captures,
512-sample packet epochs defined the time grid. Fractional sample indices
came from linear interpolation of these epochs within each clean segment.
A normalized, 80-tap Kaiser-windowed sinc (beta 8, bandwidth multiplier
0.83 × 6000 / measured input sample rate) resampled each site's complex
stream. Sample 19,200 in each clip is the specified center. The export
retains propagation and hardware offsets. Replay from prepared windows
cannot validate packet extraction. Neither route establishes the actual
RF emission time or power.

## Reading the results

Receiver labels A, B and C follow input order. `acquisition` records
pilot fits, background variation, guard-band exclusions and each pair's
ambiguity check. A nonzero selected ambiguity lobe stops this specific
replay for review. The pair and triple in the study kept their original
pilot solutions. These are limited searches near the pilot fit.

* Two sites use raw processing. Examine `scores.raw.rows["mrc/A+B"]`
  and its `gain_db.pre`. The post-event controls are a separate check.
* Three sites give 26 outputs per treatment. These include individual,
  equal, maximum-ratio, diagonally loaded minimum-variance, pilot-stability
  and pilot-tracked alternatives. The 12 dB detector uses 5 ms blocks in
  the 700–2,200 Hz guard bands and 10 ms of padding on each side.
  `blank` applies local masks. `common_support` additionally excludes
  the union of affected times with 10 ms extra padding at every site.
  For this protocol, calibration and event interiors must remain intact.
* Each row reports `decode` as `exact`, `wrong` or `no_frame` against
  the decoded reference. A reported gain is a diagnostic measurement.
  Do not infer a valid candidate from a positive score or a failed decode.
  Background variation exceeding 3 dB remains visible in the raw results.
  A subsequent exploratory treatment cannot qualify a failed survey.

For every output, project the filtered signal on the retained data symbols
of the reference. Discard all pilots and 16 samples at each symbol edge.
With 22,400 retained samples before exclusions, the coherent power is
`abs(vdot(reference, signal))**2 / (count * vdot(reference, reference).real)`.
The filter keeps [−250, +250) Hz. Each background uses the same fitted
corrections and weights. Subtract the average background projection from
the event projection and divide by mean total background power before
converting to dB. The result file includes both power arrays in window
order, all nine evaluation sets and the best individual baseline. SNDR
uses the event projection divided by the event residual power. Its gain
uses the best fixed individual SNDR baseline, which can differ from the
SNR leader. Pilot-tracked single outputs are diagnostics outside those
baseline sets.

The field inputs are restricted and absent from the public distribution.
An approved reviewer with the original receiver order can compare the
following values to the [published tables](../../../lab-notes/2026-12-27-bw500.md).
Use Palomar, KPH and then W6REK where applicable. Compare unrounded
scores to the supplied evidence within 0.01 dB in the reference environment.

Observation | JSON treatment and row | Measurement
---|---|---
Pair | `raw`, `mrc/A+B` | +0.343 dB pre, +0.325 dB post
Triple | `raw`, `mrc/A+B+C` | −0.20 dB pooled, +1.23 dB post
Triple | `blank`, `mrc/A+B+C` | +1.22 dB pooled
Triple | `common_support`, `mrc/A+B+C` | +1.22 dB pooled
Triple | `blank`, `reliability/A+B+C` | +0.89 dB in `fidelity_gain_db`

The windows reuse each event. They cannot establish a decoding threshold,
repeatability or WWVB benefit. The separate unsuccessful eastern survey
has no field gain estimate. This HF replay covers the two successful
California experiments only.
