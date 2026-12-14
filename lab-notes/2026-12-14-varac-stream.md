# Passive VarAC stream checks · 14 December 2026

[Issue 85](https://github.com/8r4n/linkwise/issues/85) concerns the distinction
between observations and confirmed exchanges. The [stdin reader](../rust/examples/varac_stream.rs)
uses the typed frame parser from [PR 90](https://github.com/8r4n/linkwise/pull/90)
at `a7f6c6d`. Input is one Julian JSON frame per line from a receiver that
has checked the frame CRC. The reader ignores supplied classification
labels. It has no access to the original wire CRC.

## Separate retained observations

The station-side replay used the aggregate-only `--summary` option on two
private logs available through 15:22 UTC. Each run started with empty
history. These are counts of saved frame rows. The denominator excludes
audio without a retained frame.

| Band | Input rows | Beacons | Beacon senders | Waiting notices | Ordered notice pairs |
| --- | ---: | ---: | ---: | ---: | ---: |
| 40 m | 94 | 86 | 17 | 8 | 2 |
| 20 m | 6 | 5 | 4 | 1 | 1 |

Both runs had zero malformed, oversized, wrong-bandwidth, unsupported,
unknown, duplicate and conflicting rows. No dial changes, overlaps,
rewinds or history evictions were reported. Neither identity counter
reached its limit. These observations do not establish audio continuity.

The [published 40 m sample](evidence/2026-12-14-vara-40m.csv) ends at row 91
with 83 beacons and eight notices. Three later beacons account for the
difference. Repeated notices at different frame starts count separately.
A repeated or reciprocal announcement cannot establish how many messages
were waiting. No complete exchange, CMS outcome or recipient retrieval
can be inferred from either run. Private frame data and private-mode
output are excluded from this record.

## Synthetic checks and reproduction

The local Linux ARM64 build used Rust 1.100.1 and the locked dependencies.
The commands below run with no radio, account, live client or network
connection when dependencies are cached.

```sh
cargo test --locked --manifest-path rust/Cargo.toml --features station-evaluation --lib modem::receiver::varac
cargo test --locked --manifest-path rust/Cargo.toml --features station-evaluation --example varac_stream --example varac_exchange
cargo build --locked --manifest-path rust/Cargo.toml --features station-evaluation --example varac_stream
```

All 13 tests passed, including five parser regressions. The six new
tests cover public redaction, location precision restricted to
parsed beacons, duplicate and conflicting starts, repeated and reciprocal
notices, invalid input, unsupported cases, channel changes and bounded
history. The two external-transcript tests passed independently. A pipe
test read four flushed updates before closing stdin in both streaming
modes, including recovery after a 30,000-byte line. Conflicting options
returned exit code 2 with no output on stdout. The documented Python
adapter converted synthetic receiver groups into two records that counted
as one beacon and one duplicate. Formatting and standalone Clippy checks
with warnings denied passed for the new example.

| Item | SHA-256 |
| --- | --- |
| Example source | `54076d3158007fe3f731dff203116c0b9bf7d38e37aafda8e0605b95c87d2453` |
| Local ARM64 debug executable | `90071f0915a3667500293dbb2e019cc1e8f16590a7a72017e4f3748056803aff` |

See the [operator guide](../rust/docs/chat.md#classify-arriving-or-retained-json-lines)
for frame metadata, the arriving-data pipeline, private display options
and memory limits. Restart at capture boundaries. After 4,096 distinct
starts the oldest entries expire, so replay detection is local to that
history. The tests did not start a monitoring service, change the station
or send notifications. Live continuity and a separately verified complete
exchange remain open under issue 85.
