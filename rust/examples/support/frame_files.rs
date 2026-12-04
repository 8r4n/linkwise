//! File I/O shared by the aligned waveform examples.

use hound::{SampleFormat, WavReader, WavSpec, WavWriter};
use linkwise::modem::bw500::SAMPLE_RATE_HZ;
use std::{error::Error, fs::File, io::Read, path::Path};

pub fn read_frame(input: &Path, length: usize) -> Result<Vec<u8>, Box<dyn Error>> {
    let mut bytes = Vec::new();
    File::open(input)?
        .take((length + 1) as u64)
        .read_to_end(&mut bytes)?;
    if bytes.len() != length {
        return Err(format!("expected {length} wire bytes including control and CRC").into());
    }
    Ok(bytes)
}

pub fn write_wav(output: &Path, samples: &[f32]) -> Result<(), Box<dyn Error>> {
    let spec = WavSpec {
        channels: 1,
        sample_rate: SAMPLE_RATE_HZ,
        bits_per_sample: 16,
        sample_format: SampleFormat::Int,
    };
    let mut wav = WavWriter::create(output, spec)?;
    for sample in samples {
        wav.write_sample((sample * f32::from(i16::MAX)).round() as i16)?;
    }
    wav.finalize()?;
    Ok(())
}

pub fn read_burst(input: &Path, start: u32, length: usize) -> Result<Vec<f32>, Box<dyn Error>> {
    let mut wav = WavReader::open(input)?;
    let spec = wav.spec();
    if spec.channels != 1 || spec.sample_rate != SAMPLE_RATE_HZ {
        return Err("expected a 48 kHz mono WAV".into());
    }
    if wav.duration().saturating_sub(start) < length as u32 {
        return Err("WAV contains less than one complete burst after the selected start".into());
    }
    wav.seek(start)?;
    let samples = match (spec.sample_format, spec.bits_per_sample) {
        (SampleFormat::Int, 16) => wav
            .samples::<i16>()
            .take(length)
            .map(|sample| sample.map(|value| f32::from(value) / 32768.0))
            .collect::<Result<Vec<_>, _>>()?,
        (SampleFormat::Float, 32) => wav
            .samples::<f32>()
            .take(length)
            .collect::<Result<Vec<_>, _>>()?,
        _ => return Err("expected 16-bit PCM or 32-bit float WAV samples".into()),
    };
    Ok(samples)
}
