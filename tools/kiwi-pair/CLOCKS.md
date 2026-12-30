# Phase 2 | BW500 with independent receiver clocks

This offline experiment extends the two-site level-2 bench. It operates on simulated, single-burst pairs. It has no radio, network, PTT or delivery interface. A CRC is insufficient to establish identity. Keep the individual results and quarantine conflicts. The CLI examples here run from a fresh results directory on Linux.

## Running optional controls

Use [the build and example instructions](README.md) first. Set the
shell variables and enter a fresh directory as in [METHODS.md](METHODS.md).
The generated example contains the HF and synthetic LF records from the
first follow-up event at −15 dB. It can also exercise the earlier receiver.

    python3 -B "$T/clockreplay.py" "$PAIR_LIB" "$T/build/examples/joint.npz" --save new-demo

For a fresh sweep, keep the above absolute paths and move to an empty directory. Use unused destination names. The first command runs 100 clock pairs at 14 SNRs and includes seven extra controls at −15 dB. The score script verifies the event digest and replaces only derived summaries and rates. Its 95 percent bootstrap ranges are conditional on estimable crossings, so inspect the censored counts.

    python3 -B "$T/clockbench.py" "$PAIR_LIB" sweep --jobs 3
    python3 -B "$T/clockstats.py" sweep
    python3 -B "$T/clockstable.py" "$PAIR_LIB" stable-check --jobs 1

An optional cross-check requires a full Linkwise checkout and its release CLI built from base 00a7c4b81ed5d116e2b7b316159c80d5b8d047d1. It checks the first 20 native waveform hashes, then feeds four WAV files per event to decode-wav via stdin. No expected bytes are passed into acquisition. The CLI evaluates combined waveforms after pilot alignment and searches the full recording again.

    python3 -B "$T/clockcheck.py" "$PAIR_LIB" /absolute/path/to/linkwise sweep cli-repeat --count 20

## Signal and reference

The HF record is 32,768 complex samples at 6 ksample/s centered at 1,500 Hz audio. The clock error multiplies an assumed 7.1 MHz RF tuning frequency. Both streams include the entire 4.949 s burst in a 5.46 s clip. The model presumes a nominal time and frequency conversion to this grid with no missing samples. The LF record is 6,400 complex samples at 200 sample/s centered on 60 kHz. Both midpoints refer to the same local instant. A site's two streams share its oscillator. The record contains 16 s on each side of that instant. This is an offline smoother with future information. It cannot run directly on a KiwiSDR WAV file.

Each site's model time relative to the clip center is u plus epoch minus 1e-6 times (ppm times u plus half the drift times u squared). RF phase accumulates at 2π times the center frequency times the variable time error. An arbitrary constant phase is already present at each site. The epoch moves the full snippet by whole samples. The small changing delay uses a third-order spectral Taylor interpolator with an enforced displacement budget of 0.025 sample. Both signal and noise pass through this map. Digital input SNR is set before distortion in the same 300 to 3300 Hz reference as the original bench. Each site has a separate random HF path phase and static frequency offset, plus the retained timing jitter and differential path delay.

The synthetic LF waveform has the 17 dB AM reduction, 0.2, 0.5 or 0.8 s pulses and antipodal PM symbols changing 0.1 s after a second edge. The bits are surrogate symbols. No UTC frame is generated or decoded. The same symbols go to both sites with independent noise and path errors. A 32-second fold estimates the second edge at 5 ms resolution, assuming coarse acquisition to within ±50 ms. The full-power window from 0.83 to 0.98 s supplies a phasor per second. Squaring removes antipodal phase, then unwrapping, halving and fitting a quadratic yields the fractional rate and its derivative. The constant phase is discarded. A large intersecond change, weak LF, RF retuning, fading or discontinuities may invalidate the result. There is no qualified lock detector. Never extrapolate this polynomial to long captures.

The clock estimator only reads LF samples. In the sweep the same linear clock corrections operate separately on component arrays to avoid duplicate computation. Only the mixed noisy waveform enters the BW500 detector. clockreplay.py demonstrates the equivalent operation on observations alone, including finite precision. The ideal arm reads the injected clock parameters only. It still estimates HF phase, timing and offset from noisy data. The signal and noise decomposition used after the fact for the gain measurement never enters the alignment fit.

## Reading results

In rates.csv, a and b are exact individual bodies, union counts either success, m counts the coherent combination, rescues and losses compare m with union. Each body includes all 22 random bytes and control 0x80. The wrong column counts unexpected decoded bodies. The quarantine column counts conflicting observations among these three decoders in a given arm. No soft combining is used. The experiment scores each method separately. A single unopposed bad result can still evade conflict detection.

* wide searches ±10 Hz at constant frequency. chirp also estimates a linear change in Hz/s from the 28 known tones. Both use a coarse search and two local refinements.
* wwvb uses the LF estimate followed by the phase 1 pilot search of ±2 Hz. perfect removes the true clock error before that same search.
* legacy uses the phase 1 pilot search without correction. epoch shifts by the estimated whole samples then runs wide. path increases LF path variation from 0.05 to 2 microseconds amplitude with the same 24 s period.
* clean removes the entire clock impairment. envelope keeps sample-rate and epoch errors but removes the RF phase term. wwvb_wide and wwvb_chirp run matched broad searches after LF correction.
* stable-check uses new events, 3% of the main oscillator offset and drift, the same epoch range and the ±2 Hz BW500 search with and without LF correction.

The LF path, clock parameters, C/N0 and signal levels are experimental assumptions. They are not measured statistics from operating receivers. NIST describes the broadcast at https://www.nist.gov/pml/time-and-frequency-division/time-distribution/radio-station-wwvb . Actual firmware can update the NCO during a recording as shown in https://github.com/jks-prv/KiwiSDR/blob/master/rx/rx_sound.cpp#L309-L319 . That behavior would require segmenting or modeling the clock corrections. This study does not measure an existing GPS-disciplined receiver or prove field gain.

## Follow-up with a cross-ambiguity check between receivers

In the original run, the two independently fitted pilot frequencies sometimes landed on different lobes of the ambiguity function. After examining the first run, we added a second stage in jointcaf.py. It keeps each independent pilot estimate and refits its neighbors displaced by the reciprocal of the mean reference spacing (about 4.96 Hz). It aligns the two signals with each candidate pair and maximizes real normalized cross power over ±310 Hz, using the entire received burst. Both lobes cannot move in the same direction together. The correction uses no transmitted values, decoding trials or CRC feedback. Independent receiver scores always come from the original single-site fits. The joint search changes the combined decode only.

The follow-up uses 100 different events (seed 6122722) with its own design and source lock. The same clock model, HF noise and 14 levels apply. Run the commands below with a new destination name. The summary script accepts either study. The original study retains its scores and the held-out follow-up is analyzed separately.

    python3 -B "$T/jointbench.py" "$PAIR_LIB" repeat-joint --jobs 3
    python3 -B "$T/clockstats.py" repeat-joint
    python3 -B "$T/clockcheck.py" "$PAIR_LIB" /absolute/path/to/linkwise repeat-joint cli-joint --joint
    python3 -B "$T/clockaudit.py" "$PAIR_LIB" sweep audit-repeat

The third command requires the ordinary native CLI. The fourth command is for the original sweep with the original default settings. It verifies a disagreement at index 64 and exports residual frequency diagnostics for the initial drift fit. The regression test checks the wide single-site error and quarantine against reproduced data.

Replay the first follow-up event using the HF pair alone or both bands. These commands do not load truth from results files.

    python3 -B "$T/jointreplay.py" "$PAIR_LIB" "$T/build/examples/joint.npz" --hf-only
    python3 -B "$T/jointreplay.py" "$PAIR_LIB" "$T/build/examples/joint.npz" --save joint-wavs

In the HF-only run neither LF array is read. With both bands the report includes the original pilot fits, the joint result, the LF-corrected result and conflicts. The system never uses failed decodes to choose an alignment. No LF quality threshold, autonomous delivery or live receiver is qualified. The held-out run tests two specific receivers in these simulations. Its conclusions need remeasurement with actual sampling and propagation.

## Exploratory threshold refinement and isolated error

After the original half-decibel grid tied, the same follow-up event IDs and noise draws were reused at four intermediate levels. The refinement command requires the joint follow-up directory and a new output name. It merges the four observations with the original grid for each combined receiver and scores the same paired bootstrap. The extra points only refine the combined curves. They do not refine the single-receiver crossings. This is a descriptive analysis of the same 100 events.

    python3 -B "$T/clockfine.py" "$PAIR_LIB" repeat-joint fine-repeat --jobs 3

The follow-up perfect-clock control produced one CRC-valid wrong combined body at event 96 and −16.5 dB. Neither individual receiver decoded. The conflict rule produced a candidate. The ordinary CLI found no frame on a separate replay of this combination. The test named test_isolated_crc_candidate reproduces the prototype failure. A candidate is not a validated message. No delivery logic is enabled.

## Matching the local spacing of single and paired thresholds

For a descriptive better-site comparison at the same local SNR resolution, add eight intermediate levels between −13 and −12 dB. This final script reuses the same observations, retains the 14 initial levels and the 4 intermediate pair levels, and scores both receivers and both combinations at all 26 levels. The grid has 0.1 dB spacing near both crossings. The original coarse-grid result remains the planned analysis.

    python3 -B "$T/clockmatch.py" "$PAIR_LIB" repeat-joint fine-repeat match-repeat --jobs 3

The generated match-repeat/summary.json file includes every count, point estimate and paired interval. The wrong list in this file only covers the newly generated levels from the two refinements. The original follow-up cases are scored in repeat-joint/summary.json. The mixed-grid design reuses the same events. Independent replication remains open.
