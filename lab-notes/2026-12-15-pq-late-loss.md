# Wider modes and late reply loss on Ubuntu ARM64

15 December 2026 UTC · [Modem recovery #145](https://github.com/8r4n/linkwise/issues/145#issuecomment-7734914447) · [Release evidence #141](https://github.com/8r4n/linkwise/issues/141)

## Decision

Keep the experimental native chat deadlines of 120 seconds of inactivity
and 1,800 seconds in total for verification. The [clean BW500 cohort](2026-12-15-pq-preview-trials.md)
met its ten-per-direction target. The failure below occurred in the virtual
modem before those timers could account for the disconnection. A complete
handshake can last longer than 120 seconds while work continues.

The wide modes completed four clean calls. A two-second pause passed on
all six calls. Dropping two later responder bursts stopped
**all six handshakes**. The [earlier erasure trials](2026-12-15-pq-candidate-impairments.md)
dropped different bursts. Keep the loss schedules separate when reporting
success. No field reliability estimate follows from these samples.

## Test design

This series reused the [Ubuntu ARM64 candidate and isolated runtime](evidence/2026-12-15-pq-preview/protocol.md)
at 20f07c8. Each call started fresh clients, software modems and disposable
identities. Up to three calls shared the host. A [registration](evidence/2026-12-15-pq-preview/registration.json)
recorded all 16 cases, the 780-second outer limit and input hashes before
launch. The digest was
`7895e73e0dbc45b2451294868899adef980179d498d4e058e2e0c5ebfc3f0fab`.
No case was replaced. The results use elapsed monotonic seconds from
the connect request. [Per-call results](evidence/2026-12-15-pq-preview/additional-trials.csv)
include waveform time, burst count, verification, receipt and proof audit
times, DATA gaps and per-process peak memory in KiB. Blank times mark
events that never occurred. An end time is the last check or the failure.

Use the [paced harness](../tools/test-pq-bw.md) with Python 3.8.10,
OpenSSL 3.5.10, a 48 kHz virtual cable, the level 4 grid,
`--tone`, `--paced` and `--trace-bursts`. For each test select
`--width` and `--impairment` from the table, then repeat with `--reverse`.
The `pause` case holds caller burst five for two extra seconds.
The `replies` case drops responder bursts eight and nine. Count bursts
at each sender independently, starting at one and including controls.
An uninterrupted trial must verify three exact deliveries, three modem
acknowledgments, the signed receipt through caller sequence two, proofs
and both DATA streams. No live radio, sound device or real keys participated.

## Signed receipt or disconnect in seconds

| Width | Schedule | Outcome for both callers | AA1AA | BB2BB |
| --- | --- | --- | ---: | ---: |
| BW2300 | clean | Signed receipt | 182.287 | 182.463 |
| BW2750 | clean | Signed receipt | 182.868 | 182.425 |
| BW500 | pause | Signed receipt | 292.644 | 292.715 |
| BW2300 | pause | Signed receipt | 183.824 | 183.814 |
| BW2750 | pause | Signed receipt | 184.451 | 185.901 |
| BW500 | replies | Disconnect | 34.877 | 34.897 |
| BW2300 | replies | Disconnect | 34.755 | 34.794 |
| BW2750 | replies | Disconnect | 34.784 | 34.739 |

The series ran from 12:22:42 to 12:36:54 UTC. All inputs matched again
at the end. Ten calls passed and six failed. The aggregate process
returned nonzero as expected for an incomplete set.

In each of the six failed attempts the caller handed 1,439 bytes to its
modem. Neither client received DATA. The virtual client disconnected
after burst 19 before any application line was submitted. No test line
was observed in the recorded streams. This establishes a reproducible
availability limit. A trial that never submits text cannot by itself
establish protection for a queued draft. See the [dedicated negative trials](../tools/test-pq-refusal.md)
for that case.

These failures apply to the preview candidate. Any later modem change
needs its own test record. It cannot change these observations.
