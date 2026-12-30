# Decode WWVB time words offline

Use [wwvb_decode.py](wwvb_decode.py) to check individual UTC minutes
in the enhanced 60 kHz WWVB phase signal. [NIST's format description](https://www.nist.gov/system/files/documents/2017/05/09/NIST-Enhanced-WWVB-Broadcast-Format-1_01-2013-11-06.pdf)
gives the symbol assignments in Table 1, time synchronization in section
4.2 and the minute counter and parity in section 4.3. The [broadcast overview](https://www.nist.gov/pml/time-and-frequency-division/time-distribution/radio-station-wwvb)
explains why power drops and phase changes are 100 ms apart.

## Replay

Use Python 3.8 or newer with NumPy. Tested with Python 3.8 and NumPy
1.17.4 on Linux. From the repository root, run the tests, then supply
a private tone vector. Neither command accesses a receiver or a network.

```sh
python3 -m unittest discover -s tools/wwvb
python3 tools/wwvb/wwvb_decode.py /path/to/tone.npy > frames.json
```

Supply 61–1,000 seconds of contiguous data as a one-dimensional complex
NumPy array at 100 samples per second. The file must be in NPY format
without pickle. Verify receiver settings, clipping and packet continuity
before exporting. A vector alone cannot establish these properties.
The station replay package includes the measured vector. Keep it private.

For a compatible capture, put 60 kHz at 1 kHz in a 12 kHz real USB
stream by tuning 59.000 kHz. Use fixed gain without compression. For
each nonoverlapping block of 120 consecutive samples, sum the sample
values times the complex exponential at +1 kHz. This is ten cycles per
block, which preserves phase across the boundaries. Given a verified
one-dimensional array named `audio`, the following example discards
only the trailing partial block.

```python
import numpy as np

blocks = audio[:len(audio) // 120 * 120].reshape(-1, 120)
tone = blocks @ np.exp(2j * np.pi * np.arange(120) / 12)
np.save('tone.npy', tone, allow_pickle=False)
```

The earlier power-only observations lack phase information and cannot
be converted to this input. The on-site observer computed the sums as
data arrived without saving the original audio.

## How to read the results

The program estimates frequency by squaring the smoothed complex signal
to remove sign changes, searching within ±2 Hz of the nominal tone.
It folds amplitude at one second, takes the first half to find the power
drop and reports the second half's phase and number of positive drops.
A short moving average of squared phasors tracks orientation. A search
over the 60 possible minute offsets uses the 13-symbol synchronization
pattern. The output includes the time word bits for each complete frame,
its start index in 10 ms bins, and either the UTC minute or a reason for
rejection. UTC denotes the start of that frame. Count the `passed` field
and inspect every rejection. Exit status zero only indicates the analysis
ran. Missing synchronization or malformed input can stop the program.

A time word must have the exact synchronization pattern, all five valid
parity bits, a matching copy of the least significant bit and an in-range
minute count. No bit correction, host clock, consecutive-minute prediction
or WWV information enters the decoder. It assumes the 2000–2099 century.
The tests use a published NIST example, deliberate bit errors, simulated
noisy signals, a polarity inversion and a year boundary.

## Limits

- The decoder targets ordinary time frames. It does not interpret special
  messages, leap-second frames or the six-minute extended sequences
  scheduled at minutes 10 and 40. Exclude such intervals from routine
  tests. The algorithm assumes one constant sample rate and minute grid.
- A shared acquisition and nearby signal conditions couple results across
  a visit. The parity test can miss some multiple-bit errors. Validate
  continuity, repeat on new visits and compare to an external clock.
- The procedure resolves the broadcast minute. The fitted second edge is
  on a 10 ms grid. No sample timestamp, path delay, receiver group delay
  or absolute timing bound follows from a decoded minute alone.
