//! Private, offline BW500 comparison. See rust/docs/varac-compare.md.
//! One recording, one continuous receiver visit, one comparison surface.
//! Reference provenance is supplied by the operator, never authenticated here.

use std::{
    collections::BTreeSet,
    fs::File,
    io::{self, Read, Write},
    path::Path,
    process::ExitCode,
};

use hound::{SampleFormat, WavReader};
use linkwise::modem::{
    bw500::SAMPLE_RATE_HZ,
    bw500_waveform::Waveform,
    receiver::{ReceivedFrame, Receiver, VaracObservation},
};
use serde::{Deserialize, Serialize};
use serde_json::json;
use sha2::{Digest, Sha256};

type Check<T> = Result<T, &'static str>;
const MAX_EVENTS: usize = 4096;

#[derive(Clone, Copy, Deserialize, Serialize)]
#[serde(rename_all = "snake_case")]
enum Provenance {
    IndependentDecoder,
    LinkwiseReplay,
    Synthetic,
}

#[derive(Clone, Copy, Deserialize, Serialize)]
#[serde(rename_all = "snake_case")]
enum View {
    Beacons,
    Notices,
    Frames,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Reference {
    provenance: Provenance,
    view: View,
    wav_sha256: String,
    sample_rate_hz: u32,
    sample_count: u64,
    continuous: bool,
    mode: String,
    dial_hz: u64,
    bw: u16,
    events: Vec<Timed>,
}

#[derive(Deserialize, PartialEq, Eq, PartialOrd, Ord)]
#[serde(deny_unknown_fields)]
struct Timed {
    start: u64,
    event: Event,
}

#[derive(Deserialize, PartialEq, Eq, PartialOrd, Ord)]
#[serde(tag = "kind", rename_all = "snake_case", deny_unknown_fields)]
enum Event {
    Beacon {
        sender: String,
        locator: String,
    },
    VmailWaiting {
        sender: String,
        recipient: String,
    },
    Frame {
        level: u8,
        control: u8,
        payload_sha256: String,
    },
}

fn station(s: &str) -> bool {
    (3..=7).contains(&s.len())
        && s.bytes()
            .all(|b| b.is_ascii_uppercase() || b.is_ascii_digit())
        && s.bytes().any(|b| b.is_ascii_digit())
        && s.bytes().any(|b| b.is_ascii_uppercase())
}

impl View {
    fn accepts(self, event: &Event) -> bool {
        match (self, event) {
            (Self::Beacons, Event::Beacon { sender, locator }) => {
                station(sender)
                    && matches!(
                        locator.as_bytes(),
                        [
                            b'A'..=b'R',
                            b'A'..=b'R',
                            b'0'..=b'9',
                            b'0'..=b'9',
                            b'A'..=b'X',
                            b'A'..=b'X'
                        ]
                    )
            }
            (Self::Notices, Event::VmailWaiting { sender, recipient }) => {
                station(sender) && station(recipient) && sender != recipient
            }
            (
                Self::Frames,
                Event::Frame {
                    level,
                    payload_sha256,
                    ..
                },
            ) => {
                (1..=13).contains(level)
                    && payload_sha256.len() == 64
                    && payload_sha256
                        .bytes()
                        .all(|b| matches!(b, b'0'..=b'9' | b'a'..=b'f'))
            }
            _ => false,
        }
    }

    fn extract(self, frame: &ReceivedFrame) -> Option<Event> {
        if matches!(self, Self::Frames) {
            return Some(Event::Frame {
                level: frame.level,
                control: frame.frame.control,
                payload_sha256: digest(&frame.frame.payload),
            });
        }
        match (self, frame.varac_observation()?) {
            (Self::Beacons, VaracObservation::Beacon { sender, locator }) => {
                Some(Event::Beacon { sender, locator })
            }
            (Self::Notices, VaracObservation::VmailWaiting { sender, recipient }) => {
                Some(Event::VmailWaiting { sender, recipient })
            }
            _ => None,
        }
    }
}

fn digest(bytes: &[u8]) -> String {
    format!("{:x}", Sha256::digest(bytes))
}

#[derive(Default, Serialize)]
struct Counts {
    matches: usize,
    conflicts: usize,
    linkwise_only: usize,
    reference_only: usize,
    ambiguous_linkwise: usize,
    ambiguous_reference: usize,
    duplicate_linkwise: usize,
    duplicate_reference: usize,
    outside_view: usize,
    truncated_candidates: usize,
}

// Associate on time alone before comparing content. Choosing the closest matching
// payload would bias the results and could count one remote event more than once.
fn partners(source: &[Timed], other: &[Timed], tolerance: u64) -> Vec<std::ops::Range<usize>> {
    source
        .iter()
        .map(|s| {
            let low = s.start.saturating_sub(tolerance);
            let high = s.start.saturating_add(tolerance);
            other.partition_point(|r| r.start < low)..other.partition_point(|r| r.start <= high)
        })
        .collect()
}

fn reconcile(local: &[Timed], peer: &[Timed], tolerance: u64, counts: &mut Counts) {
    let choices = partners(local, peer, tolerance);
    let reverse = partners(peer, local, tolerance);
    for (event, candidates) in local.iter().zip(&choices) {
        if candidates.is_empty() {
            counts.linkwise_only += 1;
        } else if candidates.len() != 1 || reverse[candidates.start].len() != 1 {
            counts.ambiguous_linkwise += 1;
        } else if event.event == peer[candidates.start].event {
            counts.matches += 1;
        } else {
            counts.conflicts += 1;
        }
    }
    counts.reference_only = reverse.iter().filter(|r| r.is_empty()).count();
    counts.ambiguous_reference =
        peer.len() - counts.reference_only - counts.matches - counts.conflicts;
}

fn read(path: &Path, limit: u64) -> Check<Vec<u8>> {
    let mut bytes = Vec::new();
    File::open(path)
        .and_then(|f| f.take(limit + 1).read_to_end(&mut bytes))
        .map_err(|_| "cannot read input")?;
    if bytes.len() as u64 > limit {
        return Err("oversized input");
    }
    Ok(bytes)
}

fn profile(name: &str) -> Check<Option<String>> {
    std::env::var_os(name)
        .map(|path| {
            String::from_utf8(read(Path::new(&path), 256 * 1024)?).map_err(|_| "invalid profile")
        })
        .transpose()
}

#[derive(Default)]
struct Profiles {
    level4: Option<String>,
    tones: Option<String>,
}

impl Profiles {
    fn receiver(&self) -> Check<Receiver> {
        let base = match self.level4.as_deref() {
            Some(text) => Receiver::with_level4(
                Waveform::from_json(text).map_err(|_| "invalid level 4 profile")?,
            ),
            None => Receiver::new(),
        };
        let rx = base
            .with_pilot_acquisition()
            .with_high_ofdm(500)
            .ok_or("invalid OFDM geometry")?;
        match self.tones.as_deref() {
            Some(text) => rx
                .with_tone_acquisition(text)
                .map_err(|_| "invalid tone profile"),
            None => Ok(rx),
        }
    }

    fn covers(&self, event: &Event) -> bool {
        match event {
            Event::Frame { level: 4, .. } => self.level4.is_some(),
            Event::Frame { level: 5 | 6, .. } => self.tones.is_some(),
            _ => true,
        }
    }
}

fn compare(
    wav: &[u8],
    reference: &[u8],
    dial: u64,
    tolerance: u64,
    profiles: &Profiles,
) -> Check<serde_json::Value> {
    let expected: Reference =
        serde_json::from_slice(reference).map_err(|_| "invalid reference format")?;
    if !expected.continuous
        || expected.mode != "USB"
        || expected.bw != 500
        || dial == 0
        || expected.dial_hz != dial
        || expected.sample_rate_hz != SAMPLE_RATE_HZ
        || expected.wav_sha256 != digest(wav)
    {
        return Err("source, channel or continuity check failed");
    }
    let mut input = WavReader::new(wav).map_err(|_| "invalid WAV")?;
    let spec = input.spec();
    let samples = expected.sample_count;
    if spec.channels != 1
        || spec.sample_rate != SAMPLE_RATE_HZ
        || samples == 0
        || samples != u64::from(input.duration())
        || samples > 300 * u64::from(SAMPLE_RATE_HZ)
        || tolerance > u64::from(SAMPLE_RATE_HZ)
        || tolerance >= samples
    {
        return Err("invalid WAV duration, geometry or match tolerance");
    }
    let view = expected.view;
    if expected.events.len() > MAX_EVENTS
        || expected
            .events
            .iter()
            .any(|r| r.start >= samples || !view.accepts(&r.event))
    {
        return Err("invalid reference observations");
    }
    if expected.events.iter().any(|r| !profiles.covers(&r.event)) {
        return Err("reference requires a missing receiver profile");
    }
    let mut rx = profiles.receiver()?;
    let mut counts = Counts::default();
    let mut peer = BTreeSet::new();
    for event in expected.events {
        if !peer.insert(event) {
            counts.duplicate_reference += 1;
        }
    }
    let stream: Box<dyn Iterator<Item = Result<f32, hound::Error>> + '_> =
        match (spec.sample_format, spec.bits_per_sample) {
            (SampleFormat::Int, 16) => Box::new(
                input
                    .samples::<i16>()
                    .map(|v| v.map(|s| f32::from(s) / 32768.0)),
            ),
            (SampleFormat::Float, 32) => Box::new(input.samples::<f32>()),
            _ => return Err("unsupported WAV encoding"),
        };

    let mut local = BTreeSet::new();
    let mut emit = |burst: linkwise::modem::receiver::Reception| {
        counts.truncated_candidates += usize::from(burst.truncated);
        for f in burst.frames {
            if let Some(event) = view.extract(&f) {
                if !local.insert(Timed {
                    start: f.samples.start,
                    event,
                }) {
                    counts.duplicate_linkwise += 1;
                }
            } else {
                counts.outside_view += 1;
            }
        }
    };
    let mut block = [0.0; 1024];
    let mut n = 0;
    for sample in stream {
        block[n] = sample.map_err(|_| "invalid WAV sample")?;
        n += 1;
        if n == block.len() {
            rx.push(&block, &mut emit).map_err(|_| "receiver error")?;
            n = 0;
        }
    }
    rx.push(&block[..n], &mut emit)
        .map_err(|_| "receiver error")?;
    rx.finish(emit);
    let local: Vec<_> = local.into_iter().collect();
    let peer: Vec<_> = peer.into_iter().collect();
    reconcile(&local, &peer, tolerance, &mut counts);
    Ok(json!({"declared_reference": expected.provenance, "view": view, "counts": counts}))
}

fn run() -> Check<()> {
    let args: Vec<_> = std::env::args_os().skip(1).collect();
    let [dial, tolerance, wav, reference] = &args[..] else {
        return Err("usage: varac_compare DIAL_HZ TOLERANCE_SAMPLES AUDIO.wav REFERENCE.json");
    };
    let dial = dial
        .to_str()
        .and_then(|s| s.parse().ok())
        .ok_or("invalid dial")?;
    let tolerance = tolerance
        .to_str()
        .and_then(|s| s.parse().ok())
        .ok_or("invalid tolerance")?;
    let result = compare(
        &read(Path::new(wav), 64 * 1024 * 1024)?,
        &read(Path::new(reference), 1024 * 1024)?,
        dial,
        tolerance,
        &Profiles {
            level4: profile("LINKWISE_BW500_PROFILE")?,
            tones: match profile("LINKWISE_TONE_PROFILE")? {
                Some(text) => Some(text),
                None => profile("LINKWISE_BW500_TONE_PROFILE")?,
            },
        },
    )?;
    writeln!(io::stdout().lock(), "{result}").map_err(|_| "cannot write output")
}

fn main() -> ExitCode {
    match run() {
        Ok(()) => ExitCode::SUCCESS,
        Err(reason) => {
            eprintln!("{reason}");
            ExitCode::FAILURE
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use hound::{WavSpec, WavWriter};
    use linkwise::modem::bw500;
    use serde_json::Value;

    // Same synthetic level-two notice as the native WAV analysis tests.
    const NOTICE: [u8; 22] = [
        80, 57, 181, 5, 77, 64, 0, 183, 1, 8, 48, 0, 242, 156, 218, 15, 191, 20, 0, 0, 0, 0,
    ];
    const BEACON: [u8; 22] = [
        33, 100, 194, 124, 73, 204, 24, 65, 131, 57, 133, 72, 180, 234, 32, 64, 129, 2, 15, 20, 0,
        0,
    ];

    fn fixture(burst: Option<[u8; 22]>) -> (Vec<u8>, Value) {
        let mut samples = vec![0.0f32; 4800];
        if let Some(payload) = burst {
            samples.extend(
                bw500::synthesize(
                    bw500::Level::Two,
                    &[bw500::Frame {
                        payload: payload.to_vec(),
                        control: 0,
                    }],
                )
                .unwrap(),
            );
        }
        samples.extend([0.0; 4800]);
        let mut audio = io::Cursor::new(Vec::new());
        let mut writer = WavWriter::new(
            &mut audio,
            WavSpec {
                sample_rate: 48000,
                channels: 1,
                bits_per_sample: 32,
                sample_format: SampleFormat::Float,
            },
        )
        .unwrap();
        for &sample in &samples {
            writer.write_sample(sample).unwrap();
        }
        writer.finalize().unwrap();
        let wav = audio.into_inner();
        // DATA starts after the 4,800 samples of silence and four 1,024-sample training columns.
        let manifest = json!({
            "provenance":"synthetic", "view":"notices","sample_rate_hz":48000,
            "sample_count":samples.len(),"wav_sha256":digest(&wav),
            "continuous":true, "dial_hz":7105000,"mode":"USB","bw":500,
            "events":[{"start":8896, "event":{"kind":"vmail_waiting","sender":"K1ABC","recipient":"N0TEST"}}]
        });
        (wav, manifest)
    }

    fn run_pair(wav: &[u8], manifest: &Value) -> Check<Value> {
        compare(
            wav,
            &serde_json::to_vec(manifest).unwrap(),
            7_105_000,
            480,
            &Profiles::default(),
        )
    }

    #[test]
    fn independently_classifies_synthetic_wav_and_suppresses_private_fields() {
        let (wav, mut record) = fixture(Some(NOTICE));
        let duplicate = record["events"][0].clone();
        record["events"].as_array_mut().unwrap().push(duplicate);
        let result = run_pair(&wav, &record).unwrap();
        assert_eq!(result["declared_reference"], "synthetic");
        assert_eq!(result["counts"]["matches"], 1);
        assert_eq!(result["counts"]["duplicate_reference"], 1);
        for key in [
            "7105000",
            "4800",
            "K1ABC",
            "N0TEST",
            "sender",
            "payload",
            "recipient",
            "delivery",
            "exchange",
            record["wav_sha256"].as_str().unwrap(),
        ] {
            assert!(!result.to_string().contains(key));
        }
        record["events"] = json!([]);
        let value = run_pair(&wav, &record).unwrap();
        assert_eq!(value["counts"]["linkwise_only"], 1);
    }

    #[test]
    fn dashboards_and_raw_frame_comparisons_remain_distinct() {
        let (wav, mut reference) = fixture(Some(BEACON));
        reference["view"] = json!("beacons");
        reference["events"][0]["event"] =
            json!({"kind":"beacon","sender":"N0TEST","locator":"DN00AA"});
        let value = run_pair(&wav, &reference).unwrap();
        assert_eq!(value["counts"]["matches"], 1);
        assert!(!value.to_string().contains("DN00AA"));
        reference["provenance"] = json!("linkwise_replay");
        reference["view"] = json!("frames");
        assert!(run_pair(&wav, &reference).is_err());
        reference["events"][0]["event"] =
            json!({"kind":"frame","level":2,"control":0,"payload_sha256":digest(&BEACON)});
        let value = run_pair(&wav, &reference).unwrap();
        assert_eq!(value["declared_reference"], "linkwise_replay");
        assert_eq!(value["counts"]["matches"], 1);
        reference["events"][0]["event"]["control"] = json!(128);
        assert_eq!(
            run_pair(&wav, &reference).unwrap()["counts"]["conflicts"],
            1
        );
    }

    #[test]
    fn missing_profile_is_not_a_reference_only_result() {
        let (wav, mut reference) = fixture(None);
        reference["view"] = json!("frames");
        for level in 4..=6 {
            reference["events"][0]["event"] =
                json!({"kind":"frame","level":level,"control":0,"payload_sha256":digest(&BEACON)});
            assert_eq!(
                run_pair(&wav, &reference).unwrap_err(),
                "reference requires a missing receiver profile"
            );
        }
    }

    #[test]
    fn silence_and_missing_context_cannot_establish_a_match() {
        let (wav, reference) = fixture(None);
        let result = run_pair(&wav, &reference).unwrap();
        assert_eq!(result["counts"]["reference_only"], 1);
        assert_eq!(result["counts"]["matches"], 0);
        let (wav, reference) = fixture(Some(BEACON));
        let result = run_pair(&wav, &reference).unwrap();
        assert_eq!(result["counts"]["outside_view"], 1);
        assert_eq!(result["counts"]["matches"], 0);
    }

    #[test]
    fn rejects_mismatched_or_malformed_evidence_without_echoing_it() {
        let (wav, reference) = fixture(None);
        for (key, value) in [
            ("wav_sha256", json!("0".repeat(64))),
            ("continuous", json!(false)),
            ("dial_hz", json!(7_105_750)),
            ("sample_count", json!(10)),
            ("sample_rate_hz", json!(44100)),
            ("mode", json!("LSB")),
            ("bw", json!(2300)),
            ("provenance", json!("K1ABC")),
            ("gaps", json!([1])),
            (
                "events",
                json!([{"start":9600,"event":{"kind":"beacon","sender":"K1ABC","locator":"DN00AA"}}]),
            ),
            (
                "events",
                json!([{"start":100,"event":{"kind":"vmail_waiting","sender":"K1ABC","recipient":"K1ABC"}}]),
            ),
        ] {
            let mut bad = reference.clone();
            bad[key] = value;
            let err = run_pair(&wav, &bad).unwrap_err();
            assert!(!err.contains("K1ABC"));
        }
        let truncated = &wav[..wav.len() - 4];
        let mut updated = reference;
        updated["wav_sha256"] = json!(digest(truncated));
        assert!(run_pair(truncated, &updated).is_err());
    }

    #[test]
    fn both_sides_must_have_one_timing_candidate_even_when_the_content_matches() {
        let events = |times: &[u64]| {
            times
                .iter()
                .map(|n| Timed {
                    start: *n,
                    event: Event::Beacon {
                        sender: "N0TEST".into(),
                        locator: "DN00AA".into(),
                    },
                })
                .collect::<Vec<_>>()
        };
        let mut counts = Counts::default();
        reconcile(
            &events(&[0, 10, 30, 31, 80, 100]),
            &events(&[1, 9, 11, 30, 90]),
            1,
            &mut counts,
        );
        assert_eq!(counts.matches, 1);
        assert_eq!(counts.ambiguous_linkwise, 3);
        assert_eq!(counts.ambiguous_reference, 3);
        assert_eq!(counts.linkwise_only, 2);
        assert_eq!(counts.reference_only, 1);
    }
}
