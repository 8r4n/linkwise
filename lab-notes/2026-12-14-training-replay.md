# Identical input for the delayed lesson replay · 14 December 2026

[Issue 103](https://github.com/8r4n/linkwise/issues/103) ·
[Original website run](https://github.com/8r4n/linkwise/actions/runs/49324479579) ·
[Node regression](../tools/hf-live/test_training_scenarios.mjs)

## What failed

The website check for PR 102 compared a narrow usable-link lesson
with the same lesson after a 400 ms operator delay. Both delivered
eight frames. One took 48.384 seconds of simulated airtime and one
retry. The other took 43.008 seconds without retry. The first attempt
differed. The mail branch had no simulator changes.

The scenario fixes the channel seed at 42 and the clock starts with the
first active frame. Each independent message still draws fresh ECDH keys
and an AES-GCM initialization vector. With nine packet bytes and a
four-byte header, the first five bytes of the vector enter frame one.
Thus the comparison changed both the send delay and the modem input.

In a local control, twelve fresh instances of the ordinary messaging
module used identical lesson text and station IDs with a byte-preserving
frame callback. All twelve delivered eight frames. Each first packet
and each complete encrypted stream had a distinct SHA-256 digest.
This demonstrates the uncontrolled input. The failed runner did not
retain its packets, so the exact corruption cannot be reconstructed.
A local baseline replay on the published browser modem passed once.

## Controlled comparison

The Node test derives fixed public test vectors for each scenario and
bandwidth. Each throwaway worker uses them for one known synthetic
message. Real WebCrypto still performs key agreement, encryption,
authentication and decryption. The staged worker, channel, retry policy,
application entropy and timeouts are unchanged. These predictable test
inputs are unsuitable for any real communication.

The comparison still requires equal outcomes, frame counts, airtime,
retries and per-frame tuning. It now also requires equal SHA-256
digests of the complete first received waveform. Each worker still
denies external fetches and checks the archived lesson data.

## Reproduction

Follow the [website build instructions](../website/README.md) with
Node 22, Rust and its WebAssembly target, Python 3.10 or newer and the
website dependencies. From the repository root after staging, run

```sh
set -e
for trial in 1 2 3
do
    node tools/hf-live/test_training_scenarios.mjs website/public/hf-simulation
done
node --test tools/hf-live/test_learning.mjs tools/hf-live/test_station_messaging.mjs tools/hf-live/test_radio_policy.mjs
```

The local ARM64 check used Node 22.23.5 and the release WebAssembly
build from Rust 1.100.1 at `e7e6d36`. Only the simulator modules,
antenna profiles and archived inputs needed by the worker were staged.
The first setup attempt lacked the generated site modules. The installed
Python 3.8 could not load the full weather builder. We staged the two
input loaders and serialized the same 48 stations and band definitions
from the repository’s station generator. No live weather source was used.

The local modem SHA-256 was
`2a62f1788e0f1a45f555b3f7ceda73ef622464ab9edd2b945efedf482f19647b`.
The separately staged published module had SHA-256
`d9ef8169ffc6cbf7a8f5cdbc820373790730c699f5502208e7d2d46b9099dc40`.
These are separate builds. The numbers below are simulator outcomes
and carry no on-air performance or delivery claim.

## Observed results

Three consecutive runs against the local WebAssembly build had
byte-identical summary output. All three delayed comparisons matched
the first received waveform digest and full tuning sequence. A separate
check of the messaging path found equal packet bytes across all eight
frames for the controlled inputs. All 16 learning, station messaging and
radio policy tests passed, including ordinary randomized messaging.

| Lesson | Bandwidth | Frames | Airtime (s) | Retries | Outcome |
| --- | ---: | ---: | ---: | ---: | --- |
| Usable | 500 Hz | 8 | 43.008 | 0 | Delivered |
| Usable | 2,300 Hz | 1 | 4.384 | 0 | Delivered |
| Weak | 500 Hz | 1 | 26.880 | 4 | Failed as expected |
| Weak | 2,300 Hz | 1 | 21.920 | 4 | Failed as expected |

The complete four-line summary had SHA-256
`563bdd64ac929716edd1d82895c45e39a9d42dc51c7e1ec0422194af09ecdbe6`
in each run. A worker trial on the published modem also passed.
The comparison isolates operator delay for these test vectors. Different
real packets can still encounter different simulated channel outcomes.
