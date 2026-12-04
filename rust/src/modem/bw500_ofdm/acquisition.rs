//! Fixed-size BW500 level-7 interface for the continuous receiver.
use super::{FRAME_BYTES, ofdm};
use std::ops::Range;

#[derive(Clone)]
pub(crate) struct Scan(ofdm::Scan);

impl Scan {
    pub(crate) fn new() -> Self {
        Self(ofdm::Scan::new(500, &[7]).unwrap())
    }

    pub(crate) fn push(
        &mut self,
        audio: &[f32],
        base: u64,
        mut emit: impl FnMut(Range<u64>, [u8; FRAME_BYTES]),
    ) {
        self.0
            .push(audio, base, |_, range, frames| emit(range, frame(frames)));
    }

    pub(crate) fn finish(
        &mut self,
        audio: &[f32],
        base: u64,
        mut emit: impl FnMut(Range<u64>, [u8; FRAME_BYTES]),
    ) {
        self.0
            .finish(audio, base, |_, range, frames| emit(range, frame(frames)));
    }
}

fn frame(mut frames: Vec<Vec<u8>>) -> [u8; FRAME_BYTES] {
    frames
        .pop()
        .expect("one level-7 frame")
        .try_into()
        .expect("level-7 frame length")
}
