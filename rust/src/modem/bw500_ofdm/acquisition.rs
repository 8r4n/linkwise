//! Streaming BW500 level-7 synchronization on its known reference symbol.

use std::{collections::VecDeque, f64::consts::TAU, ops::Range, sync::Arc};

use rustfft::num_complex::Complex64;

use super::{BURST_SAMPLES, FFT_SIZE, FIRST_BIN, FRAME_BYTES, LEAD, PREFIX, STRIDE, Waveform};
use crate::modem::bw500::SAMPLE_RATE_HZ;

// At 48 kHz a complex projection over 32 samples mixes the 1500 Hz center
// to baseband. Each 1024-sample symbol then contains 32 complex observations
// of its 11 carriers. All reference positions use the same absolute hop grid.
const HOP: usize = 32;
const OBSERVATIONS: usize = FFT_SIZE / HOP;
const REFERENCE_END: usize = LEAD * STRIDE + PREFIX + FFT_SIZE;
const OFFSETS_HZ: [f64; 3] = [-16.0, 0.0, 16.0];
// Fraction of the observed reference energy explained by a timing/frequency
// hypothesis. The prefix, repeat cells and CRC further screen each peak.
const MIN_REFERENCE_SCORE: f64 = 0.65;

#[derive(Clone)]
struct Candidate {
    start: u64,
    score: f64,
}

#[derive(Clone)]
pub(crate) struct Scan {
    waveform: Arc<Waveform>,
    mixer: [Complex64; HOP],
    references: [[Complex64; OBSERVATIONS]; OFFSETS_HZ.len()],
    history: VecDeque<Complex64>,
    pending: VecDeque<Candidate>,
    next_block: u64,
    last_end: u64,
}

impl Scan {
    pub(crate) fn new() -> Self {
        let waveform = Waveform::new();
        let mixer =
            std::array::from_fn(|n| Complex64::from_polar(1.0, -TAU * n as f64 / HOP as f64));
        // The lead depends on session state. The next symbol is known on
        // every carrier, including its bin-specific scramble rotation.
        let mut analytic = vec![Complex64::default(); FFT_SIZE];
        for (i, carrier) in waveform.carriers.iter().enumerate() {
            analytic[FIRST_BIN + i] = carrier.rotation[0];
        }
        waveform.inverse.process(&mut analytic);
        let references = OFFSETS_HZ.map(|hz| {
            let mut taps = [Complex64::default(); OBSERVATIONS];
            for (i, &value) in analytic.iter().enumerate() {
                let radians = TAU * hz * i as f64 / f64::from(SAMPLE_RATE_HZ);
                taps[i / HOP] += value * Complex64::from_polar(1.0, radians) * mixer[i % HOP];
            }
            let norm = taps.iter().map(Complex64::norm_sqr).sum::<f64>().sqrt();
            taps.map(|v| v.conj() / norm)
        });
        Self {
            waveform: Arc::new(waveform),
            mixer,
            references,
            history: VecDeque::with_capacity(OBSERVATIONS),
            pending: VecDeque::new(),
            next_block: 0,
            last_end: 0,
        }
    }

    pub(crate) fn push(
        &mut self,
        audio: &[f32],
        base: u64,
        mut emit: impl FnMut(Range<u64>, [u8; FRAME_BYTES]),
    ) {
        let end = base + audio.len() as u64;
        if self.next_block < base {
            self.history.clear();
            self.pending.clear();
            self.next_block = base
                .checked_next_multiple_of(HOP as u64)
                .unwrap_or(u64::MAX);
        }
        while end.saturating_sub(self.next_block) >= HOP as u64 {
            let i = (self.next_block - base) as usize;
            if self.history.len() == OBSERVATIONS {
                self.history.pop_front();
            }
            self.history
                .push_back(project(&audio[i..i + HOP], &self.mixer));
            self.next_block += HOP as u64;
            if self.history.len() == OBSERVATIONS
                && let Some(start) = self.next_block.checked_sub(REFERENCE_END as u64)
                && start >= base
                && start.saturating_add(HOP as u64) >= self.last_end
            {
                let score = self.reference_score();
                if score >= MIN_REFERENCE_SCORE {
                    match self.pending.back_mut() {
                        Some(prior) if start - prior.start <= (STRIDE / 2) as u64 => {
                            if score > prior.score {
                                *prior = Candidate { start, score };
                            }
                        }
                        _ => self.pending.push_back(Candidate { start, score }),
                    }
                }
            }
            // Processing in stream order also bounds the pending queue for
            // large input chunks: at most one candidate per half-symbol
            // over the duration of a frame.
            self.decode_ready(audio, base, self.next_block, false, &mut emit);
        }
        self.decode_ready(audio, base, end, false, &mut emit);
    }

    pub(crate) fn finish(
        &mut self,
        audio: &[f32],
        base: u64,
        mut emit: impl FnMut(Range<u64>, [u8; FRAME_BYTES]),
    ) {
        self.push(audio, base, &mut emit);
        self.decode_ready(audio, base, base + audio.len() as u64, true, &mut emit);
    }

    fn reference_score(&self) -> f64 {
        let energy: f64 = self.history.iter().map(Complex64::norm_sqr).sum();
        if energy == 0.0 {
            return 0.0;
        }
        self.references
            .iter()
            .map(|taps| {
                self.history
                    .iter()
                    .zip(taps)
                    .map(|(x, tap)| x * tap)
                    .sum::<Complex64>()
                    .norm_sqr()
                    / energy
            })
            .fold(0.0, f64::max)
    }

    fn decode_ready(
        &mut self,
        audio: &[f32],
        base: u64,
        end: u64,
        at_eof: bool,
        emit: &mut impl FnMut(Range<u64>, [u8; FRAME_BYTES]),
    ) {
        let Some(latest) = end.checked_sub(BURST_SAMPLES as u64) else {
            return;
        };
        while let Some(candidate) = self.pending.front() {
            // At EOF the score peak can be one timing hop late. Fit a
            // complete observed burst into the remaining samples.
            if candidate.start > latest.saturating_add(if at_eof { HOP as u64 } else { 0 }) {
                break;
            }
            let start = candidate.start.min(latest);
            self.pending.pop_front();
            if start < base || start.saturating_add(HOP as u64) < self.last_end {
                continue;
            }
            let offset = (start - base) as usize;
            let burst = &audio[offset..offset + BURST_SAMPLES];
            if let Some(hz) = self.frequency_offset(burst)
                && let Some(frame) = self.waveform.decode_at_frequency(burst, hz, true)
            {
                self.last_end = start + BURST_SAMPLES as u64;
                emit(start..self.last_end, frame);
            }
        }
    }

    fn frequency_offset(&self, burst: &[f32]) -> Option<f64> {
        // Inside the cyclic prefix, samples 1024 positions apart carry the
        // same signal. The channel's static phase cancels and the angle
        // left across this delay gives an unambiguous ±23.4375 Hz range.
        let mut cross = Complex64::default();
        let mut prefix_power = 0.0;
        let mut tail_power = 0.0;
        for symbol in burst.as_chunks::<STRIDE>().0.iter().skip(1).step_by(3) {
            for start in [48, 80] {
                let a = project(&symbol[start..start + HOP], &self.mixer);
                let b = project(
                    &symbol[FFT_SIZE + start..FFT_SIZE + start + HOP],
                    &self.mixer,
                );
                cross += b * a.conj();
                prefix_power += a.norm_sqr();
                tail_power += b.norm_sqr();
            }
        }
        (cross.norm_sqr() > 0.16 * prefix_power * tail_power)
            .then(|| cross.arg() * f64::from(SAMPLE_RATE_HZ) / (TAU * FFT_SIZE as f64))
    }
}

fn project(samples: &[f32], mixer: &[Complex64; HOP]) -> Complex64 {
    samples
        .iter()
        .zip(mixer)
        .map(|(&sample, phase)| f64::from(sample) * phase)
        .sum()
}
