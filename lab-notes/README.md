# Lab notes and presentation

- [`lab-notes.tex`](lab-notes.tex) is the chronological research log and
  evidence ledger.
- [`lab-notes.pdf`](lab-notes.pdf) is the published edition copied to the website.
- [`presentation.tex`](presentation.tex) is a Beamer progress briefing.
- Generated PDFs and LaTeX auxiliary files go in `build/`.

The [27 December BW500 study](2026-12-27-bw500.md) has a
[reproduction package](../tools/kiwi-pair/README.md) and a
[claim-by-claim evidence index](../tools/kiwi-pair/EVIDENCE.md).
They separate simulated decoding thresholds from field SNR and explain
the limits of the public data.

Build both PDFs from this directory with:

```sh
latexmk -pdf -interaction=nonstopmode -halt-on-error -outdir=build lab-notes.tex
latexmk -pdf -interaction=nonstopmode -halt-on-error -outdir=build presentation.tex
```

The October presentation records the initial setup and static analysis.
The November 25 entry records station integration, Rocky server and WSL
verification, and the remaining qualification.
The December 3–4 entry follows one decoded audio frame through the receiver,
records the modem and Windows bench work, and links to the tested Kestrel
source and recordings. It documents the live high-speed test that still
requires a registered commercial peer.
The December 11–13 entry records the Windows package review, ARM64 WinGet
trials, unattended SmartScreen failure, and the archived x64 test environment.
The December 13 roadmap review traces the proposed Rocky BW500 gateway trial
from receive-only checks through conducted commissioning and links the
parallel modem and network tasks.
The later December 13 entries record native session ownership, paced BW500
contact calibration, historical ranking replay and a paired station-policy
benchmark. The policy experiment retains its initial development failure,
pre-held-out timer amendment, complete outcome counts and scoped uncertainty.
The IC-7200 entry records the native Xavier receive candidate, software PTT
boundary, partial CAT readbacks, five audio-capture attempts, one independent
busy label, the synthetic false-clear limitation, and actual backend-process
disconnect/recovery. Physical gain/context uncertainty, unknown firmware and
the absent independent interlock remain explicit; no RF-clear or transmit
qualification is claimed.
Issue #48 remains open for its physical transmit-inhibit clause; separate
physical clear-assessment qualification is tracked in issue #73.
The validation addendum records the initial timestamp-parser failure and
correction, exact physical abstention and label counts, stale-response replay,
the final three readbacks, 48 passing tests on each host, successful CI,
PR #74's merge and the verified private evidence copy on Xavier's SSD.

When Tectonic is available instead of latexmk, the equivalent lab-notes build is:

```sh
mkdir -p build
tectonic --keep-logs --keep-intermediates --outdir build lab-notes.tex
```

After inspecting the rendered result, copy `build/lab-notes.pdf` to the published
`lab-notes.pdf` path.

## Julian field evidence, 14 December 2026

The [40 m observation log](evidence/2026-12-14-vara-40m.csv) accompanies
the 91-frame VARA HF entry. Each row is one distinct frame start from the
same recording run. The record number matches the private report. UTC is
approximate, derived from the recording start, sample offset and retune
gaps. The first and last hours are partial and the receiver visited other
channels. Do not interpret the counts as continuous coverage.

Station IDs are local to this sample and assigned in order of first
appearance, including addressees. Beacon rows give the first four grid
characters and the nearby US state. Mileage uses the original six-character
grid center and the Julian reference point, rounded to the nearest mile.
Notice rows leave those fields empty because the frame carried no grid.
Pair A and B denote distinct sender and recipient combinations. The
offline review identified the VarAC message-parking tag in all eight
notices. A notice does not confirm message delivery.

The 20 m entry records two separate attended RF tests. Compare the SHA-256
digests below with the private station logs to check the evidence copy.

| Test at 14.115 MHz (UTC) | Private log | SHA-256 |
| --- | --- | --- |
| 13:17:21 | `match20/result.log` | `6a96ca02dfea95d1b96d175a742e230f35b1928943747f29c90f33bb7a2abce7` |
| 13:19:13 | `match20b/result.log` | `f0e1ddbd4141a7bf724fc95d95090f66217cec269e7b9206c5891ea634135144` |

## Strategic review, 14 December 2026

The [audit and test receipts](2026-12-14-strategic-review.md) accompany the
[project roadmap](../docs/roadmap/README.md). The original 91-frame log remains
frozen. [Three later beacons](evidence/2026-12-14-vara-40m-supplement.csv)
extend that run to 94 frames without changing its station or state counts.

The [implementation trial](2026-12-14-integration.md) records the combined
Rust tree, offline tests and three separate 20 m observations.

## Direct chat with a VarAC peer, 14 December 2026

The [CLI peer-mode trial](2026-12-14-varac-peer.md) follows a Linkwise
terminal through two caller roles, a delayed fragmented reply and loss
of a virtual cable. It separates those tests from historical stock results.

## VarAC backend review, 14 December 2026

The [local host tests](2026-12-14-varac-backend.md) distinguish virtual
command replies, peer interoperability and direct client qualification.
The [proposed architecture](../docs/architecture/application-compatibility.md)
maps the two links to OSI responsibilities and defines the cross-client tests.

The [first BW500 host implementation](2026-12-14-varac-host.md) records
the versioned endpoint, private managed attachment, virtual handoff and
binary transfer tests. It also separates one replayed reception from
independent decoder evidence.

## Native chat delivery, 15 December 2026

The [two-terminal BW500 bench](2026-12-15-chat-v2.md) distinguishes
literal text, modem acknowledgments, peer receipts and an incomplete
incoming record. It documents the boundary with VarAC text mode.

## Post-quantum chat feasibility, 15 December 2026

The [signature and link measurements](2026-12-15-post-quantum.md)
cover the existing hybrid trials, an isolated ML-DSA-65 check and
a [compression comparison](evidence/2026-12-15-compression/README.md).
The [implementation plan](../docs/architecture/post-quantum-chat-plan.md)
defines the remaining identity, timing and release tests.

## Native chat preview, 15 December 2026

The [0.1.1 release record](2026-12-15-native-chat-release.md) links the
public installers, extracted program hashes, platform tests, enrollment
and rollback trials. It distinguishes the preview’s
[late reply loss](2026-12-15-pq-late-loss.md) from the subsequent modem fix.

## Julian to La Jolla, 22 December 2026

The [UCSD path review](2026-12-22-ucsd.md) records the receiver access
check, estimated geometry and evening foF2 snapshot before the
[one-way BW500 test](../docs/testing/julian-ucsd.md). See the
[24 December reception record](2026-12-24-ucsd.md) for the two exact live decodes.

## BW500 receiver combining, 27 December 2026

The [field and bench record](2026-12-27-bw500.md) follows the UCSD
receptions through the clock simulations and three field visits.
[Pages 103–105 of the ledger](lab-notes.pdf#page=103) show the California
terrain, receiver weights and sensitivity to a contaminated background
window. The [offline check](evidence/2026-12-27-bw500/verify.py)
recomputes the threshold shifts and field gains from public data.
