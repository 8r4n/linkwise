//! Bounded level-one acquisition below the fast path's pilot threshold.
use super::{HOP, Mode, ROTATED_OFFSETS_HZ, Scan, decode_aligned, reference_score};
use crate::modem::receiver::ReceivedFrame;

mod tracking;

// Fraction of power in the expected bin within the 25-bin FFT window.
// Also require distributed support so a few loud tones cannot start a search.
pub(super) const MIN_SCORE: f32 = 0.14;

pub(super) struct Peak {
    start: u64,
    score: f32,
    hz: f64,
}

impl Scan {
    pub(super) fn track(&mut self, start: u64, score: f32, offset: usize) {
        if self.peak.as_ref().is_some_and(|peak| peak.score >= score) {
            return;
        }
        let profile = &self.profiles[0];
        let Some(first) = self.long.powers.len().checked_sub(profile.history_needed) else {
            return;
        };
        let support = profile
            .pilots
            .iter()
            .filter(|&&(index, bin)| self.long.powers[first + index][offset][bin] >= 0.10)
            .count();
        if support >= 12 {
            self.peak = Some(Peak {
                start,
                score,
                hz: ROTATED_OFFSETS_HZ[offset].into(),
            });
        }
    }

    pub(super) fn ready(&self, end: u64) -> bool {
        let mode = &self.profiles[0].mode;
        self.peak
            .as_ref()
            .is_some_and(|peak| end - peak.start >= (mode.samples_per_frame() + mode.symbol) as u64)
    }

    // Use absolute positions across ring-buffer eviction. The caller supplies
    // only samples available at this hop (or the final, possibly partial hop).
    pub(crate) fn finish(&mut self, audio: &[f32], base: u64, mut emit: impl FnMut(ReceivedFrame)) {
        let Some(peak) = self.peak.take() else { return };
        if peak.start < base || peak.start + (HOP as u64) < self.last_end {
            return;
        }
        let mode = &self.profiles[0].mode;
        let length = mode.samples_per_frame();
        let nominal = (peak.start - base) as usize;
        let coarse = &audio[nominal..nominal + length];
        let hz = best_frequency(mode, coarse, peak.hz, 2.0, 4);
        let tones = mode.tones_at(hz);
        let first = nominal.saturating_sub(2 * HOP);
        let last = (nominal + 2 * HOP).min(audio.len() - length);
        let (index, _) = (first..=last)
            .step_by(16)
            .map(|i| (i, reference_score(mode, &tones, &audio[i..i + length])))
            .max_by(|a, b| a.1.total_cmp(&b.1))
            .unwrap();
        let start = base + index as u64;
        if start + (HOP as u64) < self.last_end {
            return;
        }
        let samples = &audio[index..index + length];
        let hz = best_frequency(mode, samples, hz, 0.25, 6);
        let tones = mode.tones_at(hz);
        // This score is normalized against the full audio passband.
        if reference_score(mode, &tones, samples) < 0.03 {
            return;
        }
        let frame = decode_aligned(mode, &tones, samples)
            .or_else(|| tracking::recover(mode, &tones, samples, hz));
        if let Some(frame) = frame {
            self.last_end = start + length as u64;
            emit(ReceivedFrame {
                level: mode.level.number(),
                samples: start..self.last_end,
                frame,
            });
        }
    }
}

fn best_frequency(mode: &Mode, samples: &[f32], center: f64, step: f64, radius: i32) -> f64 {
    (-radius..=radius)
        .map(|i| {
            let hz = center + f64::from(i) * step;
            (hz, reference_score(mode, &mode.tones_at(hz), samples))
        })
        .max_by(|a, b| a.1.total_cmp(&b.1))
        .unwrap()
        .0
}

#[cfg(test)]
mod tests {
    use crate::modem::{
        bw500::{Column, Frame, Level, Mode, sensitivity::translate, synthesize},
        receiver::{Receiver, Reception},
    };
    use rustfft::FftPlanner;
    use std::{f32::consts::TAU, ops::Range};

    fn mixed(frames: &[Frame], hz: f32, erase_data: bool) -> Vec<f32> {
        let mode = Mode::new(Level::One);
        let burst = synthesize(Level::One, frames).unwrap();
        let mut audio = vec![0.0; 911];
        audio.extend(burst);
        if erase_data {
            for (column, samples) in mode
                .columns
                .iter()
                .zip(audio[911 + mode.lead * mode.symbol..].chunks_exact_mut(mode.symbol))
            {
                if matches!(column, Column::Data(_)) {
                    samples.fill(0.0);
                }
            }
        }
        // A stronger guard tone drives normalized pilot power to about 0.20.
        let step = TAU * (mode.first_bin - 1) as f32 / mode.symbol as f32;
        for (i, sample) in audio.iter_mut().enumerate() {
            *sample = *sample * 0.4 + 0.40 * (step * i as f32).sin();
        }
        translate(&audio, hz, &mut FftPlanner::new())
    }

    fn collect(audio: &[f32], chunk: usize) -> (usize, Vec<(Range<u64>, Frame)>) {
        let mut receiver = Receiver::new().with_pilot_acquisition();
        let mut hits = Vec::new();
        let add = |event: Reception| event.frames.into_iter().map(|f| (f.samples, f.frame));
        for block in audio.chunks(chunk) {
            receiver
                .push(block, |event| hits.extend(add(event)))
                .unwrap();
        }
        let live = hits.len();
        receiver.finish(|event| hits.extend(add(event)));
        (live, hits)
    }

    #[test]
    fn adjacent_weak_frames_stream_and_flush_once_at_partial_hop() {
        let frames = [
            Frame {
                payload: (0..9).collect(),
                control: 0x42,
            },
            Frame {
                payload: vec![0xab; 9],
                control: 0x13,
            },
        ];
        for hz in [-8.75, 14.5] {
            let audio = mixed(&frames, hz, false);
            let (live, hits) = collect(&audio, 997);
            assert_eq!(live, 1, "{hz} Hz");
            assert_eq!(
                hits.iter().map(|(_, f)| f).collect::<Vec<_>>(),
                frames.iter().collect::<Vec<_>>()
            );
            assert_eq!(collect(&audio, 137), (live, hits));
        }
    }

    #[test]
    fn pilots_alone_cannot_advance_the_stream() {
        let frame = Frame {
            payload: vec![0x55; 9],
            control: 0x21,
        };
        let mut audio = mixed(std::slice::from_ref(&frame), 10.5, true);
        audio.extend(mixed(std::slice::from_ref(&frame), 10.5, false));
        let (_, hits) = collect(&audio, 480);
        assert_eq!(hits.len(), 1);
        assert!(hits[0].0.start > (audio.len() / 2) as u64);
        assert_eq!(hits[0].1, frame);
    }
}
