//! Blind timing acquisition from scattered differential pilots. Each profile
//! has known repeated phase steps across its carriers and an unknown reference.

use std::{collections::VecDeque, ops::Range, sync::Arc};

use rustfft::num_complex::Complex64;

use super::{Band, HOP, LEAD, Level, Pulses, Waveform};
use crate::modem::bw500::SAMPLE_RATE_HZ;

// Search sixteen timings per symbol on a 32-sample (2/3 ms) clock,
// independent of the boundaries of incoming audio chunks.
const STEP: usize = 32;
// Squared correlation coefficient between the observed and expected pilot steps.
const MIN_COHERENCE_SQUARED: f64 = 0.65 * 0.65;

#[derive(Clone)]
struct Carrier {
    mixer: Arc<[Complex64]>,
    blocks: VecDeque<Complex64>,
    symbols: VecDeque<Complex64>,
    steps: VecDeque<Complex64>,
}

impl Carrier {
    fn new(band: &Band) -> Self {
        // Shortest integer number of whole search steps containing an integer
        // number of cycles at this carrier's center frequency.
        let steps_per_second = SAMPLE_RATE_HZ as usize / STEP;
        let (mut a, mut b) = (steps_per_second, band.frequency_hz);
        while b != 0 {
            (a, b) = (b, a % b);
        }
        let mixer_period = STEP * steps_per_second / a;
        Self {
            mixer: band
                .carrier()
                .take(mixer_period)
                .map(|z| z.conj())
                .collect(),
            blocks: VecDeque::new(),
            symbols: VecDeque::new(),
            steps: VecDeque::new(),
        }
    }

    fn observe(&mut self, samples: &[f32], offset: u64, width: usize, history: usize) {
        let mixer_offset = (offset % self.mixer.len() as u64) as usize;
        let block: Complex64 = samples
            .iter()
            .zip(&self.mixer[mixer_offset..])
            .map(|(&sample, &oscillator)| f64::from(sample) * oscillator)
            .sum();
        if self.blocks.len() == width {
            self.blocks.pop_front();
        }
        self.blocks.push_back(block);
        let symbol: Complex64 = self.blocks.iter().sum();
        let step = if self.symbols.len() == HOP / STEP {
            symbol * self.symbols.pop_front().unwrap().conj()
        } else {
            Complex64::default()
        };
        self.symbols.push_back(symbol);
        if self.steps.len() == history {
            self.steps.pop_front();
        }
        self.steps.push_back(step);
    }
}

struct Pilot {
    carrier: usize,
    lookback: usize,
    derotate: Complex64,
}

#[derive(Clone)]
struct Peak {
    first: u64,
    best: u64,
    power: f64,
}

#[derive(Clone)]
struct Detector {
    waveform: Arc<Waveform>,
    carriers: Vec<Carrier>,
    pilots: Arc<[Pilot]>,
    width: usize,
    reference_end: u64,
    history: usize,
    pending: VecDeque<Peak>,
    last_end: u64,
}

impl Detector {
    fn new(waveform: Waveform) -> Self {
        // A short integration window isolates each carrier near its pulse peak.
        // The full measured-pulse matched filter is reserved for CRC decoding.
        let width = if waveform.pulse.len() == 513 {
            384
        } else {
            512
        };
        let mut pilots = Vec::new();
        for (carrier, band) in waveform.bands.iter().enumerate() {
            for (t, &is_pilot) in band.pilot.iter().enumerate() {
                if is_pilot {
                    let center = t * HOP + band.stagger + waveform.pulse.len() / 2;
                    let end = (center + width / 2 + STEP / 2) / STEP;
                    let cell = t - LEAD;
                    let derotate = band.grid[cell].conj() * band.grid[cell - 1];
                    pilots.push((carrier, end, derotate));
                }
            }
        }
        let last = pilots.iter().map(|p| p.1).max().unwrap();
        let first = pilots.iter().map(|p| p.1).min().unwrap();
        Self {
            carriers: waveform.bands.iter().map(Carrier::new).collect(),
            waveform: Arc::new(waveform),
            pilots: pilots
                .into_iter()
                .map(|(carrier, end, derotate)| Pilot {
                    carrier,
                    lookback: last - end,
                    derotate,
                })
                .collect(),
            width: width / STEP,
            reference_end: (last * STEP) as u64,
            history: last - first + 1,
            pending: VecDeque::new(),
            last_end: 0,
        }
    }

    fn observe(&mut self, block: &[f32], offset: u64, base: u64) {
        for carrier in &mut self.carriers {
            carrier.observe(block, offset, self.width, self.history);
        }
        let Some(start) = (offset + STEP as u64).checked_sub(self.reference_end) else {
            return;
        };
        if start < base || start < self.last_end.saturating_sub(HOP as u64 / 2) {
            return;
        }
        // During a pilot the data phase repeats. Removing the known grid
        // rotation leaves the same complex phase step on every carrier for a
        // small, common tuning offset. Its magnitude is independent of that turn.
        let mut correlation = Complex64::default();
        let mut energy = 0.0;
        for pilot in self.pilots.iter() {
            let steps = &self.carriers[pilot.carrier].steps;
            let step = steps[steps.len() - 1 - pilot.lookback];
            correlation += step * pilot.derotate;
            energy += step.norm_sqr();
        }
        let power = correlation.norm_sqr();
        if power <= MIN_COHERENCE_SQUARED * self.pilots.len() as f64 * energy {
            return;
        }
        // Among nearby coherent hypotheses, the one with the greatest pilot
        // power places the integration windows closest to the pulse peaks.
        match self.pending.back_mut() {
            Some(peak) if start - peak.first < HOP as u64 => {
                if power > peak.power {
                    peak.best = start;
                    peak.power = power;
                }
            }
            _ => self.pending.push_back(Peak {
                first: start,
                best: start,
                power,
            }),
        }
    }

    fn decode_ready(
        &mut self,
        audio: &[f32],
        base: u64,
        end: u64,
        eof: bool,
        emit: &mut impl FnMut(Level, Range<u64>, Vec<u8>),
    ) {
        let length = self.waveform.level.burst_samples();
        let Some(latest) = end.checked_sub(length as u64) else {
            return;
        };
        // An EOF can land between timing hypotheses. Fit the observed samples
        // when the pilot estimate places a complete burst just past that edge.
        let tolerance = if eof { HOP as u64 / 4 } else { 0 };
        while let Some(peak) = self.pending.front() {
            if peak.best.saturating_sub(tolerance) > latest {
                break;
            }
            let start = peak.best.min(latest);
            self.pending.pop_front();
            if start < base || start < self.last_end.saturating_sub(HOP as u64 / 2) {
                continue;
            }
            let i = (start - base) as usize;
            if let Some(wire) = self.waveform.decode_aligned(&audio[i..i + length]) {
                self.last_end = start + length as u64;
                emit(self.waveform.level, start..self.last_end, wire);
            }
        }
    }
}

#[derive(Clone)]
pub(crate) struct Scan {
    levels: Vec<Detector>,
    next_block: u64,
}

impl Scan {
    pub(crate) fn from_json(profile: &str) -> Result<Self, &'static str> {
        Self::for_bandwidth(500, profile)
    }

    pub(crate) fn for_bandwidth(bandwidth_hz: u16, profile: &str) -> Result<Self, &'static str> {
        let pulses = Pulses::parse(profile)?;
        let levels: Vec<_> = (5..=10)
            .filter_map(|n| Level::new(bandwidth_hz, n))
            .map(|level| pulses.waveform(level).map(Detector::new))
            .collect::<Result<_, _>>()?;
        if levels.is_empty() {
            return Err("unsupported tone bandwidth");
        }
        Ok(Self {
            levels,
            next_block: 0,
        })
    }

    pub(crate) fn push(
        &mut self,
        audio: &[f32],
        base: u64,
        mut emit: impl FnMut(Level, Range<u64>, Vec<u8>),
    ) {
        let end = base + audio.len() as u64;
        // The receiver retains many complete bursts and advances the scanner
        // before eviction, so each unfinished block remains in the next call.
        debug_assert!(self.next_block >= base);
        while end - self.next_block >= STEP as u64 {
            let i = (self.next_block - base) as usize;
            for detector in &mut self.levels {
                detector.observe(&audio[i..i + STEP], self.next_block, base);
                detector.decode_ready(audio, base, self.next_block + STEP as u64, false, &mut emit);
            }
            self.next_block += STEP as u64;
        }
        for detector in &mut self.levels {
            detector.decode_ready(audio, base, end, false, &mut emit);
        }
    }

    pub(crate) fn finish(
        &mut self,
        audio: &[f32],
        base: u64,
        mut emit: impl FnMut(Level, Range<u64>, Vec<u8>),
    ) {
        self.push(audio, base, &mut emit);
        for detector in &mut self.levels {
            detector.decode_ready(audio, base, base + audio.len() as u64, true, &mut emit);
        }
    }
}
