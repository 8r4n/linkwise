# Two additional VarAC beacon prefixes · 14 December 2026

## Evidence for classification

[Issue 105](https://github.com/8r4n/linkwise/issues/105) began with 112
primary observations. Three valid generic text frames had a six-character
locator and padded call but no typed classification. The two instances
of `21K` came from the same call and grid about 58 seconds apart. The
single `20K` came from a second call and grid. Replay of the retained
audio reproduced each payload and control at the primary sample start.
A secondary fit from the same audio matched each within 96 samples at
48 kHz. These fits do not add independent receptions.

[VarAC’s description](https://www.varac-hamradio.com/post/advanced-beacon)
confirms that advanced beacons include a locator at speed level 2. The
[public hfmodem fixture set](https://github.com/sstjohn/hfmodem/blob/b78e02abb96f4584ae6afff48ed29c5d2e0647b3/packages/hfmodem/hfmodem/tests/kestrel/banks/test_plaintext.py#L203-L215)
contains both prefixes. A [separate 20 m capture](https://github.com/sstjohn/hfmodem/blob/b78e02abb96f4584ae6afff48ed29c5d2e0647b3/packages/hfmodem/hfmodem/tests/kestrel/fixtures/varac-cq-air-1023/provenance.json#L12-L25)
also identifies the `20K` form. The
[hfmodem parser](https://github.com/sstjohn/hfmodem/blob/b78e02abb96f4584ae6afff48ed29c5d2e0647b3/packages/hfmodem/hfmodem/contact/vchat.py#L287-L311)
supports a status letter following the first two characters. Service
and rank semantics remain unverified. Linkwise reports neither.

The change admits only `20K` and `21K` in addition to the existing
prefix set. It preserves control, padding, grid and call checks. It
leaves `2BK` and unrelated text unknown. A beacon cannot establish a
session, a two-way exchange or delivery.

## Comparison with the prior build

The baseline was `ea84bec` on Linux ARM64. Compare each row of this
table separately. The two 40 m samples overlap, as do the 20 m samples.

| Primary frame log | Rows | Beacons before | Beacons after | Unknown before | Unknown after | Waiting notices in both |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Published 40 m baseline | 91 | 83 | 83 | 0 | 0 | 8 |
| Full 40 m log | 94 | 86 | 86 | 0 | 0 | 8 |
| 20 m through 16:27 UTC | 18 | 14 | 17 | 3 | 0 | 1 |
| 20 m through 16:38 UTC | 20 | 16 | 19 | 3 | 0 | 1 |
| 20 m through 16:58 UTC | 21 | 17 | 20 | 3 | 0 | 1 |

Only 20 m rows 16–18 changed. The final two-band total was 106 beacons
from 20 distinct senders and nine notices in three ordered pairs.
Eight additional secondary observations are excluded from those counts.
Only the explicit private mode reported station details. The default
and summary modes emitted counters and a limit flag. There was no
evidence of a complete exchange. The study measured retained frame
classification and cannot estimate over-the-air recall.

## Reproduction

Use Rust with the locked dependencies. From the repository root run
the following without a radio. The synthetic examples use fictional
identifiers and exercise both the packed envelope and the stream reader.

~~~sh
cargo test --locked --manifest-path rust/Cargo.toml --features station-evaluation --lib modem::receiver::varac
cargo test --locked --manifest-path rust/Cargo.toml --features station-evaluation --example varac_stream --example varac_exchange
~~~

Six parser tests, seven stream tests and two transcript tests passed.
The opt-in 94-row field replay also passed. Operators with the original
private receiver logs can reproduce the counts on each revision using
the [JSON Lines input contract](../rust/docs/chat.md#classify-arriving-or-retained-json-lines).
Set FRAMES_40 and FRAMES_20 to the respective paths. Use a fresh process
for each sample. The published aggregate CSV alone has no payload bytes.

~~~sh
cargo build --locked --manifest-path rust/Cargo.toml --features station-evaluation --example varac_stream
reader="${CARGO_TARGET_DIR:-rust/target}/debug/examples/varac_stream"
for n in 91 94; do head -n "$n" "$FRAMES_40" | "$reader" --summary; done
for n in 18 20 21; do head -n "$n" "$FRAMES_20" | "$reader" --summary; done
~~~

Keep the original logs private. The reader trusts the source decoder’s
CRC verification. The trial changed no receiver settings or installed
software.
