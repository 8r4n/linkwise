# Physical receive evidence, 13 December 2026

Five attempted captures: four complete four-second stereo PCM16/48 kHz WAVs,
one failed immediate reopen (`Device or resource busy`). The first completed
clip alone has an independent operator busy label; four attempts remain
unlabeled. No labels are inferred from energy or copied between clips.

`report.json` retains every attempt at the fixed historical evaluation time
one second after the last capture. `labeled-report.json` evaluates the one
independently labeled clip at one second of age. Both use the same frozen
prototype thresholds. Missing capture-time gain/squelch/CAT context forces
unknown even for the audible busy clip. Later CAT readings are not substituted
for missing earlier context. All physical clear support remains disabled.

The reports contain exact WAV hashes, signal features, timestamps, ages,
rejection reasons and separate label/capture denominators. Raw audio is held
in the station operator's private evidence store, not published here. To
reproduce, place authorized original WAVs beside `manifest.json` using its
relative names and matching SHA-256 hashes, then run from the repository root:

```sh
python3 tools/ic7200-qualification/occupancy.py \
  docs/testing/data/ic7200-receive-2026-12-13/physical/manifest.json \
  --at 2026-12-13T23:15:04.029821Z --output /tmp/physical-replay-new.json
python3 tools/ic7200-qualification/occupancy.py \
  docs/testing/data/ic7200-receive-2026-12-13/physical/labeled-manifest.json \
  --at 2026-12-13T23:10:16.693787Z --output /tmp/labeled-replay-new.json
```

Without the original private audio, hashes and retained reports are auditable
but this physical replay cannot be independently reproduced. The public
synthetic corpus is independently reproducible and is never pooled with RF
evidence. No physical false-clear rate, sensitivity, NIST station identity or
transmit qualification is established by this small, incomplete-context set.
