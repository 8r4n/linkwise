use rustfft::{FftPlanner, num_complex::Complex32};

// Move the positive-frequency spectrum on a zero-padded Fourier grid. Taking
// the real part restores the conjugate image. This introduces carrier offset
// while preserving the original sample clock and known burst duration.
pub fn shift_carriers(samples: &[f32], bins: isize) -> Vec<f32> {
    let size = samples.len().next_power_of_two();
    let mut spectrum = vec![Complex32::default(); size];
    for (dst, &sample) in spectrum.iter_mut().zip(samples) {
        dst.re = sample;
    }
    let mut planner = FftPlanner::new();
    planner.plan_fft_forward(size).process(&mut spectrum);
    spectrum[0] = Complex32::default();
    spectrum[size / 2..].fill(Complex32::default());
    spectrum.rotate_right(bins.rem_euclid(size as isize) as usize);
    planner.plan_fft_inverse(size).process(&mut spectrum);
    spectrum[..samples.len()]
        .iter()
        .map(|z| z.re * 2.0 / size as f32)
        .collect()
}
