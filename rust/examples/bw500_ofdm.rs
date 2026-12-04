//! Render or replay a BW500 level-7 burst at a known sample offset.

use hound::{SampleFormat, WavReader, WavSpec, WavWriter};
use linkwise::modem::{
    bw500::SAMPLE_RATE_HZ,
    bw500_ofdm::{BURST_SAMPLES, FRAME_BYTES, Waveform},
};
use std::{
    env,
    error::Error,
    fs::{self, File},
    io::Read,
    path::Path,
};

fn encode(state: u32, input: &Path, output: &Path) -> Result<(), Box<dyn Error>> {
    let mut bytes = Vec::new();
    File::open(input)?
        .take((FRAME_BYTES + 1) as u64)
        .read_to_end(&mut bytes)?;
    let frame = bytes
        .as_slice()
        .try_into()
        .map_err(|_| "expected 197 wire bytes including control and CRC")?;
    let samples = Waveform::new()
        .synthesize(frame, state)
        .ok_or("invalid frame CRC or lead state outside the 24-bit range")?;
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

fn decode(start: u32, input: &Path, output: &Path) -> Result<(), Box<dyn Error>> {
    let mut wav = WavReader::open(input)?;
    let spec = wav.spec();
    if spec.channels != 1 || spec.sample_rate != SAMPLE_RATE_HZ {
        return Err("expected a 48 kHz mono WAV".into());
    }
    if wav.duration().saturating_sub(start) < BURST_SAMPLES as u32 {
        return Err("WAV contains less than one level-7 burst after the selected start".into());
    }
    wav.seek(start)?;
    let samples = match (spec.sample_format, spec.bits_per_sample) {
        (SampleFormat::Int, 16) => wav
            .samples::<i16>()
            .take(BURST_SAMPLES)
            .map(|sample| sample.map(|value| f32::from(value) / 32768.0))
            .collect::<Result<Vec<_>, _>>()?,
        (SampleFormat::Float, 32) => wav
            .samples::<f32>()
            .take(BURST_SAMPLES)
            .collect::<Result<Vec<_>, _>>()?,
        _ => return Err("expected 16-bit PCM or 32-bit float WAV samples".into()),
    };
    let frame = Waveform::new()
        .decode_aligned(&samples)
        .ok_or("no CRC-valid level-7 frame at the selected start")?;
    fs::write(output, frame)?;
    Ok(())
}

fn main() -> Result<(), Box<dyn Error>> {
    let args: Vec<_> = env::args_os().skip(1).collect();
    let [operation, number, input, output] = args.as_slice() else {
        return Err("usage: bw500_ofdm encode LEAD_STATE FRAME_BIN OUT_WAV | decode START_SAMPLE WAV OUT_FRAME".into());
    };
    let number = number
        .to_str()
        .ok_or("expected a decimal integer")?
        .parse()?;
    match operation.to_str() {
        Some("encode") => encode(number, input.as_ref(), output.as_ref()),
        Some("decode") => decode(number, input.as_ref(), output.as_ref()),
        _ => Err("expected encode or decode".into()),
    }
}
