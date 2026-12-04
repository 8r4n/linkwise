//! Prepared DATA waveforms for connected, radio-free cable exchanges.

use super::{
    bw500, bw500_tone, bw500_waveform, coding,
    control::Bandwidth,
    ofdm,
    receiver::{ReceiveError, WideIndex},
    waveform::BurstDetector,
};

enum Base {
    Narrow(Box<bw500_waveform::Waveform>),
    Wide(Box<WideIndex>),
}

/// One isolated cable burst may contain two ordered level-13 DATA blocks.
pub type DecodedBurst = (u8, Vec<bw500::Frame>);

/// Keeps transforms and measured filters for one configured channel bandwidth.
pub struct Codecs {
    base: Base,
    hz: u16,
    tones: Vec<(bw500_tone::Level, bw500_tone::Waveform)>,
    ofdm: Vec<(u8, ofdm::Waveform)>,
    tone_scan: bw500_tone::acquisition::Scan,
    ofdm_scan: ofdm::Scan,
}

impl Codecs {
    pub fn from_narrow_json(grid: &str, tone: &str) -> Result<Self, String> {
        Self::prepare(
            500,
            Base::Narrow(Box::new(bw500_waveform::Waveform::from_json(grid)?)),
            tone,
        )
    }

    pub fn wide(bandwidth: Bandwidth, tone: &str) -> Result<Self, String> {
        let hz = match bandwidth {
            Bandwidth::Hz2300 => 2300,
            Bandwidth::Hz2750 => 2750,
            Bandwidth::Hz500 => return Err("expected a wide bandwidth".into()),
        };
        let grid = WideIndex::new(bandwidth).ok_or("unsupported index profile")?;
        Self::prepare(hz, Base::Wide(Box::new(grid)), tone)
    }

    fn prepare(hz: u16, base: Base, profile: &str) -> Result<Self, String> {
        let tones = (5..=10)
            .filter_map(|n| bw500_tone::Level::new(hz, n))
            .map(|level| bw500_tone::Waveform::from_json(level, profile).map(|wave| (level, wave)))
            .collect::<Result<_, _>>()?;
        let levels = match hz {
            500 => 7..=13,
            2300 => 10..=14,
            _ => 11..=14,
        };
        let levels: Vec<_> = levels.collect();
        let ofdm = levels
            .iter()
            .map(|&n| ofdm::Waveform::new(hz, n).map(|w| (n, w)))
            .collect::<Option<_>>()
            .ok_or("unsupported OFDM geometry")?;
        Ok(Self {
            hz,
            base,
            tones,
            ofdm,
            tone_scan: bw500_tone::acquisition::Scan::for_bandwidth(hz, profile)?,
            ofdm_scan: ofdm::Scan::new(hz, &levels).ok_or("unsupported OFDM geometry")?,
        })
    }

    pub fn max_level(&self) -> u8 {
        if self.hz == 500 { 13 } else { 14 }
    }

    /// Number of lead-generator advances for one FEC block in this mode.
    pub fn lead_draws(&self, level: u8) -> Option<usize> {
        if (1..=3).contains(&level) {
            // The narrow index renderer uses fixed acquisition tones, the
            // underlying per-session random sequence for these leads is unknown.
            return Some(if self.hz == 500 {
                0
            } else {
                usize::from(level) * 2
            });
        }
        if level == 4 {
            return Some(if self.hz == 500 { 18 } else { 12 });
        }
        if let Some(mode) = bw500_tone::Level::new(self.hz, level) {
            return Some(mode.lead_draws());
        }
        match (self.hz, level) {
            (500, 7..=11) => Some(44),
            (500, 12..=13) => Some(55),
            (2300, 10..=14) => Some(196),
            (2750, 11..=14) => Some(236),
            _ => None,
        }
    }

    pub fn synthesize(&self, level: u8, wire: &[u8], lead: u32) -> Option<Vec<f32>> {
        self.synthesize_burst(level, &[wire], lead)
    }

    pub fn synthesize_burst(&self, level: u8, wires: &[&[u8]], lead: u32) -> Option<Vec<f32>> {
        if let Some((_, wave)) = self.ofdm.iter().find(|(n, _)| *n == level) {
            return wave.synthesize(wires, lead);
        }
        let [frame] = wires else {
            return None;
        };
        if level <= 4 {
            return match &self.base {
                Base::Narrow(wave) if level == 4 => {
                    wave.synthesize_with_lead((*frame).try_into().ok()?, lead)
                }
                Base::Narrow(_) => {
                    let mode = match level {
                        1 => bw500::Level::One,
                        2 => bw500::Level::Two,
                        3 => bw500::Level::Three,
                        _ => return None,
                    };
                    let body = frame.get(..frame.len().checked_sub(2)?)?;
                    if frame.get(body.len()..)? != coding::crc(body).to_be_bytes() {
                        return None;
                    }
                    let (&control, payload) = body.split_last()?;
                    bw500::synthesize(
                        mode,
                        &[bw500::Frame {
                            payload: payload.to_vec(),
                            control,
                        }],
                    )
                }
                Base::Wide(indices) => indices.synthesize(level, frame, lead),
            };
        }
        let (_, tone) = self.tones.iter().find(|(mode, _)| mode.number() == level)?;
        tone.synthesize(frame, lead)
    }

    fn aligned(&self, samples: &[f32], expected: u8) -> Option<DecodedBurst> {
        if let Some((_, w)) = self.ofdm.iter().find(|(level, _)| *level == expected) {
            return Some(unpack(expected, w.decode_aligned(samples)?));
        }
        let (_, wave) = self
            .tones
            .iter()
            .find(|(mode, _)| mode.number() == expected && mode.burst_samples() == samples.len())?;
        Some(unpack(expected, [wave.decode_aligned(samples)?]))
    }

    /// Prefer the negotiated mode for nominal, aligned cable records. Padded
    /// records and an unexpected downshift use timing acquisition.
    pub fn decode_burst_at(
        &self,
        samples: &[f32],
        expected: u8,
    ) -> Result<Option<DecodedBurst>, ReceiveError> {
        self.receive(samples, Some(expected))
    }

    pub fn decode_burst(&self, samples: &[f32]) -> Result<Option<DecodedBurst>, ReceiveError> {
        self.receive(samples, None)
    }

    fn receive(
        &self,
        samples: &[f32],
        expected: Option<u8>,
    ) -> Result<Option<DecodedBurst>, ReceiveError> {
        if samples.iter().any(|x| !x.is_finite()) {
            return Err(ReceiveError::NonFiniteSample);
        }
        if samples.len() < 3 * 48_000 {
            return Ok(None);
        }
        if let Some(decoded) = expected.and_then(|n| self.aligned(samples, n)) {
            return Ok(Some(decoded));
        }
        let mut detector = BurstDetector::new(48_000);
        let mut energy = Vec::new();
        detector.push(samples, |r| energy.push(r));
        detector.finish(|r| energy.push(r));
        let mut found = Vec::new();
        for r in &energy {
            let range = r.start as usize..r.end as usize;
            match &self.base {
                Base::Narrow(wave) => {
                    if let Some(frame) = wave.decode(samples, range) {
                        found.push(unpack(4, [frame.frame.to_vec()]));
                    }
                }
                Base::Wide(indices) => {
                    if let Some(frame) = indices.decode(samples, range, 0) {
                        found.push((frame.level, vec![frame.frame]));
                    }
                }
            }
        }
        let mut accept = |burst| found.push(burst);
        self.tone_scan
            .clone()
            .finish(samples, 0, |n, _, wire| accept(unpack(n.number(), [wire])));
        self.ofdm_scan
            .clone()
            .finish(samples, 0, |n, _, wires| accept(unpack(n, wires)));
        if found.is_empty() && matches!(self.base, Base::Narrow(_)) {
            for r in energy {
                for frame in bw500::decode_burst(samples, r.start as usize..r.end as usize) {
                    found.push((frame.level.number(), vec![frame.frame]));
                }
            }
        }
        if found.len() > 1 {
            Err(ReceiveError::MultipleFrames)
        } else {
            Ok(found.pop())
        }
    }
}

fn unpack(level: u8, wires: impl IntoIterator<Item = Vec<u8>>) -> DecodedBurst {
    let frames = wires
        .into_iter()
        .map(|mut wire| {
            wire.truncate(wire.len() - 2);
            let control = wire
                .pop()
                .expect("CRC-checked DATA frame includes a control byte");
            bw500::Frame {
                payload: wire,
                control,
            }
        })
        .collect();
    (level, frames)
}
