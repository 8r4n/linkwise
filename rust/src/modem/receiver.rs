//! Bounded, chunk-independent receive worker for 48 kHz sound-card audio.
//! Pilot and reference-symbol scanners recover tone and OFDM bursts. Energy
//! candidates also feed the wide index modes and measured narrow level 4.
//! Run DSP outside the audio callback.

mod varac;

use std::{collections::VecDeque, ops::Range};

use super::{
    bw500, bw500_ofdm, bw500_tone, bw500_waveform::Waveform, control::Bandwidth, ofdm,
    waveform::BurstDetector, wide_level4,
};

const WINDOW: usize = bw500::SAMPLE_RATE_HZ as usize / 100;
const CAPACITY: usize = bw500::SAMPLE_RATE_HZ as usize * 30;

#[derive(Debug)]
pub struct ReceivedFrame {
    pub level: u8,
    /// Absolute, half-open positions in the input stream.
    pub samples: Range<u64>,
    pub frame: bw500::Frame,
}

/// Passive observations. A waiting notice does not imply acceptance or delivery.
#[derive(Debug, PartialEq, Eq, serde::Serialize)]
#[serde(tag = "kind", rename_all = "snake_case")]
pub enum VaracObservation {
    /// The locator comes from this frame. No position is inferred for other frames.
    Beacon {
        sender: String,
        locator: String,
    },
    VmailWaiting {
        sender: String,
        recipient: String,
    },
}

impl ReceivedFrame {
    fn from_wire(level: u8, samples: Range<u64>, wire: &[u8]) -> Self {
        let control = wire.len() - 3; // One control byte followed by the two CRC bytes.
        Self {
            level,
            samples,
            frame: bw500::Frame {
                payload: wire[..control].to_vec(),
                control: wire[control],
            },
        }
    }

    /// Recover the generic KISS payload from the measured 20-character
    /// BW500 level-2 broadcast form. The receiver has already checked its CRC.
    pub fn kiss_generic_payload(&self) -> Option<[u8; 20]> {
        let [0x21, packed @ .., 0x14, _, 0] = self.frame.payload.as_slice() else {
            return None;
        };
        if self.level != 2
            || !matches!(self.frame.control, 0x00 | 0x40 | 0x80)
            || packed.len() != 18
            || packed[17] & 0x0f != 0x0f
        {
            return None;
        }
        // Characters are seven bits, most-significant bit first.
        Some(std::array::from_fn(|index| {
            let bit = index * 7;
            let byte = bit / 8;
            let pair = u16::from_be_bytes([packed[byte], *packed.get(byte + 1).unwrap_or(&0)]);
            ((pair >> (9 - bit % 8)) & 0x7f) as u8
        }))
    }
}

#[derive(Debug)]
pub struct Reception {
    pub candidate: Range<u64>,
    /// The candidate began before retained audio. No partial payload is emitted.
    pub truncated: bool,
    pub frames: Vec<ReceivedFrame>,
}

impl Reception {
    fn from_frame(frame: ReceivedFrame) -> Self {
        Self {
            candidate: frame.samples.clone(),
            truncated: false,
            frames: vec![frame],
        }
    }

    fn from_burst(level: u8, samples: Range<u64>, wires: Vec<Vec<u8>>) -> Self {
        let frames = wires
            .iter()
            .map(|wire| ReceivedFrame::from_wire(level, samples.clone(), wire))
            .collect();
        Self {
            candidate: samples,
            truncated: false,
            frames,
        }
    }

    fn from_wire(level: u8, samples: Range<u64>, wire: &[u8]) -> Self {
        Self::from_frame(ReceivedFrame::from_wire(level, samples, wire))
    }
}

#[derive(Debug, thiserror::Error, PartialEq, Eq)]
pub enum ReceiveError {
    #[error("audio contains a non-finite sample")]
    NonFiniteSample,
    #[error("audio stream position overflow")]
    PositionOverflow,
    #[error("multiple DATA bursts in one cable record")]
    MultipleFrames,
}

/// Searches an isolated 48 kHz mono cable record for one level-5, 6 or 7 DATA
/// frame. Each record has its own timing origin and may include capture silence.
pub struct Bw500HighSpeedDecoder {
    tone: bw500_tone::acquisition::Scan,
    ofdm: bw500_ofdm::acquisition::Scan,
}

impl Bw500HighSpeedDecoder {
    pub fn from_json(profile: &str) -> Result<Self, &'static str> {
        Ok(Self {
            tone: bw500_tone::acquisition::Scan::from_json(profile)?,
            ofdm: bw500_ofdm::acquisition::Scan::new(),
        })
    }

    /// Empty scanner histories give each record independent timing and EOF.
    /// Their clones share the prepared waveforms, permutations and mixer tables.
    pub fn decode_record(&self, samples: &[f32]) -> Result<Option<ReceivedFrame>, ReceiveError> {
        if samples.iter().any(|sample| !sample.is_finite()) {
            return Err(ReceiveError::NonFiniteSample);
        }
        let mut result = Ok(None);
        let mut accept = |level, range, wire: &[u8]| {
            result = if matches!(result, Ok(None)) {
                Ok(Some(ReceivedFrame::from_wire(level, range, wire)))
            } else {
                Err(ReceiveError::MultipleFrames)
            };
        };
        if samples.len() >= bw500_tone::Level::Six.burst_samples() {
            self.tone.clone().finish(samples, 0, |level, range, wire| {
                accept(level.number(), range, &wire);
            });
        }
        if samples.len() >= bw500_ofdm::BURST_SAMPLES {
            self.ofdm.clone().finish(samples, 0, |range, wire| {
                accept(7, range, &wire);
            });
        }
        result
    }
}

/// Accepts normalized, 48 kHz mono audio. Memory is capped at 30 seconds.
/// Invalid chunks are rejected before any state is changed. Discontinuous
/// capture must start a new receiver rather than splice separated samples.
pub struct Receiver {
    detector: BurstDetector,
    audio: VecDeque<f32>,
    position: u64,
    capacity: usize,
    level4: Option<Waveform>,
    wide: Option<Box<WideIndex>>,
    high_ofdm: Option<Box<ofdm::Scan>>,
    pilot_scan: Option<bw500::scan::Scan>,
    tone_scan: Option<Box<bw500_tone::acquisition::Scan>>,
    ofdm_scan: Option<Box<bw500_ofdm::acquisition::Scan>>,
}

pub(crate) struct WideIndex {
    level1: wide_level4::FloorWaveform,
    level2: wide_level4::RobustWaveform,
    level3: wide_level4::LowerWaveform,
    level4: wide_level4::Waveform,
}

impl WideIndex {
    pub(crate) fn new(bandwidth: Bandwidth) -> Option<Self> {
        Some(Self {
            level1: wide_level4::FloorWaveform::new_level1(bandwidth)?,
            level2: wide_level4::RobustWaveform::new_level2(bandwidth)?,
            level3: wide_level4::LowerWaveform::new_level3(bandwidth)?,
            level4: wide_level4::Waveform::new(bandwidth)?,
        })
    }

    pub(crate) fn synthesize(&self, n: u8, wire: &[u8], state: u32) -> Option<Vec<f32>> {
        let mut lead = wide_level4::Lead::from_state(state)?;
        match n {
            1 => self.level1.synthesize(wire.try_into().ok()?, &mut lead),
            2 => self.level2.synthesize(wire.try_into().ok()?, &mut lead),
            3 => self.level3.synthesize(wire.try_into().ok()?, &mut lead),
            4 => self.level4.synthesize(wire.try_into().ok()?, &mut lead),
            _ => None,
        }
    }

    pub(crate) fn decode(
        &self,
        audio: &[f32],
        range: Range<usize>,
        base: u64,
    ) -> Option<ReceivedFrame> {
        fn recover<const N: usize, const C: usize>(
            profile: &wide_level4::IndexWaveform<N, C>,
            level: u8,
            audio: &[f32],
            range: Range<usize>,
            base: u64,
        ) -> Option<ReceivedFrame> {
            let (samples, wire) = profile.decode_located(audio, range)?;
            Some(ReceivedFrame::from_wire(
                level,
                base + samples.start as u64..base + samples.end as u64,
                &wire,
            ))
        }
        recover(&self.level4, 4, audio, range.clone(), base)
            .or_else(|| recover(&self.level3, 3, audio, range.clone(), base))
            .or_else(|| recover(&self.level2, 2, audio, range.clone(), base))
            .or_else(|| recover(&self.level1, 1, audio, range, base))
    }
}

impl Default for Receiver {
    fn default() -> Self {
        Self::new()
    }
}

impl Receiver {
    pub fn new() -> Self {
        Self {
            detector: BurstDetector::new(bw500::SAMPLE_RATE_HZ),
            audio: VecDeque::new(),
            position: 0,
            capacity: CAPACITY,
            level4: None,
            wide: None,
            high_ofdm: None,
            pilot_scan: None,
            tone_scan: None,
            ofdm_scan: None,
        }
    }

    pub fn with_level4(waveform: Waveform) -> Self {
        Self {
            level4: Some(waveform),
            ..Self::new()
        }
    }

    /// Search continuously for level 1–3 pilot patterns. Level 4 retains
    /// the burst detector while its separate acquisition path is qualified.
    pub fn with_pilot_acquisition(mut self) -> Self {
        self.pilot_scan = Some(bw500::scan::Scan::new());
        self
    }

    /// Search for level-5 and level-6 tones using their measured pulse profiles.
    pub fn with_tone_acquisition(mut self, profile: &str) -> Result<Self, &'static str> {
        self.tone_scan = Some(Box::new(bw500_tone::acquisition::Scan::from_json(profile)?));
        Ok(self)
    }

    /// Search for the level-7 OFDM reference in continuous 48 kHz audio.
    pub fn with_ofdm_acquisition(mut self) -> Self {
        if self.high_ofdm.is_none() {
            self.ofdm_scan = Some(Box::new(bw500_ofdm::acquisition::Scan::new()));
        }
        self
    }

    /// Add acquisition for the differential and coherent higher OFDM rates.
    pub fn with_high_ofdm(mut self, bandwidth_hz: u16) -> Option<Self> {
        let levels: Vec<_> = match bandwidth_hz {
            500 => (7..=13).collect(),
            2300 => (10..=14).collect(),
            2750 => (11..=14).collect(),
            _ => return None,
        };
        self.high_ofdm = Some(Box::new(ofdm::Scan::new(bandwidth_hz, &levels)?));
        self.ofdm_scan = None;
        Some(self)
    }

    /// Build a wide receiver. The optional measured pulses enable tone DATA.
    pub fn wide(bandwidth: Bandwidth, tone_profile: Option<&str>) -> Result<Self, &'static str> {
        let hz = match bandwidth {
            Bandwidth::Hz2300 => 2300,
            Bandwidth::Hz2750 => 2750,
            _ => return Err("expected a wide bandwidth"),
        };
        let mut receiver = Self::new()
            .with_high_ofdm(hz)
            .ok_or("unsupported OFDM geometry")?;
        receiver.wide = Some(Box::new(
            WideIndex::new(bandwidth).ok_or("unsupported index profile")?,
        ));
        if let Some(profile) = tone_profile {
            receiver.tone_scan = Some(Box::new(bw500_tone::acquisition::Scan::for_bandwidth(
                hz, profile,
            )?));
        }
        Ok(receiver)
    }

    pub fn push(
        &mut self,
        samples: &[f32],
        mut report: impl FnMut(Reception),
    ) -> Result<(), ReceiveError> {
        if samples.iter().any(|sample| !sample.is_finite()) {
            return Err(ReceiveError::NonFiniteSample);
        }
        self.position
            .checked_add(samples.len() as u64)
            .ok_or(ReceiveError::PositionOverflow)?;
        // Bound each detector step so a large input chunk cannot evict a
        // completed burst before its callback is processed.
        for block in samples.chunks(WINDOW) {
            let discard = (self.audio.len() + block.len()).saturating_sub(self.capacity);
            self.audio.drain(..discard);
            self.audio.extend(block);
            self.position += block.len() as u64;
            let base = self.position - self.audio.len() as u64;
            if let Some(scan) = &mut self.pilot_scan {
                scan.push(self.audio.make_contiguous(), base, |frame| {
                    report(Reception::from_frame(frame))
                });
            }
            if let Some(scan) = &mut self.tone_scan {
                scan.push(
                    self.audio.make_contiguous(),
                    base,
                    |level, samples, wire| {
                        report(Reception::from_wire(level.number(), samples, &wire));
                    },
                );
            }
            if let Some(scan) = &mut self.ofdm_scan {
                scan.push(self.audio.make_contiguous(), base, |samples, wire| {
                    report(Reception::from_wire(7, samples, &wire));
                });
            }
            if let Some(scan) = &mut self.high_ofdm {
                scan.push(
                    self.audio.make_contiguous(),
                    base,
                    |level, samples, wires| {
                        report(Reception::from_burst(level, samples, wires));
                    },
                );
            }
            let mut candidates = Vec::new();
            self.detector.push(block, |range| candidates.push(range));
            for candidate in candidates {
                report(self.decode(candidate));
            }
        }
        Ok(())
    }

    /// Flushes a final partial window and candidate, consuming this stream.
    pub fn finish(mut self, mut report: impl FnMut(Reception)) {
        let base = self.position - self.audio.len() as u64;
        if let Some(scan) = &mut self.pilot_scan {
            scan.finish(self.audio.make_contiguous(), base, |frame| {
                report(Reception::from_frame(frame))
            });
        }
        if let Some(scan) = &mut self.tone_scan {
            scan.finish(
                self.audio.make_contiguous(),
                base,
                |level, samples, wire| {
                    report(Reception::from_wire(level.number(), samples, &wire));
                },
            );
        }
        if let Some(scan) = &mut self.ofdm_scan {
            scan.finish(self.audio.make_contiguous(), base, |samples, wire| {
                report(Reception::from_wire(7, samples, &wire));
            });
        }
        if let Some(scan) = &mut self.high_ofdm {
            scan.finish(
                self.audio.make_contiguous(),
                base,
                |level, samples, wires| {
                    report(Reception::from_burst(level, samples, wires));
                },
            );
        }
        let detector = std::mem::replace(
            &mut self.detector,
            BurstDetector::new(bw500::SAMPLE_RATE_HZ),
        );
        detector.finish(|candidate| report(self.decode(candidate)));
    }

    fn decode(&mut self, candidate: Range<u64>) -> Reception {
        let base = self.position - self.audio.len() as u64;
        let truncated = candidate.start < base;
        let frames = if truncated {
            Vec::new()
        } else {
            let range = (candidate.start - base) as usize..(candidate.end - base) as usize;
            if let Some(wide) = &self.wide {
                let frames = wide
                    .decode(self.audio.make_contiguous(), range, base)
                    .into_iter()
                    .collect();
                return Reception {
                    candidate,
                    truncated,
                    frames,
                };
            }
            let mut frames: Vec<_> = if self.pilot_scan.is_some() {
                Vec::new()
            } else {
                bw500::decode_burst(self.audio.make_contiguous(), range.clone())
            }
            .into_iter()
            .map(|decoded| ReceivedFrame {
                level: decoded.level.number(),
                samples: base + decoded.samples.start as u64..base + decoded.samples.end as u64,
                frame: decoded.frame,
            })
            .collect();
            if frames.is_empty()
                && let Some(waveform) = &self.level4
                && let Some(decoded) = waveform.decode(self.audio.make_contiguous(), range)
            {
                frames.push(ReceivedFrame {
                    level: 4,
                    samples: base + decoded.samples.start as u64..base + decoded.samples.end as u64,
                    frame: bw500::Frame {
                        payload: decoded.frame[..43].to_vec(),
                        control: decoded.frame[43],
                    },
                });
            }
            frames
        };
        Reception {
            candidate,
            truncated,
            frames,
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn unpacks_the_measured_generic_kiss_payload() {
        let mut frame = ReceivedFrame {
            level: 2,
            samples: 0..0,
            frame: bw500::Frame {
                control: 0x80,
                payload: vec![
                    0x21, 0x83, 0x0a, 0x1c, 0x48, 0xb1, 0xa3, 0xc8, 0x93, 0x2a, 0x5c, 0xc9, 0xb3,
                    0xa7, 0xd0, 0xa3, 0x4a, 0x9d, 0x4f, 0x14, 0, 0,
                ],
            },
        };
        for control in [0x00, 0x40, 0x80] {
            frame.frame.control = control;
            assert_eq!(frame.kiss_generic_payload(), Some(*b"ABCDEFGHIJKLMNOPQRST"));
        }
        frame.frame.control = 0x42;
        assert_eq!(frame.kiss_generic_payload(), None);
        frame.frame.control = 0x40;
        frame.frame.payload[18] &= 0xf0;
        assert_eq!(frame.kiss_generic_payload(), None);
    }

    #[test]
    fn streaming_frames_keep_absolute_positions_across_chunk_boundaries() {
        let frame = bw500::Frame {
            payload: vec![0x5a; 9],
            control: 0x99,
        };
        let burst = bw500::synthesize(bw500::Level::One, std::slice::from_ref(&frame)).unwrap();
        let mut audio = vec![0.0; 3217];
        audio.extend(&burst);
        audio.extend(vec![0.0; 2048]);
        audio.extend(&burst);
        for size in [127, 480, 1024, audio.len()] {
            let mut receiver = Receiver::new();
            let mut receptions = Vec::new();
            for block in audio.chunks(size) {
                receiver
                    .push(block, |event| receptions.push(event))
                    .unwrap();
            }
            receiver.finish(|event| receptions.push(event));
            assert_eq!(receptions.len(), 2);
            for (i, reception) in receptions.iter().enumerate() {
                assert!(!reception.truncated);
                assert_eq!(reception.frames.len(), 1);
                assert_eq!(reception.frames[0].frame, frame);
                let expected = 3217 + i * (burst.len() + 2048) + 4096;
                assert!(reception.frames[0].samples.start.abs_diff(expected as u64) <= 32);
            }
        }
    }

    #[test]
    fn rejects_nonfinite_chunks_without_advancing_and_bounds_retention() {
        let mut receiver = Receiver::new();
        assert_eq!(
            receiver.push(&[0.0, f32::NAN], |_| panic!()),
            Err(ReceiveError::NonFiniteSample)
        );
        assert_eq!(receiver.position, 0);
        receiver.capacity = WINDOW * 4;
        let mut events = Vec::new();
        receiver
            .push(&vec![0.5; WINDOW * 10], |event| events.push(event))
            .unwrap();
        assert!(receiver.audio.len() <= receiver.capacity);
        receiver
            .push(&[0.0; WINDOW], |event| events.push(event))
            .unwrap();
        assert_eq!(events.len(), 1);
        assert!(events[0].truncated);
        assert!(events[0].frames.is_empty());
    }

    #[test]
    fn recovers_after_retained_history_wraps_and_rejects_nonframes() {
        let frame = bw500::Frame {
            payload: vec![0xa5; 9],
            control: 0x99,
        };
        let burst = bw500::synthesize(bw500::Level::One, std::slice::from_ref(&frame)).unwrap();
        let mut receiver = Receiver::new();
        receiver.capacity = burst.len() + 4 * WINDOW;
        let mut events = Vec::new();
        let silence = vec![0.0; receiver.capacity * 2];
        receiver
            .push(&silence, |_| panic!("silence is not a frame"))
            .unwrap();
        receiver.push(&burst, |event| events.push(event)).unwrap();
        receiver
            .push(&[0.0; WINDOW * 2], |event| events.push(event))
            .unwrap();
        assert_eq!(events.len(), 1);
        assert_eq!(events[0].frames.len(), 1);
        assert_eq!(events[0].frames[0].frame, frame);
        assert!(events[0].frames[0].samples.start >= silence.len() as u64);
        // Signal energy alone must never be reported as a decoded frame.
        receiver
            .push(&vec![0.25; burst.len()], |event| events.push(event))
            .unwrap();
        receiver.finish(|event| events.push(event));
        assert_eq!(events.len(), 2);
        assert!(events[1].frames.is_empty());
    }

    #[test]
    fn ofdm_acquisition_keeps_absolute_ranges_after_history_wrap() {
        let mut wire = [0x5a; bw500_ofdm::FRAME_BYTES];
        let body_len = wire.len() - 2;
        wire[body_len - 1] = 0x99;
        let crc = crate::modem::coding::crc(&wire[..body_len]);
        wire[body_len..].copy_from_slice(&crc.to_be_bytes());
        let burst = bw500_ofdm::Waveform::new().synthesize(&wire, 37).unwrap();
        let mut receiver = Receiver::new().with_ofdm_acquisition();
        receiver.capacity = burst.len() + 4608;
        let leading = receiver.capacity * 2 + 79;
        receiver
            .push(&vec![0.0; leading], |_| {
                panic!("unexpected event in silence")
            })
            .unwrap();
        let mut found = Vec::new();
        let mut record = |reception: Reception| found.extend(reception.frames);
        receiver.push(&burst, &mut record).unwrap();
        receiver.push(&[0.0; 2048], &mut record).unwrap();
        receiver.finish(record);

        let [frame] = found.as_slice() else {
            panic!("expected one recovered frame, got {found:?}")
        };
        assert_eq!(frame.level, 7);
        assert_eq!(frame.frame.payload, wire[..body_len - 1]);
        assert_eq!(frame.frame.control, 0x99);
        assert!(frame.samples.start.abs_diff(leading as u64) <= 128);
        assert_eq!(frame.samples.end - frame.samples.start, burst.len() as u64);
    }
}
