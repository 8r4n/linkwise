//! OFDM DATA waveforms at 48 kHz. The bin assignments, per-record seeds,
//! gap draws and constellation labels follow Saul St John's measured VARA HF
//! [VARA HF level measurements](https://github.com/sstjohn/hfmodem/blob/f6b6cf4e07eac6f5d33b631b94b048847bac3658/docs/protocols/vara/06-speed-gearshift.md)
//! and the corresponding TABLE-bw500-const and TAPER-WINDOW evidence tables.

use rustfft::{Fft, FftPlanner, num_complex::Complex64};
use std::{
    f64::consts::{SQRT_2, TAU},
    sync::Arc,
};

use super::coding::{self, Random24};
mod acquisition;
mod wide;
pub use acquisition::Scan;

const FFT: usize = 1024;
const PREFIX: usize = 128;
const BLEND: usize = 32;
const STRIDE: usize = FFT + PREFIX;
const FS: f64 = 48000.0;

#[derive(Clone, Copy)]
struct Profile {
    seed: u32,
    coded: usize,
    info: usize,
    bpc: usize,
    first_bin: usize,
    carriers: usize,
    gaps: usize,
}

impl Profile {
    fn get(bandwidth: u16, level: u8) -> Option<Self> {
        if bandwidth != 500 {
            return wide::profile(bandwidth, level);
        }
        let (seed, coded, info, bpc) = match level {
            7 => (8_962_378, 3168, 1578, 2),
            8 => (10_365_048, 3168, 2104, 2),
            9 => (13_750_713, 3168, 2524, 2),
            10 => (14_737_177, 4752, 3160, 3),
            11 => (6_898_907, 4752, 3792, 3),
            12 => (5_141_288, 5720, 4755, 4),
            13 => (5_015_752, 7150, 5708, 5),
            _ => return None,
        };
        Some(Self {
            seed,
            coded,
            info,
            bpc,
            first_bin: 27,
            carriers: 11,
            gaps: 4,
        })
    }

    fn coherent(self) -> bool {
        self.bpc >= 4
    }
    fn lead(self) -> usize {
        if self.coherent() { 5 } else { 4 }
    }
    fn body(self) -> usize {
        if self.coherent() { 154 } else { 149 }
    }
}

/// Complete bytes per CRC-protected wire frame, without preparing the modem.
pub fn frame_bytes(bandwidth_hz: u16, level: u8) -> Option<usize> {
    Some(Profile::get(bandwidth_hz, level)?.info / 8)
}

fn constellation(bpc: usize) -> Vec<Complex64> {
    const GRAY: [usize; 8] = [0, 1, 3, 2, 7, 6, 4, 5];
    (0..1 << bpc)
        .map(|label| match bpc {
            2 | 3 => Complex64::from_polar(1.0, TAU * GRAY[label] as f64 / (1 << bpc) as f64),
            4 => {
                let axis = |pair| (2.0 * GRAY[pair] as f64 - 3.0) * 1.1 / (3.0 * SQRT_2);
                Complex64::new(axis(label >> 2), axis(label & 3))
            }
            _ => {
                let mut x = GRAY[label & 3];
                let mut y = (label >> 2) & 1;
                if x == 3 {
                    x = 1 - y;
                    y = 2;
                }
                let axis =
                    |magnitude, sign| (2.0 * magnitude as f64 + 1.0) * (1.0 - 2.0 * sign as f64);
                Complex64::new(axis(x, label >> 4), axis(y, (label >> 3) & 1))
                    * (1.5 / (5.0 * SQRT_2))
            }
        })
        .collect()
}

struct Carrier {
    first_bit: Vec<Option<usize>>,
    rotation: Vec<Complex64>,
    pilots: Vec<usize>,
}
struct Prepared {
    profile: Profile,
    channel: Vec<usize>,
    turbo: Vec<usize>,
    lut: Vec<Complex64>,
    carriers: Vec<Carrier>,
    rise: [f64; BLEND],
    forward: Arc<dyn Fft<f64>>,
    inverse: Arc<dyn Fft<f64>>,
}

/// A reusable modem for one measured bandwidth and speed level.
#[derive(Clone)]
pub struct Waveform(Arc<Prepared>);

impl Waveform {
    pub fn new(bandwidth_hz: u16, level: u8) -> Option<Self> {
        let p = Profile::get(bandwidth_hz, level)?;
        let mut record = Random24(p.seed);
        let channel = record.permutation(p.coded);
        let turbo = record.permutation(p.info);
        let mut scramble = Random24(29_318);
        for _ in 0..p.first_bin * 409 {
            scramble.advance();
        }
        let mut next_bit = 0;
        let carriers = (0..p.carriers)
            .map(|index| {
                let odd = (p.first_bin + index) % 2;
                let mut gaps = Vec::with_capacity(p.gaps);
                while gaps.len() < p.gaps {
                    let row = if p.coherent() {
                        8 * record.draw(19) + odd + 1
                    } else {
                        7 + record.draw(142) - p.lead()
                    };
                    if !gaps.contains(&row) {
                        gaps.push(row);
                    }
                }
                let pilots = if p.coherent() {
                    (0..20).map(|row| 8 * row + odd).collect::<Vec<_>>()
                } else {
                    vec![0]
                };
                let first_bit = (0..p.body())
                    .map(|row| {
                        if pilots.contains(&row) || gaps.contains(&row) {
                            None
                        } else {
                            let first = next_bit;
                            next_bit += p.bpc;
                            Some(first)
                        }
                    })
                    .collect();
                let rotation = (0..p.body())
                    .map(|_| Complex64::from_polar(1.0, -TAU * scramble.draw(129) as f64 / 128.0))
                    .collect();
                for _ in p.body()..409 {
                    scramble.advance();
                }
                Carrier {
                    first_bit,
                    rotation,
                    pilots,
                }
            })
            .collect();
        debug_assert_eq!(next_bit, p.coded);
        let mut fft = FftPlanner::new();
        Some(Self(Arc::new(Prepared {
            profile: p,
            carriers,
            channel,
            turbo,
            lut: constellation(p.bpc),
            rise: std::array::from_fn(|i| (TAU * (i as f64 + 0.5) / 128.0).sin().powi(2)),
            forward: fft.plan_fft_forward(FFT),
            inverse: fft.plan_fft_inverse(FFT),
        })))
    }

    pub fn frame_bytes(&self) -> usize {
        self.0.profile.info / 8
    }
    /// Maximum frames in one over. BW500 level 13 can also send just one.
    pub fn frame_count(&self) -> usize {
        if self.0.profile.bpc == 5 { 2 } else { 1 }
    }
    pub fn samples_for(&self, count: usize) -> Option<usize> {
        let p = self.0.profile;
        (1..=self.frame_count())
            .contains(&count)
            .then(|| (p.lead() + p.body() * count) * STRIDE)
    }
    /// Maximum required receive buffer in samples.
    pub fn burst_samples(&self) -> usize {
        self.samples_for(self.frame_count()).unwrap()
    }

    /// Render one over. For a double over the wire PRNG consumes two lead
    /// draws per lead cell. Only the second lead block is transmitted.
    pub fn synthesize(&self, frames: &[&[u8]], lead_state: u32) -> Option<Vec<f32>> {
        let length = self.samples_for(frames.len())?;
        if lead_state > 0xff_ffff {
            return None;
        }
        let m = &self.0;
        let p = m.profile;
        let bits: Vec<_> = frames
            .iter()
            .map(|f| coding::encode_wire(f, &m.channel, &m.turbo))
            .collect::<Option<_>>()?;
        let mut rng = Random24(lead_state);
        for _ in 0..(frames.len() - 1) * p.carriers * p.lead() {
            rng.advance();
        }
        let lead: Vec<_> = (0..p.carriers * p.lead())
            .map(|_| m.lut[rng.draw(m.lut.len())])
            .collect();
        let mut phase = vec![Complex64::ONE; p.carriers];
        let mut transform = vec![Complex64::ZERO; FFT];
        let mut scratch = vec![Complex64::ZERO; m.inverse.get_inplace_scratch_len()];
        let mut suffix = [0.0; BLEND];
        let mut pcm = vec![0.0; length];
        // All constellation points fit this magnitude, including cross-QAM arms.
        let peak = m.lut.iter().map(|v| v.norm()).fold(1.0, f64::max);
        let gain = 0.5 / (peak * p.carriers as f64);
        for (symbol, output) in pcm.as_chunks_mut::<STRIDE>().0.iter_mut().enumerate() {
            transform.fill(Complex64::ZERO);
            for (i, c) in m.carriers.iter().enumerate() {
                let cell = if symbol < p.lead() {
                    lead[i * p.lead() + symbol]
                } else {
                    let body = symbol - p.lead();
                    let row = body % p.body();
                    let point = c.first_bit[row].map_or(Complex64::ONE, |bit| {
                        let label = bits[body / p.body()][bit..bit + p.bpc]
                            .iter()
                            .fold(0, |label, &b| 2 * label + usize::from(b));
                        m.lut[label]
                    });
                    phase[i] = if p.coherent() {
                        point
                    } else {
                        phase[i] * point
                    };
                    phase[i] * c.rotation[row]
                };
                let bin = p.first_bin + i;
                transform[bin] = cell;
                transform[FFT - bin] = cell.conj();
            }
            m.inverse.process_with_scratch(&mut transform, &mut scratch);
            for (n, (out, v)) in output
                .iter_mut()
                .zip(transform[FFT - PREFIX..].iter().chain(&transform))
                .enumerate()
            {
                let x = if n < BLEND {
                    m.rise[n] * v.re + (1.0 - m.rise[n]) * suffix[n]
                } else {
                    v.re
                };
                *out = (gain * x) as f32;
            }
            for (carry, v) in suffix.iter_mut().zip(&transform) {
                *carry = v.re;
            }
        }
        for (out, rise) in pcm[length - BLEND..].iter_mut().zip(m.rise) {
            *out *= (1.0 - rise) as f32;
        }
        Some(pcm)
    }

    /// Decode a complete aligned over, checking the CRC of every frame.
    pub fn decode_aligned(&self, pcm: &[f32]) -> Option<Vec<Vec<u8>>> {
        let n = (1..=self.frame_count()).find(|&n| self.samples_for(n) == Some(pcm.len()))?;
        if pcm.iter().any(|x| !x.is_finite()) {
            return None;
        }
        let p = self.0.profile;
        let hz = acquisition::frequency_offset(pcm).unwrap_or(0.0);
        pcm[p.lead() * STRIDE..]
            .chunks_exact(p.body() * STRIDE)
            .take(n)
            .map(|body| self.decode_body(body, hz))
            .collect()
    }

    fn decode_body(&self, body: &[f32], offset_hz: f64) -> Option<Vec<u8>> {
        let m = &self.0;
        let p = m.profile;
        let mut cells = vec![Complex64::ZERO; p.body() * p.carriers];
        let mut transform = vec![Complex64::ZERO; FFT];
        let mut scratch = vec![Complex64::ZERO; m.forward.get_inplace_scratch_len()];
        let radians = -TAU * offset_hz / FS;
        let mixer: Vec<_> = (0..FFT)
            .map(|n| Complex64::from_polar(1.0, radians * n as f64))
            .collect();
        for (row, symbol) in body.as_chunks::<STRIDE>().0.iter().enumerate() {
            // Inside the 96-sample clean prefix, with margin on both sides.
            for ((x, &s), &lo) in transform.iter_mut().zip(&symbol[80..]).zip(&mixer) {
                *x = lo * f64::from(s);
            }
            m.forward.process_with_scratch(&mut transform, &mut scratch);
            let advance = Complex64::from_polar(1.0, radians * (row * STRIDE) as f64);
            for (i, c) in m.carriers.iter().enumerate() {
                cells[i * p.body() + row] =
                    transform[p.first_bin + i] * c.rotation[row].conj() * advance;
            }
        }
        let mut observations = Vec::with_capacity(p.coded / p.bpc);
        let mut reference = Complex64::ZERO;
        let mut ref_power = 0.0;
        for (c, carrier_cells) in m.carriers.iter().zip(cells.chunks_exact(p.body())) {
            let power =
                carrier_cells.iter().map(Complex64::norm_sqr).sum::<f64>() / p.body() as f64;
            if !power.is_finite() || power <= 1e-30 {
                return None;
            }
            // Interpolate the complex channel between neighboring coherent
            // pilots. The extra +1 gap cells independently confirm the row.
            // A completely erased pilot provides no estimate of gain. Hold
            // the nearest observed pilot through an erased edge instead.
            let pilots: Vec<_> = c
                .pilots
                .iter()
                .copied()
                .filter(|&k| carrier_cells[k].norm_sqr() > power * 1e-6)
                .collect();
            if p.coherent() && pilots.is_empty() {
                return None;
            }
            let mut upper = 0;
            for row in usize::from(!p.coherent())..p.body() {
                let z = if p.coherent() {
                    if upper + 1 < pilots.len() && row > pilots[upper] {
                        upper += 1;
                    }
                    let hi = pilots[upper];
                    let lo = pilots[upper.saturating_sub(1)];
                    let alpha = (row.saturating_sub(lo) as f64
                        / hi.saturating_sub(lo).max(1) as f64)
                        .min(1.0);
                    let gain = carrier_cells[lo] * (1.0 - alpha) + carrier_cells[hi] * alpha;
                    carrier_cells[row] * gain.conj() / gain.norm_sqr().max(1e-30)
                } else {
                    carrier_cells[row] * carrier_cells[row - 1].conj() / power
                };
                if c.first_bit[row].is_some() {
                    observations.push(z);
                } else if !p.coherent() || c.pilots.binary_search(&row).is_err() {
                    reference += z;
                    ref_power += z.norm();
                }
            }
        }
        if reference.re <= 0.45 * ref_power || !ref_power.is_finite() {
            return None;
        }
        let mut metrics = Vec::with_capacity(p.coded);
        for z in observations {
            if z.norm_sqr() < 1e-20 {
                // Every valid constellation point has nonzero amplitude.
                // Silence is an erasure, including for the inner QAM labels.
                metrics.resize(metrics.len() + p.bpc, 0.0);
                continue;
            }
            let mut distances = [0.0; 32];
            for (d, v) in distances.iter_mut().zip(&m.lut) {
                *d = (z - v).norm_sqr();
            }
            for shift in (0..p.bpc).rev() {
                let mut nearest = [f64::INFINITY; 2];
                for (label, &d) in distances[..m.lut.len()].iter().enumerate() {
                    let bit = (label >> shift) & 1;
                    nearest[bit] = nearest[bit].min(d);
                }
                metrics.push(nearest[0] - nearest[1]); // Decoder uses positive LLR for a one.
            }
        }
        coding::decode_wire(&metrics, &m.channel, &m.turbo)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn repeat_cells_match_the_record_chain() {
        let waveform = Waveform::new(500, 7).unwrap();
        for (carrier, expected) in [(0, [31, 117, 134, 146]), (10, [47, 94, 109, 113])] {
            let repeats: Vec<_> = waveform.0.carriers[carrier]
                .first_bit
                .iter()
                .enumerate()
                .skip(1)
                .filter(|(_, bit)| bit.is_none())
                .map(|(column, _)| column + 4)
                .collect();
            assert_eq!(repeats, expected);
        }
    }
}
