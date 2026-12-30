# Erasures on the Ubuntu ARM64 encrypted chat preview

15 December 2026 UTC · [Link timing #137](https://github.com/8r4n/linkwise/issues/137) · [Qualification #141](https://github.com/8r4n/linkwise/issues/141) · [Release scope #136](https://github.com/8r4n/linkwise/issues/136)

## Which build was tested

This is a regression test of the 0.1.1 Ubuntu ARM64 package at
[36faf57](https://github.com/8r4n/linkwise/commit/36faf57a010b733b4fab7d18d2075779d0c5428c).
It predates the dependency update. A release built from another commit
needs its own evidence. The shared Linux ARM64 Xavier ran both extracted
programs with a separate Ubuntu 24.04 loader and libraries. The station
software and system libraries remained unchanged. The packaged CLI
advertised strict chat support with encryption off by default.

The digest of [artifact 16873343751](https://github.com/8r4n/linkwise/actions/runs/49528571329/artifacts/16873343751)
matched GitHub metadata. The installer matched its SHA-256 sidecar.
The files used for the experiment matched both executables inside the
Debian package byte for byte.

| Input | SHA-256 |
| --- | --- |
| GitHub artifact ZIP | `1ae36e856efd12de9d6dfe68aee7e28226a952c1ad4bd2b454ee9963b1a85311` |
| Debian package | `1d6feec9e2c636fcdd323862836c9aa562ec3e69f99d57f5f8b32023149d746b` |
| Client | `dec120bf135a78da5bba6767b9ae57338559d16e593055229016522d8964a299` |
| Modem | `61cd9fbb53b804802735478dccd168029f7becb4a14f1c16a0a1cacef00ec202` |
| Cargo.lock at 36faf57 | `eb3e9d4feadb9fa15eb3260452d6d3dc57550061690239c15e6f36522e0af42f` |
| Local trial plan | `0249b1c889890d9015e59dec1bffa190c392641d7d39e0af26455b06ba4f523a` |

## Trial design

Use the [virtual modem bench at 680a1de](https://github.com/8r4n/linkwise/blob/680a1de2fab293302de1b006a6b2e3a2723903cf/tools/test-pq-bw.md)
with Python 3.8.10, OpenSSL 3.5.10, the level 4 grid, `--tone`,
`--paced` and `--trace-bursts`. Run each width once per calling role and
loss schedule. AA1AA initiated the default calls and BB2BB the
`--reverse` calls. Each invocation enrolled disposable credentials and
ran two virtual modems linked by a paced 48 kHz cable. No RF or live
audio path participated.

The [earlier erasure design](https://github.com/8r4n/linkwise/blob/36faf57a010b733b4fab7d18d2075779d0c5428c/lab-notes/2026-12-15-pq-virtual-recovery.md)
drops caller burst 5 for `loss` and responder bursts 5 and 6 for `burst`.
Ordinals include control traffic and count independently per transmitter.
The prescribed drops must occur. The corresponding protocol phase can
vary with scheduling.

The acceptance target was a complete audit within 900 seconds of
connect and a successful exit. A separate 930-second process guard
started at launch. The client timeouts stayed unchanged. Three workers
pulled from a fixed queue. Each case kept its first outcome.

## Results

All twelve trials passed on their first attempt. Both terminals verified the
peer on every call. The relay dropped 18 bursts in the prescribed positions.
The senders observed all 36 modem acknowledgments. Every call confirmed
a signed receipt for sequence two and passed the offline proof and DATA
audits. The slowest complete audit took 316.837 seconds.

| Width in Hz | Passed | Verification in s | Receipt median in s | Receipt range in s | Audit range in s | Bursts |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 500 | 4/4 | 164.569–186.846 | 303.897 | 292.971–316.668 | 293.252–316.837 | 164–170 |
| 2300 | 4/4 | 116.602–136.105 | 196.732 | 187.111–207.734 | 187.268–207.861 | 118–122 |
| 2750 | 4/4 | 116.248–136.264 | 197.460 | 186.612–207.050 | 186.763–207.322 | 118–121 |

| Hz | Caller | Loss | Verified in s | Receipt in s | Audit in s | Waveform in s | Bursts |
| ---: | --- | --- | ---: | ---: | ---: | ---: | ---: |
| 500 | AA1AA | loss | 164.579 | 292.971 | 293.252 | 287.075 | 164 |
| 500 | BB2BB | loss | 164.569 | 294.026 | 294.190 | 288.911 | 166 |
| 500 | AA1AA | burst | 184.227 | 313.767 | 314.228 | 291.687 | 170 |
| 500 | BB2BB | burst | 186.846 | 316.668 | 316.837 | 291.217 | 169 |
| 2300 | AA1AA | loss | 116.602 | 187.347 | 187.725 | 186.087 | 118 |
| 2300 | BB2BB | loss | 116.614 | 187.111 | 187.268 | 186.087 | 118 |
| 2300 | AA1AA | burst | 136.105 | 207.734 | 207.861 | 189.119 | 122 |
| 2300 | BB2BB | burst | 135.908 | 206.117 | 206.259 | 188.393 | 121 |
| 2750 | AA1AA | loss | 116.305 | 186.612 | 186.763 | 186.412 | 118 |
| 2750 | BB2BB | loss | 116.248 | 188.236 | 188.381 | 187.138 | 119 |
| 2750 | AA1AA | burst | 136.137 | 207.050 | 207.322 | 188.718 | 121 |
| 2750 | BB2BB | burst | 136.264 | 206.684 | 206.822 | 188.718 | 121 |

The caller sent 15,021 DATA bytes and the responder 13,838 on each
link. Each final directional gap was zero. Across all milestones the
largest observed single-process high-water marks were 13,260 KiB for
a client and 25,780 KiB for a modem. The maximum excess relay delay
over the scheduled sample duration was 8.525 ms. Waveform totals include
controls, retries and erased bursts.

The trial queue ran from 11:39:41 to 11:56:36 UTC. The private archive
contains sanitized event logs, per-call results, input digests and an
offline consistency check. The digest of its SHA256SUMS file is
`7bd249db86a846becc187a433e0f8edc88a540671834b418dcb6734175edee81`.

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
calls in the [qualification plan](https://github.com/8r4n/linkwise/blob/36faf57a010b733b4fab7d18d2075779d0c5428c/docs/architecture/post-quantum-chat-plan.md).
The experiment supplies no installer lifecycle, physical channel,
independent trust approval, production security or FIPS evidence.
