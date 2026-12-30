# Linkwise test documents

[HF Across San Diego County · Report 4.3](julian-ucsd.pdf) documents two
live 40 m decodes at UC San Diego and the 20 m comparison. Start with the
[one-page executive summary](julian-ucsd-summary.pdf). The
[public evidence and field procedure](julian-ucsd.md) explain the tests,
limitations and build commands. Both the [full LaTeX source](julian-ucsd.tex)
and the [summary source](julian-ucsd-summary.tex) are self-contained.

- Pages 2–5 cover the initial attempts, station, meter stops and first success.
- Pages 6–10 cover public terrain, the antenna, surveys and timing limits.
- Pages 11–15 explain the grouped spectrograms, band comparison and repeat.
- Page 16 and the [offline 3D view](julian-ucsd-path.html) illustrate one
  possible route between public landmarks. Page 17 is a fillable worksheet.

The [27 December follow-up](../../lab-notes/2026-12-27-bw500.md) compares
UCSD audio with independent KiwiSDR receptions. It includes the clock
simulations, two- and three-site coherent combining results, an unsuccessful
survey and the limits of the WWVB timing test.

Use the [BW500 reproduction guide](../../tools/kiwi-pair/README.md)
to rebuild the seeded simulations, run a synthetic field replay and
check the published power tables. The [claim index](../../tools/kiwi-pair/EVIDENCE.md)
identifies the measurements that still require private captures.

The [3.9 archive](https://github.com/8r4n/linkwise/blob/698db3aeba2f26d4ee2f8873cd84d7e626ff458a/docs/testing/julian-ucsd.pdf) retains the earlier
29-page field plan, detailed timing records, UPS tests and all antenna plots.

The [RMS gateway evidence contract](rms-gateway.md) covers the current
host rejection, synthetic replay and independent delivery stages.

See the [VarAC direct chat bench](varac-chat.md) for socket captures and
BW500 chat qualification results.

The [paced BW500 network calibration](network-calibration.md) records actual-engine
contact timings, held-out model errors, receipt and recovery evidence, and the
resulting contact-policy comparison.

The [station ranking replay and policy benchmark](station-policy-evaluation.md)
records independent historical recomputation and paired held-out station-tool
evaluations with virtual time and separate connection, transfer and deadline
outcomes.

The KiwiSDR modem test plan follows the engineering sections of the
[acq-latex-templates Test Plan](https://github.com/8r4n/acq-latex-templates/blob/fef160e37542fd7bc8e62de81404a83b8634a396/templates/engineering/verification/test-plan/main.tex),
tailored to Linkwise project metadata and an exploratory RF-observation campaign.
It uses a portable `article` class rather than importing the acquisition class,
its placeholder roles/signatures, or its distribution markings. The template
crosswalk and lineage are retained in the plan; no standards compliance is claimed.

- Maintained content: [Markdown draft](../../rust/docs/kiwisdr-test-plan.md).
- Generated, checked-in source: [LaTeX edition](kiwisdr-modem-test-plan.tex).
- Generated PDF: `docs/build/kiwisdr-test-plan/kiwisdr-modem-test-plan.pdf` (ignored).

From the repository root:

```sh
# Regenerate LaTeX after editing the Markdown plan.
python3 tools/build-kiwisdr-test-plan.py

# Regenerate and render the PDF; requires PlantUML, Tectonic and Python PyMuPDF.
python3 tools/build-kiwisdr-test-plan.py --build
```

The generator rearranges content into Scope, Referenced Documents, Test Items,
Test Approach, Resources/Facilities/Equipment, Safety, Schedule, and Data Management
and Reporting, followed by backlog, tailoring, and readiness appendices. Its
bounded Markdown renderer supports the constructs used by this document; a
changed section structure requires an explicit tailoring-map update. The Mermaid
measurement flow is rendered as a PlantUML vector figure in the LaTeX edition.
Five PlantUML sources live under `diagrams/`; two TikZ schematics live under
`figures/`. The build uses installed PlantUML/Tectonic tools or the whitepaper
workspace-local fallback tools, with the same `LINKWISE_PLANTUML`,
`LINKWISE_TECTONIC` and `LINKWISE_JAVA_HOME` overrides. The main PDF uses latexmk/pdflatex when available and Tectonic otherwise.

**Layout rule:** all figures, diagrams and tables (including revision history)
use dedicated landscape pages. Both width and height are bounded, with reserved
caption space. Keep text legible; restructure any crowded source. Do not add
portrait tables or inline diagrams to the publication edition. The title-page
metadata is prose, rather than a portrait table.

The plan records the exploratory live receive result and the regression
expectations. The controlled RF campaign still requires a readiness review and
a scheduled transmitter and receiver window.

## Julian transmitter and candidate map

The landscape map uses an approximate Julian, California transmit reference,
not the operator's exact antenna coordinates. Eleven geographically distinct
candidate sites are cross-referenced to a dated KiwiSDR directory-mirror snapshot
and individually checked metadata endpoints. Permission, capacity at the test
time, and RF path usability remain separate readiness checks.

- [Candidate map PDF](figures/kiwisdr-candidate-map.pdf) and [PNG preview](figures/kiwisdr-candidate-map.png).
- [Registry, GIS layers and provenance](data/README.md), including a QGIS-compatible
  GeoPackage, WGS84 GeoJSON, CSV, and the selected original directory fields.
- Map renderer: `tools/build-kiwisdr-candidate-map.py`; GIS dependencies and rebuild
  instructions are in the provenance guide. The normal plan build embeds the
  checked-in map PDF without requiring the GIS stack.

## Executable procedure tables

Section 14 gives ordered commands, expected results, evidence and stop conditions
for environment checks, 30-burst source preparation, local replay, pinned
KiwiClient setup, bounded capture, conversion and scoring. Hardware transmit
steps remain explicitly manual until a station-specific procedure is qualified.

- `tools/kiwisdr-bench.py` prepares source WAVs and an exact-frame oracle through
  the local Rust demo, then verifies those source files with the Rust decoder.
- `procedures/capture-profile.env.example` supplies the reviewed capture profile;
  `procedures/capture-audio.sh` checks the pinned client and limits capture time.
- `data/kiwiclient-command-reference.json` records the client source revision and
  the command options checked against that source.

Use the sequence in the plan from the repository root. Local source verification
is separate from RF observation scoring. Receiver continuity instrumentation,
station transmit qualification and the FFmpeg conversion check remain readiness
items; generating this document does not execute those operations.

The map PDF has clickable receiver IDs and register names. The plan build uses
PyMuPDF (`pip install pymupdf`) to restore these links after LaTeX imports the
map, because PDF graphic inclusion drops source annotations. PNG previews cannot
contain clickable PDF annotations. Recheck candidate HTTP access with
`python3 tools/check-kiwisdr-candidates.py`; results overwrite the dated
`data/kiwisdr-access-check.json` report and do not open audio streams.

The [ten-minute WWVB check](../../lab-notes/2026-12-22-ucsd.md#ten-minutes-of-wwvb-at-kk6uc)
is summarized on page 10 of report 4.3. See the [offline decoder](../../tools/wwvb/README.md)
for input requirements and timing limits.
