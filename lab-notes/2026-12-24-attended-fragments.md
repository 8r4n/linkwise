# 24 December 2026 · Signed BW500 reception experiment

## Offline evidence

[Protocol and reproduction guide](../tools/attended-ptt/FRAGMENTS.md).
The test record contained a two-byte length, ten printable ASCII bytes
and a 3,309-byte OpenSSL ML-DSA-65 signature. The public key was pinned
in advance. The key was disposable. Successful verification demonstrates
integrity under that key. Station identity, freshness and propagation
mode remain unresolved.

The streaming receiver processed synthetic audio mixed with 20 archived
UCSD background windows from two 40 m sessions. Each window covered
5.376 seconds at 12 kHz. The injected signal used 80% software drive,
a frequency offset of +11.4 or +16.4 Hz and a scale set by integrated
1,250–1,750 Hz power. A one-second silent interval separated blocks.
The same backgrounds were reused, so the trials are correlated.

| Layout | Injected SNR | Decoded frames | Recovery after intentional deletion |
| --- | --- | --- | --- |
| Detached, ten three-slot trials | −6 dB | 30 / 30 | All 30 two-of-three combinations verified |
| Full, one complete transfer | +6 dB | 123 / 123 | Missing data slots 48–59 recovered and verified |

Loss was imposed on decoder output. Two missing data slots in the
same full-layout stripe, 1 and 13, withheld the text. Adding the
original slot 1 log allowed repair of 13. Modifying either the text
or the signature failed OpenSSL verification even when supplied with
a matching new record digest. These injections test software behavior.
They provide no measured reception probability.

The Rust MCP client, a fake IC-7200 and a virtual ALSA player completed
all three detached slots and the final full-layout data slot in separate
sessions. Each exercised 258,048 samples and three simulated RX replies.
The unit suite also covered the last full repair slot. No test relied
on a real RF power measurement. The existing one-use approvals, hold,
meter trips, release checks and persistent incident review remain in
effect for every slot.

## Test coverage

The attended regression run passed 170 tests. Its optional audio-loopback
test requires a separate build. The initial attempt to run that test
with the installed attended executable failed because it lacks the
audio-loopback command. The test passed with the loopback executable.
Five additional fragment tests passed, including a newly generated
disposable OpenSSL key, successful recovery and rejection of an altered
signature. In the private four-session MCP harness the first wrong-slot
assertion accidentally selected the same slot for the second data frame.
Selecting a different index corrected the assertion. All four sessions
then passed before station use.

## Attended 40 m experiment

Two independently approved Level 1 data frames used a 7.096500 MHz
USB dial and 7.098000 MHz center. The control settings were nominal
40% RF, 80% audio, USB level 239 and a −20 dB mixer. Forward, SWR and
ALC trips remained unchanged. The detached signature stayed off air.
The receiver checked each stream independently, without a payload or
timing hint. The scoring rule required exactly one matching live
CRC-valid frame per slot, uninterrupted audio without clipping and
at least 30 seconds on each side. The separate verification step
requires both data slots. No repair slot or retransmission was authorized.

| Measure | Data slot 0 | Data slot 1 |
| --- | ---: | ---: |
| First local audio acceptance, UTC | 22:41:17 | 22:44:29 |
| Return to three RX confirmations | 133.365 ms | 133.720 ms |
| Raw forward / SWR / ALC peaks | 86 / 19 / 26 | 87 / 19 / 25 |
| UCSD recording | 92.245 s | 88.491 s |
| Consecutive 512-sample packets | 2,162 | 2,074 |
| Clipped packets | 0 | 0 |
| Live valid frames | 0 | 0 |

The operator reported ALC within the marked zone and completed CW
identification after each guard interval. Both playbacks completed
without an underrun. After the final review the station confirmed
receive on the original 7.098500 MHz USB dial. The reported meter
values are raw codes. Actual radiated power and absolute receiver
time were unverified.

Both saved WAVs reproduced the live decoder input hashes. Blind replay
and six offset trials per recording returned no valid frames. The
separate reference-assisted search used a ±2 second window about
the estimated audio start. Within ±20 Hz, normalized correlations
were 0.0495 and 0.0523 against seven background windows per capture
with maxima of 0.0615 and 0.0540. Widening to ±100 Hz also produced
no peak above the corresponding control maximum. Estimated 500 Hz
power differences relative to the median of ten background windows
were +0.10 and −0.26 dB. These differences include noise. With no
decoded arrivals the guard lengths cannot be measured against a
received frame.

**Result** — The live verifier returned incomplete and requested both
slots. No signed message was recovered from the remote audio. A single
XOR slot cannot recover two missing chunks. This test establishes
neither the propagation mode nor a cause of the loss. The next
comparison is tracked in [issue 213](https://github.com/8r4n/linkwise/issues/213).
