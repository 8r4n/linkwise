//! Two-way modem host over native audio or an isolated 48 kHz waveform cable.
use linkwise::modem::multirate;
#[path = "virtual_host/rates.rs"]
mod rates;

use std::{
    io::{self, Write},
    net::SocketAddr,
    path::Path,
    sync::{Arc, Mutex},
    time::Duration,
};

use async_trait::async_trait;
use linkwise::{
    api::Command,
    host::{
        Channel, ModemPort, Reply,
        profile::{HostProfile, SessionEvent},
        reservation::{Capability, HostReservation, ReservedPair},
        session::{Identity, PlaybackToken, SessionLedger},
        tcp::Listener,
    },
    modem::{
        audio_handshake::{Action, AudioHandshake},
        bw500,
        bw500_connected::Lead,
        bw500_waveform::Waveform,
        control::{self, Bandwidth, Bandwidth::Hz500, Bw500IntermediateReply, Message},
        data,
        handshake::{Established, Event},
        setup::{LinkSetup, Profile},
        waveform::{BurstDetector, bw500 as acquisition},
        wide_level4,
    },
};
use tokio::{
    io::{AsyncReadExt, AsyncWriteExt},
    net::{TcpListener, TcpStream},
    sync::{mpsc, oneshot},
    time::{Instant, timeout},
};

const CONTROL_RETRIES: u8 = 2;
const TURN_RETRY_DELAY: Duration = Duration::from_secs(4);
const PHASE_TIMEOUT: Duration = Duration::from_secs(12);
const FINAL_ACK_WAIT: Duration = Duration::from_secs(3);
const FINAL_QUERY_DELAY: Duration = Duration::from_millis(3200);
const IO_TIMEOUT: Duration = Duration::from_secs(5);
const MAX_AUDIO: usize = 48_000 * 8;
const MAX_PAYLOAD: usize = 4096;
const MAX_RATE_PAYLOAD: usize = 16 * 1024;
const MAX_RECEIVE: usize = 4096;
const HOST_BATCH_WINDOW: Duration = Duration::from_millis(100);
const FIRST_RESPONDER_POLL_WAIT: Duration = Duration::from_millis(1600);

enum Request {
    Command(Command, oneshot::Sender<Reply>),
    Data(Vec<u8>, oneshot::Sender<io::Result<()>>),
}

enum HostAction {
    Establish(Action),
    Disconnect,
}

enum HostAttachment<'a> {
    Legacy(&'a mut Listener),
    Alternate(&'a mut Listener, &'a mut Listener),
    Managed(ReservedPair),
}

#[derive(PartialEq, Eq)]
enum Admission {
    Legacy,
    Available,
    Consumed,
}

struct Port {
    requests: mpsc::Sender<Request>,
    payload_limit: usize,
    aborts: mpsc::Sender<oneshot::Sender<Reply>>,
    #[cfg(all(windows, feature = "audio-device"))]
    report_attachment: std::sync::atomic::AtomicBool,
}

#[async_trait]
impl ModemPort for Port {
    async fn command(&self, command: Command) -> Reply {
        #[cfg(all(windows, feature = "audio-device"))]
        if self
            .report_attachment
            .swap(false, std::sync::atomic::Ordering::Relaxed)
        {
            super::windows_service::log_event(
                "TNC client attached and sent its first command",
                false,
            );
        }
        let (send, receive) = oneshot::channel();
        let queued = if matches!(command, Command::Abort) {
            self.aborts.send(send).await.is_ok()
        } else {
            self.requests
                .send(Request::Command(command, send))
                .await
                .is_ok()
        };
        if !queued {
            return Reply::Wrong;
        }
        receive.await.unwrap_or(Reply::Wrong)
    }

    async fn data(&self, bytes: &[u8]) -> io::Result<()> {
        if bytes.len() > self.payload_limit {
            return Err(io::Error::new(
                io::ErrorKind::InvalidInput,
                "virtual modem delivery exceeds the transmit limit",
            ));
        }
        let (send, receive) = oneshot::channel();
        self.requests
            .send(Request::Data(bytes.to_vec(), send))
            .await
            .map_err(|_| io::Error::other("virtual cable closed"))?;
        receive
            .await
            .map_err(|_| io::Error::other("virtual cable closed"))?
    }

    async fn closed(&self, _: Channel) {
        // The owning select drops the actor and its cable on either host EOF.
    }
}

#[derive(Clone, Copy, PartialEq, Eq)]
enum Phase {
    Handshake,
    ConfirmAck,
    ResponderConfirm,
    CallerReady,
    Collecting,
    PollAck,
    TurnGrant,
    DataAck,
    IntermediateQueryShort,
    IntermediateQueryLong,
    FinalQueryShort,
    FinalQueryLong,
    Responder,
    Receiving,
    Sent,
    TurnReleased,
    Received,
}

enum Mode {
    Bw500 {
        profile: String,
        waveform: Box<Waveform>,
        rates: Option<Box<RateMode>>,
    },
    Wide {
        bandwidth: Bandwidth,
        waveform: Box<wide_level4::Waveform>,
        rates: Option<Box<RateMode>>,
    },
}

struct RateMode {
    codecs: multirate::Codecs,
    max: u8,
}

impl Mode {
    fn rates(&self) -> Option<&RateMode> {
        match self {
            Self::Bw500 { rates, .. } | Self::Wide { rates, .. } => rates.as_deref(),
        }
    }

    fn bandwidth(&self) -> Bandwidth {
        match self {
            Self::Bw500 { .. } => Hz500,
            Self::Wide { bandwidth, .. } => *bandwidth,
        }
    }

    fn width(&self) -> u16 {
        match self.bandwidth() {
            Hz500 => 500,
            Bandwidth::Hz2300 => 2300,
            Bandwidth::Hz2750 => 2750,
        }
    }

    fn handshake(&self, local: &str, listen: bool) -> io::Result<AudioHandshake> {
        let setup = LinkSetup {
            caller: local.into(),
            high_speed: self.rates().is_some(),
            requested_level: 4,
        };
        match self {
            Self::Bw500 { profile, .. } => AudioHandshake::new(
                setup,
                listen,
                PHASE_TIMEOUT,
                Waveform::from_json(profile).map_err(io::Error::other)?,
            ),
            Self::Wide { bandwidth, .. } => {
                AudioHandshake::new_wide(setup, listen, PHASE_TIMEOUT, *bandwidth)
            }
        }
        .ok_or_else(|| io::Error::other("invalid virtual station callsign"))
    }
}

#[derive(Clone)]
struct SessionOwner {
    identity: Identity,
    ledger: Arc<Mutex<SessionLedger>>,
}

impl SessionOwner {
    fn queued(&self, remaining: usize) -> io::Result<()> {
        let mut ledger = self
            .ledger
            .lock()
            .map_err(|_| io::Error::other("session ledger poisoned"))?;
        let queued = ledger.snapshot().bytes.queued;
        if remaining > queued {
            return Err(io::Error::other("waveform queue exceeds admitted bytes"));
        }
        if queued == remaining {
            return Ok(());
        }
        ledger.acknowledge(self.identity, queued - remaining)
    }

    fn interrupt(&self) -> io::Result<()> {
        self.ledger
            .lock()
            .map_err(|_| io::Error::other("session ledger poisoned"))?
            .interrupt(self.identity)
    }
}

struct Engine<'a> {
    owner: SessionOwner,
    local: &'a str,
    log_sessions: bool,
    mode: &'a Mode,
    admission: Admission,
    wide_lead: Option<wide_level4::Lead>,
    wide_level3: Option<wide_level4::LowerWaveform>,
    wide_level2: Option<wide_level4::RobustWaveform>,
    wide_rate: u8,
    wide_outstanding: Vec<f32>,
    handshake: AudioHandshake,
    session: Option<Established>,
    rates: Option<rates::Session>,
    phase: Phase,
    listen: bool,
    disconnect_pending: bool,
    pending: Vec<u8>,
    plan: Option<data::TransmitPlan>,
    delivery_len: usize,
    send_index: usize,
    intermediate_transmissions: usize,
    retried_data: bool,
    retry_on_confirm: bool,
    returned_turn: bool,
    caller_requested_turn: bool,
    control_retries: u8,
    initial_poll: bool,
    first_responder_poll: bool,
    first_responder_level3: bool,
    closed_at_level3: bool,
    rejected_over: bool,
    receive_bytes: Vec<u8>,
    last_received: Option<(u8, bw500::Frame)>,
    deadline: Option<Instant>,
    start: Instant,
    notices: mpsc::Sender<Vec<u8>>,
    received: mpsc::Sender<Vec<u8>>,
}

impl<'a> Engine<'a> {
    fn new(
        owner: SessionOwner,
        local: &'a str,
        mode: &'a Mode,
        admission: Admission,
        log_sessions: bool,
        notices: mpsc::Sender<Vec<u8>>,
        received: mpsc::Sender<Vec<u8>>,
    ) -> io::Result<Self> {
        Ok(Self {
            owner,
            local,
            log_sessions,
            mode,
            admission,
            wide_lead: None,
            wide_level3: wide_level4::LowerWaveform::new_level3(mode.bandwidth()),
            wide_level2: wide_level4::RobustWaveform::new_level2(mode.bandwidth()),
            wide_rate: 4,
            wide_outstanding: Vec::new(),
            handshake: mode.handshake(local, false)?,
            session: None,
            rates: None,
            phase: Phase::Handshake,
            listen: false,
            disconnect_pending: false,
            pending: Vec::new(),
            plan: None,
            delivery_len: 0,
            send_index: 0,
            intermediate_transmissions: 0,
            retried_data: false,
            retry_on_confirm: false,
            returned_turn: false,
            caller_requested_turn: false,
            control_retries: 0,
            initial_poll: false,
            first_responder_poll: false,
            first_responder_level3: false,
            closed_at_level3: false,
            rejected_over: false,
            receive_bytes: Vec::new(),
            last_received: None,
            deadline: None,
            start: Instant::now(),
            notices,
            received,
        })
    }

    fn consume_admission(&mut self) {
        if self.admission == Admission::Available {
            self.admission = Admission::Consumed;
        }
    }

    fn reset(&mut self) -> io::Result<()> {
        self.owner.queued(self.unacknowledged_bytes())?;
        self.owner.interrupt()?;
        if self.session.is_some() {
            self.session_log("Modem session closed");
        }
        self.listen &= self.admission != Admission::Consumed;
        self.handshake = self.mode.handshake(self.local, self.listen)?;
        self.wide_lead = None;
        self.wide_rate = 4;
        self.wide_outstanding.clear();
        self.session = None;
        self.rates = None;
        self.phase = Phase::Handshake;
        self.deadline = None;
        self.disconnect_pending = false;
        self.pending.clear();
        self.plan = None;
        self.delivery_len = 0;
        self.send_index = 0;
        self.intermediate_transmissions = 0;
        self.retried_data = false;
        self.retry_on_confirm = false;
        self.returned_turn = false;
        self.caller_requested_turn = false;
        self.control_retries = 0;
        self.initial_poll = false;
        self.first_responder_poll = false;
        self.first_responder_level3 = false;
        self.closed_at_level3 = false;
        self.rejected_over = false;
        self.receive_bytes.clear();
        self.last_received = None;
        Ok(())
    }

    fn notify(&self, event: SessionEvent<'_>) -> io::Result<()> {
        self.notices
            .try_send(event.encode()?)
            .map_err(io::Error::other)
    }

    fn session_log(&self, message: &str) {
        #[cfg(feature = "audio-device")]
        if self.log_sessions {
            super::station::log(false, message);
        }
        #[cfg(not(feature = "audio-device"))]
        let _ = (self.log_sessions, message);
    }

    fn connected(&self) -> io::Result<()> {
        let link = self
            .session
            .as_ref()
            .ok_or_else(|| io::Error::other("missing session"))?;
        self.session_log("Modem session connected");
        self.notify(SessionEvent::Connected {
            caller: &link.caller,
            called: &link.called,
            bandwidth: self.mode.width(),
        })
    }

    async fn disconnect(&mut self, cable: &mut Audio) -> io::Result<()> {
        self.owner.queued(self.unacknowledged_bytes())?;
        if let Some(link) = &self.session {
            cable
                .send(
                    Message::SessionDisconnect {
                        responder: link.called == self.local,
                    }
                    .synthesize_on(&link.called, self.mode.bandwidth()),
                )
                .await?;
        }
        self.reset()?;
        self.notify(SessionEvent::Disconnected)
    }

    async fn fail_delivery(&mut self, cable: &mut Audio, reason: &str) -> io::Result<()> {
        eprintln!("Virtual BW{} delivery failed: {reason}", self.mode.width());
        self.disconnect(cable).await
    }

    fn transition(&mut self, phase: Phase) {
        self.phase = phase;
        self.deadline = Some(Instant::now() + PHASE_TIMEOUT);
    }

    fn virtual_rates(&self, cable: &Audio) -> bool {
        self.rates.is_some() && matches!(cable.route, AudioRoute::Virtual(_))
    }

    // The short and long query round trips can leave less than one full
    // waveform in the original receive window. Allow one extra query interval
    // per accepted over, never a sliding timeout on repeated controls.
    fn extend_receive_for_query(&mut self, virtual_rates: bool) {
        if virtual_rates
            && self.phase == Phase::Receiving
            && !self.rejected_over
            && let Some(rates) = &mut self.rates
            && rates.last_reply.is_some()
            && !rates.query_grace_used
            && let Some(deadline) = &mut self.deadline
        {
            *deadline += FINAL_QUERY_DELAY;
            rates.query_grace_used = true;
        }
    }

    fn retry_turn(&self, cable: &Audio) -> bool {
        self.mode.bandwidth() == Hz500 || self.virtual_rates(cable)
    }

    fn await_turn_grant(&mut self, cable: &Audio) {
        self.phase = Phase::TurnGrant;
        let timeout = if self.retry_turn(cable) {
            TURN_RETRY_DELAY
        } else {
            PHASE_TIMEOUT
        };
        self.deadline = Some(Instant::now() + timeout);
    }

    async fn establish(&mut self, mut action: Option<Action>, cable: &mut Audio) -> io::Result<()> {
        while let Some(next) = action {
            match next {
                Action::Transmit { token, audio } => {
                    cable.write(&audio).await?;
                    action = self.handshake.handle(
                        self.start.elapsed(),
                        Event::Transmitted {
                            token,
                            success: true,
                        },
                    );
                    self.deadline = Some(Instant::now() + PHASE_TIMEOUT);
                }
                Action::Established(session) => {
                    let caller = session.caller == self.local;
                    let mut caller_lead = self.handshake.take_caller_lead();
                    if let Mode::Wide { waveform, .. } = self.mode {
                        self.wide_lead = if caller {
                            caller_lead
                                .as_ref()
                                .and_then(|lead| wide_level4::Lead::from_state(lead.state()))
                        } else {
                            waveform.responder_lead(&session.caller)
                        };
                    }
                    if !caller && self.mode.rates().is_some() {
                        eprintln!(
                            "BW{} virtual responder decoded caller setup high_speed={}",
                            self.mode.width(),
                            session.caller_high_speed
                        );
                    }
                    if let Some(mode) = self.mode.rates().filter(|_| session.caller_high_speed) {
                        let lead = if caller {
                            caller_lead.take()
                        } else {
                            Lead::station(self.mode.bandwidth(), &session.caller, true)
                        }
                        .ok_or_else(|| io::Error::other("missing session training sequence"))?;
                        self.rates = Some(rates::Session {
                            lead,
                            next_transmit: if caller {
                                4
                            } else {
                                rates::Session::available(session.responder_first_level, mode.max)
                            },
                            max: mode.max,
                            next_receive: 4,
                            transfer: None,
                            last_reply: None,
                            last_full_audio: None,
                            query_grace_used: false,
                        });
                    }
                    self.first_responder_level3 =
                        session.called == self.local && session.responder_first_level == 3;
                    self.session = Some(session);
                    if caller {
                        self.transition(Phase::ConfirmAck);
                    } else {
                        if self.mode.bandwidth() == Hz500 || self.rates.is_some() {
                            self.first_responder_poll = true;
                            self.phase = Phase::ResponderConfirm;
                            self.deadline = Some(Instant::now() + HOST_BATCH_WINDOW);
                        } else {
                            cable
                                .send(control::synthesize_connected_ack(
                                    self.mode.bandwidth(),
                                    self.session.as_ref().unwrap().caller.as_str(),
                                ))
                                .await?;
                            self.phase = Phase::Responder;
                            self.deadline = None;
                        }
                        self.connected()?;
                    }
                    break;
                }
                Action::Failed(_) => {
                    self.reset()?;
                    self.notify(SessionEvent::Disconnected)?;
                    break;
                }
            }
        }
        Ok(())
    }

    fn awaiting_bw500_release(&self) -> bool {
        self.mode.bandwidth() == Hz500
            && self.rates.is_none()
            && self.phase == Phase::Received
            && !self.returned_turn
            && self.pending.is_empty()
    }

    fn accept_command(
        &mut self,
        command: Command,
        cable: &Audio,
        reply: oneshot::Sender<Reply>,
    ) -> io::Result<Option<HostAction>> {
        let idle = self.phase == Phase::Handshake && self.deadline.is_none();
        let mut action = None;
        let response = match command {
            Command::Version => Reply::Version(format!(
                "LINKWISE {}BW{}",
                if matches!(cable.route, AudioRoute::Virtual(_)) {
                    "VIRTUAL "
                } else {
                    ""
                },
                self.mode.width()
            )),
            Command::MyCall(calls) if calls.as_slice() == [self.local] => Reply::Ok,
            Command::Bw500 if self.mode.bandwidth() == Hz500 => Reply::Ok,
            Command::Bw2300 if self.mode.bandwidth() == Bandwidth::Hz2300 => Reply::Ok,
            Command::Bw2750 if self.mode.bandwidth() == Bandwidth::Hz2750 => Reply::Ok,
            Command::CompressionOff | Command::Public(false) | Command::Cwid(false) => Reply::Ok,
            Command::P2pSession | Command::ClearTxBuffer if idle => Reply::Ok,
            Command::Listen(on) if idle && (!on || self.admission != Admission::Consumed) => {
                self.listen = on;
                self.reset()?;
                Reply::Ok
            }
            Command::Connect {
                source,
                destination,
            } if idle && source == self.local && self.admission != Admission::Consumed => {
                action = self
                    .handshake
                    .handle(
                        self.start.elapsed(),
                        Event::Call {
                            called: destination,
                        },
                    )
                    .map(HostAction::Establish);
                if action.is_some() {
                    self.consume_admission();
                    Reply::Ok
                } else {
                    Reply::Wrong
                }
            }
            Command::Disconnect => {
                if self.awaiting_bw500_release() {
                    // The peer still holds the half-duplex turn after our final
                    // ACK. Stock can announce BUFFER 0 while keying its drained
                    // control. A disconnect transmitted then collides with it.
                    self.disconnect_pending = true;
                    self.deadline = Some(Instant::now() + FINAL_QUERY_DELAY);
                } else if self.session.is_some() && !self.pending.is_empty() {
                    self.disconnect_pending = true;
                } else {
                    action = Some(HostAction::Disconnect);
                }
                Reply::Ok
            }
            _ => Reply::Wrong,
        };
        // A command ACK reports admission. Releasing the reader before audio
        // I/O lets the same client cancel an in-flight action with ABORT.
        let _ = reply.send(response);
        Ok(action)
    }

    fn host_data(&mut self, bytes: &[u8]) -> io::Result<()> {
        // The active frame plan still indexes the acknowledged prefix.
        // Host writes can refill the space advertised by BUFFER immediately.
        let limit = if self.rates.is_some() {
            MAX_RATE_PAYLOAD
        } else {
            MAX_PAYLOAD
        };
        if bytes.is_empty() || bytes.len() > limit - self.unacknowledged_bytes() {
            return Err(io::Error::new(
                io::ErrorKind::InvalidInput,
                "virtual modem transmit buffer is full",
            ));
        }
        match self.phase {
            Phase::CallerReady
            | Phase::Responder
            | Phase::Sent
            | Phase::TurnReleased
            | Phase::Received => {
                self.initial_poll = self.phase == Phase::CallerReady;
                self.phase = Phase::Collecting;
                // Leave one stock post-confirmation poll time to finish
                // before keying an unsolicited responder turn request.
                self.deadline = Some(
                    Instant::now()
                        + if self.first_responder_poll {
                            FIRST_RESPONDER_POLL_WAIT
                        } else {
                            HOST_BATCH_WINDOW
                        },
                );
            }
            Phase::Collecting if self.first_responder_poll => {}
            Phase::Collecting => self.deadline = Some(Instant::now() + HOST_BATCH_WINDOW),
            Phase::ResponderConfirm
            | Phase::PollAck
            | Phase::TurnGrant
            | Phase::Receiving
            | Phase::DataAck
            | Phase::IntermediateQueryShort
            | Phase::IntermediateQueryLong
            | Phase::FinalQueryShort
            | Phase::FinalQueryLong => {}
            _ => {
                return Err(io::Error::new(
                    io::ErrorKind::InvalidInput,
                    "virtual modem cannot queue DATA in this phase",
                ));
            }
        }
        self.owner
            .ledger
            .lock()
            .map_err(|_| io::Error::other("session ledger poisoned"))?
            .accept(self.owner.identity, bytes.len())?;
        self.pending.extend_from_slice(bytes);
        self.report_buffer()
    }

    fn unacknowledged_bytes(&self) -> usize {
        if let Some(tx) = self.rates.as_ref().and_then(|r| r.transfer.as_ref()) {
            return self.pending.len() - tx.offset;
        }
        let acknowledged = self
            .plan
            .as_ref()
            .map_or(self.send_index * self.wide_block_bytes(), |plan| {
                self.send_index * plan.full_payload_bytes()
            });
        self.pending.len() - acknowledged
    }

    fn report_buffer(&self) -> io::Result<()> {
        self.owner.queued(self.unacknowledged_bytes())?;
        self.notify(SessionEvent::Buffer(self.unacknowledged_bytes()))
    }

    fn plan_delivery(&mut self) -> io::Result<()> {
        if let Some(rates) = &mut self.rates {
            self.delivery_len = self.pending.len();
            self.plan = None;
            rates.transfer = Some(rates::Transfer::new(rates.next_transmit, self.delivery_len));
        } else if let Mode::Wide { .. } = self.mode {
            self.wide_rate = 4;
            self.wide_lead
                .as_mut()
                .expect("wide link has a lead stream")
                .begin_delivery();
            self.delivery_len = data::wide_delivery_prefix(self.pending.len());
            self.plan = None;
        } else {
            // Stock BW500 retains level 3 for a short continuation
            // after a level-3 close, even when that close advertises level 4.
            let prefix = if self.first_responder_level3 {
                data::TransmitPlan::level3_prefix(self.pending.len())
            } else if self.closed_at_level3 && self.pending.len() <= 31 {
                data::TransmitPlan::level3_retry(self.pending.len())
                    .map(|plan| (self.pending.len(), plan))
            } else {
                data::TransmitPlan::prefix(self.pending.len())
            };
            let (length, plan) =
                prefix.ok_or_else(|| io::Error::other("could not plan nonempty BW500 delivery"))?;
            self.delivery_len = length;
            self.plan = Some(plan);
            self.first_responder_level3 = false;
        }
        self.send_index = 0;
        self.intermediate_transmissions = 0;
        self.retried_data = false;
        Ok(())
    }

    fn wide_block_bytes(&self) -> usize {
        match self.wide_rate {
            2 => data::WIDE_ROBUST_FULL_BYTES,
            3 => data::WIDE_LOWER_FULL_BYTES,
            _ => data::WIDE_FULL_BYTES,
        }
    }

    async fn start_delivery(&mut self, cable: &mut Audio) -> io::Result<()> {
        self.plan_delivery()?;
        self.caller_requested_turn = false;
        self.control_retries = 0;
        let link = self.session.as_ref().expect("sending requires a session");
        if self.initial_poll {
            cable
                .send(Message::Bw500KeepaliveA.synthesize_on(&link.called, self.mode.bandwidth()))
                .await?;
            self.transition(Phase::PollAck);
        } else {
            let request = if link.caller == self.local {
                Message::Bw500CallerTurnRequest
            } else {
                Message::Bw500ResponderTurnRequest
            };
            cable
                .send(request.synthesize_on(&link.caller, self.mode.bandwidth()))
                .await?;
            self.await_turn_grant(cable);
        }
        self.initial_poll = false;
        Ok(())
    }

    async fn acknowledge_delivery(&mut self, cable: &mut Audio) -> io::Result<()> {
        self.closed_at_level3 = self
            .plan
            .as_ref()
            .is_some_and(data::TransmitPlan::closes_at_level3);
        if let Some(rates) = &mut self.rates {
            rates.transfer = None;
        }
        self.pending.drain(..self.delivery_len);
        self.send_index = 0;
        self.delivery_len = 0;
        self.plan = None;
        self.wide_outstanding.clear();
        self.report_buffer()?;
        if self.pending.is_empty() {
            if self.disconnect_pending {
                return self.disconnect(cable).await;
            }
            self.phase = Phase::Sent;
            self.deadline = None;
            let link = self
                .session
                .as_ref()
                .expect("acknowledging an active delivery");
            if (self.mode.bandwidth() == Hz500 || self.rates.is_some()) && link.called == self.local
            {
                cable
                    .send(
                        Message::Bw500ResponderTurnRelease
                            .synthesize_on(&link.called, self.mode.bandwidth()),
                    )
                    .await?;
                self.await_handed_back_data();
            }
        } else {
            self.start_delivery(cable).await?;
        }
        Ok(())
    }

    fn await_handed_back_data(&mut self) {
        self.receive_bytes.clear();
        self.last_received = None;
        self.rejected_over = false;
        self.phase = Phase::TurnReleased;
    }

    fn queries_closing_over(&self) -> bool {
        if let Some(over) = self
            .rates
            .as_ref()
            .and_then(|r| r.transfer.as_ref())
            .and_then(|tx| tx.outstanding.as_ref())
        {
            return over.closing;
        }
        self.session
            .as_ref()
            .is_some_and(|link| link.caller == self.local)
            && self
                .plan
                .as_ref()
                .is_some_and(|plan| self.send_index == plan.full_frames())
    }

    async fn expire(&mut self, cable: &mut Audio) -> io::Result<()> {
        if self.disconnect_pending && self.phase == Phase::Received && self.pending.is_empty() {
            // Some peers end the turn silently after the closing ACK.
            return self.disconnect(cable).await;
        }
        if self.phase == Phase::Responder && self.rates.is_some() && self.first_responder_poll {
            // The high-speed caller can leave the setup turn with the responder
            // while waiting for a greeting. Release an empty turn explicitly.
            let called = &self
                .session
                .as_ref()
                .expect("release requires a session")
                .called;
            cable
                .send(
                    Message::Bw500ResponderTurnRelease.synthesize_on(called, self.mode.bandwidth()),
                )
                .await?;
            self.first_responder_poll = false;
            self.await_handed_back_data();
            self.deadline = None;
            return Ok(());
        }
        if self.phase == Phase::ResponderConfirm {
            if !self.pending.is_empty() {
                self.plan_delivery()?;
                self.retry_on_confirm = true;
                return self.send_over(cable).await;
            }
            let link = self
                .session
                .as_ref()
                .expect("confirmation requires a session");
            cable
                .send(control::synthesize_connected_ack(
                    self.mode.bandwidth(),
                    &link.caller,
                ))
                .await?;
            self.phase = Phase::Responder;
            self.deadline = self
                .rates
                .is_some()
                .then(|| Instant::now() + FIRST_RESPONDER_POLL_WAIT);
            return Ok(());
        }
        if self.phase == Phase::Collecting
            || self.phase == Phase::Received && !self.pending.is_empty()
        {
            return self.start_delivery(cable).await;
        }
        if self.phase == Phase::DataAck
            && self.rates.is_none()
            && self.mode.bandwidth() != Hz500
            && let Some(link) = &self.session
            && link.caller == self.local
        {
            let query = if self.send_index.is_multiple_of(2) {
                Message::Bw500FinalQuery
            } else {
                Message::Bw500AlternateQuery
            };
            cable
                .send(query.synthesize_on(&link.called, self.mode.bandwidth()))
                .await?;
            self.transition(Phase::IntermediateQueryLong);
            return Ok(());
        }
        if matches!(self.phase, Phase::DataAck | Phase::FinalQueryShort)
            && self.queries_closing_over()
        {
            let link = self.session.as_ref().expect("query requires a session");
            let (query, next) = if self.phase == Phase::DataAck {
                (Message::Bw500FinalQueryShort, Phase::FinalQueryShort)
            } else {
                (Message::Bw500FinalQuery, Phase::FinalQueryLong)
            };
            cable
                .send(query.synthesize_on(&link.called, self.mode.bandwidth()))
                .await?;
            self.phase = next;
            self.deadline = Some(Instant::now() + FINAL_QUERY_DELAY);
            return Ok(());
        }
        if self.intermediate_transmissions != 0
            && matches!(self.phase, Phase::DataAck | Phase::IntermediateQueryShort)
        {
            let link = self.session.as_ref().expect("query requires a session");
            let short = self.phase == Phase::DataAck;
            let alternate = self.intermediate_transmissions.is_multiple_of(2);
            let query = match (short, alternate) {
                (true, false) => Message::Bw500FinalQueryShort,
                (true, true) => Message::Bw500AlternateQueryShort,
                (false, false) => Message::Bw500FinalQuery,
                (false, true) => Message::Bw500AlternateQuery,
            };
            cable
                .send(query.synthesize_on(&link.called, self.mode.bandwidth()))
                .await?;
            self.phase = if short {
                Phase::IntermediateQueryShort
            } else {
                Phase::IntermediateQueryLong
            };
            self.deadline = Some(Instant::now() + FINAL_QUERY_DELAY);
            return Ok(());
        }
        // An initial poll can grant the responder a queued greeting instead
        // of a short ACK. Allow a full phase for either reply. Only repeat
        // the control itself, without advancing DATA or replacing its plan.
        if self.phase == Phase::PollAck
            && self.virtual_rates(cable)
            && self.control_retries < CONTROL_RETRIES
            && let Some(link) = &self.session
        {
            cable
                .send(Message::Bw500KeepaliveA.synthesize_on(&link.called, self.mode.bandwidth()))
                .await?;
            self.control_retries += 1;
            self.transition(Phase::PollAck);
            return Ok(());
        }
        if self.phase == Phase::TurnGrant
            && self.retry_turn(cable)
            && self.control_retries < CONTROL_RETRIES
            && let Some(link) = &self.session
        {
            let request = if link.caller == self.local {
                Message::Bw500CallerTurnRequest
            } else {
                Message::Bw500ResponderTurnRequest
            };
            cable
                .send(request.synthesize_on(&link.caller, self.mode.bandwidth()))
                .await?;
            self.control_retries += 1;
            self.await_turn_grant(cable);
            return Ok(());
        }
        if !self.pending.is_empty() {
            // Do not retire bytes or repeat DATA on a missing answer.
            return self
                .fail_delivery(
                    cable,
                    match self.phase {
                        Phase::PollAck => "peer did not answer the opening poll",
                        Phase::TurnGrant => "peer did not grant the transmit turn",
                        _ => "virtual DATA delivery was not acknowledged",
                    },
                )
                .await;
        }
        self.reset()?;
        self.notify(SessionEvent::Disconnected)
    }

    async fn audio(&mut self, samples: &[f32], cable: &mut Audio) -> io::Result<()> {
        let (audio, candidates) = if self.mode.bandwidth() == Hz500 {
            acquisition::prepare(samples)
        } else {
            let mut detector = BurstDetector::new(48_000);
            let mut candidates = Vec::new();
            detector.push(samples, |range| candidates.push(range));
            detector.finish(|range| candidates.push(range));
            (std::borrow::Cow::Borrowed(samples), candidates)
        };
        let samples = audio.as_ref();
        for range in candidates {
            let start = range.start as usize;
            if self.phase == Phase::Handshake {
                let action = self.handshake.receive(
                    self.start.elapsed(),
                    samples,
                    start..range.end as usize,
                );
                if action.is_some() {
                    self.consume_admission();
                    self.establish(action, cable).await?;
                    return Ok(());
                }
                continue;
            }
            let link = self.session.as_ref().unwrap();
            let local_caller = link.caller == self.local;
            let bandwidth = self.mode.bandwidth();
            let ack = || {
                if local_caller {
                    control::find_connected_ack(bandwidth, &link.caller, samples, start)
                } else {
                    control::find_caller_data_ack(bandwidth, &link.caller, samples, start)
                }
                .is_some()
            };
            let matches = |message: Message, key: &str| {
                message.find_on(key, samples, start, bandwidth).is_some()
            };
            if matches(
                Message::SessionDisconnect {
                    responder: local_caller,
                },
                &link.called,
            ) || !local_caller && matches(Message::SessionDisconnectShort, &link.called)
            {
                self.reset()?;
                return self.notify(SessionEvent::Disconnected);
            }
            let (peer_release, own_release) = if local_caller {
                (
                    Message::Bw500ResponderTurnRelease,
                    Message::Bw500CallerTurnRelease,
                )
            } else {
                (
                    Message::Bw500CallerTurnRelease,
                    Message::Bw500ResponderTurnRelease,
                )
            };
            match self.phase {
                Phase::ConfirmAck
                    if ack()
                        || bandwidth == Hz500
                            && control::find_poll_ack(bandwidth, &link.caller, samples, start)
                                .is_some() =>
                {
                    self.phase = Phase::CallerReady;
                    self.deadline = None;
                    self.connected()?;
                }
                Phase::ConfirmAck if bandwidth == Hz500 || self.rates.is_some() => {
                    // A stock responder with queued host data can send its
                    // first DATA over immediately after the confirmation.
                    let Some(reply) = self.receive_data(samples, start..range.end as usize)? else {
                        continue;
                    };
                    cable.write(&reply).await?;
                }
                Phase::PollAck
                    if control::find_poll_ack(bandwidth, &link.caller, samples, start)
                        .is_some() =>
                {
                    cable
                        .send(
                            Message::Bw500CallerTurnRequest.synthesize_on(&link.caller, bandwidth),
                        )
                        .await?;
                    self.control_retries = 0;
                    self.await_turn_grant(cable);
                }
                Phase::PollAck if bandwidth == Hz500 || self.rates.is_some() => {
                    let Some(reply) = self.receive_data(samples, start..range.end as usize)? else {
                        continue;
                    };
                    cable.write(&reply).await?;
                }
                Phase::Responder | Phase::Collecting | Phase::TurnGrant | Phase::TurnReleased
                    if !local_caller
                        && (self.phase != Phase::TurnReleased || self.rates.is_some())
                        && (self.phase == Phase::Responder
                            || bandwidth == Hz500
                            || self.rates.is_some())
                        && (matches(Message::Bw500KeepaliveA, &link.called)
                            || matches(Message::Bw500KeepaliveB, &link.called)) =>
                {
                    // Stock grants the responder's first queued delivery with
                    // its post-confirmation poll.
                    if std::mem::take(&mut self.first_responder_poll) && !self.pending.is_empty() {
                        self.plan_delivery()?;
                        self.send_over(cable).await?;
                        return Ok(());
                    }
                    if self.phase == Phase::Responder {
                        self.deadline = None;
                    }
                    cable
                        .send(control::poll_ack(bandwidth, &link.caller))
                        .await?;
                }
                Phase::Received | Phase::Receiving | Phase::Collecting | Phase::TurnGrant
                    if self.rates.is_some()
                        && (self.last_received.is_some() || self.rejected_over)
                        && [
                            Message::Bw500FinalQuery,
                            Message::Bw500AlternateQuery,
                            Message::Bw500FinalQueryShort,
                            Message::Bw500AlternateQueryShort,
                        ]
                        .into_iter()
                        .any(|q| matches(q, &link.called)) =>
                {
                    // Repeat the actual verdict. A generic same-rate query answer
                    // would lose a gear change if the original reply dropped.
                    let last = self.rates.as_ref().and_then(|r| r.last_reply);
                    let virtual_rates = self.virtual_rates(cable);
                    if virtual_rates && !self.rejected_over {
                        // After a lost full DATA burst the peer asks for the
                        // other parity. Our cached verdict belongs to the
                        // previous over. A closing ACK is never alternate.
                        let alternate = matches(Message::Bw500AlternateQuery, &link.called)
                            || matches(Message::Bw500AlternateQueryShort, &link.called);
                        if alternate != last.is_some_and(|(_, parity)| parity) {
                            return Ok(());
                        }
                    }
                    let answer = if self.rejected_over {
                        Message::DataReply {
                            responder: !local_caller,
                            step: Bw500IntermediateReply::NotDelivered,
                        }
                        .synthesize_on(&link.called, bandwidth)
                    } else if let Some((step, _)) = last {
                        Message::DataReply {
                            responder: !local_caller,
                            step,
                        }
                        .synthesize_on(&link.called, bandwidth)
                    } else if local_caller {
                        control::caller_data_ack(bandwidth, &link.caller)
                    } else {
                        control::synthesize_connected_ack(bandwidth, &link.caller)
                    };
                    cable.send(answer).await?;
                    self.extend_receive_for_query(virtual_rates);
                }
                Phase::TurnGrant | Phase::Collecting
                    if self.rates.is_some()
                        && self.last_received.is_some()
                        && range.end - range.start >= 100_000 =>
                {
                    if let Some(reply) = self.receive_rates(samples)? {
                        cable.write(&reply).await?;
                    }
                }
                Phase::TurnGrant => {
                    let responder_requested =
                        local_caller && matches(Message::Bw500ResponderTurnRequest, &link.caller);
                    let caller_requested = bandwidth == Hz500
                        && !local_caller
                        && (matches(Message::Bw500CallerTurnRequest, &link.caller)
                            || matches(Message::Bw500CallerTurnRequestShort, &link.caller));
                    // Give the responder the first opportunity when requests cross.
                    // A stock caller can repeat its request instead of granting it.
                    if responder_requested || caller_requested && self.caller_requested_turn {
                        self.first_responder_poll = false;
                        cable
                            .send(control::turn_grant(bandwidth, &link.called, !local_caller))
                            .await?;
                        self.receive_bytes.clear();
                        self.last_received = None;
                        self.rejected_over = false;
                        self.transition(Phase::Receiving);
                        return Ok(());
                    }
                    if caller_requested {
                        self.caller_requested_turn = true;
                        self.deadline = Some(Instant::now() + PHASE_TIMEOUT);
                    }
                    let grant = control::find_turn_grant(
                        bandwidth,
                        &link.called,
                        local_caller,
                        samples,
                        start,
                    );
                    let drained = if local_caller {
                        Message::Bw500ResponderDrained
                    } else {
                        Message::Bw500Drained
                    };
                    let handed_over =
                        matches(peer_release, &link.called) || matches(drained, &link.called);
                    if grant.is_none() && !handed_over {
                        continue;
                    }
                    self.send_over(cable).await?;
                }
                Phase::DataAck
                | Phase::IntermediateQueryShort
                | Phase::IntermediateQueryLong
                | Phase::FinalQueryShort
                | Phase::FinalQueryLong
                    if self.rates.is_some() =>
                {
                    if self.rate_answer(samples, start, cable).await? {
                        return Ok(());
                    }
                    continue;
                }
                Phase::DataAck | Phase::IntermediateQueryLong if bandwidth != Hz500 => {
                    let wide_reply = |reply: Bw500IntermediateReply| {
                        reply
                            .find_on(&link.called, local_caller, samples, start, bandwidth)
                            .is_some()
                    };
                    let queried = self.phase == Phase::IntermediateQueryLong;
                    let missing = queried && matches(Message::QueryMissingData, &link.called);
                    let nak = missing
                        || wide_reply(Bw500IntermediateReply::NotDelivered)
                        || matches(Message::WideSetupNak(bandwidth), &link.called);
                    let full = self.send_index < self.delivery_len / self.wide_block_bytes();
                    let decrease = !nak && full && wide_reply(Bw500IntermediateReply::DecreaseOne);
                    let increase = !nak
                        && full
                        && self.wide_rate == 2
                        && wide_reply(Bw500IntermediateReply::IncreaseTwo);
                    let next_rate = if increase {
                        4
                    } else if missing {
                        2
                    } else {
                        3
                    };
                    if ((nak || decrease) && self.wide_rate == 4) || increase {
                        let acknowledged = (self.send_index + usize::from(decrease || increase))
                            * self.wide_block_bytes();
                        let remaining = self.delivery_len - acknowledged;
                        let fits = match next_rate {
                            2 => {
                                data::wide_lower_fits(remaining, data::WIDE_ROBUST_FULL_BYTES)
                                    || remaining
                                        >= data::WIDE_ROBUST_FULL_BYTES + data::WIDE_FULL_BYTES
                            }
                            3 => data::wide_lower_fits(remaining, data::WIDE_LOWER_FULL_BYTES),
                            _ => data::wide_delivery_prefix(remaining) == remaining,
                        };
                        if fits {
                            self.pending.drain(..acknowledged);
                            self.delivery_len = remaining;
                            self.send_index = 0;
                            self.wide_rate = next_rate;
                            self.retried_data = nak;
                            if decrease || increase {
                                self.report_buffer()?;
                            }
                            self.send_over(cable).await?;
                            return Ok(());
                        }
                    }
                    if nak {
                        if self.retried_data {
                            return Err(io::Error::new(
                                io::ErrorKind::InvalidData,
                                "peer rejected the wide DATA retry",
                            ));
                        }
                        self.retried_data = true;
                        cable.write(&self.wide_outstanding).await?;
                        self.transition(Phase::DataAck);
                        return Ok(());
                    }
                    if full {
                        if !(wide_reply(Bw500IntermediateReply::SameLevel)
                            || queried && matches(Message::Bw500IntermediateQueryAck, &link.called))
                        {
                            continue;
                        }
                        self.send_index += 1;
                        self.retried_data = false;
                        self.report_buffer()?;
                        self.send_over(cable).await?;
                        return Ok(());
                    }
                    if !ack() {
                        continue;
                    }
                    self.acknowledge_delivery(cable).await?;
                }
                Phase::DataAck | Phase::IntermediateQueryShort | Phase::IntermediateQueryLong => {
                    let querying = self.phase != Phase::DataAck;
                    if self.retry_on_confirm && matches(Message::Bw500Confirm, &link.called) {
                        self.retry_on_confirm = false;
                        self.send_over(cable).await?;
                        return Ok(());
                    }
                    let plan = self.plan.as_ref().expect("transmitting requires a plan");
                    let matches = |reply: Bw500IntermediateReply| {
                        reply
                            .find(&link.called, local_caller, samples, start)
                            .is_some()
                    };
                    let over_nak = querying
                        && Message::Bw500ResponderOverNak
                            .find(&link.called, samples, start)
                            .is_some();
                    if matches(Bw500IntermediateReply::NotDelivered)
                        || over_nak
                        || !local_caller
                            && Message::Bw500CallerDataNak
                                .find(&link.called, samples, start)
                                .is_some()
                        || querying
                            && local_caller
                            && [Message::QueryMissingData, Message::Bw500DataNakQuery]
                                .into_iter()
                                .any(|message| message.find(&link.called, samples, start).is_some())
                        || local_caller
                            && Message::Bw500SetupNak
                                .find(&link.called, samples, start)
                                .is_some()
                    {
                        if !self.retried_data {
                            self.retried_data = true;
                            if !over_nak
                                && self.send_index == 0
                                && let Some(retry) =
                                    data::TransmitPlan::level3_retry(self.delivery_len)
                            {
                                self.plan = Some(retry);
                            } else if local_caller
                                && !over_nak
                                && let Some((acknowledged, retry)) = plan
                                    .level3_retry_after_prefix(self.send_index, self.delivery_len)
                            {
                                self.pending.drain(..acknowledged);
                                self.delivery_len -= acknowledged;
                                self.send_index = 0;
                                self.plan = Some(retry);
                            }
                            // Once a prefix is acknowledged, retry only the
                            // rejected frame, preserving the acknowledged bytes.
                            self.send_over(cable).await?;
                            return Ok(());
                        }
                        return self
                            .fail_delivery(
                                cable,
                                "peer rejected DATA; no qualified retry layout remains",
                            )
                            .await;
                    }
                    if self.send_index == plan.full_frames() {
                        if !ack() {
                            continue;
                        }
                        self.retry_on_confirm = false;
                        self.acknowledge_delivery(cable).await?;
                    } else {
                        if local_caller
                            && let Some((acknowledged, continuation)) =
                                plan.level4_retry_continuation(self.send_index, self.delivery_len)
                            && matches(Bw500IntermediateReply::IncreaseOne)
                        {
                            self.pending.drain(..acknowledged);
                            self.delivery_len -= acknowledged;
                            self.send_index = 0;
                            self.plan = Some(continuation);
                            self.retry_on_confirm = false;
                            self.retried_data = false;
                            self.report_buffer()?;
                            self.send_over(cable).await?;
                            return Ok(());
                        }
                        let last_full = self.send_index + 1 == plan.full_frames();
                        let query_ack = querying
                            && Message::Bw500IntermediateQueryAck
                                .find(&link.called, samples, start)
                                .is_some();
                        if !(matches(Bw500IntermediateReply::SameLevel)
                            || query_ack
                            || last_full && matches(Bw500IntermediateReply::DecreaseOne))
                        {
                            continue;
                        }
                        self.retry_on_confirm = false;
                        self.send_index += 1;
                        self.retried_data = false;
                        self.report_buffer()?;
                        self.send_over(cable).await?;
                    }
                }
                Phase::FinalQueryShort | Phase::FinalQueryLong => {
                    if ack() {
                        self.acknowledge_delivery(cable).await?;
                    } else if !self.retried_data
                        && (matches(Message::QueryMissingData, &link.called)
                            || matches(Message::Bw500DataNakQuery, &link.called)
                            || matches(Message::Bw500ResponderOverNak, &link.called))
                    {
                        let retry = if self.send_index == 0 {
                            data::TransmitPlan::level3_retry(self.delivery_len)
                                .map(|plan| (0, plan))
                        } else {
                            self.plan.as_ref().and_then(|plan| {
                                plan.level3_retry_after_prefix(self.send_index, self.delivery_len)
                            })
                        };
                        if let Some((acknowledged, plan)) = retry {
                            self.retried_data = true;
                            self.pending.drain(..acknowledged);
                            self.delivery_len -= acknowledged;
                            self.send_index = 0;
                            self.plan = Some(plan);
                            self.send_over(cable).await?;
                        }
                    } else if self.pending.len() == self.delivery_len
                        && matches(Message::Bw500ResponderTurnRequest, &link.caller)
                    {
                        cable
                            .send(Message::Bw500Drained.synthesize(&link.called))
                            .await?;
                        self.acknowledge_delivery(cable).await?;
                        self.await_handed_back_data();
                    } else {
                        continue;
                    }
                }
                Phase::Received
                    if !local_caller
                        && self.last_received.is_some()
                        && (matches(Message::Bw500FinalQuery, &link.called)
                            || bandwidth == Hz500
                                && matches(Message::Bw500FinalQueryShort, &link.called)
                            || bandwidth != Hz500
                                && matches(Message::Bw500AlternateQuery, &link.called)) =>
                {
                    cable
                        .send(control::synthesize_connected_ack(bandwidth, &link.caller))
                        .await?;
                }
                Phase::Received | Phase::Collecting
                    if !self.returned_turn
                        && self.last_received.is_some()
                        && (matches(peer_release, &link.called)
                            || matches(
                                if local_caller {
                                    Message::Bw500ResponderDrained
                                } else {
                                    Message::Bw500Drained
                                },
                                &link.called,
                            )) =>
                {
                    if self.disconnect_pending && self.pending.is_empty() {
                        return self.disconnect(cable).await;
                    }
                    self.returned_turn = true;
                    // A delivery on the returned turn may repeat the same bytes.
                    self.last_received = None;
                    if self.pending.is_empty() {
                        let reply = if local_caller {
                            own_release.synthesize_on(&link.called, bandwidth)
                        } else {
                            control::poll_ack(bandwidth, &link.caller)
                        };
                        cable.send(reply).await?;
                    } else {
                        self.plan_delivery()?;
                        self.send_over(cable).await?;
                    }
                }
                Phase::CallerReady
                | Phase::Responder
                | Phase::Sent
                | Phase::TurnReleased
                | Phase::Received
                | Phase::Collecting => {
                    let request = if local_caller {
                        Message::Bw500ResponderTurnRequest
                    } else {
                        Message::Bw500CallerTurnRequest
                    };
                    let short_request = bandwidth == Hz500
                        && !local_caller
                        && matches(Message::Bw500CallerTurnRequestShort, &link.caller);
                    if !matches(request, &link.caller) && !short_request {
                        if matches!(self.phase, Phase::Received | Phase::TurnReleased)
                            && let Some(reply) =
                                self.receive_data(samples, start..range.end as usize)?
                        {
                            cable.write(&reply).await?;
                        }
                        continue;
                    }
                    // A peer may need another over to finish its stream write
                    // even after our host has queued a response to the prefix.
                    self.first_responder_poll = false;
                    let grant = control::turn_grant(bandwidth, &link.called, !local_caller);
                    cable.send(grant).await?;
                    self.receive_bytes.clear();
                    self.last_received = None;
                    self.rejected_over = false;
                    self.transition(Phase::Receiving);
                }
                Phase::Receiving => {
                    if bandwidth == Hz500
                        && !local_caller
                        && self.last_received.is_none()
                        && !self.pending.is_empty()
                        && matches(Message::Bw500CallerTurnIdle, &link.caller)
                    {
                        self.start_delivery(cable).await?;
                        return Ok(());
                    }
                    if bandwidth == Hz500
                        && !local_caller
                        && self.last_received.is_none()
                        && !self.pending.is_empty()
                        && (matches(peer_release, &link.called)
                            || matches(Message::Bw500Drained, &link.called))
                    {
                        self.plan_delivery()?;
                        self.send_over(cable).await?;
                        return Ok(());
                    }
                    if bandwidth != Hz500
                        && !local_caller
                        && (matches(Message::Bw500FinalQuery, &link.called)
                            || matches(Message::Bw500AlternateQuery, &link.called))
                        && (self.rejected_over || self.last_received.is_some())
                    {
                        let reply = if self.rejected_over {
                            Message::QueryMissingData
                        } else {
                            Message::Bw500IntermediateQueryAck
                        };
                        cable
                            .send(reply.synthesize_on(&link.called, bandwidth))
                            .await?;
                        self.transition(Phase::Receiving);
                        return Ok(());
                    }
                    if bandwidth == Hz500
                        && !local_caller
                        && self.last_received.is_some()
                        && (matches(Message::Bw500FinalQueryShort, &link.called)
                            || matches(Message::Bw500FinalQuery, &link.called))
                    {
                        cable
                            .send(Message::Bw500IntermediateQueryAck.synthesize(&link.called))
                            .await?;
                        self.transition(Phase::Receiving);
                        return Ok(());
                    }
                    if bandwidth == Hz500
                        && local_caller
                        && self.last_received.is_none()
                        && !self.pending.is_empty()
                        && matches(Message::Bw500ResponderTurnIdle, &link.caller)
                    {
                        self.start_delivery(cable).await?;
                        return Ok(());
                    }
                    let request = if local_caller {
                        Message::Bw500ResponderTurnRequest
                    } else {
                        Message::Bw500CallerTurnRequest
                    };
                    let short_request = bandwidth == Hz500
                        && !local_caller
                        && matches(Message::Bw500CallerTurnRequestShort, &link.caller);
                    if self.last_received.is_none()
                        && (matches(request, &link.caller) || short_request)
                    {
                        cable
                            .send(control::turn_grant(bandwidth, &link.called, !local_caller))
                            .await?;
                        return Ok(());
                    }
                    let Some(reply) = self.receive_data(samples, start..range.end as usize)? else {
                        continue;
                    };
                    cable.write(&reply).await?;
                    if self.disconnect_pending && self.awaiting_bw500_release() {
                        // A continuation replaced the close timer with a receive
                        // deadline. Give the peer time to release after this new
                        // closing ACK, even when the cable still has PCM to play.
                        let playback = cable.transmission_remaining(reply.len());
                        self.deadline = Some(Instant::now() + playback + FINAL_QUERY_DELAY);
                    }
                }
                _ => continue,
            }
            return Ok(());
        }
        Ok(())
    }
    async fn send_over(&mut self, cable: &mut Audio) -> io::Result<()> {
        self.owner.queued(self.unacknowledged_bytes())?;
        if self
            .rates
            .as_ref()
            .is_some_and(|rates| !(1..=rates.max).contains(&rates.next_transmit))
        {
            return self
                .fail_delivery(cable, "peer requested an unavailable transmit rate")
                .await;
        }
        self.first_responder_poll = false;
        let link = self
            .session
            .as_ref()
            .expect("transmitting requires a session");
        if let Some(rates) = &mut self.rates {
            let tx = rates
                .transfer
                .as_mut()
                .expect("turn grant requires a delivery");
            let codec = &self.mode.rates().unwrap().codecs;
            let first = tx.offset == 0 && tx.outstanding.is_none() && tx.retries == 0;
            let level = tx.level;
            let over = tx
                .prepare(self.mode.width(), rates.max, &link.caller, &self.pending)
                .ok_or_else(|| io::Error::other("cannot frame negotiated DATA"))?;
            let wires: Vec<_> = over.wires.iter().map(Vec::as_slice).collect();
            let draws = codec
                .lead_draws(level)
                .ok_or_else(|| io::Error::other("unknown DATA training length"))?;
            if first {
                rates.lead.begin_delivery();
            }
            let state = rates.lead.take_draws(draws * wires.len());
            let samples = codec
                .synthesize_burst(level, &wires, state)
                .ok_or_else(|| io::Error::other("cannot render negotiated DATA"))?;
            let closing = over.closing;
            if closing {
                rates.next_receive = level;
            }
            self.delivery_len = tx.length;
            let playback = cable.transmission_remaining(samples.len());
            cable.write(&samples).await?;
            let role = if link.caller == self.local {
                "caller"
            } else {
                "responder"
            };
            eprintln!(
                "BW{} virtual {role} sent DATA level {level}",
                self.mode.width()
            );
            self.transition(Phase::DataAck);
            if !closing {
                self.intermediate_transmissions += 1;
            }
            self.deadline = Some(Instant::now() + playback + FINAL_ACK_WAIT);
            return Ok(());
        }
        if let Mode::Wide { waveform, .. } = self.mode {
            let lead = self
                .wide_lead
                .as_mut()
                .expect("wide link has a lead stream");
            let payload = &self.pending[..self.delivery_len];
            self.wide_outstanding = match self.wide_rate {
                2 => data::wide_lower_delivery_frame(self.send_index, payload, &link.caller)
                    .and_then(|frame| self.wide_level2.as_ref()?.synthesize(&frame, lead)),
                3 => data::wide_lower_delivery_frame(self.send_index, payload, &link.caller)
                    .and_then(|frame| self.wide_level3.as_ref()?.synthesize(&frame, lead)),
                _ => data::wide_delivery_frame(self.send_index, payload, &link.caller)
                    .and_then(|frame| waveform.synthesize(&frame, lead)),
            }
            .ok_or_else(|| io::Error::other("could not render wide DATA"))?;
            cable.write(&self.wide_outstanding).await?;
            self.transition(Phase::DataAck);
            return Ok(());
        }
        let Mode::Bw500 { waveform, .. } = self.mode else {
            unreachable!()
        };
        let over = self.plan.as_ref().and_then(|plan| {
            plan.encode(
                self.send_index,
                &self.pending[..self.delivery_len],
                &link.caller,
            )
        });
        let (level, wire) =
            over.ok_or_else(|| io::Error::other("could not encode planned BW500 DATA"))?;
        let samples = if level == 4 {
            wire.try_into()
                .ok()
                .and_then(|frame| waveform.synthesize(&frame))
        } else {
            bw500::synthesize(
                bw500::Level::Three,
                &[bw500::Frame {
                    payload: wire[..34].to_vec(),
                    control: wire[34],
                }],
            )
        };
        let samples = samples.ok_or_else(|| io::Error::other("could not render DATA waveform"))?;
        let playback = cable.transmission_remaining(samples.len());
        let local_caller = link.caller == self.local;
        cable.write(&samples).await?;
        self.transition(Phase::DataAck);
        if local_caller {
            if !self.queries_closing_over() {
                self.intermediate_transmissions += 1;
            }
            self.deadline = Some(Instant::now() + playback + FINAL_ACK_WAIT);
        }
        Ok(())
    }

    fn receive_data(
        &mut self,
        samples: &[f32],
        candidate: std::ops::Range<usize>,
    ) -> io::Result<Option<Vec<f32>>> {
        let link = self.session.as_ref().expect("receiving requires a session");
        if candidate.len() < 100_000 {
            return Ok(None);
        }
        let bandwidth = self.mode.bandwidth();
        if self.rates.is_some() {
            return self.receive_rates(samples);
        }
        let decoded = match self.mode {
            Mode::Wide { waveform, .. } => {
                if let Some(frame) = waveform.decode(samples, candidate.clone()) {
                    (
                        4,
                        bw500::Frame {
                            payload: frame[..data::WIDE_FULL_BYTES].to_vec(),
                            control: frame[data::WIDE_FULL_BYTES],
                        },
                    )
                } else if let Some(frame) = self
                    .wide_level3
                    .as_ref()
                    .and_then(|codec| codec.decode(samples, candidate.clone()))
                {
                    (
                        3,
                        bw500::Frame {
                            payload: frame[..data::WIDE_LOWER_FULL_BYTES].to_vec(),
                            control: frame[data::WIDE_LOWER_FULL_BYTES],
                        },
                    )
                } else if let Some(frame) = self
                    .wide_level2
                    .as_ref()
                    .and_then(|codec| codec.decode(samples, candidate))
                {
                    (
                        2,
                        bw500::Frame {
                            payload: frame[..data::WIDE_ROBUST_FULL_BYTES].to_vec(),
                            control: frame[data::WIDE_ROBUST_FULL_BYTES],
                        },
                    )
                } else {
                    if self.phase == Phase::Receiving
                        && !self.rejected_over
                        && link.called == self.local
                    {
                        let reply = Message::WideSetupNak(bandwidth).synthesize(&link.called);
                        self.rejected_over = true;
                        self.transition(Phase::Receiving);
                        return Ok(reply);
                    }
                    return Ok(None);
                }
            }
            Mode::Bw500 { waveform, .. } => {
                if let Some(frame) = waveform.decode(samples, candidate.clone()) {
                    (
                        4,
                        bw500::Frame {
                            payload: frame.frame[..43].to_vec(),
                            control: frame.frame[43],
                        },
                    )
                } else {
                    let mut decoded = bw500::decode_burst(samples, candidate);
                    if decoded.len() > 1 {
                        return Err(io::Error::new(
                            io::ErrorKind::InvalidData,
                            "multiple DATA frames in one over are unsupported",
                        ));
                    }
                    let Some(frame) = decoded.pop() else {
                        if self.phase == Phase::Receiving && !self.rejected_over {
                            let reply = Bw500IntermediateReply::NotDelivered
                                .synthesize(&link.called, link.called == self.local);
                            self.rejected_over = true;
                            self.transition(Phase::Receiving);
                            return Ok(reply);
                        }
                        return Ok(None);
                    };
                    (frame.level.number(), frame.frame)
                }
            }
        };
        let responder_sends = link.called == self.local;
        let closing_ack = || {
            if responder_sends {
                control::synthesize_connected_ack(bandwidth, &link.caller)
            } else {
                control::caller_data_ack(bandwidth, &link.caller)
            }
        };
        if self.phase == Phase::Received {
            if self.last_received.as_ref() == Some(&decoded) {
                return Ok(closing_ack());
            }
            if !self.returned_turn {
                return Ok(None);
            }
        }
        let frame = if bandwidth == Hz500 {
            data::decode_received(decoded.0, &decoded.1, &link.caller)
        } else {
            data::decode_wide_received(&decoded.1.payload, decoded.1.control, &link.caller)
        };
        let Some(frame) = frame else {
            return Ok(None);
        };
        if self.last_received.as_ref() == Some(&decoded) {
            return Err(io::Error::new(
                io::ErrorKind::InvalidData,
                "ambiguous intermediate DATA replay",
            ));
        }
        if bandwidth == Hz500
            && self.phase == Phase::Receiving
            && decoded.0 == 3
            && let Some((4, previous)) = &self.last_received
            && matches!(
                (responder_sends, previous.control, frame.field),
                (true, 0x8d | 0x91, 0x95) | (_, 0x81, 0x81)
            )
            && previous.payload.starts_with(&frame.payload)
        {
            // Stock can miss the same-rate ACK and replace this frame with
            // the start of a level-3 continuation. Only the closing frame
            // commits the buffered bytes to the host.
            self.receive_bytes
                .truncate(self.receive_bytes.len() - previous.payload.len());
        }
        if frame.payload.len() > MAX_RECEIVE - self.receive_bytes.len() {
            return Err(io::Error::new(
                io::ErrorKind::InvalidData,
                "virtual modem delivery exceeds receive limit",
            ));
        }
        if self.phase == Phase::ConfirmAck {
            if frame.next_receive_level.is_none()
                && (decoded.0 != 4 || !matches!(frame.field, 0x41 | 0x81 | 0x8d | 0x91 | 0x95))
            {
                return Ok(None);
            }
            self.connected()?;
        }
        self.receive_bytes.extend(frame.payload);
        self.rejected_over = false;
        let decoded_level = decoded.0;
        self.last_received = Some(decoded);
        if frame.next_receive_level.is_none() {
            let reply = if bandwidth != Hz500 && decoded_level == 2 && frame.field == 0x95 {
                Bw500IntermediateReply::IncreaseTwo
            } else if bandwidth == Hz500
                && !responder_sends
                && decoded_level == 4
                && frame.field == 0x81
            {
                Bw500IntermediateReply::DecreaseOne
            } else {
                Bw500IntermediateReply::SameLevel
            }
            .synthesize_on(&link.called, responder_sends, bandwidth);
            self.transition(Phase::Receiving);
            return Ok(reply);
        }

        if !self.receive_bytes.is_empty() {
            self.received
                .try_send(std::mem::take(&mut self.receive_bytes))
                .map_err(io::Error::other)?;
        }
        self.closed_at_level3 = false;
        self.phase = Phase::Received;
        self.returned_turn = false;
        self.deadline = (!self.pending.is_empty()).then(|| Instant::now() + HOST_BATCH_WINDOW);
        Ok(closing_ack())
    }
}

/// TCP records are a big-endian sample count followed by little-endian float
/// samples. Partial records survive a cancelled read in the input buffer.
struct Cable {
    stream: TcpStream,
    input: Vec<u8>,
    write_pending: bool,
}

impl Cable {
    fn new(stream: TcpStream) -> Self {
        Self {
            stream,
            input: Vec::new(),
            write_pending: false,
        }
    }

    async fn read(&mut self) -> io::Result<Vec<f32>> {
        loop {
            if self.input.len() >= 4 {
                let count = u32::from_be_bytes(self.input[..4].try_into().unwrap()) as usize;
                if !(1..=MAX_AUDIO).contains(&count) {
                    return Err(io::Error::new(
                        io::ErrorKind::InvalidData,
                        "invalid audio sample count",
                    ));
                }
                let end = 4 + count * 4;
                if self.input.len() >= end {
                    let samples: Vec<_> = self.input[4..end]
                        .as_chunks::<4>()
                        .0
                        .iter()
                        .copied()
                        .map(f32::from_le_bytes)
                        .collect();
                    self.input.drain(..end);
                    if samples.iter().any(|sample| !(-1.0..=1.0).contains(sample)) {
                        return Err(io::Error::new(
                            io::ErrorKind::InvalidData,
                            "invalid PCM sample",
                        ));
                    }
                    return Ok(samples);
                }
            }
            let mut chunk = [0; 8192];
            let count = self.stream.read(&mut chunk).await?;
            if count == 0 {
                return Err(io::Error::new(
                    io::ErrorKind::UnexpectedEof,
                    "virtual cable closed",
                ));
            }
            self.input.extend_from_slice(&chunk[..count]);
        }
    }

    async fn write(&mut self, samples: &[f32]) -> io::Result<()> {
        let mut frame = Vec::with_capacity(4 + samples.len() * 4);
        frame.extend_from_slice(&(samples.len() as u32).to_be_bytes());
        for sample in samples {
            frame.extend_from_slice(&sample.to_le_bytes());
        }
        self.write_pending = true;
        timeout(IO_TIMEOUT, self.stream.write_all(&frame)).await??;
        self.write_pending = false;
        Ok(())
    }
}

enum AudioRoute {
    Virtual(Cable),
    #[cfg(feature = "audio-device")]
    Native(Box<super::station::NativeAudio>),
}

struct Audio {
    route: AudioRoute,
    owner: Option<SessionOwner>,
    active: Option<PlaybackToken>,
}

impl Audio {
    fn virtual_cable(cable: Cable) -> Self {
        Self {
            route: AudioRoute::Virtual(cable),
            owner: None,
            active: None,
        }
    }

    #[cfg(feature = "audio-device")]
    fn native(device: Box<super::station::NativeAudio>) -> Self {
        Self {
            route: AudioRoute::Native(device),
            owner: None,
            active: None,
        }
    }

    fn cancel_playback(&mut self) -> io::Result<()> {
        if let (Some(token), Some(owner)) = (self.active.take(), &self.owner) {
            owner
                .ledger
                .lock()
                .map_err(|_| io::Error::other("session ledger poisoned"))?
                .cancel(token)?;
        }
        Ok(())
    }

    async fn read(&mut self) -> io::Result<Vec<f32>> {
        match &mut self.route {
            AudioRoute::Virtual(cable) => cable.read().await,
            #[cfg(feature = "audio-device")]
            AudioRoute::Native(device) => device.read().await,
        }
    }

    async fn write(&mut self, samples: &[f32]) -> io::Result<()> {
        let owner = self
            .owner
            .as_ref()
            .ok_or_else(|| io::Error::other("audio has no session owner"))?;
        let token = owner
            .ledger
            .lock()
            .map_err(|_| io::Error::other("session ledger poisoned"))?
            .begin_playback(owner.identity)?;
        self.active = Some(token);
        let result = match &mut self.route {
            AudioRoute::Virtual(cable) => cable.write(samples).await,
            #[cfg(feature = "audio-device")]
            AudioRoute::Native(device) => device.write(samples, token).await,
        };
        if result.is_ok() {
            let mut ledger = owner
                .ledger
                .lock()
                .map_err(|_| io::Error::other("session ledger poisoned"))?;
            if !ledger.presented(token)? || !ledger.released(token)? {
                return Err(io::Error::other("stale playback completion"));
            }
            self.active = None;
        }
        result
    }

    fn transmission_remaining(&self, samples: usize) -> Duration {
        match &self.route {
            AudioRoute::Virtual(_) => Duration::from_secs_f64(samples as f64 / 48_000.0),
            #[cfg(feature = "audio-device")]
            AudioRoute::Native(_) => Duration::ZERO,
        }
    }

    async fn send(&mut self, samples: Option<Vec<f32>>) -> io::Result<()> {
        self.write(&samples.ok_or_else(|| io::Error::other("could not render waveform"))?)
            .await
    }

    fn discard_after_abort(&mut self) -> io::Result<()> {
        self.cancel_playback()?;
        match &mut self.route {
            // A stopped write may have emitted only part of the PCM record.
            AudioRoute::Virtual(cable) if cable.write_pending => Err(io::Error::new(
                io::ErrorKind::ConnectionAborted,
                "waveform record was interrupted. Reconnect the cable and host",
            )),
            AudioRoute::Virtual(_) => Ok(()),
            #[cfg(feature = "audio-device")]
            AudioRoute::Native(device) => device.discard_after_abort(),
        }
    }
}

async fn run(
    mut engine: Engine<'_>,
    cable: &mut Audio,
    mut host: mpsc::Receiver<Request>,
    mut aborts: mpsc::Receiver<oneshot::Sender<Reply>>,
) -> io::Result<()> {
    loop {
        tokio::select! {
            biased;
            abort = aborts.recv() => {
                let Some(reply) = abort else { return Ok(()); };
                cable.discard_after_abort()?;
                engine.reset()?;
                engine.notify(SessionEvent::Disconnected)?;
                let _ = reply.send(Reply::Ok);
            }
            running = step(&mut engine, cable, &mut host) => {
                if !running? { return Ok(()); }
            }
        }
    }
}

async fn step(
    engine: &mut Engine<'_>,
    cable: &mut Audio,
    host: &mut mpsc::Receiver<Request>,
) -> io::Result<bool> {
    let expiry = async {
        match engine.deadline {
            Some(deadline) => tokio::time::sleep_until(deadline).await,
            None => std::future::pending().await,
        }
    };
    tokio::select! {
        request = host.recv() => match request {
            Some(Request::Command(command, reply)) => match engine.accept_command(command, cable, reply)? {
                Some(HostAction::Establish(action)) => engine.establish(Some(action), cable).await?,
                Some(HostAction::Disconnect) => engine.disconnect(cable).await?,
                None => {}
            },
            Some(Request::Data(bytes, reply)) => { let _ = reply.send(engine.host_data(&bytes)); }
            None => return Ok(false),
        },
        audio = cable.read() => engine.audio(&audio?, cable).await?,
        _ = expiry => engine.expire(cable).await?,
    }
    engine.owner.queued(engine.unacknowledged_bytes())?;
    Ok(true)
}

pub async fn serve(args: &[String], wide: bool) -> Result<(), Box<dyn std::error::Error>> {
    let (call, profile, ports) = match args {
        [call, profile, ports @ ..] => (call, profile, ports),
        _ => return Err("expected callsign and BW500 profile path or wide bandwidth".into()),
    };
    let (layout, ports) = HostLayout::parse(ports, wide)?;
    let (bench, ports) = match ports {
        [flag, path, rest @ ..] if !wide && flag == "--rx-through-7" => (Some((7, path)), rest),
        [flag, max, path, rest @ ..] if flag == "--through-level" => {
            (Some((max.parse::<u8>()?, path)), rest)
        }
        _ => (None, ports),
    };
    let make_rates = |bandwidth, grid: Option<&str>| -> Result<_, Box<dyn std::error::Error>> {
        let Some((max, path)) = bench else {
            return Ok(None);
        };
        let tone = super::setup::read_text(Path::new(path), 128 * 1024)?;
        let codecs = match grid {
            Some(grid) => multirate::Codecs::from_narrow_json(grid, &tone)?,
            None => multirate::Codecs::wide(bandwidth, &tone)?,
        };
        if !(4..=codecs.max_level()).contains(&max) {
            return Err("requested virtual DATA ceiling is outside the implemented range".into());
        }
        Ok(Some(Box::new(RateMode { codecs, max })))
    };
    let (control, data, audio) = match ports {
        [] => (8300, 8301, 8302),
        [control, data, audio] => (control.parse()?, data.parse()?, audio.parse()?),
        _ => return Err("expected all three optional ports".into()),
    };
    let mode = if wide {
        let bandwidth = match profile.as_str() {
            "2300" => Bandwidth::Hz2300,
            "2750" => Bandwidth::Hz2750,
            _ => return Err("wide bandwidth must be 2300 or 2750".into()),
        };
        Mode::Wide {
            bandwidth,
            waveform: Box::new(wide_level4::Waveform::new(bandwidth).unwrap()),
            rates: make_rates(bandwidth, None)?,
        }
    } else {
        let profile = std::fs::read_to_string(profile)?;
        let waveform = Box::new(Waveform::from_json(&profile)?);
        Mode::Bw500 {
            rates: make_rates(Hz500, Some(&profile))?,
            profile,
            waveform,
        }
    };
    let (_stop, stopped) = tokio::sync::watch::channel(false);
    serve_mode(
        call,
        mode,
        (control, data, audio),
        layout,
        false,
        stopped,
        || Ok(()),
    )
    .await
}

pub(super) async fn serve_managed(
    call: &str,
    profile: &Path,
    options: &[String],
) -> io::Result<()> {
    let host_profile = match options {
        [] => HostProfile::default(),
        [flag, name] if flag == "--host-profile" => name.parse()?,
        _ => {
            return Err(io::Error::new(
                io::ErrorKind::InvalidInput,
                "expected a single managed host profile",
            ));
        }
    };
    let capability = Capability::read_from(io::stdin().lock())?;
    let local = normalize_callsign(call)?;
    let profile = super::setup::read_text(profile, 128 * 1024).map_err(io::Error::other)?;
    let waveform = Box::new(Waveform::from_json(&profile).map_err(io::Error::other)?);
    let mode = Mode::Bw500 {
        profile,
        waveform,
        rates: None,
    };
    let loopback = SocketAddr::from(([127, 0, 0, 1], 0));
    let (host, audio) = tokio::try_join!(
        HostReservation::bind_profile(&capability, host_profile),
        TcpListener::bind(loopback)
    )?;
    let (control_port, data_port) = host.ports()?;
    {
        let mut ready = io::stdout().lock();
        writeln!(
            ready,
            "{}",
            serde_json::json!({
                "control_port": control_port,
                "data_port": data_port,
                "audio_port": audio.local_addr()?.port(),
            })
        )?;
        ready.flush()?;
    }

    let deadline = Instant::now() + IO_TIMEOUT;
    let (pair, cable) = tokio::try_join!(
        host.accept(deadline),
        capability.accept_socket(audio, deadline)
    )?;

    let (_stop, mut stopped) = tokio::sync::watch::channel(false);
    serve_audio(
        HostAttachment::Managed(pair),
        &local,
        &mode,
        Audio::virtual_cable(Cable::new(cable)),
        false,
        &mut stopped,
    )
    .await
}

#[cfg(all(windows, feature = "audio-device"))]
pub(super) async fn serve_winlink_test(
    call: &str,
    profile: &std::path::Path,
    ports: (u16, u16, u16),
    stop: tokio::sync::watch::Receiver<bool>,
    on_bound: impl FnOnce() -> io::Result<()>,
) -> Result<(), Box<dyn std::error::Error>> {
    let profile = super::setup::read_text(profile, 128 * 1024).map_err(io::Error::other)?;
    let waveform = Box::new(Waveform::from_json(&profile)?);
    serve_mode(
        call,
        Mode::Bw500 {
            profile,
            waveform,
            rates: None,
        },
        ports,
        HostLayout::Single(HostProfile::default()),
        true,
        stop,
        on_bound,
    )
    .await
}

/// The compatibility profile is opt-in on the isolated BW500 bench. Each
/// endpoint fixes its interpretation of commands before accepting a client.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum HostLayout {
    Single(HostProfile),
    WithVarac(u16, u16),
}

impl HostLayout {
    fn parse(args: &[String], wide: bool) -> io::Result<(Self, &[String])> {
        let (layout, remaining) = match args {
            [flag, name, rest @ ..] if flag == "--host-profile" => {
                (Self::Single(name.parse()?), rest)
            }
            [flag, control, data, rest @ ..] if flag == "--varac-ports" => {
                let port = |s: &str| {
                    s.parse::<u16>().ok().filter(|&p| p != 0).ok_or_else(|| {
                        io::Error::new(io::ErrorKind::InvalidInput, "expected nonzero VarAC ports")
                    })
                };
                let (control, data) = (port(control)?, port(data)?);
                if control == data {
                    return Err(io::Error::new(
                        io::ErrorKind::InvalidInput,
                        "VarAC ports must be distinct",
                    ));
                }
                (Self::WithVarac(control, data), rest)
            }
            _ => (Self::Single(HostProfile::default()), args),
        };
        if remaining
            .iter()
            .any(|arg| matches!(arg.as_str(), "--host-profile" | "--varac-ports"))
        {
            return Err(io::Error::new(
                io::ErrorKind::InvalidInput,
                "choose one complete host profile option before rate options",
            ));
        }
        if wide && !matches!(layout, Self::Single(HostProfile::LinkwiseV1)) {
            return Err(io::Error::new(
                io::ErrorKind::InvalidInput,
                "the VarAC profile requires virtual BW500",
            ));
        }
        Ok((layout, remaining))
    }
}

async fn serve_mode(
    call: &str,
    mode: Mode,
    (control, data, audio): (u16, u16, u16),
    layout: HostLayout,
    _service: bool,
    mut stop: tokio::sync::watch::Receiver<bool>,
    on_bound: impl FnOnce() -> io::Result<()>,
) -> Result<(), Box<dyn std::error::Error>> {
    let local = normalize_callsign(call)?;
    let address = |port| SocketAddr::from(([127, 0, 0, 1], port));
    let (primary, mut alternate) = match layout {
        HostLayout::Single(profile) => (profile, None),
        HostLayout::WithVarac(command, data) => (
            HostProfile::LinkwiseV1,
            Some(
                Listener::bind_profile(
                    address(command),
                    address(data),
                    IO_TIMEOUT,
                    HostProfile::VaracV1,
                )
                .await?,
            ),
        ),
    };
    let mut listener =
        Listener::bind_profile(address(control), address(data), IO_TIMEOUT, primary).await?;
    let audio = TcpListener::bind(address(audio)).await?;
    let (control, data) = listener.addresses()?;
    on_bound()?;
    println!(
        "VIRTUAL BW{} {local}. Command {control}, DATA {data}, audio {}.",
        mode.width(),
        audio.local_addr()?
    );
    loop {
        let (stream, _) = tokio::select! {
            biased;
            _ = stop.wait_for(|stopping| *stopping) => return Ok(()),
            result = audio.accept() => result?,
        };
        #[cfg(all(windows, feature = "audio-device"))]
        if _service {
            super::windows_service::log_event("Waveform peer attached", false);
        }
        let attachment = match alternate.as_mut() {
            Some(second) => HostAttachment::Alternate(&mut listener, second),
            None => HostAttachment::Legacy(&mut listener),
        };
        let result = serve_audio(
            attachment,
            &local,
            &mode,
            Audio::virtual_cable(Cable::new(stream)),
            _service,
            &mut stop,
        )
        .await;
        #[cfg(all(windows, feature = "audio-device"))]
        if _service {
            super::windows_service::log_event(
                "TNC or waveform connection ended. Waiting for a waveform peer.",
                false,
            );
        }
        if let Err(error) = result {
            eprintln!("Virtual BW{} connection ended: {error}", mode.width());
        }
    }
}

fn normalize_callsign(call: &str) -> io::Result<String> {
    let identity = LinkSetup {
        caller: call.to_owned(),
        high_speed: false,
        requested_level: 4,
    };
    let wire = identity
        .encode(Profile::Bw500)
        .ok_or_else(|| io::Error::other("invalid callsign"))?;
    Ok(LinkSetup::decode(Profile::Bw500, &wire)
        .ok_or_else(|| io::Error::other("invalid callsign"))?
        .caller)
}

async fn serve_audio(
    attachment: HostAttachment<'_>,
    local: &str,
    mode: &Mode,
    audio: Audio,
    service: bool,
    stop: &mut tokio::sync::watch::Receiver<bool>,
) -> io::Result<()> {
    let identity = Identity {
        owner: uuid::Uuid::new_v4(),
        epoch: uuid::Uuid::new_v4(),
    };
    let mut ledger = SessionLedger::memory();
    ledger.begin(
        identity,
        if mode.rates().is_some() {
            MAX_RATE_PAYLOAD
        } else {
            MAX_PAYLOAD
        },
    )?;
    serve_owned_audio(
        attachment,
        local,
        mode,
        audio,
        service,
        stop,
        SessionOwner {
            identity,
            ledger: Arc::new(Mutex::new(ledger)),
        },
    )
    .await
}

async fn serve_owned_audio(
    attachment: HostAttachment<'_>,
    local: &str,
    mode: &Mode,
    mut audio: Audio,
    _service: bool,
    stop: &mut tokio::sync::watch::Receiver<bool>,
    owner: SessionOwner,
) -> io::Result<()> {
    let admission = match attachment {
        HostAttachment::Legacy(_) | HostAttachment::Alternate(..) => Admission::Legacy,
        HostAttachment::Managed(_) => Admission::Available,
    };
    audio.owner = Some(owner.clone());
    let (send, host) = mpsc::channel(8);
    let (abort, aborts) = mpsc::channel(1);
    let (notices, control_rx) = mpsc::channel(8);
    let (received, data_rx) = mpsc::channel(1);
    let port = Port {
        payload_limit: if mode.rates().is_some() {
            MAX_RATE_PAYLOAD
        } else {
            MAX_PAYLOAD
        },
        requests: send,
        aborts: abort,
        #[cfg(all(windows, feature = "audio-device"))]
        report_attachment: std::sync::atomic::AtomicBool::new(_service),
    };
    let log_sessions = match &audio.route {
        AudioRoute::Virtual(_) => _service,
        #[cfg(feature = "audio-device")]
        AudioRoute::Native(_) => true,
    };
    let engine = Engine::new(
        owner.clone(),
        local,
        mode,
        admission,
        log_sessions,
        notices,
        received,
    )?;
    let result = tokio::select! {
        biased;
        // Drop the engine and its in-flight playback before returning. A
        // forced stop must not queue a protocol disconnect on the audio route.
        _ = stop.wait_for(|stopping| *stopping) => Ok(()),
        result = async {
            match attachment {
                HostAttachment::Legacy(listener) => listener.serve_one(&port, control_rx, data_rx).await,
                HostAttachment::Alternate(a,b) => a.serve_either(b,&port,control_rx,data_rx).await,
                HostAttachment::Managed(pair) => pair.serve(&port, control_rx, data_rx).await,
            }
        } => result,
        result = run(engine, &mut audio, host, aborts) => result,
    };
    audio.cancel_playback()?;
    owner
        .ledger
        .lock()
        .map_err(|_| io::Error::other("session ledger poisoned"))?
        .finish(owner.identity)?;
    #[cfg(feature = "audio-device")]
    if let AudioRoute::Native(device) = &audio.route {
        device.check_presentation()?;
    }
    result
}

#[cfg(feature = "audio-device")]
pub(super) async fn serve_native(
    station: &super::setup::Station,
    path: &std::path::Path,
    bandwidth: u16,
    mut stop: tokio::sync::watch::Receiver<bool>,
    on_bound: impl FnOnce() -> Result<(), String>,
) -> Result<(), String> {
    let _lease = super::station_lease::StationLease::acquire(station).map_err(|e| e.to_string())?;
    let mode = native_mode(station, path, bandwidth)?;
    let local = normalize_callsign(&station.callsign).map_err(|error| error.to_string())?;
    let address = |port| SocketAddr::from(([127, 0, 0, 1], port));
    let mut listener = Listener::bind_profile(
        address(station.command_port),
        address(station.data_port),
        IO_TIMEOUT,
        station.host_profile,
    )
    .await
    .map_err(|error| format!("Bind modem host ports: {error}"))?;
    on_bound()?;
    let mut delay = Duration::from_secs(1);
    loop {
        let audio = tokio::select! {
            biased;
            _ = stop.wait_for(|stopping| *stopping) => return Ok(()),
            result = super::station::NativeAudio::open(&station.input, &station.output, bandwidth == 500) => result,
        };
        match audio {
            Ok(audio) => {
                delay = Duration::from_secs(1);
                super::station::notify_manager(&format!(
                    "READY=1\nSTATUS=BW{bandwidth} audio ready (external PTT)"
                ));
                match serve_audio(
                    HostAttachment::Legacy(&mut listener),
                    &local,
                    &mode,
                    Audio::native(Box::new(audio)),
                    cfg!(windows),
                    &mut stop,
                )
                .await
                {
                    Ok(()) => continue,
                    Err(error) => {
                        if error.get_ref().is_some_and(|cause| {
                            cause.is::<super::station::PresentationUnconfirmed>()
                        }) {
                            super::station::notify_manager(&format!("STATUS=Faulted: {error}"));
                            super::station::log(true, &error.to_string());
                            drop(listener);
                            let _ = stop.wait_for(|stopping| *stopping).await;
                            return Ok(());
                        }
                        super::station::log(true, &format!("BW{bandwidth} session ended: {error}"))
                    }
                }
            }
            Err(error) => {
                super::station::log(true, &format!("BW{bandwidth} audio unavailable: {error}"));
                super::station::notify_manager(&format!("STATUS=Degraded: {error}"));
            }
        }
        tokio::select! {
            _ = stop.wait_for(|stopping| *stopping) => return Ok(()),
            _ = tokio::time::sleep(delay) => {}
        }
        delay = (delay * 2).min(Duration::from_secs(30));
    }
}

#[cfg(feature = "audio-device")]
fn native_mode(
    station: &super::setup::Station,
    path: &Path,
    bandwidth: u16,
) -> Result<Mode, String> {
    Ok(match bandwidth {
        500 => {
            let path = station.profile_path(path).ok_or("Missing BW500 profile")?;
            let profile = super::setup::read_text(&path, 128 * 1024)?;
            let waveform =
                Box::new(Waveform::from_json(&profile).map_err(|error| error.to_string())?);
            Mode::Bw500 {
                profile,
                waveform,
                rates: None,
            }
        }
        2300 | 2750 => {
            let bandwidth = if bandwidth == 2300 {
                Bandwidth::Hz2300
            } else {
                Bandwidth::Hz2750
            };
            let waveform =
                Box::new(wide_level4::Waveform::new(bandwidth).ok_or("Invalid bandwidth")?);
            Mode::Wide {
                bandwidth,
                waveform,
                rates: None,
            }
        }
        _ => return Err("Invalid station bandwidth".into()),
    })
}

#[cfg(feature = "audio-device")]
pub(super) async fn serve_native_managed(
    station: &super::setup::Station,
    path: &Path,
    bandwidth: u16,
    pair: ReservedPair,
    identity: Identity,
    ledger: Arc<Mutex<SessionLedger>>,
    mut stop: tokio::sync::watch::Receiver<bool>,
) -> Result<(), String> {
    let mode = native_mode(station, path, bandwidth)?;
    let local = normalize_callsign(&station.callsign).map_err(|e| e.to_string())?;
    let result = async {
        let audio = tokio::select! {
            biased;
            _ = stop.wait_for(|stopping| *stopping) => return Ok(()),
            opened = super::station::NativeAudio::open(&station.input, &station.output, bandwidth == 500) => opened,
        }.map_err(|e| e.to_string())?;
        serve_owned_audio(HostAttachment::Managed(pair), &local, &mode,
            Audio::native(Box::new(audio)), false, &mut stop,
            SessionOwner { identity, ledger: ledger.clone() }).await.map_err(|e| e.to_string())
    }.await;
    ledger
        .lock()
        .map_err(|_| "session ledger poisoned")?
        .finish(identity)
        .map_err(|e| e.to_string())?;
    result
}

/// Bridge the virtual socket to explicitly selected, isolated audio devices.
#[cfg(feature = "audio-device")]
pub async fn bridge(args: &[String]) -> Result<(), Box<dyn std::error::Error>> {
    use linkwise::audio::{
        device::Capture,
        playback::{Playback, Progress},
    };
    use std::collections::VecDeque;

    let [port, input, output] = args else {
        return Err("usage: --virtual-audio-device AUDIO_PORT INPUT_DEVICE OUTPUT_DEVICE".into());
    };
    let port: u16 = port.parse()?;
    let stream = TcpStream::connect(SocketAddr::from(([127, 0, 0, 1], port))).await?;
    let mut cable = Cable::new(stream);
    let capture = Capture::start(Some(input), 0)?;
    let mut playback: Option<Playback> = None;
    let mut playback_until = None;
    let mut detector = BurstDetector::new(48_000);
    let mut history = VecDeque::<f32>::new();
    let mut position = 0_u64;
    let mut completed = VecDeque::new();
    let mut clock = tokio::time::interval(Duration::from_millis(5));
    clock.set_missed_tick_behavior(tokio::time::MissedTickBehavior::Skip);
    const EDGE: usize = 2400;

    loop {
        tokio::select! {
            incoming = cable.read(), if playback.is_none() => {
                // Pad output with silence so acquisition and release are
                // observable even on a loopback device with no idle stream.
                let incoming = incoming?;
                let mut audio = Vec::with_capacity(incoming.len() + 2 * EDGE);
                audio.resize(EDGE, 0.0);
                audio.extend(incoming);
                audio.resize(audio.len() + EDGE, 0.0);
                let minimum = Duration::from_secs_f64(audio.len() as f64 / 48_000.0);
                playback = Some(Playback::start(output, 0, audio)?);
                playback_until = Some(Instant::now() + minimum + Duration::from_millis(100));
            }
            _ = clock.tick() => {
                if let (Some(active), Some(until)) = (&mut playback, playback_until)
                    && active.progress()? == Progress::EstimateElapsed
                    && Instant::now() >= until
                {
                    playback = None;
                    playback_until = None;
                }
                while let Some(block) = capture.read(Duration::ZERO)? {
                    let discard = (history.len() + block.samples.len()).saturating_sub(MAX_AUDIO + 2 * EDGE);
                    history.drain(..discard);
                    history.extend(block.samples);
                    position += block.samples.len() as u64;
                    let base = position - history.len() as u64;
                    detector.push(&block.samples, |candidate| completed.push_back(candidate));
                    while completed.front().is_some_and(|candidate| candidate.end + EDGE as u64 <= position) {
                        let candidate = completed.pop_front().expect("checked capture queue");
                        if candidate.start < base || candidate.end - candidate.start > MAX_AUDIO as u64 {
                            return Err("native virtual audio burst exceeded its capture window".into());
                        }
                        let start = candidate.start.saturating_sub(EDGE as u64).max(base);
                        let end = candidate.end + EDGE as u64;
                        let audio = history.range((start - base) as usize..(end - base) as usize)
                            .copied().collect::<Vec<_>>();
                        if audio.len() > MAX_AUDIO {
                            return Err("native virtual audio burst exceeded its cable record limit".into());
                        }
                        cable.write(&audio).await?;
                    }
                }
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use tokio::{net::TcpSocket, sync::watch};

    #[test]
    fn reject_ambiguous_or_incompatible_host_profile_options() {
        let check = |options: &str, wide| {
            let args: Vec<String> = options.split_ascii_whitespace().map(String::from).collect();
            HostLayout::parse(&args, wide).map(|(layout, _)| layout)
        };
        assert_eq!(
            check("", false).unwrap(),
            HostLayout::Single(HostProfile::LinkwiseV1)
        );
        assert_eq!(
            check("--host-profile varac-v1", false).unwrap(),
            HostLayout::Single(HostProfile::VaracV1)
        );
        assert_eq!(
            check("--varac-ports 18880 18881", false).unwrap(),
            HostLayout::WithVarac(18880, 18881)
        );
        assert!(check("--host-profile varac-v1", true).is_err());
        for input in [
            "--host-profile",
            "--host-profile auto",
            "--varac-ports 0 0",
            "--varac-ports 1 1",
            "--varac-ports 2",
            "--host-profile varac-v1 --varac-ports 5 6",
            "--host-profile linkwise-v1 --host-profile varac-v1",
        ] {
            assert!(check(input, false).is_err(), "{input}");
        }
    }

    fn wide_mode() -> Mode {
        Mode::Wide {
            bandwidth: Bandwidth::Hz2300,
            waveform: Box::new(wide_level4::Waveform::new(Bandwidth::Hz2300).unwrap()),
            rates: None,
        }
    }

    fn narrow_mode() -> Mode {
        let grid: Vec<_> = (0..2)
            .flat_map(|band| (0..393).map(move |column| (band * 471 + column, 0)))
            .collect();
        let mut pulse = vec![0.0; 513];
        pulse[256] = 1.0;
        // Tests below never transmit the synthetic level-4 placeholder.
        let profile = serde_json::json!({"grid": grid, "pulse": pulse}).to_string();
        Mode::Bw500 {
            waveform: Box::new(Waveform::from_json(&profile).unwrap()),
            profile,
            rates: None,
        }
    }

    #[tokio::test]
    async fn gateway_session_is_rejected_on_the_paired_host_without_audio() {
        timeout(IO_TIMEOUT, async {
            let loopback = SocketAddr::from(([127, 0, 0, 1], 0));
            let mut host = Listener::bind(loopback, loopback, IO_TIMEOUT)
                .await
                .unwrap();
            let (control, data) = host.addresses().unwrap();
            let listener = TcpListener::bind(loopback).await.unwrap();
            let mut peer = TcpStream::connect(listener.local_addr().unwrap())
                .await
                .unwrap();
            let (bridge, _) = listener.accept().await.unwrap();
            let (stop, mut stopped) = watch::channel(false);
            let mode = narrow_mode();
            let server = serve_audio(
                HostAttachment::Legacy(&mut host),
                "W1AW",
                &mode,
                Audio::virtual_cable(Cable::new(bridge)),
                false,
                &mut stopped,
            );
            let client = async {
                let mut command = TcpStream::connect(control).await.unwrap();
                let mut data = TcpStream::connect(data).await.unwrap();
                command
                    .write_all(b"MYCALL W1AW\rBW500\rCOMPRESSION OFF\rWINLINK SES")
                    .await
                    .unwrap();
                command.write_all(b"SION\rWINLINK SESSION\r").await.unwrap();
                let expected = b"OK\rOK\rOK\rWRONG\rWRONG\r";
                let mut reply = vec![0; expected.len()];
                command.read_exact(&mut reply).await.unwrap();
                assert_eq!(&reply, expected);
                stop.send_replace(true);
                // Rejection must never generate a connection or send any bytes.
                assert_eq!(command.read(&mut [0]).await.unwrap(), 0);
                assert_eq!(data.read(&mut [0]).await.unwrap(), 0);
                assert_eq!(peer.read(&mut [0]).await.unwrap(), 0);
            };
            let (result, ()) = tokio::join!(server, client);
            result.unwrap();
        })
        .await
        .unwrap();
    }

    #[tokio::test]
    async fn deferred_close_survives_a_bw500_peer_continuation() {
        let mode = narrow_mode();
        let padded = |samples: Vec<f32>| {
            let mut burst = vec![0.0; 4800];
            burst.extend(samples);
            burst.resize(burst.len() + 4800, 0.0);
            burst
        };
        let request = padded(
            Message::Bw500ResponderTurnRequest
                .synthesize("W1AW")
                .unwrap(),
        );
        let release = padded(
            Message::Bw500ResponderTurnRelease
                .synthesize("W9SSJ")
                .unwrap(),
        );
        let text = b"5 Reply";
        let wire = data::short(3, text, "W1AW", 4).unwrap();
        let continuation = padded(
            bw500::synthesize(
                bw500::Level::Three,
                &[bw500::Frame {
                    payload: wire[..34].to_vec(),
                    control: wire[34],
                }],
            )
            .unwrap(),
        );

        for peer_releases in [false, true] {
            timeout(Duration::from_secs(10), async {
                let identity = Identity {
                    owner: uuid::Uuid::new_v4(),
                    epoch: uuid::Uuid::new_v4(),
                };
                let mut ledger = SessionLedger::memory();
                ledger.begin(identity, MAX_PAYLOAD).unwrap();
                let owner = SessionOwner {
                    identity,
                    ledger: Arc::new(Mutex::new(ledger)),
                };
                let (notices, mut events) = mpsc::channel(8);
                let (received, mut data) = mpsc::channel(1);
                let mut engine = Engine::new(
                    owner.clone(),
                    "W1AW",
                    &mode,
                    Admission::Consumed,
                    false,
                    notices,
                    received,
                )
                .unwrap();
                engine.session = Some(Established {
                    caller: "W1AW".into(),
                    called: "W9SSJ".into(),
                    responder_first_level: 4,
                    caller_high_speed: false,
                });
                let listener = TcpListener::bind(("127.0.0.1", 0)).await.unwrap();
                let peer = TcpStream::connect(listener.local_addr().unwrap())
                    .await
                    .unwrap();
                let (stream, _) = listener.accept().await.unwrap();
                let mut audio = Audio::virtual_cable(Cable::new(stream));
                audio.owner = Some(owner);
                let mut peer = Cable::new(peer);

                // The local operator closes just after receiving a delivery.
                engine.phase = Phase::Received;
                let (reply, response) = oneshot::channel();
                assert!(
                    engine
                        .accept_command(Command::Disconnect, &audio, reply)
                        .unwrap()
                        .is_none()
                );
                assert!(matches!(response.await.unwrap(), Reply::Ok));
                assert!(engine.disconnect_pending && engine.deadline.is_some());
                let (result, grant) = tokio::join!(engine.audio(&request, &mut audio), peer.read());
                result.unwrap();
                assert!(
                    control::find_turn_grant(Hz500, "W9SSJ", false, &grant.unwrap(), 0).is_some()
                );
                assert!(engine.phase == Phase::Receiving);

                let start = Instant::now();
                let (result, ack) =
                    tokio::join!(engine.audio(&continuation, &mut audio), peer.read());
                result.unwrap();
                let ack = ack.unwrap();
                assert!(control::find_caller_data_ack(Hz500, "W1AW", &ack, 0).is_some());
                assert_eq!(data.try_recv().unwrap(), text);
                assert!(events.try_recv().is_err());
                assert!(engine.phase == Phase::Received && engine.disconnect_pending);
                let wait = audio.transmission_remaining(ack.len()) + FINAL_QUERY_DELAY;
                let deadline = engine.deadline.expect("continuation must rearm close");
                assert!((start + wait..=Instant::now() + wait).contains(&deadline));

                let (result, close) = if peer_releases {
                    tokio::join!(engine.audio(&release, &mut audio), peer.read())
                } else {
                    tokio::join!(engine.expire(&mut audio), peer.read())
                };
                result.unwrap();
                let disconnect = Message::SessionDisconnect { responder: false };
                assert!(disconnect.find("W9SSJ", &close.unwrap(), 0).is_some());
                assert_eq!(events.try_recv().unwrap(), b"DISCONNECTED\r");
                assert!(events.try_recv().is_err() && data.try_recv().is_err());
                assert!(engine.session.is_none() && engine.deadline.is_none());
                assert!(!engine.disconnect_pending);
            })
            .await
            .unwrap();
        }
    }

    #[tokio::test]
    async fn virtual_queries_extend_the_receive_deadline_once_per_full_over() {
        timeout(Duration::from_secs(15), async {
            for mode in [narrow_mode(), wide_mode()] {
                let identity = Identity {
                    owner: uuid::Uuid::new_v4(),
                    epoch: uuid::Uuid::new_v4(),
                };
                let mut ledger = SessionLedger::memory();
                ledger.begin(identity, MAX_RATE_PAYLOAD).unwrap();
                let owner = SessionOwner {
                    identity,
                    ledger: Arc::new(Mutex::new(ledger)),
                };
                let (notices, mut events) = mpsc::channel(8);
                let (received, mut data) = mpsc::channel(1);
                let mut engine = Engine::new(
                    owner.clone(),
                    "W9SSJ",
                    &mode,
                    Admission::Consumed,
                    false,
                    notices,
                    received,
                )
                .unwrap();
                let width = mode.bandwidth();
                engine.session = Some(Established {
                    caller: "W1AW".into(),
                    called: "W9SSJ".into(),
                    responder_first_level: 4,
                    caller_high_speed: true,
                });
                let listener = TcpListener::bind(("127.0.0.1", 0)).await.unwrap();
                let peer = TcpStream::connect(listener.local_addr().unwrap())
                    .await
                    .unwrap();
                let (stream, _) = listener.accept().await.unwrap();
                let mut audio = Audio::virtual_cable(Cable::new(stream));
                audio.owner = Some(owner);
                let mut peer = Cable::new(peer);
                let step = Bw500IntermediateReply::IncreaseOne;
                engine.rates = Some(rates::Session {
                    lead: Lead::station(width, "W1AW", true).unwrap(),
                    next_transmit: 4,
                    next_receive: 6,
                    max: 7,
                    transfer: None,
                    last_reply: Some((step, true)),
                    last_full_audio: None,
                    query_grace_used: false,
                });
                engine.last_received = Some((
                    5,
                    bw500::Frame {
                        payload: vec![1],
                        control: 0,
                    },
                ));
                engine.receive_bytes.extend(b"prefix");
                engine.transition(Phase::Receiving);
                let original = engine.deadline.unwrap();
                let burst = |query: Message| {
                    let mut samples = vec![0.0; 4800];
                    samples.extend(query.synthesize_on("W9SSJ", width).unwrap());
                    samples.resize(samples.len() + 4800, 0.0);
                    samples
                };

                // No grace on a nonvirtual route, a NAK or an unrelated timer.
                engine.extend_receive_for_query(false);
                engine.rejected_over = true;
                engine.extend_receive_for_query(true);
                engine.rejected_over = false;
                engine.phase = Phase::TurnGrant;
                engine.extend_receive_for_query(true);
                engine.phase = Phase::Receiving;
                assert_eq!(engine.deadline, Some(original));

                // A stale query cannot consume this over's allowance.
                engine
                    .audio(&burst(Message::Bw500FinalQuery), &mut audio)
                    .await
                    .unwrap();
                assert_eq!(engine.deadline, Some(original));
                let expected = Message::DataReply {
                    responder: true,
                    step,
                }
                .synthesize_on("W9SSJ", width)
                .unwrap();
                for query in [
                    Message::Bw500AlternateQueryShort,
                    Message::Bw500AlternateQuery,
                    Message::Bw500AlternateQuery,
                ] {
                    let samples = burst(query);
                    let (result, answer) =
                        tokio::join!(engine.audio(&samples, &mut audio), peer.read());
                    result.unwrap();
                    assert!(answer.unwrap() == expected);
                    assert_eq!(engine.deadline, Some(original + FINAL_QUERY_DELAY));
                    assert!(engine.phase == Phase::Receiving);
                    assert_eq!(engine.receive_bytes, b"prefix");
                    assert!(events.try_recv().is_err() && data.try_recv().is_err());
                }
                engine.expire(&mut audio).await.unwrap();
                assert_eq!(events.try_recv().unwrap(), b"DISCONNECTED\r");
                assert!(engine.session.is_none() && data.try_recv().is_err());
            }
        })
        .await
        .unwrap();
    }

    #[tokio::test]
    async fn opening_control_retries_leave_data_unresolved_until_a_real_answer() {
        timeout(Duration::from_secs(15), async {
            for mode in [narrow_mode(), wide_mode()] {
                for answer_poll in [false, true] {
                    let identity = Identity {
                        owner: uuid::Uuid::new_v4(),
                        epoch: uuid::Uuid::new_v4(),
                    };
                    let mut ledger = SessionLedger::memory();
                    ledger.begin(identity, MAX_RATE_PAYLOAD).unwrap();
                    let owner = SessionOwner {
                        identity,
                        ledger: Arc::new(Mutex::new(ledger)),
                    };
                    let (notices, mut events) = mpsc::channel(8);
                    let (received, mut data) = mpsc::channel(1);
                    let mut engine = Engine::new(
                        owner.clone(),
                        "W1AW",
                        &mode,
                        Admission::Consumed,
                        false,
                        notices,
                        received,
                    )
                    .unwrap();
                    let width = mode.bandwidth();
                    engine.session = Some(Established {
                        caller: "W1AW".into(),
                        called: "W9SSJ".into(),
                        responder_first_level: 4,
                        caller_high_speed: true,
                    });
                    let listener = TcpListener::bind(("127.0.0.1", 0)).await.unwrap();
                    let peer = TcpStream::connect(listener.local_addr().unwrap())
                        .await
                        .unwrap();
                    let (stream, _) = listener.accept().await.unwrap();
                    let mut audio = Audio::virtual_cable(Cable::new(stream));
                    audio.owner = Some(owner.clone());
                    assert!(!engine.virtual_rates(&audio));
                    assert_eq!(engine.retry_turn(&audio), width == Hz500);
                    engine.rates = Some(rates::Session {
                        lead: Lead::station(width, "W1AW", false).unwrap(),
                        next_transmit: 4,
                        next_receive: 4,
                        max: 4,
                        transfer: None,
                        last_reply: None,
                        last_full_audio: None,
                        query_grace_used: false,
                    });
                    let mut peer = Cable::new(peer);
                    let payload = b"pending";
                    engine.phase = Phase::CallerReady;
                    engine.host_data(payload).unwrap();
                    assert_eq!(events.try_recv().unwrap(), b"BUFFER 7\r");
                    let (result, poll) =
                        tokio::join!(engine.start_delivery(&mut audio), peer.read());
                    result.unwrap();
                    let poll = poll.unwrap();
                    assert!(
                        Message::Bw500KeepaliveA
                            .find_on("W9SSJ", &poll, 0, width)
                            .is_some()
                    );
                    for _ in 0..2 {
                        let (result, retry) = tokio::join!(engine.expire(&mut audio), peer.read());
                        result.unwrap();
                        assert!(retry.unwrap() == poll);
                        assert!(engine.phase == Phase::PollAck);
                    }
                    if answer_poll {
                        let mut ack = vec![0.0; 4800];
                        ack.extend(control::poll_ack(width, "W1AW").unwrap());
                        ack.resize(ack.len() + 4800, 0.0);
                        let (result, request) =
                            tokio::join!(engine.audio(&ack, &mut audio), peer.read());
                        result.unwrap();
                        let request = request.unwrap();
                        assert!(
                            Message::Bw500CallerTurnRequest
                                .find_on("W1AW", &request, 0, width)
                                .is_some()
                        );
                        for _ in 0..2 {
                            let (result, retry) =
                                tokio::join!(engine.expire(&mut audio), peer.read());
                            result.unwrap();
                            assert!(retry.unwrap() == request);
                            assert!(engine.phase == Phase::TurnGrant);
                        }
                    }
                    assert_eq!(engine.pending, payload);
                    assert_eq!(engine.unacknowledged_bytes(), payload.len());
                    assert!(events.try_recv().is_err() && data.try_recv().is_err());

                    // Exhaustion disconnects without authorizing a DATA replay.
                    let (result, close) = tokio::join!(engine.expire(&mut audio), peer.read());
                    result.unwrap();
                    let disconnect = Message::SessionDisconnect { responder: false };
                    assert!(
                        disconnect
                            .find_on("W9SSJ", &close.unwrap(), 0, width)
                            .is_some()
                    );
                    assert_eq!(events.try_recv().unwrap(), b"DISCONNECTED\r");
                    assert!(engine.session.is_none() && engine.deadline.is_none());
                    let counts = owner.ledger.lock().unwrap().snapshot().bytes;
                    assert_eq!(counts.acknowledged, 0);
                    assert_eq!(counts.unresolved, payload.len());
                    assert!(counts.balanced());
                }
            }
        })
        .await
        .unwrap();
    }

    #[tokio::test]
    async fn final_over_nak_retries_only_the_unacknowledged_suffix() {
        timeout(Duration::from_secs(5), async {
            let mode = narrow_mode();
            for phase in [Phase::FinalQueryShort, Phase::FinalQueryLong] {
                let identity = Identity {
                    owner: uuid::Uuid::new_v4(),
                    epoch: uuid::Uuid::new_v4(),
                };
                let mut ledger = SessionLedger::memory();
                ledger.begin(identity, MAX_PAYLOAD).unwrap();
                let owner = SessionOwner {
                    identity,
                    ledger: Arc::new(Mutex::new(ledger)),
                };
                let (notices, _notices) = mpsc::channel(8);
                let (received, _received) = mpsc::channel(1);
                let mut engine = Engine::new(
                    owner.clone(),
                    "W1AW",
                    &mode,
                    Admission::Consumed,
                    false,
                    notices,
                    received,
                )
                .unwrap();
                engine.phase = Phase::CallerReady;
                let payload: Vec<_> = (0..400).map(|i| (i % 251) as u8).collect();
                engine.host_data(&payload).unwrap();
                engine.plan_delivery().unwrap();
                assert!(engine.plan.as_ref().unwrap().full_frames() > 0);
                engine.session = Some(Established {
                    caller: "W1AW".into(),
                    called: "W9SSJ".into(),
                    responder_first_level: 4,
                    caller_high_speed: false,
                });
                engine.send_index = 1;
                engine.report_buffer().unwrap();
                let acknowledged = owner.ledger.lock().unwrap().snapshot().bytes.acknowledged;
                assert!(acknowledged > 0);
                engine.phase = phase;
                let listener = TcpListener::bind(("127.0.0.1", 0)).await.unwrap();
                let peer = TcpStream::connect(listener.local_addr().unwrap())
                    .await
                    .unwrap();
                let (stream, _) = listener.accept().await.unwrap();
                let mut audio = Audio::virtual_cable(Cable::new(stream));
                audio.owner = Some(owner.clone());
                let mut peer = Cable::new(peer);
                let mut nak = vec![0.0; 4800];
                nak.extend(
                    Message::Bw500ResponderOverNak
                        .synthesize_on("W9SSJ", Hz500)
                        .unwrap(),
                );
                nak.resize(nak.len() + 4800, 0.0);
                let (result, output) = tokio::join!(engine.audio(&nak, &mut audio), peer.read());
                result.unwrap();
                assert!(!output.unwrap().is_empty());
                assert!(engine.retried_data);
                assert_eq!(engine.pending, payload[acknowledged..]);
                let counts = owner.ledger.lock().unwrap().snapshot().bytes;
                assert_eq!(counts.acknowledged, acknowledged);
                assert_eq!(counts.queued, payload.len() - acknowledged);
                assert!(counts.balanced());
            }
        })
        .await
        .unwrap();
    }

    #[test]
    fn waveform_reset_persists_partial_acknowledgment_before_retiring_queue() {
        let directory = tempfile::tempdir().unwrap();
        let path = directory.path().join("session.json");
        let identity = Identity {
            owner: uuid::Uuid::new_v4(),
            epoch: uuid::Uuid::new_v4(),
        };
        let mut ledger = SessionLedger::open(&path).unwrap();
        ledger.begin(identity, MAX_PAYLOAD).unwrap();
        let owner = SessionOwner {
            identity,
            ledger: Arc::new(Mutex::new(ledger)),
        };
        let mode = wide_mode();
        let (notices, _notices) = mpsc::channel(8);
        let (received, _received) = mpsc::channel(1);
        let mut engine = Engine::new(
            owner.clone(),
            "W1AW",
            &mode,
            Admission::Available,
            false,
            notices,
            received,
        )
        .unwrap();
        engine.phase = Phase::CallerReady;
        engine.host_data(&vec![1; MAX_PAYLOAD]).unwrap();
        assert!(engine.host_data(&[2]).is_err());
        // One validated intermediate reply has advanced the production frame
        // cursor. Reset must persist it before discarding the waveform plan.
        engine.send_index = 1;
        let acknowledged = engine.wide_block_bytes();
        engine.reset().unwrap();
        owner.ledger.lock().unwrap().finish(identity).unwrap();
        drop(engine);
        drop(owner);
        let mut recovered = SessionLedger::open(&path).unwrap();
        let bytes = recovered.snapshot().bytes;
        assert_eq!(bytes.acknowledged, acknowledged);
        assert_eq!(bytes.unresolved, MAX_PAYLOAD - acknowledged);
        assert_eq!(bytes.discarded, 0);
        assert!(bytes.balanced());
        let next = Identity {
            epoch: uuid::Uuid::new_v4(),
            ..identity
        };
        assert!(recovered.begin(next, MAX_PAYLOAD).is_err());
        recovered.reconcile(identity, 0, bytes.unresolved).unwrap();
        recovered.begin(next, MAX_PAYLOAD).unwrap();
        assert_eq!(recovered.snapshot().bytes.accepted, 0);
    }

    #[tokio::test]
    async fn owned_attachment_loss_retires_inflight_playback_and_ignores_stale_completion() {
        timeout(Duration::from_secs(8), async {
            for ending in ["command_eof", "data_eof", "abort", "supervisor_stop"] {
                let directory = tempfile::tempdir().unwrap();
                let path = directory.path().join("session.json");
                let identity = Identity {
                    owner: uuid::Uuid::new_v4(),
                    epoch: uuid::Uuid::new_v4(),
                };
                let mut ledger = SessionLedger::open(&path).unwrap();
                ledger.begin(identity, MAX_PAYLOAD).unwrap();
                let owner = SessionOwner {
                    identity,
                    ledger: Arc::new(Mutex::new(ledger)),
                };
                let secret = format!("{}\n", "a".repeat(64));
                let capability = Capability::read_from(secret.as_bytes()).unwrap();
                let reservation = HostReservation::bind(&capability).await.unwrap();
                let (control_port, data_port) = reservation.ports().unwrap();
                let mut command = TcpStream::connect(("127.0.0.1", control_port))
                    .await
                    .unwrap();
                command.write_all(secret.as_bytes()).await.unwrap();
                let mut data = TcpStream::connect(("127.0.0.1", data_port)).await.unwrap();
                data.write_all(secret.as_bytes()).await.unwrap();
                let pair = reservation
                    .accept(Instant::now() + IO_TIMEOUT)
                    .await
                    .unwrap();

                let listener = TcpSocket::new_v4().unwrap();
                listener.set_send_buffer_size(1024).unwrap();
                listener
                    .bind(SocketAddr::from(([127, 0, 0, 1], 0)))
                    .unwrap();
                let listener = listener.listen(1).unwrap();
                let peer = TcpSocket::new_v4().unwrap();
                peer.set_recv_buffer_size(1024).unwrap();
                let _peer = peer.connect(listener.local_addr().unwrap()).await.unwrap();
                let (bridge, _) = listener.accept().await.unwrap();
                bridge.writable().await.unwrap();
                while let Ok(n) = bridge.try_write(&[0; 8192]) {
                    assert!(n > 0);
                }

                let (stop, mut stopped) = watch::channel(false);
                let task_owner = owner.clone();
                let mode = wide_mode();
                let server = async move {
                    serve_owned_audio(
                        HostAttachment::Managed(pair),
                        "W1AW",
                        &mode,
                        Audio::virtual_cable(Cable::new(bridge)),
                        false,
                        &mut stopped,
                        task_owner,
                    )
                    .await
                };
                let client = async {
                    command.write_all(b"CONNECT W1AW W9SSJ\r").await.unwrap();
                    let mut reply = [0; 3];
                    command.read_exact(&mut reply).await.unwrap();
                    assert_eq!(&reply, b"OK\r");
                    let token = loop {
                        if let Some(token) = owner.ledger.lock().unwrap().snapshot().playback {
                            break token;
                        }
                        tokio::task::yield_now().await;
                    };
                    match ending {
                        "command_eof" => drop(command),
                        "data_eof" => drop(data),
                        "abort" => {
                            command.write_all(b"ABORT\r").await.unwrap();
                        }
                        _ => {
                            stop.send_replace(true);
                        }
                    }
                    token
                };
                let (_, token) = tokio::join!(server, client);
                assert!(!owner.ledger.lock().unwrap().snapshot().active);
                drop(owner);
                let mut recovered = SessionLedger::open(&path).unwrap();
                assert!(recovered.snapshot().playback_interrupted);
                assert!(!recovered.presented(token).unwrap());
                assert!(!recovered.released(token).unwrap());
                assert_eq!(recovered.snapshot().bytes.discarded, 0);
            }
        })
        .await
        .unwrap();
    }

    #[tokio::test]
    async fn abort_cancels_a_blocked_waveform_write() {
        timeout(Duration::from_secs(2), async {
            let loopback = SocketAddr::from(([127, 0, 0, 1], 0));
            let mut host = Listener::bind(loopback, loopback, IO_TIMEOUT)
                .await
                .unwrap();
            let (command_address, data_address) = host.addresses().unwrap();

            // Exhaust the virtual cable's transmit capacity without allowing
            // the peer to read. A partially written record cannot be reused.
            let server = TcpSocket::new_v4().unwrap();
            server.set_send_buffer_size(1024).unwrap();
            server.bind(loopback).unwrap();
            let server = server.listen(1).unwrap();
            let peer = TcpSocket::new_v4().unwrap();
            peer.set_recv_buffer_size(1024).unwrap();
            let _peer = peer.connect(server.local_addr().unwrap()).await.unwrap();
            let (bridge, _) = server.accept().await.unwrap();
            bridge.writable().await.unwrap();
            loop {
                match bridge.try_write(&[0; 8192]) {
                    Ok(written) => assert!(written > 0),
                    Err(error) if error.kind() == io::ErrorKind::WouldBlock => break,
                    Err(error) => panic!("fill waveform cable: {error}"),
                }
            }

            let (_stop, mut stopped) = watch::channel(false);
            let server = async {
                let bandwidth = Bandwidth::Hz2300;
                let mode = Mode::Wide {
                    bandwidth,
                    waveform: Box::new(wide_level4::Waveform::new(bandwidth).unwrap()),
                    rates: None,
                };
                serve_audio(
                    HostAttachment::Legacy(&mut host),
                    "W1AW",
                    &mode,
                    Audio::virtual_cable(Cable::new(bridge)),
                    false,
                    &mut stopped,
                )
                .await
            };
            let client = async {
                let mut command = TcpStream::connect(command_address).await.unwrap();
                let mut data = TcpStream::connect(data_address).await.unwrap();
                command.write_all(b"CONNECT W1AW N0CALL\r").await.unwrap();
                let mut reply = [0; 3];
                command.read_exact(&mut reply).await.unwrap();
                assert_eq!(&reply, b"OK\r");
                command.write_all(b"ABORT\r").await.unwrap();
                assert_eq!(data.read(&mut [0]).await.unwrap(), 0);
            };
            let (result, ()) = tokio::join!(server, client);
            let error = result.unwrap_err();
            assert_eq!(error.kind(), io::ErrorKind::ConnectionAborted);
        })
        .await
        .unwrap();
    }
}
