//! Differential tone geometry from Kestrel's measured `rx.varatone.ROWS`.

/// A validated bandwidth and speed-level pair in the staggered tone family.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Level {
    bandwidth_hz: u16,
    number: u8,
}

pub(super) struct Record {
    pub(super) seed: u32,
    pub(super) info: usize,
    pub(super) bands: usize,
    pub(super) pilots: usize,
    spacing_hz: usize,
    pub(super) pulse: Pulse,
}

#[derive(Clone, Copy)]
pub(super) enum Pulse {
    P500,
    P8,
    P9,
}

impl Level {
    // Preserve the original BW500 constructor names.
    #[allow(non_upper_case_globals)]
    pub const Five: Self = Self {
        bandwidth_hz: 500,
        number: 5,
    };
    #[allow(non_upper_case_globals)]
    pub const Six: Self = Self {
        bandwidth_hz: 500,
        number: 6,
    };

    pub fn new(bandwidth_hz: u16, number: u8) -> Option<Self> {
        matches!(
            (bandwidth_hz, number),
            (500, 5..=6) | (2300, 5..=9) | (2750, 5..=10)
        )
        .then_some(Self {
            bandwidth_hz,
            number,
        })
    }

    pub fn bandwidth_hz(self) -> u16 {
        self.bandwidth_hz
    }

    pub fn number(self) -> u8 {
        self.number
    }

    pub(super) fn record(self) -> Record {
        use Pulse::*;
        let (seed, info, bands, pilots, spacing_hz, pulse) = match (self.bandwidth_hz, self.number)
        {
            (500, 5) => (9_007_905, 744, 2, 18, 300, P500),
            (500, 6) => (11_166_657, 1080, 3, 12, 180, P8),
            (bw, 5) => (
                15_597_635,
                1080,
                3,
                12,
                if bw == 2300 { 600 } else { 900 },
                P500,
            ),
            (bw, 6) => (
                12_826_936,
                1410,
                4,
                9,
                if bw == 2300 { 500 } else { 660 },
                P500,
            ),
            (bw, 7) => (
                11_990_104,
                2076,
                6,
                6,
                if bw == 2300 { 320 } else { 420 },
                P8,
            ),
            (bw, 8) => (
                4_346_103,
                2754,
                8,
                5,
                if bw == 2300 { 228 } else { 320 },
                P8,
            ),
            (bw, 9) => (
                3_400_245,
                3424,
                10,
                4,
                if bw == 2300 { 210 } else { 250 },
                P9,
            ),
            (2750, 10) => (15_908_083, 4466, 13, 3, 210, P9),
            _ => unreachable!("validated tone profile"),
        };
        Record {
            seed,
            info,
            bands,
            pilots,
            spacing_hz,
            pulse,
        }
    }

    pub(super) fn symbols(self) -> usize {
        let record = self.record();
        super::LEAD + 1 + record.pilots + record.coded() / (2 * record.bands)
    }

    /// Complete wire bytes including control and big-endian CRC.
    pub fn frame_bytes(self) -> usize {
        self.record().info / 8
    }

    /// One phase reference plus eight lead cells per carrier in the session stream.
    pub fn lead_draws(self) -> usize {
        (super::LEAD + 1) * self.record().bands
    }

    pub fn pulse_taps(self) -> usize {
        match self.record().pulse {
            Pulse::P500 => 513,
            Pulse::P8 | Pulse::P9 => 2049,
        }
    }

    pub fn burst_samples(self) -> usize {
        let max_stagger = if self.record().bands == 3 { 336 } else { 256 };
        (self.symbols() - 1) * super::HOP + max_stagger + self.pulse_taps()
    }
}

impl Record {
    pub(super) fn coded(&self) -> usize {
        2 * self.info + 12
    }

    pub(super) fn carrier(&self, band: usize) -> (f64, usize) {
        let center =
            1500.0 + self.spacing_hz as f64 * (band as f64 - (self.bands - 1) as f64 / 2.0);
        let stagger = if self.bands == 3 {
            [0, 176, 336][band]
        } else {
            256 * (band % 2)
        };
        (center, stagger)
    }
}
