//! Audio codec boundary for base-rate VARA HF link establishment.
//!
//! Transmit completion must be supplied after actual playback and PTT release;
//! returning audio does not advance the protocol. The device/session owner
//! schedules turnaround and maintains exclusive ownership of the audio route.

use super::{
    bw500_connected::Lead,
    bw500_waveform::Waveform,
    control::{self, Bandwidth, Message},
    handshake::{self, Burst, Event, Expected, Handshake},
    setup::{LinkSetup, Profile},
    wide_level4,
};
use std::{ops::Range, time::Duration};

pub enum Action {
    Transmit { token: u64, audio: Vec<f32> },
    Established(handshake::Established),
    Failed(handshake::Failure),
}

pub struct AudioHandshake {
    protocol: Handshake,
    waveform: SetupWaveform,
    caller_lead: Option<Lead>,
}

enum SetupWaveform {
    Bw500(Box<Waveform>),
    Wide(Bandwidth, Box<wide_level4::Waveform>),
}

#[derive(Clone, Copy)]
enum Codec<'a> {
    Bw500(&'a Waveform),
    Wide(Bandwidth, &'a wide_level4::Waveform),
}

impl Codec<'_> {
    fn bandwidth(self) -> Bandwidth {
        match self {
            Self::Bw500(_) => Bandwidth::Hz500,
            Self::Wide(bandwidth, _) => bandwidth,
        }
    }

    fn profile(self) -> Profile {
        match self {
            Self::Bw500(_) => Profile::Bw500,
            Self::Wide(..) => Profile::Wide,
        }
    }

    fn setup_nak(self) -> Message {
        match self {
            Self::Bw500(_) => Message::Bw500SetupNak,
            Self::Wide(bandwidth, _) => Message::WideSetupNak(bandwidth),
        }
    }

    fn render_setup(self, setup: &LinkSetup, lead: Option<u32>) -> Option<Vec<f32>> {
        let frame = setup.encode(self.profile())?;
        match self {
            Self::Bw500(waveform) => {
                let frame = frame.try_into().ok()?;
                match lead {
                    Some(state) => waveform.synthesize_with_lead(&frame, state),
                    None => waveform.synthesize(&frame),
                }
            }
            Self::Wide(_, waveform) => {
                let mut lead = match lead {
                    Some(state) => wide_level4::Lead::from_state(state)?,
                    None => waveform.setup_lead(&setup.caller)?,
                };
                waveform.synthesize(&frame.try_into().ok()?, &mut lead)
            }
        }
    }

    fn read_setup(self, audio: &[f32], candidate: Range<usize>) -> Option<LinkSetup> {
        match self {
            Self::Bw500(waveform) => {
                let decoded = waveform.decode(audio, candidate)?;
                LinkSetup::decode(self.profile(), &decoded.frame)
            }
            Self::Wide(_, waveform) => {
                let decoded = waveform.decode(audio, candidate)?;
                LinkSetup::decode(self.profile(), &decoded)
            }
        }
    }
}

impl AudioHandshake {
    pub fn new(
        local: LinkSetup,
        listen: bool,
        timeout: Duration,
        waveform: Waveform,
    ) -> Option<Self> {
        Some(Self {
            protocol: Handshake::new(local, listen, timeout)?,
            waveform: SetupWaveform::Bw500(Box::new(waveform)),
            caller_lead: None,
        })
    }

    /// Construct a level-4 setup codec for one wide bandwidth.
    pub fn new_wide(
        local: LinkSetup,
        listen: bool,
        timeout: Duration,
        bandwidth: Bandwidth,
    ) -> Option<Self> {
        Some(Self {
            protocol: Handshake::new_with_profile(local, listen, timeout, Profile::Wide)?,
            waveform: SetupWaveform::Wide(
                bandwidth,
                Box::new(wide_level4::Waveform::new(bandwidth)?),
            ),
            caller_lead: None,
        })
    }

    fn codec(&self) -> Codec<'_> {
        match &self.waveform {
            SetupWaveform::Bw500(waveform) => Codec::Bw500(waveform),
            SetupWaveform::Wide(bandwidth, waveform) => Codec::Wide(*bandwidth, waveform),
        }
    }

    pub fn deadline(&self) -> Option<Duration> {
        self.protocol.deadline()
    }

    /// Hand the caller's training sequence to its DATA sender
    /// after confirmation. It includes every transmitted setup attempt.
    pub fn take_caller_lead(&mut self) -> Option<Lead> {
        if self.protocol.deadline().is_some() {
            return None;
        }
        self.caller_lead.take()
    }

    pub fn handle(&mut self, now: Duration, event: Event) -> Option<Action> {
        let action = self.protocol.handle(now, event)?;
        self.encode(now, action)
    }

    /// Decode only the burst expected by this phase, using the known peer key.
    /// A setup identity is accepted only after waveform FEC and frame CRC pass.
    pub fn receive(
        &mut self,
        now: Duration,
        audio: &[f32],
        candidate: Range<usize>,
    ) -> Option<Action> {
        let burst = decode(self.codec(), self.protocol.expected()?, audio, candidate)?;
        self.handle(now, Event::Received(burst))
    }

    fn encode(&mut self, now: Duration, action: handshake::Action) -> Option<Action> {
        Some(match action {
            handshake::Action::Established(session) => Action::Established(session),
            handshake::Action::Failed(failure) => {
                self.caller_lead = None;
                Action::Failed(failure)
            }
            handshake::Action::Transmit { token, burst } => {
                let audio = self.render(&burst);
                match audio {
                    Some(audio) => Action::Transmit { token, audio },
                    None => {
                        return self.handle(
                            now,
                            Event::Transmitted {
                                token,
                                success: false,
                            },
                        );
                    }
                }
            }
        })
    }

    fn render(&mut self, burst: &Burst) -> Option<Vec<f32>> {
        match burst {
            Burst::Request { .. } | Burst::Response { .. } => self.caller_lead = None,
            Burst::Setup(setup) => {
                let bandwidth = self.codec().bandwidth();
                if self.caller_lead.is_none() {
                    self.caller_lead = Some(Lead::station(bandwidth, &setup.caller, false)?);
                }
                let draws = if bandwidth == Bandwidth::Hz500 {
                    18
                } else {
                    12
                };
                let state = self.caller_lead.as_mut()?.take_draws(draws);
                return self.codec().render_setup(setup, Some(state));
            }
            _ => {}
        }
        encode(self.codec(), burst)
    }
}

pub(crate) fn decode_burst(
    waveform: &Waveform,
    expected: Expected<'_>,
    audio: &[f32],
    candidate: Range<usize>,
) -> Option<Burst> {
    decode(Codec::Bw500(waveform), expected, audio, candidate)
}

fn decode(
    codec: Codec<'_>,
    expected: Expected<'_>,
    audio: &[f32],
    candidate: Range<usize>,
) -> Option<Burst> {
    if candidate.start >= candidate.end
        || candidate.end > audio.len()
        || audio.iter().any(|sample| !sample.is_finite())
    {
        return None;
    }
    let request = |called: &str| {
        let bw = codec.bandwidth();
        [
            Message::ConnectRequest(bw),
            Message::ConnectRequestRetry(bw),
        ]
        .into_iter()
        .any(|control| {
            control
                .find_on(called, audio, candidate.start, bw)
                .is_some()
        })
        .then(|| Burst::Request {
            called: called.into(),
        })
    };
    Some(match expected {
        Expected::Request(called) => request(called)?,
        Expected::Response(called) => {
            Message::ConnectResponse(codec.bandwidth()).find(called, audio, candidate.start)?;
            Burst::Response {
                called: called.into(),
            }
        }
        Expected::Setup => Burst::Setup(codec.read_setup(audio, candidate)?),
        Expected::SetupOrRequest(called) => codec
            .read_setup(audio, candidate.clone())
            .map(Burst::Setup)
            .or_else(|| request(called))?,
        Expected::ConnectedAck { caller, called } => {
            let bandwidth = codec.bandwidth();
            // Stock CHAT mode can begin with the caller-keyed poll ACK
            // sequence. Accept it only while waiting for the setup reply.
            if control::find_connected_ack(bandwidth, caller, audio, candidate.start).is_some()
                || bandwidth == Bandwidth::Hz500
                    && control::find_poll_ack(bandwidth, caller, audio, candidate.start).is_some()
            {
                Burst::ConnectedAck {
                    caller: caller.into(),
                }
            } else {
                codec.setup_nak().find(called, audio, candidate.start)?;
                Burst::SetupRejected {
                    called: called.into(),
                }
            }
        }
        Expected::Confirm(called) => {
            let level = (4..=6).find(|level| {
                Message::ConfirmAt(*level)
                    .find_on(called, audio, candidate.start, codec.bandwidth())
                    .is_some()
            })?;
            Burst::Confirm {
                called: called.into(),
                level,
            }
        }
    })
}

pub(crate) fn encode_burst(waveform: &Waveform, burst: &Burst) -> Option<Vec<f32>> {
    encode(Codec::Bw500(waveform), burst)
}

fn encode(codec: Codec<'_>, burst: &Burst) -> Option<Vec<f32>> {
    match burst {
        Burst::Request { called } => Message::ConnectRequest(codec.bandwidth()).synthesize(called),
        Burst::Response { called } => {
            Message::ConnectResponse(codec.bandwidth()).synthesize(called)
        }
        Burst::Setup(setup) => codec.render_setup(setup, None),
        Burst::ConnectedAck { caller } => {
            control::synthesize_connected_ack(codec.bandwidth(), caller)
        }
        Burst::Confirm { called, level } => {
            Message::ConfirmAt(*level).synthesize_on(called, codec.bandwidth())
        }
        _ => None,
    }
}
