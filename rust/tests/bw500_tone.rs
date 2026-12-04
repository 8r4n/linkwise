use linkwise::modem::bw500_tone::{Level, Waveform};
use sha2::{Digest, Sha256};
use std::{env, fs};

fn profile(level: Level) -> Waveform {
    let path = env::var_os("LINKWISE_BW500_TONE_PROFILE").expect("run tools/test-modem.py");
    Waveform::from_json(level, &fs::read_to_string(path).unwrap()).unwrap()
}

#[test]
#[ignore = "requires the pinned tone pulses from tools/test-modem.py"]
fn renders_both_tone_levels_against_independent_pcm_vectors() {
    // Kestrel f6b6cf4e, varatone_tx.synth_frame, with the full counter-pattern
    // frames below and the same pre-lead PRNG state. Project the independently
    // generated PCM onto a signed amplitude grid of 1/8 burst RMS, retaining
    // samples 178, 681, ... in order. This checks absolute timing, phase and
    // pulse shape across each carrier's lead, body and tail at any fixed gain.
    let cases = [
        (
            Level::Five,
            5,
            93,
            206_081,
            [0x50, 0x10],
            "667c907e11d1118e4535803dfcb1133ecd20fe28a872c8bad1a99c8ad67c0a36",
        ),
        (
            Level::Six,
            6,
            135,
            197_969,
            [0xc2, 0x3a],
            "e6b78a5fb82cee8427c906c57e647f389d6e24d31dc50ccc6596398d45178850",
        ),
    ];
    for (level, number, bytes, length, crc, fingerprint) in cases {
        let mut frame: Vec<u8> = (0..bytes - 3)
            .map(|i| (29 * i + 13 * number) as u8)
            .collect();
        frame.push(0x99);
        frame.extend(crc);
        let waveform = profile(level);
        let audio = waveform.synthesize(&frame, 0x123456).unwrap();
        assert_eq!(audio.len(), length);
        assert!(audio.iter().all(|x| x.is_finite() && x.abs() <= 1.0));
        let rms = (audio.iter().map(|&x| f64::from(x).powi(2)).sum::<f64>() / length as f64).sqrt();
        let grid: Vec<_> = audio[178..]
            .iter()
            .step_by(503)
            .map(|&x| (8.0 * f64::from(x) / rms).round() as i8 as u8)
            .collect();
        assert_eq!(
            format!("{:x}", Sha256::digest(grid)),
            fingerprint,
            "level {number}"
        );
        let pcm16: Vec<_> = audio
            .iter()
            .map(|&x| (x * 8192.0).round() / 32768.0)
            .collect();
        assert_eq!(waveform.decode_aligned(&pcm16).unwrap(), frame);
        assert!(waveform.decode_aligned(&pcm16[..length - 1]).is_none());
        frame[0] ^= 1;
        assert!(waveform.synthesize(&frame, 0x123456).is_none());
    }
}

#[test]
#[ignore = "requires the VA2OPS recording and measured pulses from tools/test-modem.py"]
fn decodes_recorded_level_six_retry_from_va2ops() {
    let path = env::var_os("LINKWISE_BW500_TONE_L6_FIXTURE").expect("run tools/test-modem.py");
    let mut wav = hound::WavReader::open(path).unwrap();
    let spec = wav.spec();
    assert_eq!(
        (spec.channels, spec.sample_rate, spec.bits_per_sample),
        (1, 48_000, 16)
    );
    // Recorded first pulse centre at 4072 minus the 1024-sample half pulse.
    wav.seek(3048).unwrap();
    let audio: Vec<_> = wav
        .samples::<i16>()
        .take(197_969)
        .map(|x| f32::from(x.unwrap()) / 32768.0)
        .collect();
    let frame = profile(Level::Six).decode_aligned(&audio).unwrap();
    assert_eq!(&frame[..7], b"5 <AWQ>");
    assert_eq!(&frame[131..], &[0x05, 0x42, 0x18, 0xaf]);
    assert_eq!(
        format!("{:x}", Sha256::digest(&frame)),
        "08ff05a458c7d910306035681dcc5eaee14ac77c235cbe6a43d192ad5377292a",
    );
}
