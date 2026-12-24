//! One coherent retry after a weak Level 1 candidate fails ordinary decoding.
//! Integral tone bins leave a common carrier phase at each symbol boundary.
use std::f64::consts::TAU;

use rustfft::num_complex::Complex64;

use crate::modem::{
    bw500::{Column, Frame, Mode, SAMPLE_RATE_HZ, Tone, decode_metrics},
    waveform::energy,
};

// Scan one neighborhood of the energy estimate. A 0.02 Hz step leaves
// at most 0.053 cycle of grid error across a 5.29 s DATA field.
const STEP_HZ: f64 = 0.02;
const RADIUS: i32 = 150;
const WIDTH: f64 = 6.0; // symbols, slightly more than one pilot interval

fn unit_tone(tone: &Tone, chunk: &[f32], norm: f64) -> Complex64 {
    let (re, im) = tone.project(chunk);
    Complex64::new(re, im) / norm
}

fn pilots(mode: &Mode, tones: &[Tone], samples: &[f32], norms: &[f64]) -> Vec<(usize, Complex64)> {
    mode.columns
        .iter()
        .zip(samples.chunks_exact(mode.symbol))
        .enumerate()
        .filter_map(|(i, (column, chunk))| match column {
            Column::Reference(bin) => Some((i, unit_tone(&tones[*bin], chunk, norms[i]))),
            Column::Data(_) => None,
        })
        .collect()
}

fn rotation(index: usize, radians: f64) -> Complex64 {
    Complex64::from_polar(1.0, -(index as f64) * radians)
}

pub(super) fn recover(mode: &Mode, tones: &[Tone], samples: &[f32], hz: f64) -> Option<Frame> {
    let norms: Vec<_> = samples
        .chunks_exact(mode.symbol)
        .map(|chunk| {
            (energy(chunk) * mode.symbol as f64 / 2.0)
                .max(f64::EPSILON)
                .sqrt()
        })
        .collect();
    let references = pilots(mode, tones, samples, &norms);
    let scale = TAU * mode.symbol as f64 / f64::from(SAMPLE_RATE_HZ);
    let (carrier, peak) = (-RADIUS..=RADIUS)
        .map(|step| {
            let f = hz + f64::from(step) * STEP_HZ;
            let sum: Complex64 = references
                .iter()
                .map(|&(i, value)| value * rotation(i, f * scale))
                .sum();
            (f, sum.norm())
        })
        .max_by(|a, b| a.1.total_cmp(&b.1))?;
    // Reject phase-inconsistent pilots before making another CRC attempt.
    let mass: f64 = references.iter().map(|(_, value)| value.norm()).sum();
    if mass == 0.0 || peak < 0.5 * mass {
        return None;
    }

    let tones = mode.tones_at(carrier);
    let radians = carrier * scale;
    let mut aligned = pilots(mode, &tones, samples, &norms);
    for (i, value) in &mut aligned {
        *value *= rotation(*i, radians);
    }
    decode_metrics(mode, samples, |i, bins, chunk| {
        // Smooth complex gain locally. Faded or disagreeing references
        // cancel, reducing the coherent contribution without amplifying noise.
        let mut gain = Complex64::default();
        let mut total = 0.0;
        for &(j, value) in &aligned {
            let distance = i.abs_diff(j) as f64 / WIDTH;
            let weight = (-0.5 * distance * distance).exp();
            total += weight;
            gain += weight * value;
        }
        let phase = rotation(i, radians) * (gain / total).conj();
        bins.map(|bin| {
            let z = unit_tone(&tones[bin], chunk, norms[i]);
            0.5 * z.norm_sqr() + (phase * z).re
        })
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::modem::{
        bw500::{Level, decode_aligned, synthesize},
        receiver::{Receiver, Reception},
    };

    // An interfering tone has greater energy but the opposite phase.
    // Use a different wrong choice in each DATA symbol. The reference
    // symbols see a guard tone that keeps the fast path below threshold.
    fn mixture(mode: &Mode, frame: &Frame, offset: f64) -> Vec<f32> {
        let clean = synthesize(Level::One, std::slice::from_ref(frame)).unwrap();
        let tones = mode.tones();
        let mut audio = Vec::new();
        let data = &clean[mode.lead * mode.symbol..];
        for (i, (column, chunk)) in mode
            .columns
            .iter()
            .zip(data.chunks_exact(mode.symbol))
            .enumerate()
        {
            let (wanted, other, strength) = match column {
                Column::Reference(bin) => (mode.first_bin + bin, mode.first_bin - 1, 0.38),
                Column::Data(bins) => {
                    let k = (0..8)
                        .max_by(|&a, &b| {
                            tones[bins[a]]
                                .power(chunk)
                                .total_cmp(&tones[bins[b]].power(chunk))
                        })
                        .unwrap();
                    (
                        mode.first_bin + bins[k],
                        mode.first_bin + bins[(k + 1 + i % 7) % 8],
                        0.25,
                    )
                }
            };
            for j in 0..mode.symbol {
                let t = audio.len() as f64 / f64::from(SAMPLE_RATE_HZ);
                let phase = TAU * (offset * t + 0.08 * t * t) + 1.3;
                let tone = |bin| (phase + TAU * (bin * j) as f64 / mode.symbol as f64).sin();
                audio.push((0.2 * tone(wanted) - strength * tone(other)) as f32);
            }
        }
        audio
    }

    #[test]
    fn coherent_retry_recovers_adjacent_drifting_frames_and_flushes_once() {
        let mode = Mode::new(Level::One);
        let mut receiver = Receiver::new().with_pilot_acquisition();
        let mut hits = Vec::new();
        let add = |event: Reception| event.frames.into_iter().map(|hit| hit.frame);
        let mut expected = Vec::new();
        for (control, offset) in [(19, -10.6), (222, 9.1)] {
            let frame = Frame {
                payload: vec![control; 9],
                control,
            };
            let audio = mixture(&mode, &frame, offset);
            let hz = offset + 0.4;
            let tones = mode.tones_at(hz);
            assert!(decode_aligned(&mode, &tones, &audio).is_none());
            assert_eq!(recover(&mode, &tones, &audio, hz).as_ref(), Some(&frame));
            expected.push(frame);
            for chunk in audio.chunks(997) {
                receiver
                    .push(chunk, |event| hits.extend(add(event)))
                    .unwrap();
            }
        }
        assert_eq!(hits, expected[..1]);
        receiver.finish(|event| hits.extend(add(event)));
        assert_eq!(hits, expected);
    }
}
