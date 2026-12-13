# Lab notes and presentation

- [`lab-notes.tex`](lab-notes.tex) is the chronological research log and
  evidence ledger.
- [`lab-notes.pdf`](lab-notes.pdf) is the published edition copied to the website.
- [`presentation.tex`](presentation.tex) is a Beamer progress briefing.
- Generated PDFs and LaTeX auxiliary files go in `build/`.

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
