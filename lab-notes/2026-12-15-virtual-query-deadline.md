# Virtual DATA receive deadline after lost replies · 15 December 2026

## Finding for [#145](https://github.com/8r4n/linkwise/issues/145)

The paced `replies` schedule dropped the responder’s eighth and ninth
bursts during strict chat verification. In the BW2300 reproduction the
responder had accepted level 5. The relay dropped the direct reply and
the answer to the short query. The long query succeeded and the caller
started level 6. The responder still measured its 12-second receive
timeout from level 5. The virtual cable presents a complete waveform at
once, so the next DATA arrived too late. The chat bench stopped after
burst 19 at 34.732 seconds with no user text submitted.

A separate pair of virtual modems reproduced the failure with a raw
1,439-byte DATA write and no chat or TLS. The receiving host saw
`DISCONNECTED` 12.003 seconds after its level-5 verdict became available.
The relay still had 0.885 seconds of level 6 left to play. In a timing
control that paced only the affected portion of the call, shortening
the wait for level 6 by 1.25 seconds let the original modem deliver
the exact payload and reach `BUFFER 0`. No waveform samples changed.

## Change and bounds

After sending an answer to a matching query for a full, accepted DATA
over, the virtual negotiated-rate receiver adds one 3.2-second query
interval to its original 12-second deadline. It can spend this allowance
once per fresh full over. A second query can recover a lost answer
without sliding the deadline past 15.2 seconds. A stale parity query
cannot spend the allowance. Rejected DATA, other phases and the native
audio route retain their previous timing. No sender credits, retries,
chat timeouts or cryptographic decisions change.

## Verification

At base `20f07c8` the new Rust regression failed on the first valid
query with the observed deadline exactly 3.2 seconds short. With the
change all 19 modem tests passed. The new test exercises both narrow
and wide control waveforms, checks a stale query and repeated valid
queries, preserves the buffered prefix, and verifies a bounded
disconnect without a host delivery. It also checks the timer guard
with the virtual-route flag off, a rejected over and a turn-grant timer.

The new [`paced-long` case](../tools/test-bw500-query.md) uses a
130-byte BW500 transfer. It paces the two affected full overs and
the surviving recovery controls. The original Ubuntu ARM64 modem
reported `DISCONNECTED` before the third 205,825-sample over reached
the peer. With the local patch, both caller and responder sent all
130 bytes, drained the sender and passed the duplicate check.

For an independent BW2300 check, connect two virtual wide modems on
loopback with `--through-level 14` and the tone fixture. Use AA1AA as
caller and BB2BB as responder. Write the bytes below in one send after
connection.

~~~python
payload = b"raw data test " * 102 + b"abcdefghijk"
~~~

For each surviving waveform, divide its sample count by 48,000 and
delay forwarding by that many seconds. Discard the
16,416-sample direct answer and 65,568-sample short-query answer after
the indicated DATA levels. Measure elapsed time from the connect
request. These times include unrelated concurrent work.

| Modem | Levels affected | Observed result |
| --- | --- | --- |
| Ubuntu ARM64 CI artifact 49532140956 | 5 | Receiver disconnected at 34.089 s while level 6 was in flight. |
| Local patch | 5 | Level 6 arrived 12.848 s after the level-5 verdict. Exact payload and `BUFFER 0` at 58.565 s. |
| Local patch | 5 and 7 | Both recovery windows crossed 12 s. Exact payload and `BUFFER 0` at 65.281 s. |

The second loss pair follows a clean level-6 reply. Consecutive
ambiguous losses still require a bounded refusal under the existing
[reply ownership rules](2026-12-15-bw500-query.md).

## Local reproduction

Use the [fixture instructions](../tools/test-bw500-query.md), Rust
1.100.1 and the package build prerequisites on Linux AArch64. The
local build used cached dependencies and disabled debug information.

~~~sh
export CARGO_PROFILE_DEV_DEBUG=0 CARGO_PROFILE_TEST_DEBUG=0
cargo test --manifest-path rust/Cargo.toml --locked --offline \
  --features audio-device,experimental-pq-chat --bin linkwise-modemd
cargo build --manifest-path rust/Cargo.toml --locked --offline \
  --features audio-device,experimental-pq-chat,tokio/test-util --bin linkwise-modemd
modem=${CARGO_TARGET_DIR:-rust/target}/debug/linkwise-modemd
grid=reference/vara/fixtures/level4/bw500-level4.json
tone=reference/vara/fixtures/tone/bw500-tone.json
python3 -B tools/test-bw500-query.py "$modem" "$grid" "$tone" paced-long
python3 -B tools/test-bw500-query.py "$modem" "$grid" "$tone" paced-long --reverse
~~~

| Input | SHA-256 |
| --- | --- |
| Original modem executable | `6399c4094eace55a4dbaf9790859172309b8be2b0e387d37cdc734e4f9dc4463` |
| Patched development modem | `debb372e569b9d2f61a7d97e46e34a1750342414a88b3e074bac693a7a5cbfdb` |
| Cargo.lock | `94cb94ec13a783bf3169031aadba4e4c0e0d40c0a63cbf5ead005259685c6240` |
| BW500 level-4 grid | `7fe1eed44ca50f20cb7f64e1e70b9e21d8fe9c348a920609b9888bfdde82bb48` |
| Tone fixture | `af152ebf4648a7d4eb8da0e207d391f10c70808bd200cdf4d4c55b54bd5bc783` |

Targeted formatting and modem Clippy checks passed. With this local
toolchain, full-crate formatting reported existing line wraps in
`pki_mail.rs` and Clippy with all tests selected reported three
existing cloned-reference warnings in `secure_cli.rs`. Those files
are unchanged.

These checks cover the local virtual modem and disposable inputs.
No radio, audio device or real identity participated. Release package
qualification and completion of an encrypted exchange require separate
evidence.
