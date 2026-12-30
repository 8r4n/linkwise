# Controlled burst loss after the Ubuntu ARM64 dependency update

15 December 2026 UTC · [Link timing #137](https://github.com/8r4n/linkwise/issues/137) · [Qualification #141](https://github.com/8r4n/linkwise/issues/141) · [Release scope #136](https://github.com/8r4n/linkwise/issues/136)

## Which build was tested

This is a regression test of the 0.1.1 Ubuntu ARM64 package at
[20f07c8](https://github.com/8r4n/linkwise/commit/20f07c890c9d53c8318067ec119d3b5b25351082).
This candidate includes the revised QR reader and Serde dependencies
and the corrected bindgen lock. Both package builds report version 0.1.1.
Keep this set separate from the twelve tests on [36faf57](https://github.com/8r4n/linkwise/commit/36faf57a010b733b4fab7d18d2075779d0c5428c).
The shared Linux ARM64 Xavier ran both extracted
programs with a separate Ubuntu 24.04 loader and libraries. The station
software and system libraries remained unchanged. The packaged CLI
advertised strict chat support with encryption off by default.

The digest of [artifact 16876911425](https://github.com/8r4n/linkwise/actions/runs/49532140956/artifacts/16876911425)
matched GitHub metadata. The installer matched its SHA-256 sidecar.
The files used for the experiment matched both executables inside the
Debian package byte for byte.

| Input | SHA-256 |
| --- | --- |
| GitHub artifact ZIP | `1ac558fdd8c0c30536b3de63670d9fde8dbf78ebec01541c3898b38e174e6681` |
| Debian package | `06a62c920ec7e55c7c0d5807a5a345d4d509287ec95039529a98fc9b0eee116a` |
| Client | `255a1c2470bbced7898dc3776e95aec107b3fa17ca188be2d360b9925a5237a9` |
| Modem | `6399c4094eace55a4dbaf9790859172309b8be2b0e387d37cdc734e4f9dc4463` |
| Cargo.lock at 20f07c8 | `94cb94ec13a783bf3169031aadba4e4c0e0d40c0a63cbf5ead005259685c6240` |
| Local trial plan | `66e195f3e5f8dd1de9d0f477ea106e277af78ae1d27a631a5bd60bd0ab17e293` |

## Trial design

Use the [virtual modem bench at 20f07c8](https://github.com/8r4n/linkwise/blob/20f07c890c9d53c8318067ec119d3b5b25351082/tools/test-pq-bw.md)
with Python 3.8.10, OpenSSL 3.5.10, the level 4 grid, `--tone`,
`--paced` and `--trace-bursts`. Run each width once per calling role and
loss schedule. AA1AA initiated the default calls and BB2BB the
`--reverse` calls. Each invocation enrolled disposable credentials and
ran two virtual modems linked by a paced 48 kHz cable. No RF or live
audio path participated.

The [earlier erasure design](https://github.com/8r4n/linkwise/blob/20f07c890c9d53c8318067ec119d3b5b25351082/lab-notes/2026-12-15-pq-virtual-recovery.md)
drops caller burst 5 for `loss` and responder bursts 5 and 6 for `burst`.
Ordinals include control traffic and count independently per transmitter.
The prescribed drops must occur. The corresponding protocol phase can
vary with scheduling.

The acceptance target was a complete audit within 900 seconds of
connect and a successful exit. A separate 930-second process guard
started at launch. The client timeouts stayed unchanged. Three workers
pulled from a fixed queue. Each case kept its first outcome. Separate
clean calls were running concurrently during part of this trial.
The earlier and current erasure sets used the same fixture parameters,
harness scripts, profile digests and runtime libraries.

## Results

All twelve trials passed on their first attempt. Both terminals verified the
peer on every call. The relay dropped 18 bursts in the prescribed positions.
The senders observed all 36 modem acknowledgments. Every call confirmed
a signed receipt for sequence two and passed the offline proof and DATA
audits. The slowest complete audit took 313.885 seconds.

| Width in Hz | Passed | Verification in s | Receipt median in s | Receipt range in s | Audit range in s | Bursts |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 500 | 4/4 | 165.156–184.861 | 303.456 | 293.775–313.731 | 293.920–313.885 | 166–169 |
| 2300 | 4/4 | 115.645–135.359 | 195.899 | 185.972–205.781 | 186.122–205.934 | 118–121 |
| 2750 | 4/4 | 116.130–136.178 | 196.449 | 185.401–206.594 | 185.561–206.744 | 116–121 |

| Hz | Caller | Loss | Verified in s | Receipt in s | Audit in s | Waveform in s | Bursts |
| ---: | --- | --- | ---: | ---: | ---: | ---: | ---: |
| 500 | AA1AA | loss | 165.156 | 293.803 | 293.947 | 288.911 | 166 |
| 500 | BB2BB | loss | 165.156 | 293.775 | 293.920 | 288.911 | 166 |
| 500 | AA1AA | burst | 184.861 | 313.731 | 313.885 | 291.217 | 169 |
| 500 | BB2BB | burst | 184.563 | 313.109 | 313.240 | 291.217 | 169 |
| 2300 | AA1AA | loss | 115.729 | 186.079 | 186.244 | 186.087 | 118 |
| 2300 | BB2BB | loss | 115.645 | 185.972 | 186.122 | 186.087 | 118 |
| 2300 | AA1AA | burst | 135.359 | 205.719 | 205.834 | 188.393 | 121 |
| 2300 | BB2BB | burst | 135.315 | 205.781 | 205.934 | 188.393 | 121 |
| 2750 | AA1AA | loss | 116.130 | 185.401 | 185.561 | 184.576 | 116 |
| 2750 | BB2BB | loss | 116.393 | 186.846 | 186.986 | 186.412 | 118 |
| 2750 | AA1AA | burst | 136.178 | 206.594 | 206.744 | 188.718 | 121 |
| 2750 | BB2BB | burst | 135.764 | 206.052 | 206.208 | 188.718 | 121 |

The caller sent 15,021 DATA bytes and the responder 13,838 on each
link. Each final directional gap was zero. Across all milestones the
largest observed single-process high-water marks were 11,224 KiB for
a client and 25,776 KiB for a modem. The maximum excess relay delay
over the scheduled sample duration was 6.447 ms. Waveform totals include
controls, retries and erased bursts.

The trial queue ran from 12:11:36 to 12:28:24 UTC. The private archive
contains sanitized event logs, per-call results, input digests and an
offline consistency check. The digest of its SHA256SUMS file is
`406dab1d279e1f12629d971609037d3e8bcbb9c7f5564c3ef1a48b0021ea8b23`.

## Interpretation

Verification, receipt and audit are cumulative monotonic seconds from the
connect command. Receipt marks online confirmation through caller sequence
two. The final audit follows verification of the signed receipt. Each
successful trial required three exact signed lines of 24, 12 and 1,024
bytes in one session, all three modem acknowledgments, matching opposite
DATA streams, strict framing and no complete literal test line on either
stream. A confirmation alone would have been insufficient.

This small concurrent sample cannot estimate isolated latency or a failure
probability. Erasure tests do not count toward the consecutive clean
calls in the [qualification plan](https://github.com/8r4n/linkwise/blob/20f07c890c9d53c8318067ec119d3b5b25351082/docs/architecture/post-quantum-chat-plan.md).
The experiment supplies no installer lifecycle, physical channel,
independent trust approval, production security or FIPS evidence.
