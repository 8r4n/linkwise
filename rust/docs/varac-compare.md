# Compare passive BW500 observations on the same recording

The [varac_compare example](../examples/varac_compare.rs) runs the Linkwise
receiver on a saved WAV and compares the results with a private JSON export
from another run. It prints aggregate counts. It does not start another
modem, open a radio, play audio, change the receiver or contact a service.

## Prepare one continuous visit

1. Save one lossless 48 kHz mono WAV, signed 16-bit PCM or 32-bit float,
   with silence before the first signal. Use one USB channel at a fixed
   dial setting and 500 Hz bandwidth. Split the source at every retune,
   dropped block, clock reset or incomplete reference interval. Both
   decoders must receive the same file including pre-roll. Avoid filtered
   audio, MP3 streams and capture from an additional live device.
2. Obtain observations from an authorized, independent decoder or a known
   synthetic case. Record the source WAV SHA-256, observed USB channel in
   Hz, sample count and decoder provenance with that run. Keep build IDs,
   test settings and comparisons local. Only use data you may process.
   This tool accepts a normalized export. It needs no vendor software,
   traffic trace, application database or undocumented interface.
3. Use the start of the DATA field in **zero-based WAV sample positions**.
   Convert an independent time to samples only when the time origin,
   timestamp convention and processing delay are calibrated. Subtract
   known delay and multiply elapsed seconds from file start by 48,000.
   Predeclare a residual timing tolerance. If only an uncalibrated UI
   arrival time is available, leave the case unverified.
4. Select a single observation type. Use a beacon dashboard for beacons,
   and an independent frame decoder for frame content. A monitor displaying
   chat text need not expose the modem's raw frame bytes. Do not manufacture
   a frame digest from displayed text, infer a missing turn or treat an
   unclassified frame as a negative observation.

## Run the comparison

Use the repository Rust toolchain, its locked dependencies and the same
optional measured profiles as [offline decoding](chat.md#passive-varac-observations).
From the repository root, the following example compares a 14.105 MHz
recording with a maximum start difference of 4,800 samples (100 ms).

~~~sh
cargo test --locked --manifest-path rust/Cargo.toml --example varac_compare
cargo run --quiet --release --locked --manifest-path rust/Cargo.toml \
  --example varac_compare -- 14105000 4800 recording.wav reference.json
~~~

The dial and tolerance are integers. The tolerance can be zero and must be
less than the clip length and at most 48,000 samples. A recording covers
at most 300 seconds and 64 MiB. The reference is one JSON object up to
1 MiB with at most 4,096 events. These bounds cover a three-minute
observation with pre-roll. The receiver uses BW500 pilot and OFDM
acquisition. Set `LINKWISE_BW500_PROFILE` for level 4 and
`LINKWISE_TONE_PROFILE` for levels 5 and 6. The older
`LINKWISE_BW500_TONE_PROFILE` variable is used when the tone variable is
unset. A reference frame at one of these levels requires its profile.
Without one the tool refuses the comparison instead of counting a miss.

## Export fields

This example uses fabricated identifiers. Replace the illustrative digest
with the lowercase SHA-256 of the **whole WAV file** recorded by the
reference run, including its header. Obtain the sample count from the WAV
header. For this example it is 8,640,000 samples in 180 seconds.

~~~json
{
  "provenance": "synthetic",
  "view": "beacons",
  "wav_sha256": "0000000000000000000000000000000000000000000000000000000000000000",
  "sample_rate_hz": 48000,
  "sample_count": 8640000,
  "continuous": true,
  "mode": "USB",
  "dial_hz": 14105000,
  "bw": 500,
  "events": [
    {"start": 96000, "event": {"kind": "beacon", "sender": "N0TEST", "locator": "DN00AA"}}
  ]
}
~~~

Use `independent_decoder` only for a separately produced reference,
`linkwise_replay` for a previous Linkwise run, and `synthetic` for a
constructed test. The tool validates the reference against the audio
bytes, geometry and supplied dial. The recording alone cannot prove
its RF frequency, continuity or decoder independence. These remain
operator declarations. A replay through the same decoder only tests
repeatability.

| View | One event object |
| --- | --- |
| `beacons` | `{"kind":"beacon","sender":"N0TEST","locator":"DN00AA"}` |
| `notices` | `{"kind":"vmail_waiting","sender":"K1ABC","recipient":"N0TEST"}` |
| `frames` | `{"kind":"frame","level":5,"control":2,"payload_sha256":"…"}` |

Calls use 3–7 uppercase letters or digits, including at least one of each.
The locator has six uppercase Maidenhead characters. A frame uses its
speed level (1–13), unsigned control byte and 64 lowercase hexadecimal
SHA-256 digits computed over the complete decoded payload bytes,
including any padding. Exclude the control byte and CRC from that digest.
Only compare reference frames that passed the other decoder's integrity checks.

## Read the result

The JSON contains `declared_reference`, `view` and `counts`. No content,
callsigns, grid squares, hashes, paths, frequency or sample positions
appear in the output. An invalid reference or audio file causes a nonzero
exit and no report. Zero means comparison completed, including when the
two decoders disagree or both saw only silence.

| Count | Interpretation |
| --- | --- |
| `matches`, `conflicts` | Each side has exactly one candidate within the inclusive timing window. All event fields agree, or at least one differs. |
| `linkwise_only`, `reference_only` | No candidate in the opposite set. Investigate coverage and lost context before attributing a miss. |
| `ambiguous_linkwise`, `ambiguous_reference` | Multiple possible partners in either direction. No candidate is selected using its content. |
| `duplicate_linkwise`, `duplicate_reference` | Collapsed exact repeats at the same start. A later repeat remains a separate observation. |
| `outside_view` | Linkwise frames outside the selected comparison, including unknowns in the beacon and notice views. |
| `truncated_candidates` | Linkwise energy candidates with incomplete audio. Review recording quality before drawing conclusions. |

No count establishes an acknowledgment, complete contact or message
delivery. Use [separate session evidence](chat.md) for those claims.
