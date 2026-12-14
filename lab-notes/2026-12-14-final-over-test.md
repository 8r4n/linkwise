# Final-over retry test · 14 December 2026

## Observed

The [Intel macOS job for PR #102](https://github.com/8r4n/linkwise/actions/runs/49324479449/job/151784620633)
at `6f1eb1e` passed the station shutdown test. The modem suite finished
in 5.54 s with 10 of 11 tests passing. The outer five-second timer in
`final_over_nak_retries_only_the_unacknowledged_suffix` expired.
The [same suite on the parent branch](https://github.com/8r4n/linkwise/actions/runs/49314778091/job/151746680094)
at `5c86780` passed all 11 tests in 3.51 s with identical modem source.
The logs do not identify which operation consumed the time.

## Change and verification

The test now allows 30 seconds for setup, waveform processing and
loopback across the short and long final queries combined. The cable
write deadline remains five seconds. Both cases still require retry
output, an unchanged acknowledged prefix, the exact pending suffix
and balanced byte counts.

Run from the repository root with Rust and the native audio development
libraries installed. The fixture uses loopback sockets.

```sh
cargo test --locked --manifest-path rust/Cargo.toml --features audio-device --bin linkwise-modemd
```

On ARM64 Linux with Rust 1.100.1 and two test threads, all 11 tests
passed three times in succession. Suite times were 1.15, 1.23 and
1.65 seconds. Intel macOS verification remains pending.

After #94 merged, the follow-up run included main at `5c44327`.
The retry fixture uses main’s shared narrow-mode helper with the
combined test deadline described above. All 12 modem tests passed
in 1.25 seconds on the same Linux host, including the gateway
rejection case. This run did not exercise a physical radio.
