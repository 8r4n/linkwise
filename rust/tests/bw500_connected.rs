//! Test the caller's rate changes over the virtual responder's command, DATA
//! and waveform sockets. Every reply goes through both control codecs.
use linkwise::modem::{
    audio_handshake::{Action, AudioHandshake},
    bw500_connected::{Answer, Delivery},
    bw500_ofdm, bw500_tone, bw500_waveform,
    control::{self, Bandwidth::Hz500, Message},
    handshake::Event,
    setup::LinkSetup,
};
use std::{
    env, fs,
    io::{BufRead, BufReader, Read, Write},
    net::{SocketAddr, TcpStream},
    process::{Child, Command, Stdio},
    time::Duration,
};

const CALLER: &str = "W9SSJ";
const CALLED: &str = "W1AW";

struct Responder(Child);
impl Drop for Responder {
    fn drop(&mut self) {
        let _ = self.0.kill();
        let _ = self.0.wait();
    }
}

fn receive_audio(cable: &mut TcpStream) -> Vec<f32> {
    let mut header = [0; 4];
    cable.read_exact(&mut header).expect("audio reply");
    let count = u32::from_be_bytes(header) as usize;
    assert!((1..=6 * 48_000).contains(&count));
    let mut pcm = vec![0; 4 * count];
    cable.read_exact(&mut pcm).unwrap();
    pcm.as_chunks::<4>()
        .0
        .iter()
        .copied()
        .map(f32::from_le_bytes)
        .collect()
}

fn send_audio(cable: &mut TcpStream, audio: &[f32]) {
    let mut record = Vec::with_capacity(4 + 4 * audio.len());
    record.extend((audio.len() as u32).to_be_bytes());
    for sample in audio {
        record.extend(sample.to_le_bytes());
    }
    cable.write_all(&record).unwrap();
}

fn command_line(command: &mut BufReader<TcpStream>) -> Vec<u8> {
    let mut line = Vec::new();
    command.read_until(b'\r', &mut line).unwrap();
    line
}

#[test]
#[ignore = "requires verified BW500 level-4 grid and level-5/6 pulse profiles"]
fn virtual_responder_climbs_to_level_seven_and_recovers_the_rejected_suffix() {
    let base_path = env::var("LINKWISE_BW500_PROFILE").unwrap();
    let tone_path = env::var("LINKWISE_BW500_TONE_PROFILE").unwrap();
    let mut responder = Responder(
        Command::new(env!("CARGO_BIN_EXE_linkwise-modemd"))
            .args([
                "--serve-virtual-bw500",
                CALLED,
                &base_path,
                "--rx-through-7",
                &tone_path,
                "0",
                "0",
                "0",
            ])
            .stdout(Stdio::piped())
            .spawn()
            .unwrap(),
    );
    let mut startup = String::new();
    BufReader::new(responder.0.stdout.take().unwrap())
        .read_line(&mut startup)
        .unwrap();
    let sockets: Vec<_> = startup
        .split_whitespace()
        .filter_map(|s| s.trim_end_matches([',', '.']).parse::<SocketAddr>().ok())
        .map(|address| {
            assert!(address.ip().is_loopback());
            let stream = TcpStream::connect(address).unwrap();
            stream
                .set_read_timeout(Some(Duration::from_secs(15)))
                .unwrap();
            stream
                .set_write_timeout(Some(Duration::from_secs(15)))
                .unwrap();
            stream
        })
        .collect();
    let [command, mut data, mut cable]: [TcpStream; 3] = sockets.try_into().unwrap();
    let mut command = BufReader::new(command);
    command.get_mut().write_all(b"LISTEN ON\r").unwrap();
    assert_eq!(command_line(&mut command), b"OK\r");

    let four =
        bw500_waveform::Waveform::from_json(&fs::read_to_string(base_path).unwrap()).unwrap();
    let pulses = fs::read_to_string(tone_path).unwrap();
    let five = bw500_tone::Waveform::from_json(bw500_tone::Level::Five, &pulses).unwrap();
    let six = bw500_tone::Waveform::from_json(bw500_tone::Level::Six, &pulses).unwrap();
    let seven = bw500_ofdm::Waveform::new();
    let mut handshake = AudioHandshake::new(
        LinkSetup {
            caller: CALLER.into(),
            high_speed: true,
            requested_level: 4,
        },
        false,
        Duration::from_secs(15),
        four.clone(),
    )
    .unwrap();
    let mut action = handshake
        .handle(
            Duration::ZERO,
            Event::Call {
                called: CALLED.into(),
            },
        )
        .unwrap();
    loop {
        let Action::Transmit { token, audio } = action else {
            panic!("missing caller transmission");
        };
        send_audio(&mut cable, &audio);
        let completion = handshake.handle(
            Duration::ZERO,
            Event::Transmitted {
                token,
                success: true,
            },
        );
        let reply = receive_audio(&mut cable);
        if let Some(Action::Established(session)) = completion {
            assert!(session.caller_high_speed);
            assert!(control::find_connected_ack(Hz500, CALLER, &reply, 0).is_some());
            break;
        }
        action = handshake
            .receive(Duration::ZERO, &reply, 0..reply.len())
            .expect("handshake reply");
    }
    assert_eq!(command_line(&mut command), b"CONNECTED W9SSJ W1AW 500\r");
    send_audio(
        &mut cable,
        &Message::Bw500KeepaliveA.synthesize(CALLED).unwrap(),
    );
    assert!(control::find_poll_ack(Hz500, CALLER, &receive_audio(&mut cable), 0).is_some());
    send_audio(
        &mut cable,
        &Message::Bw500CallerTurnRequest.synthesize(CALLER).unwrap(),
    );
    assert!(control::find_turn_grant(Hz500, CALLED, true, &receive_audio(&mut cable), 0).is_some());

    let payload: Vec<u8> = (0..631_u32).map(|i| (i * 73 + i / 256) as u8).collect();
    let mut delivery = Delivery::caller(CALLER, CALLED, &payload, 4).unwrap();
    let mut lead = handshake.take_caller_lead().unwrap();
    lead.begin_delivery();
    // Full-frame fields are explicit inputs for this scenario. The caller
    // advances payload only after recognizing the peer's waveform reply.
    for (attempt, (level, offset, field, expected)) in [
        (4, 0, 0x95, Answer::Continue { next_level: 5 }),
        (5, 43, 0x91, Answer::Continue { next_level: 6 }),
        (6, 133, 0x8d, Answer::Continue { next_level: 7 }),
        (7, 265, 0x89, Answer::Continue { next_level: 7 }),
        (7, 459, 0x81, Answer::Retry { next_level: 6 }),
        (6, 459, 0x81, Answer::Continue { next_level: 7 }),
        (7, 591, 0x81, Answer::Closed),
    ]
    .into_iter()
    .enumerate()
    {
        let frame = delivery.prepare(field).unwrap();
        assert_eq!((frame.level, frame.offset), (level, offset));
        let state = lead.take_burst(level).unwrap();
        let mut audio = match level {
            4 => four.synthesize_with_lead(frame.wire.as_slice().try_into().unwrap(), state),
            5 => five.synthesize(&frame.wire, state),
            6 => six.synthesize(&frame.wire, state),
            7 => seven.synthesize(frame.wire.as_slice().try_into().unwrap(), state),
            _ => unreachable!(),
        }
        .unwrap();
        if attempt == 4 {
            // An in-band carrier replaces the OFDM payload while leaving
            // the lead, initial reference and sustained burst energy visible.
            let end = audio.len() - 5000;
            for (i, sample) in audio[10_000..end].iter_mut().enumerate() {
                *sample = 0.12 * (std::f32::consts::TAU * (i % 32) as f32 / 32.0).sin();
            }
        }
        let mut padded = vec![0.; 73 + 19 * attempt];
        padded.extend(audio);
        padded.resize(padded.len() + 321, 0.);
        send_audio(&mut cable, &padded);
        let reply = receive_audio(&mut cable);
        assert_eq!(
            delivery.answer(frame.token, &reply, 0),
            Some(expected),
            "attempt {attempt}"
        );
        if expected == Answer::Closed {
            // A lost final ACK can make the caller repeat the closing frame.
            send_audio(&mut cable, &padded);
            let repeated_ack = receive_audio(&mut cable);
            assert!(control::find_connected_ack(Hz500, CALLER, &repeated_ack, 0).is_some());
        }
    }
    assert_eq!(delivery.acknowledged_bytes(), payload.len());
    let mut received = vec![0; payload.len()];
    data.read_exact(&mut received).unwrap();
    assert_eq!(received, payload);
    data.set_nonblocking(true).unwrap();
    assert_eq!(
        data.read(&mut [0]).unwrap_err().kind(),
        std::io::ErrorKind::WouldBlock
    );
}
