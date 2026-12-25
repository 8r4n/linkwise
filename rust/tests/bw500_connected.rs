//! Test the caller's rate changes over the virtual responder's command, DATA
//! and waveform sockets. Every reply goes through both control codecs.
use linkwise::modem::{
    audio_handshake::{Action, AudioHandshake},
    bw500_connected::{Answer, Delivery, Lead},
    bw500_ofdm, bw500_tone, bw500_waveform,
    control::{self, Bandwidth::Hz500, Bw500IntermediateReply as Reply, Message},
    data::DataMode,
    handshake::Event,
    multirate::Codecs,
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
        bw500_waveform::Waveform::from_json(&fs::read_to_string(&base_path).unwrap()).unwrap();
    let pulses = fs::read_to_string(tone_path).unwrap();
    let five = bw500_tone::Waveform::from_json(bw500_tone::Level::Five, &pulses).unwrap();
    let six = bw500_tone::Waveform::from_json(bw500_tone::Level::Six, &pulses).unwrap();
    let seven = bw500_ofdm::Waveform::new();
    let mut handshake = AudioHandshake::new(
        LinkSetup {
            caller: CALLER.into(),
            high_speed: true,
            requested_level: 6,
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
    let mut first_request = true;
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
        let mut reply = receive_audio(&mut cable);
        if std::mem::take(&mut first_request) {
            // Lose the first offer. While waiting for setup the responder
            // recognizes only its own keyed request on the correct bandwidth.
            for unmatched in [
                Message::ConnectRequestRetry(Hz500)
                    .synthesize("W1A")
                    .unwrap(),
                Message::ConnectRequestRetry(control::Bandwidth::Hz2300)
                    .synthesize(CALLED)
                    .unwrap(),
            ] {
                send_audio(&mut cable, &unmatched);
            }
            cable
                .set_read_timeout(Some(Duration::from_millis(200)))
                .unwrap();
            let err = cable.peek(&mut [0u8]).unwrap_err();
            assert!(matches!(
                err.kind(),
                std::io::ErrorKind::WouldBlock | std::io::ErrorKind::TimedOut
            ));
            cable
                .set_read_timeout(Some(Duration::from_secs(15)))
                .unwrap();
            send_audio(
                &mut cable,
                &Message::ConnectRequestRetry(Hz500)
                    .synthesize(CALLED)
                    .unwrap(),
            );
            let repeated = receive_audio(&mut cable);
            assert_eq!(reply, repeated);
            reply = repeated;
        }
        if let Some(Action::Established(session)) = completion {
            assert!(session.caller_high_speed);
            assert_eq!(session.responder_first_level, 6);
            assert!(control::find_connected_ack(Hz500, CALLER, &reply, 0).is_some());
            break;
        }
        action = handshake
            .receive(Duration::ZERO, &reply, 0..reply.len())
            .expect("handshake reply");
    }
    assert_eq!(command_line(&mut command), b"CONNECTED W9SSJ W1AW 500\r");
    // A stale retry must not reopen the established session. The next record
    // returned to the caller is the expected poll ACK.
    send_audio(
        &mut cable,
        &Message::ConnectRequestRetry(Hz500)
            .synthesize(CALLED)
            .unwrap(),
    );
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
    let mut delivery = Delivery::caller(CALLER, CALLED, &payload, 7).unwrap();
    let mut caller_lead = handshake.take_caller_lead().unwrap();
    caller_lead.begin_delivery();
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
        let state = caller_lead.take_burst(level).unwrap();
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
    // The close asked this responder to start its reply at seven. Refuse the
    // first outbound frame, then gear back up after the repacketized suffix.
    data.set_nonblocking(false).unwrap();
    let reverse: Vec<_> = (0..490).map(|i| (i * 47 + 29) as u8).collect();
    data.write_all(&reverse).unwrap();
    let request = receive_audio(&mut cable);
    assert!(
        Message::Bw500ResponderTurnRequest
            .find(CALLER, &request, 0)
            .is_some()
    );
    send_audio(
        &mut cable,
        &control::turn_grant(Hz500, CALLED, false).unwrap(),
    );
    let mut lead = Lead::station(Hz500, CALLER, true).unwrap();
    lead.begin_delivery();
    let mut received = Vec::new();
    for (level, answer) in [
        (7, Some(Reply::NotDelivered)),
        (6, Some(Reply::IncreaseOne)),
        (7, Some(Reply::SameLevel)),
        (7, None),
    ] {
        let audio = receive_audio(&mut cable);
        let wire = match level {
            6 => six.decode_aligned(&audio),
            7 => seven.decode_aligned(&audio).map(|wire| wire.to_vec()),
            _ => unreachable!(),
        }
        .expect("reverse DATA crossed the waveform socket at the requested rate");
        let initial = lead.take_burst(level).unwrap();
        let expected_audio = if level == 6 {
            six.synthesize(&wire, initial)
        } else {
            seven.synthesize(wire.as_slice().try_into().unwrap(), initial)
        }
        .unwrap();
        assert_eq!(audio, expected_audio, "responder training stream");
        let frame = DataMode::new(500, level)
            .unwrap()
            .decode(&wire, CALLER)
            .unwrap();
        assert_eq!(
            &reverse[received.len()..][..frame.payload.len()],
            frame.payload
        );
        if answer != Some(Reply::NotDelivered) {
            received.extend_from_slice(&frame.payload);
        }
        if let Some(reply) = answer {
            assert_eq!(frame.next_receive_level, None);
            let answer = if reply == Reply::IncreaseOne {
                // Expanded replies belong to a query. An unsolicited one
                // cannot retire this retry. It must leave the first full
                // over outstanding, including its original query parity.
                let expanded = Message::DataReply {
                    responder: false,
                    step: reply,
                }
                .synthesize_on(CALLED, Hz500)
                .unwrap();
                send_audio(&mut cable, &expanded);
                let query = receive_audio(&mut cable);
                assert!(
                    Message::Bw500FinalQueryShort
                        .find(CALLED, &query, 0)
                        .is_some(),
                    "expected a short query for the still-unacknowledged first over"
                );
                Some(expanded)
            } else {
                reply.synthesize(CALLED, false)
            };
            send_audio(&mut cable, &answer.unwrap());
        } else {
            assert_eq!(frame.next_receive_level, Some(7));
            // A wrong-role closing ACK leaves the delivery pending. The actual
            // caller answers the modem's query after the original ACK is lost.
            send_audio(
                &mut cable,
                &control::synthesize_connected_ack(Hz500, CALLER).unwrap(),
            );
            let query = receive_audio(&mut cable);
            assert!(
                Message::Bw500FinalQueryShort
                    .find(CALLED, &query, 0)
                    .is_some()
            );
            send_audio(
                &mut cable,
                &control::caller_data_ack(Hz500, CALLER).unwrap(),
            );
        }
    }
    assert_eq!(received, reverse);
    let release = receive_audio(&mut cable);
    assert!(
        Message::Bw500ResponderTurnRelease
            .find(CALLED, &release, 0)
            .is_some()
    );
    while command_line(&mut command) != b"BUFFER 0\r" {}

    // A duplicate final ACK from the previous turn is harmless. Two following
    // identical full frames are both legitimate host data. After a lost first
    // ACK the peer queries the verdict, without replaying that full frame.
    send_audio(
        &mut cable,
        &control::caller_data_ack(Hz500, CALLER).unwrap(),
    );
    send_audio(
        &mut cable,
        &Message::Bw500CallerTurnRequest.synthesize(CALLER).unwrap(),
    );
    assert!(control::find_turn_grant(Hz500, CALLED, true, &receive_audio(&mut cable), 0).is_some());
    caller_lead.begin_delivery();
    let layout = DataMode::new(500, 7).unwrap();
    let repeated = vec![0x51; layout.full_payload_bytes()];
    let full = layout.full(&repeated, 0x89).unwrap();
    for index in 0..2 {
        let pcm = seven
            .synthesize(
                full.as_slice().try_into().unwrap(),
                caller_lead.take_burst(7).unwrap(),
            )
            .unwrap();
        send_audio(&mut cable, &pcm);
        let original = receive_audio(&mut cable);
        assert!(Reply::SameLevel.find(CALLED, true, &original, 0).is_some());
        if index == 0 {
            send_audio(&mut cable, &pcm);
            assert_eq!(receive_audio(&mut cable), original);
            send_audio(
                &mut cable,
                &Message::Bw500FinalQueryShort.synthesize(CALLED).unwrap(),
            );
            let recovered = receive_audio(&mut cable);
            assert!(
                Message::DataReply {
                    responder: true,
                    step: Reply::SameLevel
                }
                .find_on(CALLED, &recovered, 0, Hz500)
                .is_some()
            );
        }
    }
    let tail = b"tail";
    let close = layout.short(tail, CALLER, 4).unwrap();
    let pcm = seven
        .synthesize(
            close.as_slice().try_into().unwrap(),
            caller_lead.take_burst(7).unwrap(),
        )
        .unwrap();
    send_audio(&mut cable, &pcm);
    let closing = receive_audio(&mut cable);
    assert!(control::find_connected_ack(Hz500, CALLER, &closing, 0).is_some());
    send_audio(
        &mut cable,
        &Message::Bw500FinalQuery.synthesize(CALLED).unwrap(),
    );
    assert_eq!(receive_audio(&mut cable), closing);
    let expected = [repeated.as_slice(), repeated.as_slice(), tail].concat();
    let mut identical = vec![0; expected.len()];
    data.read_exact(&mut identical).unwrap();
    assert_eq!(identical, expected);

    // Drive rejected closing and full frames down through the pilot modes,
    // then gear up again. Only the ACKed low-rate bytes leave BUFFER.
    let codecs =
        Codecs::from_narrow_json(&fs::read_to_string(base_path).unwrap(), &pulses).unwrap();
    let low: Vec<_> = (0..35).map(|i| (11 * i + 1) as u8).collect();
    data.write_all(&low).unwrap();
    let grant_reverse = |cable: &mut TcpStream| {
        assert!(
            Message::Bw500ResponderTurnRequest
                .find(CALLER, &receive_audio(cable), 0)
                .is_some()
        );
        send_audio(cable, &control::turn_grant(Hz500, CALLED, false).unwrap());
    };
    grant_reverse(&mut cable);
    let mut delivered = Vec::new();
    for (level, reply) in [
        (4, Some(Reply::NotDelivered)),
        (3, Some(Reply::NotDelivered)),
        (2, Some(Reply::NotDelivered)),
        (1, Some(Reply::IncreaseOne)),
        (2, Some(Reply::IncreaseTwo)),
        (4, None),
    ] {
        let pcm = receive_audio(&mut cable);
        let (found, mut frames) = codecs.decode_burst_at(&pcm, level).unwrap().unwrap();
        assert_eq!((found, frames.len()), (level, 1));
        let frame = DataMode::new(500, level)
            .unwrap()
            .decode_received(&frames.pop().unwrap(), CALLER)
            .unwrap();
        assert_eq!(
            frame.payload,
            &low[delivered.len()..][..frame.payload.len()]
        );
        if reply != Some(Reply::NotDelivered) {
            delivered.extend_from_slice(&frame.payload);
        }
        let answer = match reply {
            Some(reply) => reply.synthesize(CALLED, false),
            None => control::caller_data_ack(Hz500, CALLER),
        };
        send_audio(&mut cable, &answer.unwrap());
    }
    assert_eq!(delivered, low);
    assert!(
        Message::Bw500ResponderTurnRelease
            .find(CALLED, &receive_audio(&mut cable), 0)
            .is_some()
    );
    while command_line(&mut command) != b"BUFFER 0\r" {}

    // A request above the configured ceiling retires the acknowledged prefix.
    // Reject the resulting L7 attempt. The same remaining bytes must be keyed
    // at L6 and then closed after those full bytes actually receive an ACK.
    let capped: Vec<_> = (0..200).map(|i| (61 * i + 37) as u8).collect();
    data.write_all(&capped).unwrap();
    grant_reverse(&mut cable);
    let mut acknowledged = Vec::new();
    for (level, reply) in [
        (4, Some(Reply::IncreaseFour)),
        (7, Some(Reply::NotDelivered)),
        (6, Some(Reply::SameLevel)),
        (6, None),
    ] {
        let pcm = receive_audio(&mut cable);
        let (found, mut frames) = codecs.decode_burst_at(&pcm, level).unwrap().unwrap();
        assert_eq!((found, frames.len()), (level, 1));
        let frame = DataMode::new(500, level)
            .unwrap()
            .decode_received(&frames.pop().unwrap(), CALLER)
            .unwrap();
        assert_eq!(
            &capped[acknowledged.len()..][..frame.payload.len()],
            frame.payload
        );
        if reply != Some(Reply::NotDelivered) {
            acknowledged.extend_from_slice(&frame.payload);
        }
        let answer = match reply {
            Some(step) => step.synthesize(CALLED, false),
            None => control::caller_data_ack(Hz500, CALLER),
        };
        send_audio(&mut cable, &answer.unwrap());
    }
    assert_eq!(acknowledged, capped);
    assert!(
        Message::Bw500ResponderTurnRelease
            .find(CALLED, &receive_audio(&mut cable), 0)
            .is_some()
    );
    for expected in ["BUFFER 200\r", "BUFFER 157\r", "BUFFER 25\r", "BUFFER 0\r"] {
        assert_eq!(command_line(&mut command), expected.as_bytes());
    }
}
