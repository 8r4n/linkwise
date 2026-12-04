use linkwise::modem::{
    bw500_ofdm,
    bw500_tone::{Level, Waveform},
    data,
    receiver::{Bw500HighSpeedDecoder, ReceiveError, ReceivedFrame, Receiver, Reception},
};
use sha2::{Digest, Sha256};
use std::{env, fs, process::Command};

#[path = "support/frequency.rs"]
mod frequency;

fn pulse_profile() -> String {
    let path = env::var_os("LINKWISE_BW500_TONE_PROFILE").expect("run tools/test-modem.py");
    fs::read_to_string(path).unwrap()
}

fn profile(level: Level) -> Waveform {
    Waveform::from_json(level, &pulse_profile()).unwrap()
}

fn receive_tones(json: &str, audio: &[f32], chunk: usize) -> Vec<ReceivedFrame> {
    let mut receiver = Receiver::new().with_tone_acquisition(json).unwrap();
    let mut found = Vec::new();
    let mut collect = |reception: Reception| found.extend(reception.frames);
    for block in audio.chunks(chunk) {
        receiver.push(block, &mut collect).unwrap();
    }
    receiver.finish(collect);
    found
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
        // Virtual cables can supply one complete record from sample zero to EOF.
        let hits = receive_tones(&pulse_profile(), &pcm16, pcm16.len());
        let [hit] = hits.as_slice() else {
            panic!("expected one level-{number} frame, got {hits:?}");
        };
        assert_eq!(hit.level, number as u8);
        assert_eq!(hit.frame.payload, frame[..bytes - 3]);
        assert_eq!(hit.frame.control, 0x99);
        assert_eq!(hit.samples, 0..length as u64);
        frame[0] ^= 1;
        assert!(waveform.synthesize(&frame, 0x123456).is_none());
    }
}

#[test]
#[ignore = "requires the VA2OPS recording and measured pulses from tools/test-modem.py"]
fn decodes_recorded_level_six_retry_from_va2ops() {
    let path = env::var_os("LINKWISE_BW500_TONE_L6_FIXTURE").expect("run tools/test-modem.py");
    let mut wav = hound::WavReader::open(&path).unwrap();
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

    // Replay the whole independently recorded WAV through the diagnostic CLI.
    // Only the aligned reference decoder above gets the known start sample.
    let output = Command::new(env!("CARGO_BIN_EXE_linkwise"))
        .arg("decode-wav")
        .arg(path)
        .output()
        .unwrap();
    assert!(
        output.status.success(),
        "{}",
        String::from_utf8_lossy(&output.stderr)
    );
    let report: serde_json::Value = serde_json::from_slice(&output.stdout).unwrap();
    let frames = report["bw500_data_frames"].as_array().unwrap();
    assert_eq!(frames.len(), 1, "{frames:?}");
    let received = &frames[0];
    assert_eq!(received["level"], 6);
    assert_eq!(received["control"], 0x42);
    let payload_hex: String = frame[..132].iter().map(|b| format!("{b:02x}")).collect();
    assert_eq!(received["payload_hex"], payload_hex);
    let start = received["samples"]["start"].as_u64().unwrap();
    let end = received["samples"]["end"].as_u64().unwrap();
    assert!(start.abs_diff(3048) <= 128, "received {start}..{end}");
    assert_eq!(end - start, Level::Six.burst_samples() as u64);
}

#[test]
#[ignore = "requires the pinned tone pulses from tools/test-modem.py"]
fn finds_adjacent_detuned_tone_levels_in_continuous_audio_through_eof() {
    let json = pulse_profile();
    let prefix = 216_037;
    let mut audio = vec![0.0; prefix];
    let mut expected = Vec::new();
    // For both bursts the test FFT has 262144 bins. Shift level 5 by +6.96 Hz
    // and level 6 by -4.03 Hz independently of the modem's carrier generator.
    for (level, bins, seed) in [(Level::Five, 38, 8759), (Level::Six, -22, 15413)] {
        let wire = data::short(level.number(), b"test RF link", "W9SSJ", 5).unwrap();
        let burst = Waveform::from_json(level, &json)
            .unwrap()
            .synthesize(&wire, seed)
            .unwrap();
        expected.push((level, audio.len(), wire));
        audio.extend(frequency::shift_carriers(&burst, bins));
    }
    // A continuous unmodulated carrier occupies the start of the recording
    // for more than a full frame and keeps the energy detector open through EOF.
    for (i, sample) in audio.iter_mut().enumerate() {
        let phase = std::f64::consts::TAU * 1500.0 * i as f64 / 48_000.0;
        *sample = 0.7 * *sample + 0.025 * phase.sin() as f32;
    }
    let mut first_ranges = Vec::new();
    for chunk in [997, 8192] {
        let found = receive_tones(&json, &audio, chunk);
        assert_eq!(found.len(), expected.len(), "chunk {chunk}: {found:?}");
        for (hit, (level, start, wire)) in found.iter().zip(&expected) {
            let control = wire.len() - 3;
            assert_eq!(hit.level, level.number());
            assert_eq!(hit.frame.payload, wire[..control]);
            assert_eq!(hit.frame.control, wire[control]);
            assert!(
                hit.samples.start.abs_diff(*start as u64) <= 128,
                "expected {start}, got {:?}",
                hit.samples
            );
            assert_eq!(
                hit.samples.end - hit.samples.start,
                level.burst_samples() as u64
            );
            assert!(hit.samples.end <= audio.len() as u64);
        }
        let ranges: Vec<_> = found.into_iter().map(|hit| hit.samples).collect();
        if first_ranges.is_empty() {
            first_ranges = ranges;
        } else {
            assert_eq!(ranges, first_ranges);
        }
    }
}

#[test]
#[ignore = "requires the pinned tone pulses from tools/test-modem.py"]
fn independently_acquires_each_cable_record_and_rejects_multiple_frames() {
    let json = pulse_profile();
    let decoder = Bw500HighSpeedDecoder::from_json(&json).unwrap();
    let tone_wire = data::short(6, b"first", "W9SSJ", 7).unwrap();
    let ofdm_wire = data::short(7, b"second", "W9SSJ", 5).unwrap();
    let mut tone = vec![0.0; 1053];
    tone.extend(
        Waveform::from_json(Level::Six, &json)
            .unwrap()
            .synthesize(&tone_wire, 43)
            .unwrap(),
    );
    let mut ofdm = vec![0.0; 449];
    ofdm.extend(
        bw500_ofdm::Waveform::new()
            .synthesize(ofdm_wire.as_slice().try_into().unwrap(), 51)
            .unwrap(),
    );

    assert!(decoder.decode_record(&tone[..48_000]).unwrap().is_none());
    assert_eq!(
        decoder.decode_record(&[f32::NAN]).unwrap_err(),
        ReceiveError::NonFiniteSample
    );
    assert_eq!(
        decoder
            .decode_record(&[tone.as_slice(), ofdm.as_slice()].concat())
            .unwrap_err(),
        ReceiveError::MultipleFrames
    );
    for (samples, level, start, wire) in [
        (&tone, 6, 1053, &tone_wire),
        (&ofdm, 7, 449, &ofdm_wire),
        (&tone, 6, 1053, &tone_wire),
    ] {
        let frame = decoder.decode_record(samples).unwrap().unwrap();
        assert_eq!(frame.level, level);
        assert!(frame.samples.start.abs_diff(start) <= 64);
        assert_eq!(frame.frame.payload, wire[..wire.len() - 3]);
        assert_eq!(frame.frame.control, wire[wire.len() - 3]);
    }
}
