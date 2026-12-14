//! Private, receive-only WAV replay to generic KISS data frames.
//! See rust/docs/kiss.md. No AX.25 decoding or station access.

use hound::{SampleFormat, WavReader};
use linkwise::{
    host::{
        kiss::{Access, Channel, Frame},
        session::Identity,
    },
    modem::{
        bw500::SAMPLE_RATE_HZ,
        receiver::{Receiver, Reception},
    },
};
use std::{
    env,
    error::Error,
    ffi::OsStr,
    io::{self, BufReader, IsTerminal, Read, Write},
};
use uuid::Uuid;

const MAX_WAV: u64 = 60 * 1024 * 1024;
const MAX_FRAMES: usize = 1024;
const USAGE: &str = "usage: varac_kiss --private < mono-48k.wav > private.kiss";

fn decode(
    samples: impl Iterator<Item = hound::Result<f32>>,
) -> Result<Vec<[u8; 20]>, Box<dyn Error>> {
    // Pilot acquisition applies the existing BW500 CRC check before reporting.
    let mut receiver = Receiver::new().with_pilot_acquisition();
    let mut payloads = Vec::new();
    let mut collect = |event: Reception| {
        for frame in event.frames {
            if payloads.len() <= MAX_FRAMES
                && let Some(payload) = frame.kiss_generic_payload()
            {
                payloads.push(payload);
            }
        }
    };
    let mut block = Vec::with_capacity(4096);
    for sample in samples {
        block.push(sample?);
        if block.len() == 4096 {
            receiver.push(&block, &mut collect)?;
            block.clear();
        }
    }
    receiver.push(&block, &mut collect)?;
    receiver.finish(collect);
    if payloads.len() > MAX_FRAMES {
        return Err("too many KISS frames".into());
    }
    Ok(payloads)
}

fn run(
    mut args: impl Iterator<Item = impl AsRef<OsStr>>,
    terminal: bool,
    mut input: impl Read,
    mut output: impl Write,
) -> Result<(), Box<dyn Error>> {
    match (args.next(), args.next()) {
        (Some(flag), None) if flag.as_ref() == "--help" => {
            eprintln!("{USAGE}");
            return Ok(());
        }
        (Some(flag), None) if flag.as_ref() == "--private" => {}
        _ => return Err(USAGE.into()),
    }
    if terminal {
        return Err("redirect private binary output to a protected file or pipe".into());
    }
    // Hold output until all samples and both declared lengths have been checked.
    let mut header = [0; 12];
    input.read_exact(&mut header)?;
    let declared = hound::read_wave_header(&mut header.as_slice())?;
    if declared > MAX_WAV {
        return Err("WAV exceeds 60 MiB".into());
    }
    let bounded = header.as_slice().chain(input).take(declared + 1);
    let mut wav = WavReader::new(BufReader::new(bounded))?;
    let spec = wav.spec();
    if spec.channels != 1
        || spec.sample_rate != SAMPLE_RATE_HZ
        || !(1..=300 * SAMPLE_RATE_HZ).contains(&wav.duration())
    {
        return Err("expected nonempty 48 kHz mono WAV up to 300 seconds".into());
    }
    let payloads = match (spec.sample_format, spec.bits_per_sample) {
        (SampleFormat::Int, 16) => decode(
            wav.samples::<i16>()
                .map(|sample| sample.map(|v| f32::from(v) / 32768.0)),
        )?,
        (SampleFormat::Float, 32) => decode(wav.samples::<f32>())?,
        _ => return Err("expected 16-bit PCM or 32-bit float WAV".into()),
    };
    let mut source = wav.into_inner();
    if source.read(&mut [0])? != 0 || source.get_ref().limit() != 1 {
        return Err("WAV must end after its single data chunk".into());
    }

    // An isolated replay identity exists only in memory. It conveys no access.
    let id = Identity {
        owner: Uuid::new_v4(),
        epoch: Uuid::new_v4(),
    };
    let channel = Channel::new(id, 0, Access::ReceiveOnly)?;
    for body in payloads {
        output.write_all(&channel.encode(&Frame::new(id, 0, &body)?)?)?;
    }
    output.flush()?;
    Ok(())
}

fn main() -> Result<(), Box<dyn Error>> {
    run(
        env::args_os().skip(1),
        io::stdout().is_terminal(),
        io::stdin().lock(),
        io::stdout().lock(),
    )
}

#[cfg(test)]
mod tests {
    use super::*;
    use hound::{WavSpec, WavWriter};
    use linkwise::modem::bw500;

    fn synthetic(floating: bool) -> Vec<u8> {
        // Hand-packed seven-bit alphabet sample, no station data.
        let frame = bw500::Frame {
            control: 0x80,
            payload: vec![
                0x21, 0x83, 0x0a, 0x1c, 0x48, 0xb1, 0xa3, 0xc8, 0x93, 0x2a, 0x5c, 0xc9, 0xb3, 0xa7,
                0xd0, 0xa3, 0x4a, 0x9d, 0x4f, 0x14, 0, 0,
            ],
        };
        // Include a CRC-valid, unrelated DATA frame that must remain private.
        let other = bw500::Frame {
            control: 0,
            payload: vec![0x50; 22],
        };
        let signal = bw500::synthesize(bw500::Level::Two, &[other, frame]).unwrap();
        let spec = WavSpec {
            channels: 1,
            sample_rate: SAMPLE_RATE_HZ,
            bits_per_sample: if floating { 32 } else { 16 },
            sample_format: if floating {
                SampleFormat::Float
            } else {
                SampleFormat::Int
            },
        };
        let mut bytes = io::Cursor::new(Vec::new());
        let mut writer = WavWriter::new(&mut bytes, spec).unwrap();
        for s in std::iter::repeat_n(0.0, 4800)
            .chain(signal)
            .chain(std::iter::repeat_n(0.0, 4800))
        {
            if floating {
                writer.write_sample(s).unwrap();
            } else {
                writer.write_sample((s * 32767.0).round() as i16).unwrap();
            }
        }
        writer.finalize().unwrap();
        bytes.into_inner()
    }

    #[test]
    fn exports_only_the_crc_checked_twenty_bytes_in_one_data_frame() {
        for floating in [false, true] {
            let wav = synthetic(floating);
            let mut output = Vec::new();
            run(
                ["--private"].into_iter(),
                false,
                wav.as_slice(),
                &mut output,
            )
            .unwrap();
            assert_eq!(output, b"\xc0\x00ABCDEFGHIJKLMNOPQRST\xc0");
        }
    }

    #[test]
    fn requires_explicit_private_binary_output() {
        for args in [vec![], vec!["--public"], vec!["--private", "--other"]] {
            let mut output = Vec::new();
            let error = run(args.into_iter(), false, io::empty(), &mut output).unwrap_err();
            assert_eq!(error.to_string(), USAGE);
            assert!(output.is_empty());
        }
        let mut output = Vec::new();
        let error = run(["--private"].into_iter(), true, io::empty(), &mut output).unwrap_err();
        assert!(error.to_string().starts_with("redirect"));
        assert!(output.is_empty());
    }

    #[test]
    fn rejects_damaged_or_wrong_audio_without_leaking_early_frames() {
        let mut bad = synthetic(true);
        let n = bad.len();
        bad[n - 4..].copy_from_slice(&f32::NAN.to_le_bytes());
        let mut wrong = synthetic(false);
        wrong[24..28].copy_from_slice(&24_000u32.to_le_bytes());
        wrong[28..32].copy_from_slice(&48_000u32.to_le_bytes());
        let mut truncated = synthetic(false);
        truncated.pop();
        for input in [&bad, &wrong, &truncated] {
            let mut output = Vec::new();
            assert!(
                run(
                    ["--private"].into_iter(),
                    false,
                    input.as_slice(),
                    &mut output
                )
                .is_err()
            );
            assert!(output.is_empty());
        }
    }
}
