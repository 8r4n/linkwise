# Autonomous HF Sounder · passive worker

See the [campaign guide](campaign.md) for the synthetic demonstration,
receiver scheduling, evidence formats, band ranking and scoring commands.
The separate field listener runs [paired WWV checks](qualification.md#automatic-wwv-calibration-at-ucsd)
for authorized UCSD visits. The [UTC comparison](qualification.md#absolute-utc-comparison-at-ucsd)
uses longer WWV windows to check the broadcast date and minute. The
passive watcher never opens a receiver.

Use `watch.py` to follow the local files produced by the two existing
[KK6UC survey jobs](https://github.com/8r4n/linkwise/pull/181). It updates
a single private report as each visit finishes. It opens no network, audio,
serial or station connection. The upstream jobs own receiver access. See
the [campaign design](../../docs/architecture/hf-sounder-plan.md) for the
separate capture, correlation and station milestones.

## Run

Requires Python 3.8 or later with the standard library, an accurate UTC clock,
two trusted hourly exports, and a writable private directory with a dedicated
output path. Keep one writer per report. From the repository root, set
`SURVEY20` and `SURVEY40` to the respective hourly CSV paths.

```sh
umask 077
out=$(mktemp -d)
python3 tools/hf-sounder/watch.py --watch \
    --20m "${SURVEY20:?set SURVEY20}" --40m "${SURVEY40:?set SURVEY40}" \
    "$out/report.json"
```

Omit `--watch` for one snapshot. Watch mode checks every 30 seconds until
six minutes after the last scheduled start in either file. It refreshes
one last time at close. Run again with the same paths after interruption
or to pick up late corrections. Ctrl-C stops only the worker. It cannot
restart itself after reboot. A supervisor should bound runtime to the
campaign window. The watcher retries read or write errors twice, ten seconds
apart, within the known deadline. Persistent errors exit nonzero. Inspect
stderr and the source jobs before relying on an old report.

## Input contract

Supply the entire preallocated schedule in each CSV, including pending rows.
The producer must atomically replace each export when a slot changes. Use
one to 72 consecutive hourly UTC slots per band with one row per center
and a common status for all three rows per slot. Times use whole seconds
in `YYYY-MM-DDTHH:MM:SSZ`. Use this exact header.

```csv
scheduled_utc,status,center_hz,first_utc,last_utc,sampled,valid,max_gap_s,p10_dbm,median_dbm,p90_dbm
```

The 500 Hz primary centers are 7,100,000 Hz and 14,106,500 Hz. Include the
two comparison rows at ±2,000 Hz. Only the primary is scored. This worker
checks the supplied summary. It assumes correct tuning and bandwidth at
capture. A single spot check, raw meter stream or signal model cannot replace
an hourly export.

## Read the report

`bands.20m` and `bands.40m` each include the input digest, counts, primary
visits and median of usable visit medians in receiver-indicated dBm.
The median is null without usable data. The worker rebuilds the report from
the latest snapshots and atomically replaces the JSON only on a change.
It rejects incompatible schedules and malformed inputs. Retain the upstream
history separately for audit.

- **Used** requires 29–31 seconds inside the six-minute window, at least 30
  valid readings, no reported gap over one second and ordered finite
  percentiles. A partial, tuning-error or error-prefixed visit can still
  qualify if the primary succeeded before an offset failed.
- **Excluded** retains a primary observation failing the quality checks.
- **Missing** includes unavailable visits and pending slots past their
  deadline. The original status is retained.
- **Pending** means the result is outstanding within the schedule.

These are background observations. Local traffic can raise the readings.
Nothing in this file establishes channel clearance, propagation, SNR,
or frame delivery. It cannot request tuning or transmission.

Run the offline tests with `python3 -m unittest discover -s tools/hf-sounder -v`.
They use temporary CSV files and a simulated clock.
