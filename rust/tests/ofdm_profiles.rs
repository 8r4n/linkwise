use linkwise::modem::ofdm::{Scan, Waveform, frame_bytes};
use rustfft::{FftPlanner, num_complex::Complex64};
use sha2::{Digest, Sha256};

#[path = "support/frequency.rs"]
mod frequency;

// Measured counter payloads, lead seeds and controls in W9SSJ's
// TABLE-bw500-const. Digests from independent Kestrel varaofdm_tx.cells,
// f6b6cf4e07eac6f5d33b631b94b048847bac3658. Hash every complex carrier,
// including the lead, in (symbol, bin, real/imag) order, rounded to 0.001.
struct Case {
    level: u8,
    len: usize,
    first: u8,
    control: u8,
    seed: u32,
    crcs: &'static [u16],
    digest: &'static str,
}

const CASES: &[Case] = &[
    Case {
        level: 8,
        len: 263,
        first: 237,
        control: 0x81,
        seed: 1738267,
        crcs: &[0xc916],
        digest: "092d66310625f9b34703fac55d26805f6469b8ab8e918518226fcfe8051fc89c",
    },
    Case {
        level: 9,
        len: 315,
        first: 176,
        control: 0x89,
        seed: 15830618,
        crcs: &[0x3dc3],
        digest: "93941f2e670281c26f05120b146a1a646f2de5bd174aa84e64788d09f6d1e5ac",
    },
    Case {
        level: 10,
        len: 395,
        first: 74,
        control: 0x91,
        seed: 12254096,
        crcs: &[0x4dd3],
        digest: "7e91000a4845528af04550c0c013af205c8820d7a5304a9d50ad626206467e70",
    },
    Case {
        level: 11,
        len: 474,
        first: 160,
        control: 0x8d,
        seed: 10227278,
        crcs: &[0x7510],
        digest: "f27b648c067e85d973f98bd2f229690fbe2f51328c5a02cca0526e013cc47130",
    },
    Case {
        level: 12,
        len: 594,
        first: 47,
        control: 0x99,
        seed: 7911975,
        crcs: &[0xa0be],
        digest: "872bb4336afd7d622643e3b277254cc167bc531289f158ea20176e41ed5f0704",
    },
    Case {
        level: 13,
        len: 713,
        first: 126,
        control: 0x99,
        seed: 2751532,
        crcs: &[0x87d0],
        digest: "16880bc00abbd28b392b0c98fe15b979e7f2d960f1622ad0cde183e1df2b2f66",
    },
    Case {
        level: 13,
        len: 713,
        first: 34,
        control: 0x99,
        seed: 15284671,
        crcs: &[0x1db0, 0x4f33],
        digest: "1873709ed17c72bd2c456e58885c97c3dd78a327815b660b525f86d9c78ffa0e",
    },
];

fn frames(case: &Case) -> Vec<Vec<u8>> {
    let count = case.len - 3;
    case.crcs
        .iter()
        .enumerate()
        .map(|(j, crc)| {
            let mut frame: Vec<_> = (0..count)
                .map(|i| case.first.wrapping_add((i + j * count) as u8))
                .collect();
            frame.push(case.control);
            frame.extend(crc.to_be_bytes());
            frame
        })
        .collect()
}

fn render(case: &Case) -> Vec<f32> {
    let frames = frames(case);
    Waveform::new(500, case.level)
        .unwrap()
        .synthesize(
            &frames.iter().map(Vec::as_slice).collect::<Vec<_>>(),
            case.seed,
        )
        .unwrap()
}

#[test]
fn every_narrowband_ofdm_carrier_matches_the_independent_transmitter() {
    let fft = FftPlanner::new().plan_fft_forward(1024);
    for c in CASES {
        let w = Waveform::new(500, c.level).unwrap();
        let pcm = render(c);
        assert_eq!(frame_bytes(500, c.level), Some(c.len));
        assert_eq!(Some(pcm.len()), w.samples_for(c.crcs.len()));
        assert_eq!(w.decode_aligned(&pcm), Some(frames(c)));
        let mut hash = Sha256::new();
        let peak = match c.level {
            12 => 1.1,
            13 => 34.0_f64.sqrt() * 1.5 / 50.0_f64.sqrt(),
            _ => 1.0,
        };
        for symbol in pcm.as_chunks::<1152>().0 {
            let mut bins: Vec<_> = symbol[80..1104]
                .iter()
                .map(|&x| Complex64::new(f64::from(x), 0.0))
                .collect();
            fft.process(&mut bins);
            for (bin, value) in (27..=37).zip(&bins[27..=37]) {
                let phase = std::f64::consts::TAU * (48 * bin) as f64 / 1024.0;
                let z = value * Complex64::from_polar(22.0 * peak / 1024.0, phase);
                for v in [z.re, z.im] {
                    hash.update(((v * 1000.0).round() as i16).to_le_bytes());
                }
            }
        }
        assert_eq!(
            format!("{:x}", hash.finalize()),
            c.digest,
            "L{}, {} frames",
            c.level,
            c.crcs.len()
        );
    }
    assert!(frame_bytes(500, 14).is_none());
}

#[test]
fn acquires_adjacent_psk_and_single_and_double_qam_at_arbitrary_chunk_boundaries() {
    let mut scan = Scan::new(500, &[8, 9, 10, 11, 12, 13]).unwrap();
    let mut signal = vec![0.0; 2513];
    let mut expected = Vec::new();
    for (index, c) in CASES.iter().enumerate() {
        let start = signal.len();
        let bins = [80, -92, 75, -81, 93, -76, 170][index];
        signal.extend(frequency::shift_carriers(&render(c), bins));
        expected.push((c.level, start as u64..signal.len() as u64, frames(c)));
    }
    let mut noise = 43_u32;
    for sample in &mut signal {
        noise = noise.wrapping_mul(1664525).wrapping_add(1013904223);
        *sample = -*sample * 0.8 + (noise as f32 / u32::MAX as f32 - 0.5) * 0.008;
    }
    let mut hits = Vec::new();
    let retained = Waveform::new(500, 13).unwrap().burst_samples() + 1152;
    for end in (997..signal.len()).step_by(997).chain([signal.len()]) {
        let base = end.saturating_sub(retained);
        scan.push(&signal[base..end], base as u64, |level, span, frames| {
            hits.push((level, span, frames))
        });
    }
    let base = signal.len().saturating_sub(retained);
    scan.finish(&signal[base..], base as u64, |level, span, frames| {
        hits.push((level, span, frames))
    });
    assert_eq!(
        hits.iter()
            .map(|(l, _, f)| (*l, f.len()))
            .collect::<Vec<_>>(),
        expected
            .iter()
            .map(|(l, _, f)| (*l, f.len()))
            .collect::<Vec<_>>()
    );
    for ((l, span, wire), (_, want_span, want_wire)) in hits.into_iter().zip(expected) {
        assert!(
            span.start.abs_diff(want_span.start) <= 48,
            "L{l}, {span:?} vs {want_span:?}"
        );
        assert!(span.end.abs_diff(want_span.end) <= 48);
        assert_eq!(span.end - span.start, want_span.end - want_span.start);
        assert_eq!(wire, want_wire);
    }
}

#[test]
fn incomplete_or_corrupt_second_frame_cannot_confirm_a_double_over() {
    let c = &CASES[6];
    let w = Waveform::new(500, 13).unwrap();
    let mut pcm = render(c);
    let one = w.samples_for(1).unwrap();
    let scan = Scan::new(500, &[12, 13]).unwrap();
    // Leave both continuation pilot rows intact. Ending midway through the
    // second frame or erasing the rest of its payload must fail the double.
    let midway = one + (pcm.len() - one) / 2;
    let mut count = 0;
    scan.clone()
        .finish(&pcm[..pcm.len() - 1], 0, |_, _, _| count += 1);
    assert_eq!(count, 0, "one sample short of an aligned double over");
    for cut in [one + 1152, one + 2304, midway] {
        scan.clone().finish(&pcm[..cut], 0, |_, _, _| count += 1);
        assert_eq!(count, 0, "continuation cut at sample {cut}");
    }
    let mut erased_pilots = pcm.clone();
    erased_pilots[one..one + 2 * 1152].fill(0.0);
    let mut recovered = Vec::new();
    scan.clone()
        .finish(&erased_pilots, 0, |_, _, wires| recovered.extend(wires));
    assert_eq!(
        recovered,
        frames(c),
        "the next pilot pair identifies the continuation"
    );

    pcm[one + 10 * 1152..].fill(0.0);
    assert!(w.decode_aligned(&pcm).is_none());
    scan.clone().finish(&pcm, 0, |_, _, _| count += 1);
    assert_eq!(count, 0);
    let mut frames = frames(c);
    frames[1][0] ^= 1;
    assert!(w.synthesize(&[&frames[0], &frames[1]], c.seed).is_none());
    assert!(w.synthesize(&[], c.seed).is_none());
    assert!(
        w.synthesize(&[&frames[0]; 3].map(Vec::as_slice), c.seed)
            .is_none()
    );
    assert!(w.synthesize(&[&frames[0]], 1 << 24).is_none());
    assert!(Waveform::new(500, 12).unwrap().samples_for(2).is_none());
}

#[test]
fn acquires_double_then_single_without_an_idle_gap_in_one_window() {
    let double = &CASES[6];
    let single = &CASES[5];
    let mut audio = render(double);
    audio.extend(render(single));
    let mut bursts = Vec::new();
    // The retained window may start at any absolute sample index.
    Scan::new(500, &[12, 13])
        .unwrap()
        .finish(&audio, 1777, |level, span, bytes| {
            assert_eq!(level, 13);
            bursts.push((span, bytes));
        });
    assert_eq!(
        bursts,
        vec![
            (1777..1777 + 360576, frames(double)),
            (1777 + 360576..1777 + 360576 + 183168, frames(single))
        ]
    );
}
