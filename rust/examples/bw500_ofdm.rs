//! Render or replay a BW500 level-7 burst at a known sample offset.

#[path = "support/frame_files.rs"]
mod frame_files;

use linkwise::modem::bw500_ofdm::{BURST_SAMPLES, FRAME_BYTES, Waveform};
use std::{env, error::Error, fs};

fn main() -> Result<(), Box<dyn Error>> {
    let args: Vec<_> = env::args_os().skip(1).collect();
    let [operation, number, input, output] = args.as_slice() else {
        return Err("usage: bw500_ofdm encode LEAD_STATE FRAME_BIN OUT_WAV | decode START_SAMPLE WAV OUT_FRAME".into());
    };
    let number = number
        .to_str()
        .ok_or("expected a decimal integer")?
        .parse()?;
    let waveform = Waveform::new();
    match operation.to_str() {
        Some("encode") => {
            let bytes = frame_files::read_frame(input.as_ref(), FRAME_BYTES)?;
            let samples = waveform
                .synthesize(bytes.as_slice().try_into()?, number)
                .ok_or("invalid frame CRC or lead state outside the 24-bit range")?;
            frame_files::write_wav(output.as_ref(), &samples)
        }
        Some("decode") => {
            let samples = frame_files::read_burst(input.as_ref(), number, BURST_SAMPLES)?;
            let frame = waveform
                .decode_aligned(&samples)
                .ok_or("no CRC-valid level-7 frame at the selected start")?;
            Ok(fs::write(output, frame)?)
        }
        _ => Err("expected encode or decode".into()),
    }
}
