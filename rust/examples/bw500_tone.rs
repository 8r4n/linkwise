//! Bench waveform I/O for the BW500 level-5 and level-6 differential tones.

#[path = "support/frame_files.rs"]
mod frame_files;

use linkwise::modem::bw500_tone::{Level, Waveform};
use std::{env, error::Error, fs};

fn main() -> Result<(), Box<dyn Error>> {
    let args: Vec<_> = env::args_os().skip(1).collect();
    let [level, profile, operation, number, input, output] = args.as_slice() else {
        return Err("usage: bw500_tone LEVEL PROFILE encode LEAD_STATE FRAME_BIN OUT_WAV | LEVEL PROFILE decode START_SAMPLE WAV OUT_FRAME".into());
    };
    let level = match level.to_str() {
        Some("5") => Level::Five,
        Some("6") => Level::Six,
        _ => return Err("expected BW500 tone level 5 or 6".into()),
    };
    let waveform = Waveform::from_json(level, &fs::read_to_string(profile)?)?;
    let number = number
        .to_str()
        .ok_or("expected a decimal integer")?
        .parse()?;
    match operation.to_str() {
        Some("encode") => {
            let frame = frame_files::read_frame(input.as_ref(), level.frame_bytes())?;
            let samples = waveform
                .synthesize(&frame, number)
                .ok_or("invalid frame CRC or lead state outside the 24-bit range")?;
            frame_files::write_wav(output.as_ref(), &samples)
        }
        Some("decode") => {
            let samples = frame_files::read_burst(input.as_ref(), number, level.burst_samples())?;
            let frame = waveform
                .decode_aligned(&samples)
                .ok_or("no CRC-valid tone frame at the selected start")?;
            Ok(fs::write(output, frame)?)
        }
        _ => Err("expected encode or decode".into()),
    }
}
