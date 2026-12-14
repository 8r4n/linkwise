//! Offline WAV replay for the bench receiver.

use std::{
    error::Error,
    io::{BufReader, Read},
    ops::Range,
    path::Path,
};

use hound::{SampleFormat, WavReader};
use linkwise::modem::{
    bw500,
    receiver::{ReceivedFrame, Receiver, Reception, VaracObservation},
    waveform::BurstDetector,
};
use serde::Serialize;

#[derive(Serialize)]
pub(crate) struct Report {
    sample_rate_hz: u32,
    #[serde(skip_serializing_if = "Option::is_none")]
    bandwidth_hz: Option<u16>,
    sample_count: u32,
    burst_candidates: Vec<Range<u64>>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub(crate) bw500_data_frames: Option<Vec<FrameReport>>,
    #[serde(skip_serializing_if = "Option::is_none")]
    truncated_energy_candidates: Option<usize>,
    #[serde(skip_serializing_if = "Option::is_none")]
    wide_data_frames: Option<Vec<FrameReport>>,
}

#[derive(Serialize)]
pub(crate) struct FrameReport {
    level: u8,
    samples: Range<u64>,
    pub(crate) payload_hex: String,
    control: u8,
    #[serde(skip_serializing_if = "Option::is_none")]
    varac: Option<VaracObservation>,
}

impl FrameReport {
    pub(crate) fn from_frame(decoded: ReceivedFrame, bandwidth: u16) -> Self {
        Self {
            varac: if bandwidth == 500 {
                decoded.varac_observation()
            } else {
                None
            },
            level: decoded.level,
            samples: decoded.samples,
            payload_hex: decoded
                .frame
                .payload
                .iter()
                .map(|byte| format!("{byte:02x}"))
                .collect(),
            control: decoded.frame.control,
        }
    }
}

pub(crate) fn analyze(path: &Path, decode: bool) -> Result<Report, Box<dyn Error>> {
    analyze_bandwidth(path, decode.then_some(500))
}

pub(crate) fn analyze_bandwidth(
    path: &Path,
    bandwidth: Option<u16>,
) -> Result<Report, Box<dyn Error>> {
    let input: Box<dyn Read> = if path == Path::new("-") {
        Box::new(std::io::stdin().lock())
    } else {
        Box::new(std::fs::File::open(path)?)
    };
    let mut wav = WavReader::new(BufReader::new(input))?;
    let spec = wav.spec();
    if spec.channels != 1 || spec.sample_rate == 0 {
        return Err("expected a mono WAV with a nonzero sample rate".into());
    }
    if bandwidth.is_some() && spec.sample_rate != bw500::SAMPLE_RATE_HZ {
        return Err("DATA decoding requires a 48 kHz mono WAV".into());
    }

    let mut report = Report {
        sample_rate_hz: spec.sample_rate,
        bandwidth_hz: bandwidth,
        wide_data_frames: None,
        sample_count: wav.duration(),
        burst_candidates: Vec::new(),
        bw500_data_frames: None,
        truncated_energy_candidates: None,
    };
    let mut detector = BurstDetector::new(spec.sample_rate);
    let samples: Box<dyn Iterator<Item = Result<f32, hound::Error>>> =
        match (spec.sample_format, spec.bits_per_sample) {
            (SampleFormat::Int, 16) => Box::new(
                wav.samples::<i16>()
                    .map(|sample| sample.map(|value| f32::from(value) / 32768.0)),
            ),
            (SampleFormat::Float, 32) => Box::new(wav.samples::<f32>()),
            _ => return Err("expected 16-bit PCM or 32-bit float WAV samples".into()),
        };

    let mut block = [0.0; 1024];
    let mut filled = 0;
    let mut receiver = bandwidth.map(receiver_for_bandwidth).transpose()?;
    let mut receptions = Vec::new();
    for sample in samples {
        let sample = sample?;
        if !sample.is_finite() {
            return Err("WAV contains a non-finite sample".into());
        }
        block[filled] = sample;
        filled += 1;
        if filled == block.len() {
            detector.push(&block, |burst| report.burst_candidates.push(burst));
            if let Some(receiver) = &mut receiver {
                receiver.push(&block, |event| receptions.push(event))?;
            }
            filled = 0;
        }
    }
    detector.push(&block[..filled], |burst| {
        report.burst_candidates.push(burst)
    });
    detector.finish(|burst| report.burst_candidates.push(burst));
    if let (Some(mut receiver), Some(bandwidth)) = (receiver, bandwidth) {
        receiver.push(&block[..filled], |event| receptions.push(event))?;
        receiver.finish(|event| receptions.push(event));
        let truncated = receptions.iter().filter(|event| event.truncated).count();
        if truncated != 0 {
            report.truncated_energy_candidates = Some(truncated);
        }
        let frames = Some(
            receptions
                .into_iter()
                .flat_map(|event: Reception| event.frames)
                .map(|decoded| FrameReport::from_frame(decoded, bandwidth))
                .collect(),
        );
        if bandwidth == 500 {
            report.bw500_data_frames = frames;
        } else {
            report.wide_data_frames = frames;
        }
    }
    Ok(report)
}

pub(crate) fn configured_receiver() -> Result<Receiver, Box<dyn Error>> {
    receiver_for_bandwidth(500)
}

fn receiver_for_bandwidth(bandwidth: u16) -> Result<Receiver, Box<dyn Error>> {
    use linkwise::modem::control::Bandwidth;
    let tone_profile = std::env::var_os("LINKWISE_TONE_PROFILE")
        .or_else(|| std::env::var_os("LINKWISE_BW500_TONE_PROFILE"))
        .map(std::fs::read_to_string)
        .transpose()?;
    if bandwidth != 500 {
        let wide = match bandwidth {
            2300 => Bandwidth::Hz2300,
            2750 => Bandwidth::Hz2750,
            _ => return Err("bandwidth must be 500, 2300 or 2750 Hz".into()),
        };
        return Ok(Receiver::wide(wide, tone_profile.as_deref())?);
    }
    let receiver = match std::env::var_os("LINKWISE_BW500_PROFILE") {
        None => Receiver::new(),
        Some(path) => {
            let json = std::fs::read_to_string(path)?;
            let waveform = linkwise::modem::bw500_waveform::Waveform::from_json(&json)
                .map_err(|error| std::io::Error::new(std::io::ErrorKind::InvalidData, error))?;
            Receiver::with_level4(waveform)
        }
    };
    let receiver = receiver
        .with_pilot_acquisition()
        .with_high_ofdm(500)
        .ok_or("unsupported OFDM geometry")?;
    if let Some(json) = tone_profile {
        Ok(receiver.with_tone_acquisition(&json)?)
    } else {
        Ok(receiver)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn varac_notice_survives_pcm_and_wav_without_creating_an_exchange() {
        let frame = bw500::Frame {
            payload: vec![
                80, 57, 181, 5, 77, 64, 0, 183, 1, 8, 48, 0, 242, 156, 218, 15, 191, 20, 0, 0, 0, 0,
            ],
            control: 0,
        };
        let mut audio = vec![0.; 4800];
        audio.extend(bw500::synthesize(bw500::Level::Two, &[frame]).unwrap());
        audio.extend(vec![0.; 4800]);
        let mut receiver = Receiver::new();
        let mut frames = Vec::new();
        let mut emit = |event: Reception| {
            let mut bytes = Vec::new();
            crate::write_reception(&mut bytes, event).unwrap();
            let value: serde_json::Value = serde_json::from_slice(&bytes).unwrap();
            frames.extend_from_slice(value["bw500_data_frames"].as_array().unwrap());
        };
        for chunk in audio.chunks(4096) {
            receiver.push(chunk, &mut emit).unwrap();
        }
        receiver.finish(emit);
        assert_eq!(frames.len(), 1);
        assert_eq!(
            frames[0]["varac"],
            json!({
                "kind": "vmail_waiting", "sender": "K1ABC", "recipient": "N0TEST"
            })
        );
        assert_eq!(
            frames[0]["payload_hex"],
            "5039b5054d4000b701083000f29cda0fbf1400000000"
        );
        let root = tempfile::tempdir().unwrap();
        let path = root.path().join("notice.wav");
        let mut wav = hound::WavWriter::create(
            &path,
            hound::WavSpec {
                channels: 1,
                sample_rate: 48_000,
                bits_per_sample: 32,
                sample_format: SampleFormat::Float,
            },
        )
        .unwrap();
        for x in audio {
            wav.write_sample(x).unwrap();
        }
        wav.finalize().unwrap();
        let report = analyze(&path, true).unwrap();
        assert_eq!(
            json!(report)["bw500_data_frames"][0]["varac"],
            frames[0]["varac"]
        );
    }

    #[test]
    fn other_formats_keep_the_original_fields() {
        for bandwidth in [500, 2300, 2750] {
            let frame = ReceivedFrame {
                level: 2,
                samples: 50..75,
                frame: bw500::Frame {
                    payload: vec![0x50, 0],
                    control: 0,
                },
            };
            assert_eq!(
                json!(FrameReport::from_frame(frame, bandwidth)),
                json!({
                    "level": 2, "samples": {"start": 50, "end": 75},
                    "payload_hex": "5000", "control": 0
                })
            );
        }
    }
}
