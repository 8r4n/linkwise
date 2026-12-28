# Data and reuse decisions

This edition contains project software, generated examples, the existing
public measurements and an illustrated report. No grant to redistribute
third-party receiver samples was identified during the project review on
27 December 2026. Receiving a public stream does not establish permission
to republish the recording. Each decision below applies to version 1.0.

| Source | Evidence included | Material withheld pending explicit clearance |
|---|---|---|
| UC San Diego, 24 and 27 December | Visit and plot tables, reported outcomes | Audio, continuous recordings, individual burst files |
| KK6UC, background work | No new samples or estimates | Receiver recordings |
| Palomar ARC, 18:21 and 22:35 UTC | HF power summaries, timing assessment | Native I/Q, 60 kHz reference where captured, packet and gain logs |
| KPH #3, 18:21 and 22:35 | HF power summaries, timing assessment | Native I/Q, 60 kHz reference where captured, packet and gain logs |
| W6REK, 22:35 | HF power summaries | Native I/Q and acquisition logs |
| W9AD, KT4RS and K2ZN, 21:56 | Survey status and absence of exact I/Q decodes | All three receiver streams and capture logs |
| Transmitter | Published frequency and timing descriptions | Reference WAVs, message contents, operator files and station metadata |

The release maintainer reviewed the public record and local evidence for
redistribution scope. No receiver owner endorsement or new permission is
implied. Excerpts, derived audio, machine histories, personal positions,
unrelated traffic and raw device logs are outside this release. The
[UCSD record](https://github.com/8r4n/linkwise/blob/2c0679478220900ffcfe4f774e7ff9826402ce0b/docs/testing/julian-ucsd.md)
also limits its public evidence to derived results.

## Rights and attribution

- The Linkwise source follows the repository's [Apache 2.0 license](../../LICENSE).
  The software citation identifies the code release. Dependencies retain
  their own terms. No third-party wheels are bundled.
- Public tables are reproduced unchanged from the project record identified
  in [EVIDENCE.md](EVIDENCE.md). Retain their provenance, date, units and
  exclusions. This edition makes no separate rights grant over receiver
  content. Examples rendered by the tools use simulated signals only.
- California relief uses [Mapzen Terrain Tiles](https://registry.opendata.aws/terrain-tiles/)
  with [USGS, NOAA and INEGI credits](https://github.com/tilezen/joerd/blob/master/docs/attribution.md)
  and [Natural Earth](https://www.naturalearthdata.com/) boundaries.
  The image marks public reference locations. A line on the map cannot
  identify the propagation mode.

## Future clearance

Before publishing any recording, document its owner or applicable terms,
permission scope and evidence, reviewer, date, transformation and file
hashes. Check each channel separately. Minimize unrelated traffic and
identifiers. Retain timing, gain changes, gap flags, all calibration and
evaluation windows, guard bands and the original disturbance. Compare
each cleared export against the private scores within 0.01 dB and recheck
exact frame decisions. State which acquisition steps were lost to redaction.
Issue a new version for additions or corrections. Keep this edition fixed.
