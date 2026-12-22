# Revising the 40 m Linkwise forecast

`kiwi_hourly.py` joins one finished KK6UC survey to the [December signal
model](nvis.md). It uses Python 3.8 or later and only the standard library.
Run from the repository root. No radio, network connection, location data
or account is needed. Use a separate output name for each model run.

```sh
python3 tools/kiwi_hourly.py hourly.csv december.csv hourly-snr.csv
python3 -m unittest discover -s tools -p 'test_kiwi*.py'
```

For a snapshot before the final visit, keep all 24 scheduled rows in
the input and add `--interim`. Only consecutive pending slots at the
end are omitted. Earlier failures remain in the output with blank SNR.
An entirely pending schedule or a pending slot between finished visits
raises an error. The default mode still requires a closed survey.

## Inputs

Use UTF-8 CSV with headers. Provide 24 consecutive hourly UTC slots for
7100000 Hz. Supply one row even for a missed visit. Each row starts with
`scheduled_utc,status` followed by all nine output columns from
[kiwi_noise.py](kiwi_noise.py). Use whole seconds in UTC ending in Z.
A missed visit has a center frequency and status but empty measurements.
The input must come from USB with the dial 1500 Hz below the RF center,
1250–1750 Hz cuts, five seconds of settling and 30 seconds of sampling.
The hourly summary cannot independently verify receiver settings. Keep the
underlying logs for review. The two offset channels are ignored.

For the signal model use the December CSV from `nvis.py` at 10 W in 500 Hz.
It must include a unique `median_dBm` for `MHz` 7.1, each `hour_PST`
from 0 to 23, and each `SSN` of 25, 75 and 125. Keep the public and
station runs separate. Time conversion is fixed at UTC minus eight hours.
Do not use this for daylight time or a clock transition.

## Output and interpretation

The tool creates a new CSV and refuses to replace an existing file. In default mode a pending
or duplicate primary slot, a missing slot row or an incomplete signal model
halts the calculation. For each slot the output records the original UTC
times, scheduled PST time, visit status, quality, counts, gap, percentiles
and the three modeled signal powers and revised SNRs. A blank SNR indicates
a missing or excluded measurement. Keep the distinction between an absent
observation and an observed level of zero.

An eligible block must start and finish within six minutes of its slot,
span 29–31 seconds on the whole-second host clock, contain at least 30
valid readings, have ordered finite percentiles and no observed polling
gap over one second. The duration tolerance allows whole-second timestamps.
A complete visit can qualify. A partial visit or a later tuning or browser
error can still supply a usable primary block if that block passes every
check. Inspect partial rows and gaps before an RF trial.

For each scenario, subtract the primary median dBm from the modeled
received dBm for the local hour. This replaces the residential noise
term once. Never add a second meter correction or reuse the model SNR as
received power. The 10th and 90th percentiles describe sampled readings.
They are not confidence bounds. Neither adjacent channels nor the earlier
evening reference fill gaps. The 80 m model is unchanged.

The S-meter can include other signals and local interference. Absolute
calibration, equivalent noise bandwidth and receiver antenna gain remain
uncertain. These are conditional predictions based on a single day of
short visits. They cannot establish actual burst SNR or short skip.
