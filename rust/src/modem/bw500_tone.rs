//! BW500 level-5 and level-6 differential QPSK tone waveforms at 48 kHz.
//! Geometry and phase conventions follow Saul St John's measured VARA HF
//! [physical layer](https://github.com/sstjohn/hfmodem/blob/f6b6cf4e07eac6f5d33b631b94b048847bac3658/docs/protocols/vara/01-physical-layer.md)
//! and [lead measurements](https://github.com/sstjohn/hfmodem/blob/f6b6cf4e07eac6f5d33b631b94b048847bac3658/docs/protocols/vara/evidence/LEAD-CHECK-tone.md).

use std::f64::consts::TAU;

use rustfft::num_complex::Complex64;
use serde::Deserialize;

pub(crate) mod acquisition;

use super::{
    bw500::SAMPLE_RATE_HZ,
    coding::{self, Random24},
    data::{BW500_LEVEL5_FRAME_BYTES as FRAME_5, BW500_LEVEL6_FRAME_BYTES as FRAME_6},
};

const HOP: usize = 512;
const LEAD: usize = 8;
const CODED_5: usize = FRAME_5 * 16 + 12;
const CODED_6: usize = FRAME_6 * 16 + 12;

// Two bits index Gray-coded quarter turns 0, 1, 3, 2.
const QPSK: [Complex64; 4] = [
    Complex64::new(1.0, 0.0),
    Complex64::new(0.0, 1.0),
    Complex64::new(0.0, -1.0),
    Complex64::new(-1.0, 0.0),
];

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Level {
    Five,
    Six,
}

impl Level {
    pub fn number(self) -> u8 {
        match self {
            Self::Five => 5,
            Self::Six => 6,
        }
    }

    fn carriers(self) -> &'static [(f64, usize)] {
        match self {
            Self::Five => &[(1350.0, 0), (1650.0, 256)],
            Self::Six => &[(1320.0, 0), (1500.0, 176), (1680.0, 336)],
        }
    }

    fn symbols(self) -> usize {
        match self {
            Self::Five => 402,
            Self::Six => 383,
        }
    }

    /// Complete wire bytes including control and big-endian CRC.
    pub fn frame_bytes(self) -> usize {
        match self {
            Self::Five => FRAME_5,
            Self::Six => FRAME_6,
        }
    }

    /// Number of real-valued taps in this speed level's measured pulse.
    pub fn pulse_taps(self) -> usize {
        match self {
            Self::Five => 513,
            Self::Six => 2049,
        }
    }

    /// Includes the leading and trailing pulse tails of the staggered carriers.
    pub fn burst_samples(self) -> usize {
        (self.symbols() - 1) * HOP + self.carriers().last().unwrap().1 + self.pulse_taps()
    }
}

struct Band {
    oscillator_step: Complex64,
    stagger: usize,
    // Phase applied on transmission, including the fixed offset of grid row 2.
    grid: Vec<Complex64>,
    pilot: Vec<bool>,
}

impl Band {
    fn carrier(&self) -> impl Iterator<Item = Complex64> {
        std::iter::successors(Some(QPSK[0]), |phase| Some(phase * self.oscillator_step))
    }
}

pub struct Waveform {
    level: Level,
    pulse: Vec<f64>,
    bands: Vec<Band>,
    gain: f64,
    channel: Vec<usize>,
    turbo: Vec<usize>,
}

#[derive(Deserialize)]
struct Pulses {
    p500: Option<Vec<f64>>,
    p8: Option<Vec<f64>>,
}

impl Pulses {
    fn parse(json: &str) -> Result<Self, &'static str> {
        if json.len() > 128 * 1024 {
            return Err("tone pulse profile exceeds 128 KiB");
        }
        serde_json::from_str(json).map_err(|_| "invalid tone pulse profile")
    }

    fn waveform(&self, level: Level) -> Result<Waveform, &'static str> {
        let taps = match level {
            Level::Five => self.p500.as_deref().ok_or("tone profile is missing p500")?,
            Level::Six => self.p8.as_deref().ok_or("tone profile is missing p8")?,
        };
        Waveform::new(level, taps)
    }
}

impl Waveform {
    /// Use P500 for level 5 or P8 for level 6, with the pulse peak centered
    /// in the array. The same taps shape TX and correlate the RX symbols.
    pub fn new(level: Level, pulse: &[f64]) -> Result<Self, &'static str> {
        if pulse.len() != level.pulse_taps() {
            return Err("wrong pulse length for BW500 tone level");
        }
        if pulse.iter().any(|v| !v.is_finite() || v.abs() > 2.0)
            || pulse[pulse.len() / 2].abs() < 0.1
        {
            return Err("invalid measured tone pulse");
        }
        let (seed, pilot_count) = match level {
            Level::Five => (9_007_905, 18),
            Level::Six => (11_166_657, 12),
        };
        let info_bits = 8 * level.frame_bytes();
        let mut record = Random24(seed);
        let channel = record.permutation(2 * info_bits + 12);
        let turbo = record.permutation(info_bits);
        let mut grid_stream = Random24(29_318);
        let mut bands = Vec::new();
        let body = level.symbols() - LEAD;
        for (i, &(frequency, stagger)) in level.carriers().iter().enumerate() {
            // Each grid row reserves 411 draws; only the prefix used by this
            // level becomes part of the waveform.
            let offset = [0, 0, 119][i];
            let grid = (0..body)
                .map(|_| {
                    let angle = (grid_stream.draw(129) + offset) % 128;
                    Complex64::from_polar(1.0, -TAU * angle as f64 / 128.0)
                })
                .collect();
            for _ in body..411 {
                grid_stream.advance();
            }
            let mut pilot = vec![false; level.symbols()];
            let mut count = 0;
            while count < pilot_count {
                let symbol = 13 + record.draw(body - 7);
                if !std::mem::replace(&mut pilot[symbol], true) {
                    count += 1;
                }
            }
            bands.push(Band {
                oscillator_step: Complex64::from_polar(
                    1.0,
                    TAU * frequency / f64::from(SAMPLE_RATE_HZ),
                ),
                stagger,
                grid,
                pilot,
            });
        }
        // A data-independent bound on the sum of overlapping unit cells.
        let max_overlap = (0..HOP)
            .map(|n| pulse[n..].iter().step_by(HOP).map(|v| v.abs()).sum::<f64>())
            .fold(0.0, f64::max);
        let gain = 1.0 / (bands.len() as f64 * max_overlap);
        Ok(Self {
            level,
            pulse: pulse.to_vec(),
            bands,
            gain,
            channel,
            turbo,
        })
    }

    /// Load the selected pulse from a JSON profile generated by the fixture tool.
    pub fn from_json(level: Level, json: &str) -> Result<Self, &'static str> {
        Pulses::parse(json)?.waveform(level)
    }

    fn bits<const B: usize, const C: usize>(&self, frame: &[u8]) -> Option<Vec<u8>> {
        let coded =
            coding::encode_frame::<B, C>(frame.try_into().ok()?, &self.channel, &self.turbo)?;
        Some(coded.to_vec())
    }

    /// Render one complete CRC-checked wire frame, given the session's 24-bit
    /// generator state immediately before the reference and lead draws.
    /// Sample zero is the first tap of band zero's first lead symbol.
    pub fn synthesize(&self, frame: &[u8], lead_state: u32) -> Option<Vec<f32>> {
        if lead_state > 0xff_ffff {
            return None;
        }
        let bits = match self.level {
            Level::Five => self.bits::<FRAME_5, CODED_5>(frame)?,
            Level::Six => self.bits::<FRAME_6, CODED_6>(frame)?,
        };
        let mut dibits = bits.as_chunks::<2>().0.iter();
        let mut random = Random24(lead_state);
        // Time-major: row 0 seeds the phase reference, rows 1–8 are the lead.
        let lead: Vec<_> = (0..(LEAD + 1) * self.bands.len())
            .map(|_| QPSK[random.draw(4)])
            .collect();
        let mut audio = vec![0.0; self.level.burst_samples()];
        for (index, band) in self.bands.iter().enumerate() {
            let mut phase = lead[index];
            let mut envelope = vec![Complex64::default(); audio.len()];
            for t in 0..self.level.symbols() {
                let cell = if t < LEAD {
                    lead[(t + 1) * self.bands.len() + index] * band.grid[t]
                } else {
                    if t > LEAD && !band.pilot[t] {
                        let &[msb, lsb] = dibits.next()?;
                        phase *= QPSK[usize::from(msb * 2 + lsb)];
                    }
                    phase * band.grid[t - LEAD]
                };
                let start = t * HOP + band.stagger;
                for (sample, &tap) in envelope[start..].iter_mut().zip(&self.pulse) {
                    *sample += cell * tap;
                }
            }
            for ((out, symbol), carrier) in audio.iter_mut().zip(envelope).zip(band.carrier()) {
                *out += (symbol * carrier).re;
            }
        }
        debug_assert!(dibits.next().is_none());
        Some(
            audio
                .into_iter()
                .map(|sample| (sample * self.gain) as f32)
                .collect(),
        )
    }

    /// Recover one CRC-checked frame from a complete nominal-rate burst, aligned
    /// to the same first pulse tap as the encoder. Pilot repeats measure and
    /// remove a small residual phase advance on each carrier.
    pub fn decode_aligned(&self, audio: &[f32]) -> Option<Vec<u8>> {
        if audio.len() != self.level.burst_samples() || audio.iter().any(|v| !v.is_finite()) {
            return None;
        }
        let mut metrics = Vec::with_capacity(self.channel.len());
        for band in &self.bands {
            let mixed: Vec<_> = audio
                .iter()
                .zip(band.carrier())
                .map(|(&sample, carrier)| f64::from(sample) * carrier.conj())
                .collect();
            let symbols: Vec<Complex64> = (LEAD..self.level.symbols())
                .map(|t| {
                    let start = t * HOP + band.stagger;
                    let correlation: Complex64 = mixed[start..]
                        .iter()
                        .zip(&self.pulse)
                        .map(|(&sample, &tap)| sample * tap)
                        .sum();
                    correlation * band.grid[t - LEAD].conj()
                })
                .collect();
            let steps: Vec<_> = symbols
                .windows(2)
                .map(|pair| pair[1] * pair[0].conj())
                .collect();
            let pilots = &band.pilot[LEAD + 1..];
            let drift: Complex64 = steps
                .iter()
                .zip(pilots)
                .filter(|(_, pilot)| **pilot)
                .map(|(step, _)| step)
                .sum();
            let correction = if drift.norm_sqr() > 0.0 {
                drift.conj() / drift.norm()
            } else {
                QPSK[0]
            };
            for (step, pilot) in steps.iter().zip(pilots) {
                if !pilot {
                    let z = step * correction;
                    metrics.extend([-z.re - z.im, z.im - z.re]);
                }
            }
        }
        match self.level {
            Level::Five => Some(
                coding::decode_frame::<FRAME_5, CODED_5>(
                    metrics.as_slice().try_into().ok()?,
                    &self.channel,
                    &self.turbo,
                )?
                .to_vec(),
            ),
            Level::Six => Some(
                coding::decode_frame::<FRAME_6, CODED_6>(
                    metrics.as_slice().try_into().ok()?,
                    &self.channel,
                    &self.turbo,
                )?
                .to_vec(),
            ),
        }
    }
}
