# 14 December 2026 · Roadmap implementation and integration trial

The [initial review](2026-12-14-strategic-review.md) measured main before
this work. The current trial measures six proposed Rust changes together
on Linux ARM64. No code was installed on the listening station. No new
RF test, gateway login, external mail delivery or package qualification
took place.

## Decisions supported by the tests

| Change and tested revision | Finding | What remains |
| --- | --- | --- |
| [#92](https://github.com/8r4n/linkwise/pull/92) `776632d` | Strict Clippy passed with station evaluation and all package targets on this host. | Check other feature combinations and target systems separately. |
| [#89](https://github.com/8r4n/linkwise/pull/89) `cf54b46` | The present host rejects the gateway mode. Replayed success and abort records are synthetic. | Establish a supported client and authorized gateway route for #58. |
| [#90](https://github.com/8r4n/linkwise/pull/90) `a7f6c6d` | The 40 m replay classified 86 beacons and eight notices. The browser initially failed to stage the new module. The corrected website build passed. | Validate a connected exchange from continuous evidence for #85. |
| [#93](https://github.com/8r4n/linkwise/pull/93) `3fd909c` | Test-only permits expire, cannot be reused and preserve uncertain release through journal reopen. | Qualify the supervisor, physical routes and independent observation for #59. |
| [#94](https://github.com/8r4n/linkwise/pull/94) `5c86780` | Reopening after a lost acknowledgement left one inbox copy. A subsequent refusal produced a sender-side rejection. | Preserve ambiguity and implement supervised durable retry under #55. |
| [#95](https://github.com/8r4n/linkwise/pull/95) `0039991` | A reordered input previously hid conflicting older active forecast rows. The corrected test rejects the ambiguity. | Use the old implementation to recompute old rankings. Continue authorized inventory and model integration under #53. |

## Integration receipt

The base was [f054bf7](https://github.com/8r4n/linkwise/tree/f054bf76c2de74126c9b80acee5ffd7e06aad3b9).
Applying each branch's Rust diff against that base in table order gave Git
subtree `35ab6ad9a0d5f587b9caf1eca68ad675a8cf04da`. A second assembly
using an isolated index matched the tested files. This is a temporary
combination, independent of GitHub merge and review status.

| Selection | Passed | Scope |
| --- | ---: | --- |
| Rust all package targets | 241 | Station evaluation enabled, 21 cases initially ignored |
| Opt-in Rust replays | 17 | Five connected and tone cases, six level-4 waveform cases, two published BW500 recordings, two wide-tone cases, one virtual station and one private field replay |
| [#81](https://github.com/8r4n/linkwise/pull/81) `68e7317` | 59 | Receive qualification scripts with the combined debug binary |
| [#88](https://github.com/8r4n/linkwise/pull/88) `0007be0` | 13 | Derived telemetry, contradiction rejection and interrupted writes |
| [#91](https://github.com/8r4n/linkwise/pull/91) `82d64f7` | 4 | Native evidence validator, six unqualified targets |
| [#96](https://github.com/8r4n/linkwise/pull/96) `17fa5c0` | 6 | ACK-loss evidence checks with synthetic transport |

All 258 executed Rust tests and 82 Python tests passed. The four remaining
ignored Rust cases require stock ACK and noise-study inputs, local BW500
delivery and fallback captures, or BW2300 and BW2750 setup recordings.
No stock test was substituted with synthetic evidence. The 432 archived
journals separately reconciled 64 development and 507 held-out attempts
across 4,452 input files. All 571 simulated CMS outcomes were unknown.

The [early scan and later study](https://github.com/8r4n/linkwise/pull/82)
were reconciled at `e881884` with a regenerated lab PDF. The first 91
frames remain a frozen sample within the 94-record 40 m replay. The
eight notices comprise six and two observations of two ordered pairs.
These counts do not establish delivery.

## Separate 20 m observations through 15:01 UTC

The existing receiver logged three BW500 level-2 frames on 14.105 MHz
USB during this separate monitoring run. The combined WAV decoder
reproduced all three from private 48 kHz mono excerpts. Frame level,
payload, control byte and sample bounds after offset correction matched
the receive log in each case.

| Approximate UTC start | Classification | Geographic evidence |
| --- | --- | --- |
| 14:46:16 | Addressed mail-waiting notice | No locator in the frame |
| 15:00:15 | Beacon | Reported grid near [Springboro, Ohio](https://edits.nationalmap.gov/apps/gaz-domestic/public/summary/2392998) |
| 15:00:44 | Beacon | Reported grid northwest of [Simla, Colorado](https://palmerdivideresearch.com/places/simla/) |

The grid describes an area. No station address, callsign or audio is
included in this receipt. Neither beacon proves a connection to the
notice. Message delivery remains unknown. The 40 m dataset is unchanged.

## Reproduction and limits

Use Rust 1.100.1, Clippy, the locked dependencies, a native linker and
Python 3.8 or newer. On a disposable checkout of the base with all listed
Git objects available, apply the six Rust diffs in order. The local run
used two build jobs, two Rust test threads and no debug symbols.

```sh
set -e
for tip in 776632d cf54b46 a7f6c6d 3fd909c 5c86780 0039991
do
    git diff --binary f054bf7 "$tip" -- rust | git apply --3way
done
test "$(git write-tree --prefix=rust/)" = 35ab6ad9a0d5f587b9caf1eca68ad675a8cf04da
export CARGO_BUILD_JOBS=2 RUST_TEST_THREADS=2
export CARGO_PROFILE_TEST_DEBUG=0 CARGO_PROFILE_DEV_DEBUG=0
cargo clippy --locked --manifest-path rust/Cargo.toml --features station-evaluation --all-targets -- -D warnings
cargo test --locked --manifest-path rust/Cargo.toml --features station-evaluation --all-targets --no-fail-fast
```

The opt-in runs used the pinned recordings and profile preparation in
[the modem test helper](../tools/test-modem.py). With its six fixture
environment variables and the private `LINKWISE_JULIAN_FRAMES` path set,
run the following selections. Omit the field replay when that input is
unavailable and record the omission.

```sh
run_station_test() {
    cargo test --locked --manifest-path rust/Cargo.toml --features station-evaluation "$@"
}
run_station_test --test bw500_waveform --test olm_station --test varac_field_replay --test bw500_connected --test bw500_tone -- --ignored
run_station_test --test bw500_replay -- --ignored --exact decodes_published_bw500_payloads
run_station_test --test bw500_ofdm -- --ignored --exact decodes_published_bw500_level7_monitor
run_station_test --lib modem::bw500_tone::tests -- --ignored
```

The resulting local debug executable had SHA-256
`a44ff37de5a8aa6094deb6a521db9c30be9c241f1325fc8d9c476fb9b8310b59`.
The level-4 and tone profile SHA-256 values were
`7fe1eed44ca50f20cb7f64e1e70b9e21d8fe9c348a920609b9888bfdde82bb48`
and `af152ebf4648a7d4eb8da0e207d391f10c70808bd200cdf4d4c55b54bd5bc783`.
A different build environment can change the executable digest.

Run the Python selections in their respective checkouts. Set
`LINKWISE_TEST_BINARY` to the absolute path of the combined `linkwise`
executable for the first command.

```sh
python3 -B -m unittest discover -s tools/ic7200-qualification -p 'test_*.py'
python3 -B -m unittest discover -s tools/station-evidence -p 'test*.py'
python3 -B tools/test-platform-evidence.py
python3 -B tools/bw500-review/test_review.py
```

## Next release decision

Keep the operator-tested supply switch as evidence for a manual power
cutoff. Powered receive inhibition, timed release and watchdog coverage
remain distinct checks under #48, #49 and #59. The local results support
review of the proposed code. They do not qualify autonomous operation,
a complete on-air exchange, a production CMS client or a signed deployment.
