//! Fixed-size BW500 level-7 interface to the shared OFDM modem.

use super::ofdm;
pub(crate) mod acquisition;

/// Complete level-7 wire frame, including the control byte and big-endian CRC.
pub const FRAME_BYTES: usize = 197;
/// 153 symbols, including the lead and phase reference.
pub const BURST_SAMPLES: usize = 153 * 1152;

pub struct Waveform(ofdm::Waveform);

impl Default for Waveform {
    fn default() -> Self {
        Self::new()
    }
}

impl Waveform {
    pub fn new() -> Self {
        Self(ofdm::Waveform::new(500, 7).unwrap())
    }
    pub fn synthesize(&self, frame: &[u8; FRAME_BYTES], lead_state: u32) -> Option<Vec<f32>> {
        self.0.synthesize(&[frame], lead_state)
    }
    pub fn decode_aligned(&self, samples: &[f32]) -> Option<[u8; FRAME_BYTES]> {
        self.0.decode_aligned(samples)?.pop()?.try_into().ok()
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    use rustfft::num_complex::Complex64;
    use std::f64::consts::TAU;
    const FFT_SIZE: usize = 1024;
    const PREFIX: usize = 128;
    const BLEND: usize = 32;
    const STRIDE: usize = FFT_SIZE + PREFIX;
    const LEAD: usize = 4;
    const CARRIERS: usize = 11;
    const QPSK: [Complex64; 4] = [
        Complex64::ONE,
        Complex64::I,
        Complex64::new(0.0, -1.0),
        Complex64::new(-1.0, 0.0),
    ];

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
