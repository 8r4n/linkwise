//! 48 kHz BW500 level-7 OFDM bursts. Geometry, constellation and
//! scrambler follow Saul St John's VARA HF measurements, sections 01, 03 and
//! 06 and the evidence tables TABLE-bw500-const and TAPER-WINDOW.

use std::{f64::consts::TAU, sync::Arc};

use rustfft::{Fft, FftPlanner, num_complex::Complex64};

use super::coding::{self, Random24};

pub(crate) mod acquisition;

/// Complete wire frame, including the control byte and big-endian CRC.
pub const FRAME_BYTES: usize = 197;
const INFO_BITS: usize = 1578;
const CODED_BITS: usize = 3168;
const FFT_SIZE: usize = 1024;
const PREFIX: usize = 128;
const BLEND: usize = 32;
const STRIDE: usize = PREFIX + FFT_SIZE;
const FIRST_BIN: usize = 27;
const CARRIERS: usize = 11;
const LEAD: usize = 4;
const BODY: usize = 1 + 148; // One phase reference, then 148 differential steps.
/// Exact length of one burst, including its lead and edge tapers.
pub const BURST_SAMPLES: usize = (LEAD + BODY) * STRIDE;
const QPSK: [Complex64; 4] = [
    Complex64::new(1.0, 0.0),
    Complex64::new(0.0, 1.0),
    Complex64::new(0.0, -1.0),
    Complex64::new(-1.0, 0.0),
];

struct Carrier {
    /// Index of the first bit of a pair in channel order. The reference and
    /// repeat cells hold phase and consume no bits.
    bit: [Option<usize>; BODY],
    rotation: [Complex64; BODY],
}

pub struct Waveform {
    channel: Vec<usize>,
    turbo: Vec<usize>,
    carriers: [Carrier; CARRIERS],
    rise: [f64; BLEND],
    forward: Arc<dyn Fft<f64>>,
    inverse: Arc<dyn Fft<f64>>,
}

impl Default for Waveform {
    fn default() -> Self {
        Self::new()
    }
}

impl Waveform {
    pub fn new() -> Self {
        let mut record = Random24(8_962_378);
        let channel = record.permutation(CODED_BITS);
        let turbo = record.permutation(INFO_BITS);
        // The scramble stream has 409 columns for each absolute FFT bin,
        // including the unused bins below the occupied band.
        let mut scramble = Random24(29_318);
        for _ in 0..FIRST_BIN * 409 {
            scramble.advance();
        }
        let carriers = std::array::from_fn(|carrier| {
            let mut gaps = [0; 4];
            for i in 0..gaps.len() {
                loop {
                    let symbol = 7 + record.draw(142);
                    if !gaps[..i].contains(&symbol) {
                        gaps[i] = symbol;
                        break;
                    }
                }
            }
            let mut next_bit = carrier * (CODED_BITS / CARRIERS);
            let bit = std::array::from_fn(|column| {
                if column == 0 || gaps.contains(&(LEAD + column)) {
                    return None;
                }
                let start = next_bit;
                next_bit += 2;
                Some(start)
            });
            let rotation = std::array::from_fn(|_| {
                Complex64::from_polar(1.0, -TAU * scramble.draw(129) as f64 / 128.0)
            });
            for _ in BODY..409 {
                scramble.advance();
            }
            Carrier { bit, rotation }
        });
        let rise = std::array::from_fn(|i| (TAU * (i as f64 + 0.5) / 128.0).sin().powi(2));
        let mut planner = FftPlanner::new();
        Self {
            channel,
            turbo,
            carriers,
            rise,
            forward: planner.plan_fft_forward(FFT_SIZE),
            inverse: planner.plan_fft_inverse(FFT_SIZE),
        }
    }

    /// Render one CRC-protected wire frame to mono PCM. `lead_state` is the
    /// transmitter's 24-bit session PRNG state immediately before the first
    /// lead draw. An invalid state or frame CRC returns `None`.
    pub fn synthesize(&self, frame: &[u8; FRAME_BYTES], lead_state: u32) -> Option<Vec<f32>> {
        if lead_state > 0xff_ffff {
            return None;
        }
        let bits: [u8; CODED_BITS] = coding::encode_frame(frame, &self.channel, &self.turbo)?;
        let mut lead_stream = Random24(lead_state);
        let lead: [[Complex64; LEAD]; CARRIERS] =
            std::array::from_fn(|_| std::array::from_fn(|_| QPSK[lead_stream.draw(4)]));
        let mut phase = [QPSK[0]; CARRIERS];
        let mut transform = vec![Complex64::default(); FFT_SIZE];
        let mut scratch = vec![Complex64::default(); self.inverse.get_inplace_scratch_len()];
        let mut suffix = [0.0; BLEND];
        let mut pcm = vec![0.0; BURST_SAMPLES];
        for (symbol, output) in pcm.as_chunks_mut::<STRIDE>().0.iter_mut().enumerate() {
            transform.fill(Complex64::default());
            for (i, carrier) in self.carriers.iter().enumerate() {
                let cell = if symbol < LEAD {
                    lead[i][symbol]
                } else {
                    let column = symbol - LEAD;
                    if let Some(bit) = carrier.bit[column] {
                        let value = (bits[bit] << 1) | bits[bit + 1];
                        phase[i] *= QPSK[usize::from(value)];
                    }
                    phase[i] * carrier.rotation[column]
                };
                let bin = FIRST_BIN + i;
                transform[bin] = cell;
                transform[FFT_SIZE - bin] = cell.conj();
            }
            self.inverse
                .process_with_scratch(&mut transform, &mut scratch);
            // RustFFT's unscaled inverse sums the conjugate pairs. This gain
            // leaves their largest possible coherent sum at full scale.
            let gain = 0.5 / CARRIERS as f64;
            let cyclic = transform[FFT_SIZE - PREFIX..].iter().chain(&transform);
            for (n, (sample, value)) in output.iter_mut().zip(cyclic).enumerate() {
                let value = if n < BLEND {
                    let rise = self.rise[n];
                    rise * value.re + (1.0 - rise) * suffix[n]
                } else {
                    value.re
                };
                *sample = (gain * value) as f32;
            }
            for (sample, value) in suffix.iter_mut().zip(&transform) {
                *sample = value.re;
            }
        }
        // The final symbol ends on its own falling ramp, without a suffix.
        for (sample, rise) in pcm[BURST_SAMPLES - BLEND..].iter_mut().zip(self.rise) {
            *sample *= (1.0 - rise) as f32;
        }
        Some(pcm)
    }

    /// Decode one complete, time-aligned burst starting at the first prefix
    /// sample. Timing acquisition and carrier-frequency tracking belong to
    /// the caller. A malformed length, nonfinite sample or bad CRC returns
    /// `None`.
    pub fn decode_aligned(&self, samples: &[f32]) -> Option<[u8; FRAME_BYTES]> {
        if samples.len() != BURST_SAMPLES || samples.iter().any(|value| !value.is_finite()) {
            return None;
        }
        self.decode_at_frequency(samples, 0.0, false)
    }

    fn decode_at_frequency(
        &self,
        samples: &[f32],
        offset_hz: f64,
        check_repeats: bool,
    ) -> Option<[u8; FRAME_BYTES]> {
        let mut metrics = [0.0; CODED_BITS];
        let mut previous = [Complex64::default(); CARRIERS];
        let mut transform = vec![Complex64::default(); FFT_SIZE];
        let mut scratch = vec![Complex64::default(); self.forward.get_inplace_scratch_len()];
        let radians = -TAU * offset_hz / f64::from(super::bw500::SAMPLE_RATE_HZ);
        let rotation: Vec<_> = (0..FFT_SIZE)
            .map(|n| Complex64::from_polar(1.0, radians * n as f64))
            .collect();
        // Each FFT uses a local oscillator starting at phase zero. Correct
        // the remaining inter-symbol rotation in the differential step.
        let advance = Complex64::from_polar(1.0, radians * STRIDE as f64);
        let mut repeat_signal = 0.0;
        let mut repeat_power = 0.0;
        let symbols = samples.as_chunks::<STRIDE>().0;
        for (column, symbol) in symbols[LEAD..].iter().enumerate() {
            // Halfway into the clean 96-sample prefix avoids both edge tapers.
            // The constant phase offset per bin cancels in the differential.
            let start = PREFIX - (PREFIX - BLEND) / 2;
            for ((value, &sample), &phase) in
                transform.iter_mut().zip(&symbol[start..]).zip(&rotation)
            {
                *value = phase * f64::from(sample);
            }
            self.forward
                .process_with_scratch(&mut transform, &mut scratch);
            for (i, carrier) in self.carriers.iter().enumerate() {
                let cell = transform[FIRST_BIN + i] * carrier.rotation[column].conj();
                let step = cell * previous[i].conj() * advance;
                if let Some(bit) = carrier.bit[column] {
                    // Max-log bit scores for steps [1, +j, -j, -1].
                    metrics[bit] = -step.re - step.im;
                    metrics[bit + 1] = step.im - step.re;
                } else if column != 0 {
                    // All 44 known repeats have a +1 differential step.
                    repeat_signal += step.re;
                    repeat_power += step.norm();
                }
                previous[i] = cell;
            }
        }
        if check_repeats && repeat_signal <= 0.5 * repeat_power {
            return None;
        }
        coding::decode_frame(&metrics, &self.channel, &self.turbo)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn repeat_cells_match_the_record_chain() {
        let waveform = Waveform::new();
        for (carrier, expected) in [(0, [31, 117, 134, 146]), (10, [47, 94, 109, 113])] {
            let repeats: Vec<_> = waveform.carriers[carrier]
                .bit
                .iter()
                .enumerate()
                .skip(1)
                .filter(|(_, bit)| bit.is_none())
                .map(|(column, _)| column + LEAD)
                .collect();
            assert_eq!(repeats, expected);
        }
    }

    #[test]
    fn lead_bins_reference_and_edge_windows_follow_the_measured_grid() {
        // Full L7 counter over in TABLE-bw500-const, tape 20260926T053832Z.
        let mut frame = [0; FRAME_BYTES];
        for (i, byte) in frame[..194].iter_mut().enumerate() {
            *byte = 35 + i as u8;
        }
        frame[194..].copy_from_slice(&[0x99, 0x94, 0xca]);
        let pcm = Waveform::new().synthesize(&frame, 9_942_433).unwrap();
        // Direct projection of the real PCM at the FFT origin. Recover the
        // complex amplitude of one positive-frequency carrier at unity gain.
        let bin_value = |symbol: usize, bin: usize| {
            let start = symbol * STRIDE + PREFIX;
            pcm[start..start + FFT_SIZE]
                .iter()
                .enumerate()
                .map(|(n, &x)| {
                    let angle = -TAU * (bin * n) as f64 / FFT_SIZE as f64;
                    Complex64::from_polar(f64::from(x), angle)
                })
                .sum::<Complex64>()
                * (2 * CARRIERS) as f64
                / FFT_SIZE as f64
        };
        for (symbol, expected) in [QPSK[1], QPSK[2], QPSK[0], QPSK[1]].iter().enumerate() {
            assert!((bin_value(symbol, 27) - expected).norm() < 1e-6);
        }
        assert!(bin_value(LEAD, 26).norm() < 1e-6);
        assert!(bin_value(LEAD, 38).norm() < 1e-6);
        for (bin, phase) in [(27, 89), (32, 63), (37, 59)] {
            let expected = Complex64::from_polar(1.0, -TAU * f64::from(phase) / 128.0);
            assert!((bin_value(LEAD, bin) - expected).norm() < 1e-6);
        }
        // Both bits of these cells are systematic. Reading them directly
        // from the whitened counter frame gives labels 1, 0, 3, 2, 1.
        // Include each bin's scramble delta to predict the angle in the PCM.
        // Bin 36 symbol 100 immediately follows a repeat at symbol 99.
        for (bin, symbol, angle) in [
            (27, 7, 73),
            (27, 8, 28),
            (27, 9, 9),
            (27, 26, 51),
            (36, 100, 118),
        ] {
            let step = bin_value(symbol, bin) * bin_value(symbol - 1, bin).conj();
            let expected = Complex64::from_polar(1.0, TAU * f64::from(angle) / 128.0);
            assert!((step - expected).norm() < 1e-6);
        }
        for n in 0..BLEND {
            let rise = ((n as f64 + 0.5) * std::f64::consts::PI / 64.0)
                .sin()
                .powi(2) as f32;
            assert!((pcm[n] - rise * pcm[FFT_SIZE + n]).abs() < 1e-6);
            let blend = (1.0 - rise) * pcm[PREFIX + n] + rise * pcm[STRIDE + FFT_SIZE + n];
            assert!((pcm[STRIDE + n] - blend).abs() < 1e-6);
            let end = BURST_SAMPLES - BLEND + n;
            assert!((pcm[end] - (1.0 - rise) * pcm[end - FFT_SIZE]).abs() < 1e-6);
        }
    }
}
