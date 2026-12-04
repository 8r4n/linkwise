//! Streaming synchronization on the known differential reference, or the two
//! staggered coherent pilot rows. One template bank serves all rows of a class.
use super::{Complex64, FFT, FS, PREFIX, STRIDE, TAU, Waveform};
use std::{collections::VecDeque, ops::Range, sync::Arc};

const OFFSETS: [f64; 3] = [0.0, -16.0, 16.0];
// A 16-sample hop spans more phase at the wide band edges. The worst
// half-hop timing offset therefore explains a smaller share of the energy.
const PSK_NARROW_SCORE: f64 = 0.59;
const PSK_WIDE_SCORE: f64 = 0.45;
const QAM_SCORE: f64 = 0.34;

struct Reference {
    taps: Vec<Vec<Complex64>>,
}

impl Reference {
    fn new(wave: &Waveform, column: usize, hop: usize) -> Self {
        let m = &wave.0;
        let mut bins = vec![Complex64::ZERO; FFT];
        for (i, c) in m.carriers.iter().enumerate() {
            if !m.profile.coherent() || c.pilots.contains(&column) {
                bins[m.profile.first_bin + i] = c.rotation[column];
            }
        }
        m.inverse.process(&mut bins);
        let taps = OFFSETS
            .iter()
            .map(|&hz| {
                let mut v = vec![Complex64::ZERO; FFT / hop];
                for (n, x) in bins.iter().enumerate() {
                    // project() restarts its 1500 Hz oscillator at each block;
                    // on the 16-sample wide hop this matters on alternate blocks.
                    let phase = (hz * n as f64 - 1500.0 * (n % hop) as f64) * TAU / FS;
                    let lo = Complex64::from_polar(1.0, phase);
                    v[n / hop] += x * lo;
                }
                let norm = v.iter().map(Complex64::norm_sqr).sum::<f64>().sqrt();
                v.iter_mut().for_each(|x| *x = x.conj() / norm);
                v
            })
            .collect();
        Self { taps }
    }

    fn score(&self, samples: &[Complex64], energy: f64) -> f64 {
        if energy <= 1e-24 {
            return 0.0;
        }
        let score = |taps: &[Complex64]| {
            samples
                .iter()
                .zip(taps)
                .map(|(x, h)| x * h)
                .sum::<Complex64>()
                .norm_sqr()
                / energy
        };
        // A 16 Hz shift is about a third of a bin. The center template still
        // has a substantial response there. Avoid the side trials on noise.
        let center = score(&self.taps[0]);
        if center < 0.13 {
            center
        } else {
            self.taps[1..]
                .iter()
                .map(|v| score(v))
                .fold(center, f64::max)
        }
    }
}

struct Bank {
    levels: Vec<(u8, Waveform)>,
    refs: Vec<Reference>,
    coherent: bool,
}

impl Bank {
    // Detect a second QAM body without requiring its data to pass CRC.
    // The next regular pilot pair eight symbols later also works if the
    // first two symbols of the continuation were erased.
    fn continuation(&self, audio: &[f32], mixer: &[Complex64], eof: bool) -> Option<bool> {
        for (pair, &first) in [0, 8].iter().enumerate() {
            let mut scores = [0.0; 2];
            for (index, score) in scores.iter_mut().enumerate() {
                let origin = (first + index) * STRIDE + PREFIX;
                let Some(window) = audio.get(origin..origin + FFT) else {
                    // At EOF even one full, matching row identifies an
                    // incomplete continuation. Suppress its first frame.
                    return eof.then(|| index == 1 && scores[0] >= QAM_SCORE);
                };
                let samples: Vec<_> = window
                    .chunks_exact(mixer.len())
                    .map(|block| project(block, mixer))
                    .collect();
                *score = self.refs[2 * pair + index]
                    .score(&samples, samples.iter().map(Complex64::norm_sqr).sum());
            }
            if (scores[0] * scores[1]).sqrt() >= QAM_SCORE {
                return Some(true);
            }
        }
        Some(false)
    }
}

#[derive(Clone)]
struct Candidate {
    start: u64,
    score: f64,
}

#[derive(Clone)]
struct Detector {
    bank: Arc<Bank>,
    pending: VecDeque<Candidate>,
    delay: VecDeque<f64>,
}

#[derive(Clone)]
struct Second {
    start: u64,
    level: u8,
    first: Vec<u8>,
    hz: f64,
    continuation: Option<bool>,
}

/// Scans overlapping windows of retained mono 48 kHz PCM. Supply the absolute
/// index of the first retained sample each time, and retain at least the longest
/// enabled over plus one symbol between pushes.
#[derive(Clone)]
pub struct Scan {
    detectors: Vec<Detector>,
    mixer: Vec<Complex64>,
    history: VecDeque<Complex64>,
    next: u64,
    last_end: u64,
    second: Option<Second>,
}

impl Scan {
    pub fn new(bandwidth_hz: u16, levels: &[u8]) -> Option<Self> {
        if levels.is_empty() {
            return None;
        }
        let hop = if bandwidth_hz == 500 { 32 } else { 16 };
        let mut rows = Vec::new();
        for &level in levels {
            if !rows.iter().any(|(l, _)| *l == level) {
                rows.push((level, Waveform::new(bandwidth_hz, level)?));
            }
        }
        let mut detectors = Vec::new();
        for coherent in [false, true] {
            let levels: Vec<_> = rows
                .iter()
                .filter(|(_, w)| w.0.profile.coherent() == coherent)
                .cloned()
                .collect();
            if let Some((_, w)) = levels.first() {
                let columns: &[usize] = if coherent { &[0, 1, 8, 9] } else { &[0] };
                let refs = columns
                    .iter()
                    .map(|&col| Reference::new(w, col, hop))
                    .collect();
                detectors.push(Detector {
                    bank: Arc::new(Bank {
                        levels,
                        refs,
                        coherent,
                    }),
                    pending: VecDeque::new(),
                    delay: VecDeque::new(),
                });
            }
        }
        let mixer = (0..hop)
            .map(|i| Complex64::from_polar(1.0, -TAU * 1500.0 * i as f64 / FS))
            .collect();
        Some(Self {
            detectors,
            mixer,
            history: VecDeque::with_capacity(FFT / hop),
            next: 0,
            last_end: 0,
            second: None,
        })
    }

    pub fn push(
        &mut self,
        audio: &[f32],
        base: u64,
        mut emit: impl FnMut(u8, Range<u64>, Vec<Vec<u8>>),
    ) {
        let hop = self.mixer.len();
        if self.next < base {
            self.history.clear();
            self.second = None;
            for d in &mut self.detectors {
                d.pending.clear();
                d.delay.clear();
            }
            self.next = base;
        }
        let end = base + audio.len() as u64;
        while end.saturating_sub(self.next) >= hop as u64 {
            let i = (self.next - base) as usize;
            if self.history.len() == FFT / hop {
                self.history.pop_front();
            }
            self.history
                .push_back(project(&audio[i..i + hop], &self.mixer));
            self.next += hop as u64;
            if self.history.len() != FFT / hop {
                continue;
            }
            let window = self.history.make_contiguous();
            let energy = window.iter().map(Complex64::norm_sqr).sum::<f64>();
            for d in &mut self.detectors {
                let first = d.bank.refs[0].score(window, energy);
                let (symbol, score, threshold) = if d.bank.coherent {
                    let prior = if d.delay.len() == STRIDE / hop {
                        d.delay.pop_front().unwrap()
                    } else {
                        0.0
                    };
                    d.delay.push_back(first);
                    // Both staggered sets of pilots must be present.
                    let next = if prior > 0.18 {
                        d.bank.refs[1].score(window, energy)
                    } else {
                        0.0
                    };
                    (6, (prior * next).sqrt(), QAM_SCORE)
                } else {
                    (
                        4,
                        first,
                        if hop == 32 {
                            PSK_NARROW_SCORE
                        } else {
                            PSK_WIDE_SCORE
                        },
                    )
                };
                if score < threshold {
                    continue;
                }
                // If the first sample is on the window boundary, the best
                // discrete peak can fall at most one hop ahead of it.
                let Some(start) = self
                    .next
                    .checked_sub((symbol * STRIDE + PREFIX + FFT) as u64)
                else {
                    continue;
                };
                if start < base || start.saturating_add(hop as u64) < self.last_end {
                    continue;
                }
                if let Some(last) = d
                    .pending
                    .back_mut()
                    .filter(|last| start - last.start <= (STRIDE / 2) as u64)
                {
                    if score > last.score {
                        *last = Candidate { start, score };
                    }
                } else {
                    d.pending.push_back(Candidate { start, score });
                }
            }
            if self.next % (STRIDE as u64) < hop as u64 {
                self.ready(audio, base, self.next, false, &mut emit);
            }
        }
        self.ready(audio, base, end, false, &mut emit);
    }

    pub fn finish(
        &mut self,
        audio: &[f32],
        base: u64,
        mut emit: impl FnMut(u8, Range<u64>, Vec<Vec<u8>>),
    ) {
        self.push(audio, base, &mut emit);
        self.ready(audio, base, base + audio.len() as u64, true, &mut emit);
    }

    fn ready(
        &mut self,
        audio: &[f32],
        base: u64,
        end: u64,
        eof: bool,
        emit: &mut impl FnMut(u8, Range<u64>, Vec<Vec<u8>>),
    ) {
        let hop = self.mixer.len() as u64;
        for d in &mut self.detectors {
            let w = &d.bank.levels[0].1;
            let len = w.samples_for(1).unwrap() as u64;
            let Some(latest) = end.checked_sub(len) else {
                continue;
            };
            while let Some(hit) = d.pending.front() {
                if hit.start > latest + if eof { hop } else { 0 } {
                    break;
                }
                let start = hit.start.min(latest);
                d.pending.pop_front();
                if start < base || start + hop < self.last_end {
                    continue;
                }
                let i = (start - base) as usize;
                let pcm = &audio[i..i + len as usize];
                let Some(hz) = frequency_offset(pcm) else {
                    continue;
                };
                let body = &pcm[w.0.profile.lead() * STRIDE..];
                for (level, wave) in &d.bank.levels {
                    if let Some(frame) = wave.decode_body(body, hz) {
                        self.last_end = start + len;
                        if wave.frame_count() == 2 {
                            self.second = Some(Second {
                                start,
                                level: *level,
                                first: frame,
                                hz,
                                continuation: None,
                            });
                        } else {
                            emit(*level, start..self.last_end, vec![frame]);
                        }
                        break;
                    }
                }
            }
        }
        let Some(second) = self.second.as_mut() else {
            return;
        };
        let detector = self.detectors.iter().find(|d| d.bank.coherent).unwrap();
        let wave = &detector
            .bank
            .levels
            .iter()
            .find(|(level, _)| *level == second.level)
            .unwrap()
            .1;
        let body_start = second.start + wave.samples_for(1).unwrap() as u64;
        let full_end = second.start + wave.burst_samples() as u64;
        if body_start < base {
            self.second = None;
            return;
        }
        let i = (body_start - base) as usize;
        if second.continuation.is_none() {
            second.continuation =
                detector
                    .bank
                    .continuation(&audio[i..(end - base) as usize], &self.mixer, eof);
        }
        if second.continuation == Some(false) || (eof && second.continuation.is_none()) {
            let single = self.second.take().unwrap();
            emit(single.level, single.start..body_start, vec![single.first]);
        } else if second.continuation == Some(true)
            && end - base >= wave.burst_samples() as u64
            && (end >= full_end || eof && end.saturating_add(hop) >= full_end)
        {
            let actual_end = end.min(full_end);
            let at = (actual_end - base) as usize - wave.0.profile.body() * STRIDE;
            let tail = wave.decode_body(&audio[at..(actual_end - base) as usize], second.hz);
            let double = self.second.take().unwrap();
            self.last_end = actual_end;
            if let Some(tail) = tail {
                emit(
                    double.level,
                    actual_end - wave.burst_samples() as u64..actual_end,
                    vec![double.first, tail],
                );
            }
        } else if eof {
            self.second = None;
        }
    }
}

fn project(samples: &[f32], mixer: &[Complex64]) -> Complex64 {
    samples
        .iter()
        .zip(mixer)
        .map(|(&s, lo)| lo * f64::from(s))
        .sum()
}

/// Correlate quadrature measurements exactly one FFT length apart in the clean
/// cyclic prefix. The phase gives CFO modulo 46.875 Hz. Reject unrelated audio.
pub(super) fn frequency_offset(audio: &[f32]) -> Option<f64> {
    let mixer: [Complex64; 32] =
        std::array::from_fn(|n| Complex64::from_polar(1.0, -TAU * n as f64 / 32.0));
    let mut cross = Complex64::ZERO;
    let mut pa = 0.0;
    let mut pb = 0.0;
    for symbol in audio.as_chunks::<STRIDE>().0.iter().skip(1).step_by(3) {
        for pos in [48, 80] {
            let a = project(&symbol[pos..pos + 32], &mixer);
            let b = project(&symbol[FFT + pos..FFT + pos + 32], &mixer);
            cross += b * a.conj();
            pa += a.norm_sqr();
            pb += b.norm_sqr();
        }
    }
    (cross.norm_sqr() > 0.16 * pa * pb).then(|| cross.arg() * FS / (TAU * FFT as f64))
}
