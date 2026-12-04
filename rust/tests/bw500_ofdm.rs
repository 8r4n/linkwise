use linkwise::modem::bw500_ofdm::{BURST_SAMPLES, FRAME_BYTES, Waveform};
use rustfft::num_complex::Complex64;
use sha2::{Digest, Sha256};

// Reconstruct the two measured L7 counter frames described in
// Saul St John's TABLE-bw500-const. CRC bytes are fixed GENIBUS check values.
#[test]
fn recovers_both_frame_layouts_through_quantized_pcm() {
    let mut full = [0; FRAME_BYTES];
    full[..194].copy_from_slice(&(35..=228).collect::<Vec<u8>>());
    full[194..].copy_from_slice(&[0x99, 0x94, 0xca]);
    let mut closing = [0; FRAME_BYTES];
    closing[..15].copy_from_slice(&(241..=255).collect::<Vec<u8>>());
    closing[15..17].copy_from_slice(&[0x14, 0x09]);
    closing[193..].copy_from_slice(&[0x07, 0x82, 0xb4, 0xa4]);

    let waveform = Waveform::new();
    for (frame, seed) in [(full, 9_942_433), (closing, 5_901_591)] {
        let mut pcm = waveform.synthesize(&frame, seed).unwrap();
        assert_eq!(pcm.len(), 176_256);
        assert!(pcm.iter().all(|x| x.is_finite() && x.abs() <= 1.0));
        for sample in &mut pcm {
            // Invert and attenuate before a signed 16-bit recording.
            *sample = (-8192.0 * *sample).round() / 32768.0;
        }
        assert_eq!(waveform.decode_aligned(&pcm), Some(frame));
        assert!(waveform.decode_aligned(&pcm[1..]).is_none());
    }
    full[0] ^= 1;
    assert!(waveform.synthesize(&full, 9_942_433).is_none());
    assert!(waveform.synthesize(&closing, 1 << 24).is_none());
    assert!(waveform.decode_aligned(&vec![0.0; BURST_SAMPLES]).is_none());
}

#[test]
#[ignore = "requires the pinned W9SSJ transmit-monitor recording from tools/test-modem.py"]
fn decodes_published_bw500_level7_monitor() {
    let path = std::env::var_os("LINKWISE_BW500_OFDM_FIXTURE").expect("run tools/test-modem.py");
    let mut flac = claxon::FlacReader::open(path).unwrap();
    let format = flac.streaminfo();
    assert_eq!(
        (format.channels, format.sample_rate, format.bits_per_sample),
        (1, 48_000, 16)
    );
    // Known alignment within the 4.4-second monitor excerpt.
    let samples: Vec<_> = flac
        .samples()
        .skip(14_072)
        .take(BURST_SAMPLES)
        .map(|sample| sample.unwrap() as f32 / 32768.0)
        .collect();
    let waveform = Waveform::new();
    let frame = waveform.decode_aligned(&samples).unwrap();
    assert_eq!(&frame[..3], b"FQ\r");
    assert_eq!(&frame[195..], &[0x48, 0x75]);
    assert_eq!(
        format!("{:x}", Sha256::digest(frame)),
        "9fcf2548dbac0ef8af07ea2412eafc0885c910101ea3b437dec924952f8574b6",
    );

    // The 44 lead labels of this recording uniquely identify the 24-bit
    // state immediately before its first lead draw.
    let rendered = waveform.synthesize(&frame, 11_666_828).unwrap();
    let relative: Vec<[Complex64; 11]> = occupied_bins(&samples)
        .iter()
        .zip(occupied_bins(&rendered))
        .map(|(measured, sent)| std::array::from_fn(|i| measured[i] / sent[i]))
        .collect();
    let mut leads = 0;
    let mut steps = 0;
    for (symbol, cells) in relative.iter().enumerate() {
        // Use the reference (symbol 4) to calibrate the fixed monitor phase
        // and gain per carrier for the lead. Successive ratios cancel the
        // same channel response for each differential data or repeat step.
        let reference = match symbol {
            0..4 => &relative[4],
            4 => continue,
            _ => &relative[symbol - 1],
        };
        for (i, (&cell, &previous)) in cells.iter().zip(reference).enumerate() {
            let ratio = cell / previous;
            let error = ratio.arg().to_degrees().abs();
            // Recorded errors stay below 2.86° on the lead and 1.52° on the body.
            assert!(
                ratio.is_finite() && ratio.norm() > 0.0 && error < 5.0,
                "symbol {symbol} bin {} differs by {error} degrees",
                27 + i,
            );
        }
        if symbol < 4 {
            leads += cells.len();
        } else {
            steps += cells.len();
        }
    }
    assert_eq!((leads, steps), (44, 1584 + 44));
}

/// Direct projection at the 11 occupied frequencies, independent of the
/// modem's soft decoder. The 1024-sample window begins in the clean prefix.
fn occupied_bins(burst: &[f32]) -> Vec<[Complex64; 11]> {
    let basis: [Vec<_>; 11] = std::array::from_fn(|i| {
        (0..1024)
            .map(|n| {
                Complex64::from_polar(1.0, -std::f64::consts::TAU * ((27 + i) * n) as f64 / 1024.0)
            })
            .collect()
    });
    burst
        .as_chunks::<1152>()
        .0
        .iter()
        .map(|symbol| {
            std::array::from_fn(|i| {
                basis[i]
                    .iter()
                    .zip(&symbol[80..1104])
                    .map(|(weight, sample)| weight * f64::from(*sample))
                    .sum()
            })
        })
        .collect()
}
