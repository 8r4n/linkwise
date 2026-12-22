# HF Sounder planning and baseline replay · 22 December 2026

[Design](../docs/architecture/hf-sounder-plan.md) · [Software #182](https://github.com/8r4n/linkwise/issues/182) · [Field work #180](https://github.com/8r4n/linkwise/issues/180)

## Verified offline

At source revision `d4c3e25` I checked the
[existing bench verifier](../tools/kiwisdr-bench.py) against the
[distributed synthetic audio](../docs/media/modem/audio-manifest.json).
Two independent invocations produced identical JSON. Both matched all four
WAV hashes and all six expected frames in order, including level, control and
payload bytes. The level-1 demonstration contains three frames. The clean
level-2, clean level-3 and noise-added level-3 examples contain one each.

The decoder was an existing ARM64 debug build reporting Linkwise 0.1.0 on
Ubuntu 20.04.6. Its SHA-256 was
`774558a6fb8a62724356c7b590270c1eb10b5344509ac4bbfc193548bdf0008d`.
Both verifier reports had SHA-256
`6756749cf99d74470905d94c984da9c50af27c6973c710c98865a3b4d459af98`.
This checks the available binary against the fixtures. It does not qualify
a fresh build, receiver conversion, a detection threshold or any RF path.

To repeat from the repository root with Python 3, a compatible Linkwise
executable and a POSIX shell, set `DECODER` to the executable path.
The verifier reads local files only. Inspect both summaries for four files,
six verified frames and a passing result. A different decoder revision may
change report formatting or sample boundaries.

```sh
out=$(mktemp -d)
for run in 1 2
do
    python3 tools/kiwisdr-bench.py verify \
        --manifest docs/media/modem/audio-manifest.json \
        --decoder "${DECODER:?set DECODER to the Linkwise executable}" \
        --output "$out/replay-$run.json" || exit 1
done
cmp "$out/replay-1.json" "$out/replay-2.json"
```

## Planned work and open questions

Start with a unique single-frame source and separate known-waveform detection
from native decoding. The stock generator restarts its sequence for each
pilot. A campaign registry would prevent accidental token reuse. Whether a
separate pseudorandom probe earns its airtime remains an offline comparison.

The software backlog is open. Receiver access for continuous lossless capture,
clock quality, field false alarms and short-path reception remain unresolved.
This work used no radio or public receiver and changed no scheduled surveys.
