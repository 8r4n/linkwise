use super::*;
use sha2::{Digest, Sha256};
use std::{env, fs};

fn pulses() -> String {
    let path = env::var_os("LINKWISE_BW500_TONE_PROFILE").expect("run tools/test-modem.py");
    fs::read_to_string(path).unwrap()
}

#[test]
#[ignore = "requires measured tone pulses from tools/test-modem.py"]
fn wide_tone_audio_matches_kestrel() {
    // Kestrel f6b6cf4e, varatone_tx.render(cells(frame)): 96 samples at
    // 1901-sample spacing, scaled by Linkwise's peak bound and rounded to
    // signed little-endian units of 1/1024 full scale.
    let cases = [
        (
            2300,
            5,
            "aeba1b84ea7a0e3a4f21a62d93d36104d31ed5cef553f0468e8632699c1ea919",
        ),
        (
            2300,
            6,
            "c065bdbc38b14345a7843ba7a4edbc3a4ff07ce84dcd165590217bddd76fb67a",
        ),
        (
            2300,
            7,
            "4331760f06af40c20090a2aef8d544a55e6e38b28d12c662f5dfebece41e45ec",
        ),
        (
            2300,
            8,
            "8a5fa8e2b982ad1d1c42194e2dc17d14a86077b45cb626a9e333d083be86985f",
        ),
        (
            2300,
            9,
            "58d377e80727096f573cc0434d6bbf2a33596f62792be233fdf3cab12e6943c6",
        ),
        (
            2750,
            5,
            "f070f537cd44c2914e9e56f21023111f83c8e3f7e563296c7f9bd54030e0e26e",
        ),
        (
            2750,
            6,
            "19c005c53c64fa9b2d46ddea32e6a14dd6ccbad5385e3cbf8fd139b42a58a927",
        ),
        (
            2750,
            7,
            "266dd12f158688e759431783b9e1656ae61eba1c3c67f06da5b609b7d0c03d24",
        ),
        (
            2750,
            8,
            "fa07bd3b08c67e5df84a482cac36ce6091fee5f1b9c7bcf68d83acd4325fe7c0",
        ),
        (
            2750,
            9,
            "89ae9429ccecccfca59ce29fc8bff1e56204db778c6187edc85c53d50c490675",
        ),
        (
            2750,
            10,
            "7d2e57d5e4cb3749533a4d31a71fd76eda9117cd4070663b12fda0d2f1059491",
        ),
    ];
    let profile = pulses();
    for (hz, number, expected) in cases {
        let level = Level::new(hz, number).unwrap();
        let mut frame: Vec<u8> = (0..level.frame_bytes() - 2)
            .map(|i| (37 * i + 19) as u8)
            .collect();
        frame.extend(coding::crc(&frame).to_be_bytes());
        let waveform = Waveform::from_json(level, &profile).unwrap();
        let samples = waveform.synthesize(&frame, 0x12345).unwrap();
        let fingerprint: Vec<u8> = samples
            .iter()
            .step_by(1901)
            .take(96)
            .flat_map(|sample| ((sample * 1024.0).round() as i16).to_le_bytes())
            .collect();
        assert_eq!(
            format!("{:x}", Sha256::digest(fingerprint)),
            expected,
            "{level:?}"
        );
        assert_eq!(
            waveform.decode_aligned(&samples),
            Some(frame.clone()),
            "{level:?}"
        );
        // The receiver searches across all tone records for this bandwidth.
        let mut recording = vec![0.0; 701];
        recording.extend(samples);
        recording.resize(recording.len() + 1200, 0.0);
        let mut found = Vec::new();
        acquisition::Scan::for_bandwidth(hz, &profile)
            .unwrap()
            .finish(&recording, 0, |level, _range, frame| {
                found.push((level, frame))
            });
        assert_eq!(found, [(level, frame)], "{level:?}");
    }
}

#[test]
#[ignore = "requires W9SSJ's rig monitor and measured tone pulses from tools/test-modem.py"]
fn published_wide_tone_monitor() {
    let path = env::var_os("LINKWISE_WIDE_TONE_FIXTURE").expect("run tools/test-modem.py");
    let mut flac = claxon::FlacReader::open(path).unwrap();
    let info = flac.streaminfo();
    assert_eq!(
        (info.channels, info.sample_rate, info.bits_per_sample),
        (1, 48000, 16)
    );
    // The publisher's event timeline is 22.22 s behind this monitor.
    // Feed the entire interval containing its eight CRC-valid tone frames,
    // with both the peer's received audio and the local transmitter tap.
    let audio: Vec<_> = flac
        .samples()
        .skip(89 * 48000)
        .take(66 * 48000)
        .map(|sample| sample.unwrap() as f32 / 32768.0)
        .collect();
    let mut found = Vec::new();
    let mut detector = acquisition::Scan::for_bandwidth(2300, &pulses()).unwrap();
    let mut collect = |level: Level, _, frame: Vec<u8>| {
        assert_eq!(level.frame_bytes(), frame.len());
        found.push((level.number(), format!("{:x}", Sha256::digest(frame))));
    };
    for end in (8192..audio.len()).step_by(8192).chain([audio.len()]) {
        let base = end.saturating_sub(480_000);
        detector.push(&audio[base..end], base as u64, &mut collect);
    }
    let base = audio.len().saturating_sub(480_000);
    detector.finish(&audio[base..], base as u64, collect);
    let expected = [
        (
            5,
            "e5c2a7a9145dc69909a06ac04c70944f8342657838fa4bf05a2c8e4bfefcbe71",
        ),
        (
            9,
            "3e78ee18dfe2967d3fb6ed426176050dfa8b81d0e2c2b1ac39583fe83a2dfad6",
        ),
        (
            5,
            "6d8032b510948f760f92b20efa20723190611d696905e8359c08f3a5da0bbb4c",
        ),
        (
            9,
            "62e73c5a2f13765585b10195ebdb8a9c47f3f8238d4d0e4e518e16c9231478b7",
        ),
        (
            9,
            "779c0bf916c214f5b748dc68df714e923fc6878e36a4ef965e0db1749fab4547",
        ),
        (
            9,
            "bf3926425af16d9ec435d7977f9fd218e34631318bc068ad444c7558f3f566a5",
        ),
        (
            9,
            "47ea315052ad41e0d2d307c925d546d06cef5630b21f49b7d92beddccff0353b",
        ),
        (
            6,
            "6fdc14d81ee306f3d4e79fd481072081c9e33e6b38a00eeeb98824620119154f",
        ),
    ];
    assert_eq!(found, expected.map(|(level, sha)| (level, sha.to_string())));
}
