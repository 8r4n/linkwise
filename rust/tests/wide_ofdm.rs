use linkwise::modem::ofdm::{Scan, Waveform};
use sha2::{Digest, Sha256};

#[path = "support/frequency.rs"]
mod frequency;

#[test]
fn all_wide_ofdm_rows_match_independent_pcm_and_acquire() {
    // Kestrel f6b6cf4e varaofdm_tx.render on the CRC-valid frame below.
    // Every 509th sample starting at 31, including the lead, signed i8
    // in units of one eighth of the RMS amplitude. Independent of gain.
    let rows = [
        (
            2300,
            10,
            0x2c05u16,
            "cb6955e14a1e9a37e00d447216f3acee4204908090f27431425000aed3042c63",
        ),
        (
            2300,
            11,
            0xc141u16,
            "365323f9b2062af456ab1fe5290b46844922131d3f4de1693730cb67af5c3a25",
        ),
        (
            2300,
            12,
            0x8efeu16,
            "9ac715edd19f23643abbb2ac3a348fd9952bada967aa97c3734a4cf5c5cb259c",
        ),
        (
            2300,
            13,
            0x8ac7u16,
            "6cfbdaa5bd6fead5b72cd78178df344bfe8d6f7f1a1e69930c2ea91805090524",
        ),
        (
            2300,
            14,
            0x9c7au16,
            "371a0097c0f96255cfc16759782ee71fa90a28be02737b62a921d29dd52042da",
        ),
        (
            2750,
            11,
            0xfef6u16,
            "76cd73a4254c5b83b2468b0a9a14982d427fd19530ce0579a9782b10f083a308",
        ),
        (
            2750,
            12,
            0x6385u16,
            "5dba2863afea17443107e2b88c478ac47069d4a8b24068e06a1056ab2400290c",
        ),
        (
            2750,
            13,
            0xcb76u16,
            "c9e041f2e4c7d946cbacee25bbc2c5723f75beef716b2d8484b3dcd68354de4d",
        ),
        (
            2750,
            14,
            0x56c2u16,
            "8978e8a4994288d30cf3280fc57816e7a25490af2c6b2f72a865502f6001457d",
        ),
    ];
    for (hz, level, crc, expected) in rows {
        let wave = Waveform::new(hz, level).unwrap();
        let mut frame: Vec<u8> = (0..wave.frame_bytes() - 2)
            .map(|i| (37 * i + 19) as u8)
            .collect();
        frame.extend(crc.to_be_bytes());
        let audio = wave.synthesize(&[&frame], 0x12345).unwrap();
        let rms =
            (audio.iter().map(|&v| f64::from(v).powi(2)).sum::<f64>() / audio.len() as f64).sqrt();
        let fingerprint: Vec<u8> = audio[31..]
            .iter()
            .step_by(509)
            .map(|&v| (8.0 * f64::from(v) / rms).round() as i8 as u8)
            .collect();
        assert_eq!(
            format!("{:x}", Sha256::digest(fingerprint)),
            expected,
            "BW{hz} L{level}"
        );
        let mut record = vec![0.0; 903];
        // 68 zero-padded FFT bins correspond to 12.45 Hz at this burst length.
        // Exercise both signs and a seven-sample mismatch to the 16-sample timing grid.
        let offset = if level % 2 == 0 { 68 } else { -68 };
        record.extend(frequency::shift_carriers(&audio, offset));
        record.resize(record.len() + 617, 0.0);
        let first = if hz == 2300 { 10 } else { 11 };
        let levels: Vec<_> = (first..=14).collect();
        let mut hits = Vec::new();
        Scan::new(hz, &levels)
            .unwrap()
            .finish(&record, 0, |level, _, frames| hits.push((level, frames)));
        assert_eq!(hits.len(), 1, "BW{hz} L{level}");
        assert_eq!(hits[0], (level, vec![frame]), "BW{hz} L{level}");
    }
}
