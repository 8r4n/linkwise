//! BW2300 and BW2750 setup and index-modulated DATA waveforms.
//!
//! The coding, pilot and allocation rules follow §§3.5 and 01 of Saul St
//! John's published VARA HF protocol measurements.

use std::ops::Range;

use super::{
    coding::{self, Random24},
    control::{self, Bandwidth},
    waveform::{Tone, energy},
};

pub const FRAME_BYTES: usize = 92;
pub const LOWER_FRAME_BYTES: usize = 50;
pub type Waveform = IndexWaveform<FRAME_BYTES, 1484>;
pub const FLOOR_FRAME_BYTES: usize = 12;
pub type FloorWaveform = IndexWaveform<FLOOR_FRAME_BYTES, 300>;
pub const ROBUST_FRAME_BYTES: usize = 25;
pub type RobustWaveform = IndexWaveform<ROBUST_FRAME_BYTES, 612>;
pub type LowerWaveform = IndexWaveform<LOWER_FRAME_BYTES, 816>;
#[cfg(test)]
mod measured {
    include!("wide_allocations.rs");
}
const GRAY: [usize; 16] = [0, 1, 3, 2, 7, 6, 4, 5, 15, 14, 12, 13, 8, 9, 11, 10];

pub struct IndexWaveform<const BYTES: usize, const CELLS: usize> {
    bandwidth: Bandwidth,
    span: usize,
    channel: Vec<usize>,
    turbo: Vec<usize>,
    symbol: usize,
    training: usize,
    training_bits: usize,
    stride: usize,
    bits: usize,
    allocation: Vec<usize>,
    pilots: Vec<Option<usize>>,
    tones: Vec<Tone>,
}

impl Waveform {
    pub fn new(bandwidth: Bandwidth) -> Option<Self> {
        let (first_bin, span) = match bandwidth {
            Bandwidth::Hz2300 => (9, 16),
            Bandwidth::Hz2750 => (6, 20),
            Bandwidth::Hz500 => return None,
        };
        let mut random = Random24(9_947_396);
        let channel = random.permutation(1484);
        let turbo = random.permutation(FRAME_BYTES * 8);
        let allocation: Vec<_> = (0..395).map(|_| random.draw(span)).collect();
        let mut pilots = vec![None; 395];
        for index in 0..24 {
            let column = (279 * index + 263) / 17;
            pilots[column] = Some((allocation[column] + 2 * random.draw(8)) % span);
        }
        let tones = (first_bin..first_bin + span)
            .map(|bin| Tone::new(bin, 512))
            .collect();
        Some(Self {
            bandwidth,
            span,
            channel,
            turbo,
            symbol: 512,
            training: 12,
            training_bits: 4,
            stride: 1,
            bits: 4,
            allocation,
            pilots,
            tones,
        })
    }

    /// Set the lead to the caller's setup position. The session owner can
    /// advance this stream for subsequent DATA bursts.
    pub fn setup_lead(&self, caller: &str) -> Option<Lead> {
        control::lead_stream(self.bandwidth, caller, false).map(Lead)
    }

    /// Initialize the caller's DATA lead after its level-4 setup preamble.
    pub fn caller_data_lead(&self, caller: &str) -> Option<Lead> {
        let mut lead = self.setup_lead(caller)?;
        self.training(&mut lead);
        Some(lead)
    }

    /// Initialize the responder's lead stream, which does not carry setup.
    pub fn responder_lead(&self, caller: &str) -> Option<Lead> {
        control::lead_stream(self.bandwidth, caller, true).map(Lead)
    }
}

impl FloorWaveform {
    pub fn new_level1(bandwidth: Bandwidth) -> Option<Self> {
        Self::lower(bandwidth, 12_600_710, 96, 2, 3)
    }
}

impl LowerWaveform {
    pub fn new_level3(bandwidth: Bandwidth) -> Option<Self> {
        Self::lower(bandwidth, 14_955_604, 402, 6, 4)
    }
}

impl RobustWaveform {
    pub fn new_level2(bandwidth: Bandwidth) -> Option<Self> {
        Self::lower(bandwidth, 7_910_701, 200, 4, 3)
    }
}

impl<const BYTES: usize, const CELLS: usize> IndexWaveform<BYTES, CELLS> {
    fn lower(
        bandwidth: Bandwidth,
        seed: u32,
        info: usize,
        training: usize,
        bits: usize,
    ) -> Option<Self> {
        let floor = training == 2;
        let (first_bin, span) = match (bandwidth, floor) {
            (Bandwidth::Hz2300, true) => (33, 64),
            (Bandwidth::Hz2750, true) => (24, 80),
            (Bandwidth::Hz2300, false) => (17, 32),
            (Bandwidth::Hz2750, false) => (12, 40),
            (Bandwidth::Hz500, _) => return None,
        };
        let symbol = if floor { 2048 } else { 1024 };
        let columns = CELLS / bits + 24;
        let mut random = Random24(seed);
        let channel = random.permutation(CELLS);
        let turbo = random.permutation(info);
        let mut allocation: Vec<_> = (0..columns)
            .map(|col| (1 - col % 2 + 2 * random.draw(span / 2 + 1)) % span)
            .collect();
        let mut pilots = vec![None; columns];
        // The last 24 draws select the fixed pilot bins on this record's comb.
        let class_stride = if bits == 4 { 4 } else { 2 };
        for index in 0..24 {
            let column = if floor {
                (41 * index + 33) / 8
            } else {
                (104 * index + 93) / 11
            };
            allocation[column] = (allocation[column] + class_stride * random.draw(8)) % span;
            pilots[column] = Some(allocation[column]);
        }
        let training_bits = if bandwidth == Bandwidth::Hz2750 {
            bits
        } else {
            4
        };
        Some(Self {
            bandwidth,
            span,
            channel,
            turbo,
            symbol,
            training,
            training_bits,
            stride: 2,
            bits,
            allocation,
            pilots,
            tones: (first_bin..first_bin + span)
                .map(|bin| Tone::new(bin, symbol))
                .collect(),
        })
    }

    fn training(&self, lead: &mut Lead) -> Vec<usize> {
        (1..=self.training)
            .map(|index| {
                (self.allocation[index] + self.stride * lead.0.draw(1 << self.training_bits))
                    % self.span
            })
            .collect()
    }

    /// Render one DATA frame, consuming one training preamble from the lead.
    pub fn synthesize(&self, frame: &[u8; BYTES], lead: &mut Lead) -> Option<Vec<f32>> {
        let coded: [u8; CELLS] = coding::encode_frame(frame, &self.channel, &self.turbo)?;
        let mut groups = coded.chunks_exact(self.bits);
        let mut output = vec![0.0; self.symbol * 2];
        let training = self.training(lead);
        let columns =
            self.allocation
                .iter()
                .zip(self.pilots.iter().copied())
                .map(|(&allocation, pilot)| {
                    if let Some(bin) = pilot {
                        bin
                    } else {
                        let label = groups
                            .next()
                            .unwrap()
                            .iter()
                            .fold(0, |value, &bit| (value << 1) | usize::from(bit));
                        (allocation + self.stride * GRAY[label]) % self.span
                    }
                });
        for bin in training.into_iter().chain(columns) {
            output.extend(
                self.tones[bin]
                    .quadrature
                    .iter()
                    .map(|&(_, sin)| (0.3 * sin) as f32),
            );
        }
        output.resize(output.len() + self.symbol * 2, 0.0);
        Some(output)
    }

    /// Recover a CRC-checked frame from one energy-gated burst. The fixed
    /// pilot columns allow acquisition before the caller's identity is known.
    pub fn decode(&self, audio: &[f32], candidate: Range<usize>) -> Option<[u8; BYTES]> {
        self.decode_located(audio, candidate)
            .map(|(_, frame)| frame)
    }

    /// Returns the recovered interval between the first training symbol and
    /// the end of the final data symbol, excluding synthesis guard silence.
    pub fn decode_located(
        &self,
        audio: &[f32],
        candidate: Range<usize>,
    ) -> Option<(Range<usize>, [u8; BYTES])> {
        if candidate.start >= candidate.end || candidate.end > audio.len() {
            return None;
        }
        let last = audio
            .len()
            .checked_sub((self.training + self.allocation.len()) * self.symbol)?;
        let from = candidate.start.saturating_sub(self.symbol * 2);
        let through = candidate.start.saturating_add(self.symbol * 2).min(last);
        let pilot_score = |start| {
            self.pilots
                .iter()
                .enumerate()
                .filter_map(|(column, &pilot)| Some((column, pilot?)))
                .map(|(column, bin)| {
                    let offset = start + (self.training + column) * self.symbol;
                    let samples = &audio[offset..offset + self.symbol];
                    let norm = energy(samples) * self.symbol as f64 / 2.0;
                    self.tones[bin].power(samples) / norm.max(f64::EPSILON)
                })
                .sum::<f64>()
                / 24.0
        };
        let (start, score) = (from..=through)
            .step_by(16)
            .map(|start| (start, pilot_score(start)))
            .filter(|(_, score)| score.is_finite())
            .max_by(|a, b| a.1.total_cmp(&b.1))?;
        if score < 0.55 {
            return None;
        }
        let mut cells = [0.0; CELLS];
        let mut groups = cells.chunks_exact_mut(self.bits);
        for (column, &allocation) in self.allocation.iter().enumerate() {
            if self.pilots[column].is_some() {
                continue;
            }
            let offset = start + (self.training + column) * self.symbol;
            let samples = &audio[offset..offset + self.symbol];
            let all_powers = GRAY.map(|gray| {
                self.tones[(allocation + self.stride * gray) % self.span].power(samples)
            });
            let powers = &all_powers[..1 << self.bits];
            let maximum = powers
                .iter()
                .copied()
                .fold(0.0_f64, f64::max)
                .max(f64::EPSILON);
            for (bit, cell) in groups.next()?.iter_mut().enumerate() {
                let mut best = [0.0_f64; 2];
                for (label, &power) in powers.iter().enumerate() {
                    let value = (label >> (self.bits - 1 - bit)) & 1;
                    best[value] = best[value].max(power);
                }
                *cell = 8.0 * (best[1] - best[0]) / maximum;
            }
        }
        let frame = coding::decode_frame(&cells, &self.channel, &self.turbo)?;
        Some((
            start..start + (self.training + self.allocation.len()) * self.symbol,
            frame,
        ))
    }
}

/// Position in one station's session training sequence.
pub struct Lead(Random24);

impl Lead {
    /// Initialize a single burst at a session-owned 24-bit generator position.
    pub fn from_state(state: u32) -> Option<Self> {
        (state <= 0xff_ffff).then_some(Self(Random24(state)))
    }

    /// The first DATA frame of a delivery advances once before its preamble.
    pub fn begin_delivery(&mut self) {
        self.0.advance();
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::modem::{
        data,
        setup::{LinkSetup, Profile},
    };

    #[test]
    fn lower_wide_records_round_trip_in_both_bandwidths() {
        for bandwidth in [Bandwidth::Hz2300, Bandwidth::Hz2750] {
            let base = Waveform::new(bandwidth).unwrap();
            let mut lead = base.caller_data_lead("KN6MQS").unwrap();
            let floor = FloorWaveform::new_level1(bandwidth).unwrap();
            let frame = data::wide_lower_delivery_frame(0, &[0x3c; 9], "KN6MQS").unwrap();
            let audio = floor.synthesize(&frame, &mut lead).unwrap();
            assert_eq!(floor.decode(&audio, 4096..audio.len()), Some(frame));

            let level2 = RobustWaveform::new_level2(bandwidth).unwrap();
            let frame = data::wide_lower_delivery_frame(0, &[0x5a; 22], "KN6MQS").unwrap();
            let audio = level2.synthesize(&frame, &mut lead).unwrap();
            assert_eq!(level2.decode(&audio, 2048..audio.len()), Some(frame));

            let level3 = LowerWaveform::new_level3(bandwidth).unwrap();
            let (l2, l3) = if bandwidth == Bandwidth::Hz2300 {
                (&measured::BW2300_L2, &measured::BW2300)
            } else {
                (&measured::BW2750_L2, &measured::BW2750)
            };
            assert_eq!(level2.allocation.as_slice(), l2);
            assert_eq!(level3.allocation.as_slice(), l3);
            let frame = data::wide_lower_delivery_frame(0, &[0xa5; 25], "KN6MQS").unwrap();
            let audio = level3.synthesize(&frame, &mut lead).unwrap();
            assert_eq!(level3.decode(&audio, 2048..audio.len()), Some(frame));
        }
    }

    #[test]
    fn floor_bins_match_independent_transmitter() {
        use rustfft::{FftPlanner, num_complex::Complex32};
        use sha2::{Digest, Sha256};
        // Kestrel f6b6cf4e: preamble_bins(0x12345), then column_bins for
        // the ten counter bytes and their CRC. Covers both combs and all pilots.
        let mut frame = [0u8; FLOOR_FRAME_BYTES];
        for (i, byte) in frame[..10].iter_mut().enumerate() {
            *byte = i as u8;
        }
        let crc = coding::crc(&frame[..10]);
        frame[10..].copy_from_slice(&crc.to_be_bytes());
        let fft = FftPlanner::new().plan_fft_forward(2048);
        for (bandwidth, expected) in [
            (
                Bandwidth::Hz2300,
                "218cb144a970d2250c51c4bcf7ab52bf2ffcea31a3451f0e39f158e56eeb84b0",
            ),
            (
                Bandwidth::Hz2750,
                "8d8076b576308985ab69a07b0e0ca5b2dade94e7f5dc44213fe3e0eee7ed231e",
            ),
        ] {
            let wave = FloorWaveform::new_level1(bandwidth).unwrap();
            let audio = wave
                .synthesize(&frame, &mut Lead(Random24(0x12345)))
                .unwrap();
            let mut bins = Vec::new();
            for symbol in audio.as_chunks::<2048>().0.iter().skip(2).take(126) {
                let mut spectrum: Vec<_> = symbol.iter().map(|&x| Complex32::new(x, 0.0)).collect();
                fft.process(&mut spectrum);
                let bin = (0..1024)
                    .max_by(|&a, &b| spectrum[a].norm_sqr().total_cmp(&spectrum[b].norm_sqr()))
                    .unwrap();
                bins.push(bin as u8);
            }
            assert_eq!(format!("{:x}", Sha256::digest(bins)), expected);
        }
    }

    #[test]
    fn wide_setup_round_trips_both_combs() {
        let setup = LinkSetup {
            caller: "AAAA1".into(),
            high_speed: false,
            requested_level: 4,
        };
        let frame = setup.encode(Profile::Wide).unwrap().try_into().unwrap();
        for bandwidth in [Bandwidth::Hz2300, Bandwidth::Hz2750] {
            let waveform = Waveform::new(bandwidth).unwrap();
            let mut lead = waveform.setup_lead(&setup.caller).unwrap();
            let training = waveform.training(&mut lead);
            if matches!(bandwidth, Bandwidth::Hz2300) {
                assert_eq!(
                    training.into_iter().map(|bin| bin + 9).collect::<Vec<_>>(),
                    [14, 24, 10, 21, 23, 21, 22, 24, 15, 24, 23, 15]
                );
            }
            let mut lead = waveform.setup_lead(&setup.caller).unwrap();
            let mut audio = vec![0.0; 321];
            audio.extend(waveform.synthesize(&frame, &mut lead).unwrap());
            let decoded = waveform.decode(&audio, 960..audio.len()).unwrap();
            assert_eq!(
                LinkSetup::decode(Profile::Wide, &decoded),
                Some(setup.clone())
            );
            let payload = b"Wide-mode DATA\x00\xff";
            let frame = crate::modem::data::wide_short(payload, &setup.caller).unwrap();
            lead.begin_delivery();
            let audio = waveform.synthesize(&frame, &mut lead).unwrap();
            let decoded = waveform.decode(&audio, 960..audio.len()).unwrap();
            let data = crate::modem::data::decode_wide(&decoded, &setup.caller).unwrap();
            assert_eq!(data.payload, payload);
        }
    }
}
