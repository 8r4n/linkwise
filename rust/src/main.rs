use std::{env, path::Path, sync::Arc};

mod chat_cli;
mod frame_cli;
mod mail_cli;
#[cfg(feature = "secure-transfer")]
mod pki;
#[cfg(feature = "secure-transfer")]
mod pki_mail;
#[cfg(feature = "secure-transfer")]
mod qsl;

#[cfg(feature = "secure-transfer")]
mod secure_cli;
mod session_cli;
mod wav_analysis;
mod wav_synthesis;

use linkwise::{
    mcp, olm,
    radio::{RadioControlPort, RigctldRadio, SimulatedRadio},
};

const USAGE: &str = "linkwise — radio-control and modem research service

Usage:
  linkwise pki capabilities   Report available chat encryption and its default as JSON
  linkwise pki check FILE     Validate a shared station identity and trust profile
  linkwise pki verify-chat FILE PROOF  Verify an exported signed chat message
  linkwise pki fingerprint ca|cert FILE  Display a SHA-256 fingerprint
  Experimental PQ chat builds also support
  linkwise pki setup          Set up isolated encrypted chat (see pki setup --help)
  linkwise pki pq-manifest FILE  Inspect public enrollment data without installing
  linkwise pki pq-enroll|pq-rotate FILE SHA256  Install an independently verified manifest
  linkwise pki archive-chat FILE PEER  Export current public chat certificates
  linkwise pki verify-chat-history ARCHIVE SHA256 PROOF  Check a historical signature
  linkwise qsl card|inspect|import|receive  Public certificate postcards (see qsl --help)
  linkwise                 Start the MCP server on stdio
  linkwise analyze-wav PATH  Report bench burst candidates as JSON
  linkwise decode-wav [--bandwidth HZ] PATH   Decode a 48 kHz mono WAV at 500, 2300 or 2750 Hz (default 500)
  linkwise audio-inputs      List input devices (requires audio-device feature)
  linkwise audio-outputs     List output devices (requires audio-device feature)
  linkwise receive-audio SECONDS  Receive BW500 DATA as JSON lines
  linkwise receive-pcm       Stream mono 48 kHz s16le stdin to BW500 JSON lines
  linkwise render-wav REQUEST_JSON OUTPUT_WAV  Render a file-only BW500 handshake stimulus
  linkwise encode-frame LEVEL CONTROL INPUT OUTPUT [wav|pcm-f32le]
  linkwise decode-frame INPUT  Write one decoded payload as raw bytes
  linkwise transmit-frame LEVEL CONTROL INPUT  Play one BW500 frame
  linkwise send SOURCE DESTINATION INPUT [COMMAND_PORT DATA_PORT]  Send via local P2P modem
  linkwise chat --varac LOCAL [COMMAND_PORT DATA_PORT]  Direct plain text with a VarAC peer
  linkwise chat [--pki FILE [--encrypt]] [--secure-config FILE] LOCAL [COMMAND_PORT DATA_PORT]
  linkwise chat --pki FILE --enroll LOCAL [COMMAND_PORT DATA_PORT]  Certificate-only call
  linkwise chat --pki FILE [--encrypt] [--bandwidth 500|2300|2750] LOCAL [COMMAND_PORT DATA_PORT]
    Bandwidth selection requires an experimental strict profile. Default 500 Hz.
    Ordinary chat starts unencrypted. Strict profiles always require encryption.
    See linkwise chat --help or linkwise chat --varac --help for terminal commands.
  linkwise mail queue [--pki FILE [--encrypt]] MAILBOX ENVELOPE
  linkwise mail import [--pki FILE [--encrypt]] MAILBOX MESSAGE.eml
  linkwise mail export [--pki FILE [--encrypt]] MAILBOX MESSAGE_ID
  linkwise mail submit --pki FILE MAILBOX RECIPIENT   Sign and encrypt MIME from stdin
  linkwise mail smtp MAILBOX CALLSIGN [PORT [--tls|--starttls CERT.pem KEY.pem]]
  linkwise mail imap MAILBOX [PORT [--tls CERT.pem KEY.pem]]
  linkwise mail exchange|listen MAILBOX LOCAL PEER [COMMAND_PORT DATA_PORT]
  linkwise secure send|receive CONFIG FILE  Encrypted P2P transfer (requires secure-transfer feature)
  linkwise --help | -h
  linkwise --version | -V

Mail TLS listeners require mail-tls or rocky-mail-tls.
Manuals: linkwise(1), linkwise-chat(1), linkwise-mail(1), linkwise-pki(1),
         linkwise-station(5), linkwise-modemd(8).

Environment:
  LINKWISE_RADIO_BACKEND=simulated|rigctld (default: simulated)
  LINKWISE_RIGCTLD_ADDR=host:port (default: hamlib:4532)
  LINKWISE_RADIO_WRITES=true (disabled by default; requires station limits)
  LINKWISE_OLM_CONFIG=path to station inventory or shadow profile (optional)
  LINKWISE_AUDIO_INPUT=exact device name (default: system input)
  LINKWISE_AUDIO_CHANNEL=zero-based channel (default: 0)
  LINKWISE_BW500_PROFILE=path to verified level-4 measurement JSON (optional)
  LINKWISE_TONE_PROFILE=path to measured narrow and wide tone pulse JSON (optional)
  LINKWISE_BW500_TONE_PROFILE=legacy name for the tone profile

Frame commands accept '-' for stdin or stdout where applicable.
LEVEL is 1, 2, or 3. CONTROL is a decimal or 0x-prefixed byte.
INPUT to encode-frame or transmit-frame must be exactly 9, 22, or 34 bytes.
LINKWISE_AUDIO_OUTPUT names the playback device; LINKWISE_AUDIO_OUTPUT_CHANNEL defaults to 0.
Frame commands, send and mail accept -- immediately after the command.
For chat and decode-wav, place -- after options and before operands.

Receive commands report CRC-valid DATA frames, not established sessions.";

#[tokio::main]
async fn main() {
    use std::io::Write;

    let mut args: Vec<_> = env::args_os().skip(1).collect();
    if args.first().is_some_and(|arg| arg == "qsl") {
        #[cfg(feature = "secure-transfer")]
        {
            if let Err(error) = qsl::run(&args[1..]) {
                let status = if error.kind() == std::io::ErrorKind::InvalidInput {
                    2
                } else {
                    1
                };
                fail(status, error.into());
            }
            return;
        }
        #[cfg(not(feature = "secure-transfer"))]
        fail(
            2,
            "QSL card support requires the secure-transfer feature".into(),
        );
    }
    if args.first().is_some_and(|arg| arg == "pki") {
        if args.len() >= 2 && args[1] == "setup" {
            #[cfg(all(feature = "experimental-pq-chat", any(unix, windows)))]
            {
                if let Err(error) = pki::setup::run(&args[2..]) {
                    let status = if error.kind() == std::io::ErrorKind::InvalidInput {
                        2
                    } else {
                        1
                    };
                    fail(status, error.into());
                }
                return;
            }
            #[cfg(not(all(feature = "experimental-pq-chat", any(unix, windows))))]
            fail(
                2,
                "PKI setup requires an experimental-pq-chat build on Unix or Windows".into(),
            );
        }
        if args.len() == 2 && args[1] == "capabilities" {
            #[cfg(feature = "experimental-pq-chat")]
            if let Err(error) = aws_lc_rs::try_fips_mode() {
                fail(1, error.into());
            }
            let strict = cfg!(all(any(unix, windows), feature = "experimental-pq-chat"));
            let report = serde_json::json!({
                "experimental_pq_chat": strict,
                "encryption_default": false,
                "strict_profile_requires_encryption": strict,
            });
            if let Err(error) = writeln!(std::io::stdout().lock(), "{report}") {
                fail(1, error.into());
            }
            return;
        }
        #[cfg(feature = "secure-transfer")]
        {
            #[cfg(feature = "experimental-pq-chat")]
            if let Some(result) = pki::pq_command(&args[1..]) {
                if let Err(error) = result {
                    fail(1, error.into());
                }
                return;
            }
            if let [_, check, config] = args.as_slice()
                && check == "check"
            {
                match pki::Pki::load(Path::new(config)).and_then(|pki| {
                    pki.check()?;
                    writeln!(
                        std::io::stdout().lock(),
                        "PKI configuration verified for {}",
                        pki.callsign()
                    )
                }) {
                    Ok(()) => return,
                    Err(error) => fail(1, error.into()),
                }
            }
            if let [_, command, config, proof] = args.as_slice()
                && command == "verify-chat"
            {
                if let Err(error) = pki::verify_chat_proof(Path::new(config), Path::new(proof)) {
                    fail(1, error.into());
                }
                return;
            }
            if let [_, command, kind, file] = args.as_slice()
                && command == "fingerprint"
                && (kind == "ca" || kind == "cert")
            {
                if let Err(error) = pki::print_fingerprint(Path::new(file), kind == "ca") {
                    fail(1, error.into());
                }
                return;
            }
            fail(
                2,
                "use linkwise pki check FILE, pki verify-chat FILE PROOF, or pki fingerprint ca|cert FILE".into(),
            );
        }
        #[cfg(not(feature = "secure-transfer"))]
        fail(2, "PKI support is unavailable in this build".into());
    }
    if args.first().is_some_and(|arg| arg == "chat") {
        if let Err(error) = chat_cli::run(&args[1..]).await {
            fail(error.status, error.source);
        }
        return;
    }
    if args.first().is_some_and(|arg| arg == "secure") {
        #[cfg(feature = "secure-transfer")]
        {
            if let Err(error) = secure_cli::run(&args[1..]).await {
                fail(error.status, error.source);
            }
            return;
        }
        #[cfg(not(feature = "secure-transfer"))]
        fail(
            2,
            "secure transfer support is unavailable in this build".into(),
        );
    }
    if matches!(
        args.first().and_then(|arg| arg.to_str()),
        Some("encode-frame" | "decode-frame" | "transmit-frame" | "send" | "mail")
    ) {
        if args.get(1).is_some_and(|arg| arg == "--") {
            args.remove(1);
        }
        let result = if args.len() == 2 && matches!(args[1].to_str(), Some("--help" | "-h")) {
            writeln!(std::io::stdout().lock(), "{USAGE}").map_err(frame_cli::Failure::operation)
        } else if args[0] == "mail" {
            mail_cli::run(&args[1..]).await
        } else if args[0] == "send" {
            session_cli::run(&args[1..]).await
        } else {
            frame_cli::run(&args).await
        };
        if let Err(error) = result {
            fail(error.status, error.source);
        }
        return;
    }
    if args.first().is_some_and(|arg| arg == "decode-wav") {
        let operands = &args[1..];
        let (hz, path) = match operands {
            [path] => (Some(500), path),
            [end, path] if end == "--" => (Some(500), path),
            [flag, value, path] if flag == "--bandwidth" => {
                (value.to_str().and_then(|s| s.parse().ok()), path)
            }
            [flag, value, end, path] if flag == "--bandwidth" && end == "--" => {
                (value.to_str().and_then(|s| s.parse().ok()), path)
            }
            _ => fail(2, USAGE.into()),
        };
        let Some(hz @ (500 | 2300 | 2750)) = hz else {
            fail(2, "bandwidth must be 500, 2300 or 2750 Hz".into());
        };
        match wav_analysis::analyze_bandwidth(Path::new(path), Some(hz)) {
            Ok(report) => output(format_args!(
                "{}",
                serde_json::to_string_pretty(&report).unwrap()
            )),
            Err(error) => fail(1, error),
        }
        return;
    }
    if args.len() >= 3 && args[1] == "--" {
        args.remove(1);
    }
    let mut args = args.into_iter();
    let arguments = (args.next(), args.next(), args.next());
    if args.next().is_some() {
        eprintln!("{USAGE}");
        std::process::exit(2);
    }
    match arguments {
        (None, None, None) => {
            let backend = env::var("LINKWISE_RADIO_BACKEND").unwrap_or_else(|_| "simulated".into());
            let scenario = env::var_os("LINKWISE_BENCH_SCENARIO");
            let recovery_dir = env::var_os("LINKWISE_BENCH_RECOVERY_DIR");
            let recovery_apc = env::var_os("LINKWISE_BENCH_RECOVERY_APC");
            if (recovery_dir.is_some()
                && (backend != "simulated-bench"
                    || scenario.as_deref() != Some(std::ffi::OsStr::new("host_freeze"))))
                || (recovery_apc.is_some() && recovery_dir.is_none())
            {
                eprintln!(
                    "bench recovery requires simulated-bench, host_freeze and LINKWISE_BENCH_RECOVERY_DIR"
                );
                std::process::exit(2);
            }
            if scenario.is_some() && backend != "simulated-bench" {
                eprintln!("LINKWISE_BENCH_SCENARIO requires simulated-bench");
                std::process::exit(2);
            }
            let simulated = (backend == "simulated").then(|| Arc::new(SimulatedRadio::from_env()));
            let radio: Arc<dyn RadioControlPort> = match backend.as_str() {
                "simulated" => simulated.as_ref().expect("initialized simulator").clone(),
                "simulated-bench" => {
                    if env::var_os("LINKWISE_OLM_CONFIG").is_some() {
                        eprintln!(
                            "the simulated bench requires exclusive access without an OLM profile"
                        );
                        std::process::exit(2);
                    }
                    let scenario = scenario.unwrap_or_else(|| "normal".into());
                    let Some(scenario) = scenario.to_str().and_then(|name| {
                        serde_json::from_value(serde_json::Value::String(name.into())).ok()
                    }) else {
                        eprintln!("invalid LINKWISE_BENCH_SCENARIO");
                        std::process::exit(2);
                    };
                    if let Some(dir) = recovery_dir {
                        let apc = recovery_apc.unwrap_or_else(|| "normal".into());
                        let Some(apc) = apc.to_str().and_then(|name| {
                            serde_json::from_value(serde_json::Value::String(name.into())).ok()
                        }) else {
                            eprintln!("invalid LINKWISE_BENCH_RECOVERY_APC");
                            std::process::exit(2);
                        };
                        Arc::new(
                            SimulatedRadio::freeze_bench(Path::new(&dir), apc).unwrap_or_else(
                                |error| {
                                    eprintln!("bench recovery failed: {error}");
                                    std::process::exit(2);
                                },
                            ),
                        )
                    } else {
                        Arc::new(SimulatedRadio::bench_scenario(scenario))
                    }
                }
                "rigctld" => Arc::new(RigctldRadio::from_env()),
                other => {
                    eprintln!("unsupported LINKWISE_RADIO_BACKEND: {other}");
                    std::process::exit(2);
                }
            };
            let station = env::var_os("LINKWISE_OLM_CONFIG").map(|path| {
                olm::Olm::open(Path::new(&path), simulated).unwrap_or_else(|error| {
                    eprintln!("Station initialization failed: {error}");
                    std::process::exit(2);
                })
            });
            if let Err(error) = mcp::serve_station(radio, station).await {
                eprintln!("MCP server failed: {error}");
                std::process::exit(1);
            }
        }
        (Some(arg), None, None) if arg == "--help" || arg == "-h" => {
            output(format_args!("{USAGE}"));
        }
        (Some(arg), None, None) if arg == "--version" || arg == "-V" => {
            output(format_args!("linkwise {}", env!("CARGO_PKG_VERSION")));
        }
        #[cfg(feature = "audio-device")]
        (Some(arg), None, None) if arg == "audio-outputs" => {
            match linkwise::audio::playback::output_devices() {
                Ok(devices) => output(format_args!(
                    "{}",
                    serde_json::to_string_pretty(&devices).unwrap()
                )),
                Err(error) => {
                    eprintln!("Audio enumeration failed: {error}");
                    std::process::exit(1);
                }
            }
        }
        #[cfg(feature = "audio-device")]
        (Some(arg), None, None) if arg == "audio-inputs" => {
            match linkwise::audio::device::input_devices() {
                Ok(devices) => output(format_args!(
                    "{}",
                    serde_json::to_string_pretty(&devices).unwrap()
                )),
                Err(error) => {
                    eprintln!("Audio enumeration failed: {error}");
                    std::process::exit(1);
                }
            }
        }
        (Some(arg), None, None) if arg == "receive-pcm" => {
            if let Err(error) = receive_pcm() {
                fail(1, error);
            }
        }
        #[cfg(feature = "audio-device")]
        (Some(arg), Some(seconds), None) if arg == "receive-audio" => {
            let seconds = seconds.to_string_lossy();
            let result = tokio::select! {
                biased;
                event = linkwise::signals::stop() => Err(frame_cli::interruption(event, "audio receive interrupted")),
                result = receive_audio(&seconds) => result.map_err(frame_cli::Failure::operation),
            };
            if let Err(error) = result {
                fail(error.status, error.source);
            }
        }
        (Some(arg), Some(path), None) if arg == "analyze-wav" => {
            match wav_analysis::analyze(Path::new(&path), false) {
                Ok(report) => output(format_args!(
                    "{}",
                    serde_json::to_string_pretty(&report).expect("serialize WAV report")
                )),
                Err(error) => {
                    eprintln!("WAV analysis failed: {error}");
                    std::process::exit(1);
                }
            }
        }
        (Some(arg), Some(input), Some(destination)) if arg == "render-wav" => {
            match wav_synthesis::render(Path::new(&input), Path::new(&destination)) {
                Ok(count) => output(format_args!(
                    "{}",
                    serde_json::json!({"sample_rate_hz":48000, "samples":count})
                )),
                Err(error) => {
                    eprintln!("WAV synthesis failed: {error}");
                    std::process::exit(1);
                }
            }
        }
        _ => {
            eprintln!("{USAGE}");
            std::process::exit(2);
        }
    }
}

fn output(args: std::fmt::Arguments<'_>) {
    use std::io::Write;
    let mut stdout = std::io::stdout().lock();
    if let Err(error) = writeln!(stdout, "{args}").and_then(|_| stdout.flush()) {
        fail(1, error.into());
    }
}

fn fail(status: i32, error: Box<dyn std::error::Error>) -> ! {
    if !error
        .downcast_ref::<std::io::Error>()
        .is_some_and(|error| error.kind() == std::io::ErrorKind::BrokenPipe)
    {
        eprintln!("linkwise: {error}");
    }
    std::process::exit(status);
}

#[cfg(feature = "audio-device")]
async fn receive_audio(seconds: &str) -> Result<(), Box<dyn std::error::Error>> {
    use linkwise::audio::device::Capture;
    use std::time::{Duration, Instant};

    let seconds: u64 = seconds.parse()?;
    if !(1..=3600).contains(&seconds) {
        return Err("receive duration must be 1–3600 seconds".into());
    }
    let name = env::var("LINKWISE_AUDIO_INPUT").ok();
    let channel: u16 = env::var("LINKWISE_AUDIO_CHANNEL")
        .unwrap_or_else(|_| "0".into())
        .parse()?;
    let capture = Capture::start(name.as_deref(), channel)?;
    let mut receiver = wav_analysis::configured_receiver()?;
    let deadline = Instant::now() + Duration::from_secs(seconds);
    let mut output = std::io::BufWriter::new(std::io::stdout().lock());
    let mut output_error = None;
    let failed = std::cell::Cell::new(false);
    let mut emit = |event: linkwise::modem::receiver::Reception| {
        if output_error.is_some() {
            return;
        }
        if let Err(error) = write_reception(&mut output, event) {
            output_error = Some(error);
            failed.set(true);
        }
    };
    while Instant::now() < deadline && !failed.get() {
        if let Some(block) = capture.read(Duration::ZERO)? {
            receiver.push(&block.samples, &mut emit)?;
            tokio::task::yield_now().await;
        } else {
            tokio::time::sleep(Duration::from_millis(10)).await;
        }
    }
    if !failed.get() {
        receiver.finish(&mut emit);
    }
    if let Some(error) = output_error {
        return Err(error.into());
    }
    Ok(())
}

fn write_reception(
    output: &mut impl std::io::Write,
    event: linkwise::modem::receiver::Reception,
) -> std::io::Result<()> {
    let frames: Vec<_> = event
        .frames
        .into_iter()
        .map(|frame| wav_analysis::FrameReport::from_frame(frame, 500))
        .collect();
    let event = serde_json::json!({"burst_candidate": event.candidate,
            "truncated": event.truncated, "bw500_data_frames": frames});
    writeln!(output, "{event}")?;
    output.flush()
}

fn receive_pcm() -> Result<(), Box<dyn std::error::Error>> {
    use std::io::{BufRead, BufReader};

    let mut input = BufReader::new(std::io::stdin().lock());
    let mut output = std::io::stdout().lock();
    let mut receiver = wav_analysis::configured_receiver()?;
    let mut output_error = None;
    let failed = std::cell::Cell::new(false);
    let mut emit = |event| {
        if output_error.is_none() {
            output_error = write_reception(&mut output, event).err();
            failed.set(output_error.is_some());
        }
    };
    let mut carry = None;
    let mut samples = Vec::with_capacity(4096);
    while !failed.get() {
        let bytes = input.fill_buf()?;
        if bytes.is_empty() {
            break;
        }
        let count = bytes.len();
        samples.clear();
        for &byte in bytes {
            if let Some(low) = carry.take() {
                samples.push(f32::from(i16::from_le_bytes([low, byte])) / 32768.0);
            } else {
                carry = Some(byte);
            }
        }
        receiver.push(&samples, &mut emit)?;
        input.consume(count);
    }
    if failed.get() {
        return Err(output_error.unwrap().into());
    }
    if carry.is_some() {
        return Err("incomplete 16-bit PCM sample at end of input".into());
    }
    receiver.finish(&mut emit);
    if let Some(error) = output_error {
        return Err(error.into());
    }
    Ok(())
}
