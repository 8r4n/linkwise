mod codec;
mod file;
mod native;
#[cfg(feature = "secure-transfer")]
pub(crate) mod pki_chat;
mod terminal;
mod varac;

use std::{
    collections::VecDeque,
    ffi::{OsStr, OsString},
    io::{self, IsTerminal, Write},
    net::Ipv4Addr,
    path::Path,
    time::Duration,
};

use crossterm::event::{self, Event, KeyCode, KeyEventKind, KeyModifiers};
use tokio::{
    io::{AsyncReadExt, AsyncWriteExt},
    net::TcpStream,
    time::{Instant, interval, timeout},
};

use crate::{
    frame_cli::{Failure, interruption},
    session_cli::{Control, callsign, parse_ports},
};
use terminal::{Terminal, View};

const HELP: &str = "Usage: linkwise chat [--pki FILE [--encrypt]] [--secure-config FILE] LOCAL [COMMAND_PORT DATA_PORT]
       linkwise chat --pki FILE --enroll LOCAL [COMMAND_PORT DATA_PORT]
Direct terminal chat via local linkwise-modemd (default BW500, ports 8300/8301).
Listening starts off. Use linkwise chat --varac LOCAL for VarAC text mode.

  /connect CALL      Start a direct call
  /listen on|off     Enable or disable incoming calls while idle
  /ack               Confirm received text without sending a reply
  /disconnect        Drain and end the current call
  /encrypt           Request or accept encryption on the current verified call
  /cert offer [--encrypt]      Send public certificates during enrollment
  /cert inspect                Show fingerprints and validation results
  /cert accept [replace] SIGNING [ENCRYPTION]   Confirm out-of-band fingerprints
  /status            Show listening and session state
  /who               Show who's in the current chat
  /window N          Select window 0–9 (also Alt+0–9)
  /sendfile PATH               Offer a gzip file with SHA-256
  /accept 1 [PATH]             Accept the file and optionally choose a destination
  /reject 1                    Decline the file offer
  /cancel 1                    Stop a file transfer
  /transfers                   Show the current file transfer
  /proof PATH                  Save the last verified message from this peer
  /receipt-proof PATH          Save the latest strict chat receipt (experimental)
  /sendfile --encrypt PATH     Send over a dedicated authenticated session
  /receivefile --encrypt PATH  Accept a dedicated authenticated session
  /help              Show commands and keys
  /quit              Disconnect and exit (also Ctrl-C)

In the connected peer window, Enter sends text. Use // for a leading slash.
Up/Down recall input. Page Up/Down scroll. Backspace edits. Ctrl-U clears.";

const HOST_WAIT: Duration = Duration::from_secs(5);
const LINK_WAIT: Duration = Duration::from_secs(90);
const SEND_WAIT: Duration = Duration::from_secs(120);
const CLOSE_WAIT: Duration = Duration::from_secs(30);
const DATA_TAIL_WAIT: Duration = Duration::from_millis(250);
#[cfg(feature = "secure-transfer")]
const REVOCATION_REFRESH: Duration = Duration::from_secs(30);

// A paced BW500 proof can span many DATA frames. Bound both an idle
// exchange and the total time a peer can occupy a handshake.
#[cfg(feature = "secure-transfer")]
struct VerificationTimer {
    idle: Instant,
    limit: Instant,
}

#[cfg(feature = "secure-transfer")]
impl VerificationTimer {
    fn new(now: Instant) -> Self {
        Self {
            idle: now + SEND_WAIT,
            limit: now + Duration::from_secs(30 * 60),
        }
    }

    fn expired(&self, now: Instant) -> bool {
        now >= self.idle || now >= self.limit
    }

    fn progress(&mut self, now: Instant) {
        if !self.expired(now) {
            self.idle = now + SEND_WAIT;
        }
    }
}

pub async fn run(args: &[OsString]) -> Result<(), Failure> {
    if args.len() == 1 && (args[0] == "--help" || args[0] == "-h") {
        #[cfg(feature = "experimental-pq-chat")]
        return writeln!(
            io::stdout().lock(),
            "{HELP}\nOrdinary chat starts unencrypted. Selecting an enrolled strict profile requires encryption.\nExperimental strict profiles also accept --bandwidth 500|2300|2750.\nThey cannot use --enroll or --secure-config. See linkwise-chat(1)."
        )
        .map_err(Failure::operation);
        #[cfg(not(feature = "experimental-pq-chat"))]
        return writeln!(io::stdout().lock(), "{HELP}").map_err(Failure::operation);
    }
    if matches!(args, [mode, help] if mode == "--varac" && (help == "-h" || help == "--help")) {
        return writeln!(io::stdout().lock(), "{}", varac::HELP).map_err(Failure::operation);
    }
    #[cfg(feature = "experimental-pq-chat")]
    let mut bandwidth = None;
    #[cfg(not(feature = "experimental-pq-chat"))]
    let bandwidth = None;
    let mut varac = false;
    let mut args = args;
    let mut secure_config = None;
    let mut pki_config = None;
    let mut encrypt = false;
    let mut enroll = false;
    loop {
        match args {
            #[cfg(feature = "experimental-pq-chat")]
            [flag, value, rest @ ..] if flag == "--bandwidth" && bandwidth.is_none() => {
                bandwidth = Some(match value.to_str() {
                    Some("500") => "500",
                    Some("2300") => "2300",
                    Some("2750") => "2750",
                    _ => return Err(Failure::usage("expected --bandwidth 500, 2300 or 2750")),
                });
                args = rest;
            }
            [flag, rest @ ..] if flag == "--varac" && !varac => {
                varac = true;
                args = rest;
            }
            [flag, path, ..]
                if (flag == "--pki" || flag == "--secure-config") && path == "--varac" =>
            {
                return Err(Failure::usage(
                    "expected a configuration filename before --varac",
                ));
            }
            [flag, path, rest @ ..] if flag == "--secure-config" && secure_config.is_none() => {
                secure_config = Some(path.clone());
                args = rest;
            }
            [flag, path, rest @ ..] if flag == "--pki" && pki_config.is_none() => {
                pki_config = Some(path.clone());
                args = rest;
            }
            [flag, rest @ ..] if flag == "--encrypt" && !encrypt => {
                encrypt = true;
                args = rest;
            }
            [flag, rest @ ..] if flag == "--enroll" && !enroll => {
                enroll = true;
                args = rest;
            }
            [flag, ..] if flag != "--" && flag.as_encoded_bytes().starts_with(b"-") => {
                return Err(Failure::usage(
                    "unknown, repeated or incomplete chat option. See linkwise chat --help",
                ));
            }
            _ => break,
        }
    }
    if bandwidth.is_some() && pki_config.is_none() {
        return Err(Failure::usage(
            "--bandwidth requires an experimental strict chat profile",
        ));
    }
    if varac && (secure_config.is_some() || pki_config.is_some() || encrypt || enroll) {
        return Err(Failure::usage(
            "VarAC text mode cannot use Linkwise PKI, enrollment or encrypted transfers",
        ));
    }
    if (secure_config.is_some() || pki_config.is_some()) && !cfg!(feature = "secure-transfer") {
        return Err(Failure::usage(
            "this build does not support PKI or encrypted file transfer",
        ));
    }
    if encrypt && pki_config.is_none() {
        return Err(Failure::usage("--encrypt requires --pki FILE"));
    }
    if enroll && (pki_config.is_none() || encrypt || secure_config.is_some()) {
        return Err(Failure::usage(
            "--enroll requires --pki FILE and runs a certificate-only call",
        ));
    }
    let [local, ports @ ..] = args.strip_prefix(&[OsString::from("--")]).unwrap_or(args) else {
        return Err(Failure::usage(
            "use linkwise chat LOCAL [COMMAND_PORT DATA_PORT]",
        ));
    };
    let local = callsign(local)?;
    let (command_port, data_port) = parse_ports(ports)?;
    if !io::stdin().is_terminal() || !io::stdout().is_terminal() {
        return Err(Failure::usage("chat requires an interactive terminal"));
    }

    tokio::select! {
        biased;
        event = linkwise::signals::stop() => Err(interruption(event, "chat interrupted; delivery may be unconfirmed")),
        result = chat(&local, (command_port, data_port), secure_config, pki_config, encrypt, enroll, (varac,bandwidth)) => result.map_err(Failure::operation),
    }
}

enum Link {
    Idle,
    Dialing(String, Instant),
    Connected(usize),
    Closing {
        window: Option<usize>,
        deadline: Option<Instant>,
    },
    ReceivingTail(usize, Instant),
}

impl Link {
    fn window(&self) -> Option<usize> {
        match self {
            Self::Connected(index) | Self::ReceivingTail(index, _) => Some(*index),
            Self::Closing { window, .. } => *window,
            _ => None,
        }
    }
}

#[derive(Default)]
enum Departure {
    #[default]
    Disconnected,
    Left,
    TimedOut(&'static str),
}

#[derive(Default)]
enum Payload {
    #[default]
    Control,
    File,
    Text(Option<u64>),
}

struct Chat {
    bandwidth: &'static str,
    link: Link,
    peer_present: bool,
    departure: Departure,
    listening: bool,
    listen_change: Option<(bool, Instant)>,
    pending: Option<(usize, usize, Instant)>,
    payload: Payload,
    files: file::Transfer,
    quitting: bool,
    view: View,
    decoder: codec::Decoder,
    varac: Option<varac::Peer>,
    native: Option<native::Session>,
    native_rejected: bool,
    early_data: Vec<u8>,
    history: VecDeque<String>,
    recall: Option<usize>,
    #[cfg(feature = "secure-transfer")]
    secure_config: Option<OsString>,
    #[cfg(feature = "secure-transfer")]
    secure_job: Option<crate::secure_cli::ChatTransfer>,
    #[cfg(feature = "secure-transfer")]
    pki: Option<pki_chat::Session>,
    #[cfg(feature = "secure-transfer")]
    pki_deadline: Option<VerificationTimer>,
    #[cfg(feature = "secure-transfer")]
    pki_recheck_at: Option<Instant>,
    #[cfg(feature = "secure-transfer")]
    pki_rejected: bool,
}

impl Chat {
    fn new() -> Self {
        Self {
            bandwidth: "500",
            link: Link::Idle,
            peer_present: false,
            departure: Departure::default(),
            listening: false,
            listen_change: None,
            pending: None,
            payload: Payload::Control,
            files: file::Transfer::default(),
            quitting: false,
            view: View::new(),
            decoder: codec::Decoder::default(),
            varac: None,
            native: None,
            native_rejected: false,
            early_data: Vec::new(),
            history: VecDeque::new(),
            recall: None,
            #[cfg(feature = "secure-transfer")]
            secure_config: None,
            #[cfg(feature = "secure-transfer")]
            secure_job: None,
            #[cfg(feature = "secure-transfer")]
            pki: None,
            #[cfg(feature = "secure-transfer")]
            pki_deadline: None,
            #[cfg(feature = "secure-transfer")]
            pki_recheck_at: None,
            #[cfg(feature = "secure-transfer")]
            pki_rejected: false,
        }
    }

    fn status(&self) -> String {
        let listening = if self.listening {
            "listen on"
        } else {
            "listen off"
        };
        let link = match &self.link {
            Link::Idle => "idle".into(),
            Link::Dialing(peer, _) => format!("calling {peer}"),
            Link::Connected(index) => format!("connected {}", self.view.windows[*index].peer),
            Link::Closing { deadline: None, .. } | Link::ReceivingTail(..) => "draining".into(),
            Link::Closing { .. } => "disconnecting".into(),
        };
        let pending = if self.pending.is_some() {
            " | TX pending"
        } else {
            ""
        };
        let file = if self.files.busy() { " | file 1" } else { "" };
        let status = format!("{link} | {listening}{pending}{file}");
        if let Some(mode) = &self.varac {
            let typing = if mode.typing() { " | peer typing" } else { "" };
            return format!("VarAC text mode | {status}{typing}");
        }
        #[cfg(feature = "secure-transfer")]
        if let Some(pki) = &self.pki {
            let protection = if self.pki_rejected {
                "PKI failed"
            } else {
                pki.status()
            };
            #[cfg(feature = "experimental-pq-chat")]
            if pki.strict_chat() {
                return format!("Chat v3 | {status} | {protection}");
            }
            return format!("{status} | {protection}");
        }
        format!("Chat v2 | {status}")
    }

    fn receipt(&mut self, index: usize) {
        if !matches!(self.link, Link::Connected(active) if active == index) || !self.peer_present {
            self.view
                .log(index, "Select the connected chat peer first.");
            return;
        }
        if self.files.busy() || self.pending.is_some() {
            self.view
                .log(index, "Wait for the transmit queue before /ack.");
            return;
        }
        let result = self
            .native
            .as_mut()
            .filter(|s| s.receipt_due())
            .map(native::Session::queue_receipt);
        #[cfg(feature = "secure-transfer")]
        let result = result.or_else(|| {
            self.pki
                .as_mut()
                .filter(|pki| pki.receipt_due())
                .map(pki_chat::Session::queue_receipt)
        });
        self.view.log(
            index,
            match result {
                None => "No receipt due".to_owned(),
                Some(Ok(())) => "Receipt queued".to_owned(),
                Some(Err(error)) => format!("Receipt failed: {error}"),
            },
        );
    }

    fn presence_notice(&mut self, index: usize, message: &str) {
        let time = chrono::Local::now().format("%H:%M");
        let line = format!("{time}  {message}");
        if index != 0 {
            self.view.log(index, line.clone());
        }
        self.view.log(0, line);
    }

    fn peer_joined(&mut self, index: usize) {
        if !self.peer_present && matches!(self.link, Link::Connected(active) if active == index) {
            self.peer_present = true;
            let peer = &self.view.windows[index].peer;
            let label = if self.signed_chat() {
                " (verified)"
            } else {
                ""
            };
            self.presence_notice(index, &format!("{peer} joined the chat{label}"));
        }
    }

    fn who(&mut self, local: &str, index: usize) {
        self.view.log(index, format!("You: {local}"));
        if let Link::Connected(active) = self.link
            && (index == 0 || index == active)
            && !self.verification_rejected()
        {
            let peer = &self.view.windows[active].peer;
            let label = if self.peer_present {
                #[cfg(feature = "secure-transfer")]
                {
                    self.pki.as_ref().map_or("connected", |pki| pki.status())
                }
                #[cfg(not(feature = "secure-transfer"))]
                {
                    "connected"
                }
            } else if self.native.is_some() {
                "chat negotiation pending"
            } else {
                "verification pending"
            };
            self.view.log(index, format!("Peer: {peer} ({label})"));
        } else {
            self.view.log(index, "No peer connected.");
        }
    }

    fn verification_rejected(&self) -> bool {
        #[cfg(feature = "secure-transfer")]
        return self.pki_rejected;
        #[cfg(not(feature = "secure-transfer"))]
        false
    }

    fn expired_call(&mut self, now: Instant) -> bool {
        let Link::Dialing(peer, deadline) = &self.link else {
            return false;
        };
        if now < *deadline {
            return false;
        }
        self.presence_notice(0, &format!("{peer} timed out (call unanswered)"));
        true
    }

    fn transmit_timed_out(&self, now: Instant) -> bool {
        self.link.window().is_some()
            && !matches!(self.link, Link::ReceivingTail(..))
            && !matches!(self.departure, Departure::TimedOut(_))
            && self.pending.is_some_and(|(_, _, deadline)| now >= deadline)
    }

    fn notice(&mut self, local: &str, line: &str) -> io::Result<()> {
        if let Some(rest) = line.strip_prefix("CONNECTED ") {
            if matches!(self.link, Link::ReceivingTail(..)) {
                self.finish_disconnect();
            }
            let parts: Vec<_> = rest.split_ascii_whitespace().collect();
            let [caller, called, width] = parts.as_slice() else {
                return Err(io::Error::other("unexpected modem connection notice"));
            };
            if *width != self.bandwidth {
                return Err(io::Error::other("unexpected modem connection bandwidth"));
            }
            let peer = match &self.link {
                Link::Idle
                    if (self.listening || self.listen_change.is_some_and(|(on, _)| on))
                        && *called == local =>
                {
                    *caller
                }
                Link::Dialing(peer, _) if *caller == local && *called == peer => *called,
                Link::Closing { .. } => return Ok(()),
                _ => return Err(io::Error::other("modem connected to an unexpected station")),
            };
            let peer =
                callsign(OsStr::new(peer)).map_err(|_| io::Error::other("invalid modem peer"))?;
            let index = self.view.peer(&peer);
            self.view.select(index);
            self.view.log(index, format!("Connected at BW{width}"));
            self.link = Link::Connected(index);
            #[cfg(feature = "secure-transfer")]
            if let Some(pki) = &mut self.pki {
                if let Err(error) = pki.start(&peer, *caller == local) {
                    self.reject_pki(index, error);
                    return Ok(());
                }
                self.pki_deadline = Some(VerificationTimer::new(Instant::now()));
                self.pki_recheck_at = Some(Instant::now() + REVOCATION_REFRESH);
            }
            if self.varac.is_some() {
                self.peer_joined(index);
            } else if !self.signed_chat() {
                self.native = Some(native::Session::new(*caller == local));
            }
            let early = std::mem::take(&mut self.early_data);
            self.inbound(&early)?;
        } else if line == "DISCONNECTED" {
            if let Some(index) = self.link.window() {
                // DATA and command notices are written by separate socket tasks.
                // Keep routing the tail to this peer while the DATA socket drains.
                self.link = Link::ReceivingTail(index, Instant::now() + DATA_TAIL_WAIT);
            } else {
                self.finish_disconnect();
            }
        } else if line == "OK" {
            if let Some((value, _)) = self.listen_change.take() {
                self.listening = value;
                if !value {
                    self.early_data.clear();
                }
                self.view.log(
                    0,
                    if value {
                        "Listening enabled"
                    } else {
                        "Listening disabled"
                    },
                );
            }
        } else if line == "WRONG" {
            if self.listen_change.take().is_some() {
                self.view.log(0, "Modem rejected listen change");
            } else if matches!(self.link, Link::Dialing(..)) {
                self.view.log(0, "Modem rejected call");
                self.link = Link::Idle;
                self.early_data.clear();
            } else {
                return Err(io::Error::other("modem rejected chat command"));
            }
        } else if let Some(value) = line.strip_prefix("BUFFER ")
            && let Some((remaining, previous, deadline)) = &mut self.pending
        {
            let current: usize = value.parse().map_err(io::Error::other)?;
            let acknowledged = previous.saturating_sub(current);
            if acknowledged > 0 {
                *remaining = remaining.saturating_sub(acknowledged);
                *deadline = Instant::now() + SEND_WAIT;
                #[cfg(feature = "secure-transfer")]
                if let Some(timer) = &mut self.pki_deadline {
                    timer.progress(Instant::now());
                }
                if matches!(self.payload, Payload::File) {
                    self.files.progress();
                }
            }
            *previous = current;
            if current == 0 && *remaining == 0 {
                self.pending = None;
                match std::mem::take(&mut self.payload) {
                    Payload::File => self.files.acknowledged(),
                    Payload::Control => (),
                    Payload::Text(sequence) => {
                        let label = sequence.map_or_else(String::new, |seq| format!(" #{seq}"));
                        self.view.log(
                            self.link.window().unwrap_or(0),
                            format!("Modem acknowledged queued text{label}"),
                        );
                    }
                }
            }
        }
        Ok(())
    }

    const INCOMPLETE: &str = "Incomplete incoming record discarded.";

    fn incomplete(&self) -> bool {
        #[cfg(feature = "secure-transfer")]
        if self.pki.as_ref().is_some_and(|pki| pki.incomplete()) {
            return true;
        }
        self.decoder.incomplete()
    }

    fn delivery_unconfirmed(&self) -> bool {
        #[cfg(feature = "secure-transfer")]
        if let Some(pki) = &self.pki {
            return pki.unconfirmed();
        }
        self.native
            .as_ref()
            .map_or_else(|| self.pending.is_some(), native::Session::unconfirmed)
    }

    fn finish_disconnect(&mut self) {
        let index = self.link.window().unwrap_or(0);
        if self.incomplete() {
            self.view.log(index, Self::INCOMPLETE);
        }
        #[cfg(feature = "secure-transfer")]
        if !self.pki_rejected && self.pki.as_ref().is_some_and(|pki| pki.upgrading()) {
            self.reject_pki(
                index,
                pki_chat::Failure::Encryption(io::Error::other(
                    "call ended before the encryption upgrade completed",
                )),
            );
        }
        let peer = &self.view.windows[index].peer;
        let event = match std::mem::take(&mut self.departure) {
            Departure::TimedOut(reason) => Some(format!("{peer} timed out ({reason})")),
            Departure::Left if self.peer_present => Some(format!("{peer} left the chat")),
            Departure::Disconnected if self.peer_present => Some(format!("{peer} disconnected")),
            _ => None,
        };
        self.peer_present = false;
        let delivery_unconfirmed = self.delivery_unconfirmed();
        self.pending = None;
        self.native = None;
        self.native_rejected = false;
        if let Some(event) = event {
            self.presence_notice(index, &event);
        } else if !matches!(self.link, Link::Idle) {
            self.view.log(index, "Disconnected");
        }
        if delivery_unconfirmed {
            self.view
                .log(index, "Delivery unconfirmed. Nothing will be resent.");
        }
        if self.files.busy() {
            self.view.log(
                index,
                "File transfer ended on disconnect. Delivery may be unconfirmed.",
            );
        }
        self.files = file::Transfer::default();
        self.payload = Payload::Control;
        self.link = Link::Idle;
        self.decoder = codec::Decoder::default();
        if let Some(peer) = &mut self.varac {
            *peer = varac::Peer::default();
        }
        self.early_data.clear();
        #[cfg(feature = "secure-transfer")]
        if let Some(pki) = &mut self.pki {
            pki.reset();
            self.pki_deadline = None;
            self.pki_recheck_at = None;
            self.pki_rejected = false;
        }
    }

    #[cfg(feature = "secure-transfer")]
    fn reject_pki(&mut self, index: usize, error: pki_chat::Failure) {
        self.view
            .log(index, error.format(&self.view.windows[index].peer));
        self.pki_deadline = None;
        self.pki_recheck_at = None;
        self.pki_rejected = true;
    }

    fn inbound(&mut self, bytes: &[u8]) -> io::Result<()> {
        if self.native_rejected || self.verification_rejected() {
            return Ok(());
        }
        if let Some(index) = self.link.window() {
            if !bytes.is_empty() {
                self.files.received_bytes();
            }
            let peer = self.view.windows[index].peer.clone();
            #[cfg(feature = "secure-transfer")]
            if let Some(pki) = &mut self.pki {
                if !bytes.is_empty()
                    && let Some(timer) = &mut self.pki_deadline
                {
                    timer.progress(Instant::now());
                }
                let mut error = None;
                let decoded = self
                    .decoder
                    .push_bounded(bytes, pki.record_limit(), |record| {
                        if error.is_none() {
                            match pki.receive(record) {
                                Ok(messages) => {
                                    for message in messages {
                                        self.view.log(index, message);
                                    }
                                    pki.delivered();
                                    if let Some(seq) = pki.take_receipt() {
                                        self.view
                                            .log(index, format!("Peer received through #{seq}"));
                                    }
                                }
                                Err(failure) => error = Some(failure),
                            }
                        }
                    });
                if let Some(error) = error.or_else(|| decoded.err().map(Into::into)) {
                    self.decoder = codec::Decoder::default();
                    self.reject_pki(index, error);
                    return Ok(());
                }
                let verified = pki.verified();
                if pki.upgrading() {
                    self.pki_deadline
                        .get_or_insert_with(|| VerificationTimer::new(Instant::now()));
                } else if verified || pki.enrollment_ready() {
                    self.pki_deadline = None;
                }
                if verified {
                    self.peer_joined(index);
                }
                if let Link::ReceivingTail(_, deadline) = &mut self.link
                    && !bytes.is_empty()
                {
                    *deadline = Instant::now() + DATA_TAIL_WAIT;
                }
                return Ok(());
            }
            let mut failure = None;
            let decoded = self.decoder.push(bytes, |record| {
                if let Some(mode) = &mut self.varac {
                    if let Some(message) = mode.receive(&peer, record) {
                        self.view.log(index, message);
                    }
                } else if let Some(session) = &mut self.native
                    && failure.is_none()
                {
                    if let Some(body) = session.file_body(record) {
                        let result = self
                            .files
                            .receive(body)
                            .unwrap_or_else(|| Err(io::Error::other("unknown file record")));
                        self.view.log(
                            index,
                            result.unwrap_or_else(|error| format!("File transfer: {error}")),
                        );
                        return;
                    }
                    match session.receive(record) {
                        Ok(update) => {
                            if let Some(text) = update.text {
                                self.view.log(
                                    index,
                                    terminal::format_message(
                                        &peer,
                                        terminal::MessageProtection::Plain,
                                        &text,
                                    ),
                                );
                            }
                            if let Some(seq) = update.confirmed {
                                self.view
                                    .log(index, format!("Peer received through #{seq}"));
                            }
                        }
                        Err(error) => failure = Some(error),
                    }
                }
            });
            if let Some(error) = failure.or_else(|| decoded.err()) {
                if self.native.is_none() {
                    return Err(error);
                }
                self.view.log(index, format!("Chat v2 rejected: {error}"));
                self.native_rejected = true;
                self.decoder = codec::Decoder::default();
            }
            if let Link::ReceivingTail(_, deadline) = &mut self.link
                && !bytes.is_empty()
            {
                *deadline = Instant::now() + DATA_TAIL_WAIT;
            }
        } else if matches!(self.link, Link::Dialing(..))
            || self.listening
            || self.listen_change.is_some_and(|(on, _)| on)
        {
            if self.early_data.len() + bytes.len() > 4096 {
                return Err(io::Error::other(
                    "DATA arrived without a matching connection notice",
                ));
            }
            self.early_data.extend_from_slice(bytes);
        }
        Ok(())
    }

    fn drained(&self) -> bool {
        #[cfg(feature = "secure-transfer")]
        if !self.pki_rejected && self.pki.as_ref().is_some_and(|pki| pki.has_outbound()) {
            return false;
        }
        self.pending.is_none()
    }

    async fn close(&mut self, control: &mut Control) -> io::Result<()> {
        if matches!(self.link, Link::Connected(_)) && self.files.busy() {
            return self.abort_file(control).await;
        }
        let (command, window) = match self.link {
            Link::Idle | Link::Closing { .. } | Link::ReceivingTail(..) => return Ok(()),
            Link::Dialing(..) => ("ABORT", None),
            Link::Connected(index) => ("DISCONNECT", Some(index)),
        };
        let deadline = if self.drained() {
            request(control, command).await?;
            Some(Instant::now() + CLOSE_WAIT)
        } else {
            None
        };
        if matches!(self.link, Link::Connected(_)) {
            self.departure = Departure::Left;
        }
        self.link = Link::Closing { window, deadline };
        Ok(())
    }

    async fn abort_file(&mut self, control: &mut Control) -> io::Result<()> {
        request(control, "ABORT").await?;
        let window = self.link.window();
        self.view.log(
            window.unwrap_or(0),
            "File transfer cancelled. Delivery may be unconfirmed.",
        );
        self.files = file::Transfer::default();
        self.link = Link::Closing {
            window,
            deadline: Some(Instant::now() + CLOSE_WAIT),
        };
        Ok(())
    }

    async fn pump_outbound(
        &mut self,
        data: &mut tokio::net::tcp::OwnedWriteHalf,
    ) -> io::Result<bool> {
        if self.pending.is_some()
            || !matches!(
                self.link,
                Link::Connected(_) | Link::Closing { deadline: None, .. }
            )
        {
            return Ok(false);
        }
        if self.verification_rejected() || self.native_rejected {
            return Ok(false);
        }
        #[cfg(feature = "secure-transfer")]
        if let Some(pki) = &mut self.pki {
            let record = match pki.next() {
                Ok(Some(record)) => record,
                Ok(None) => return Ok(false),
                Err(error) => {
                    self.reject_pki(self.link.window().unwrap_or(0), error);
                    return Ok(true);
                }
            };
            timeout(HOST_WAIT, data.write_all(&record)).await??;
            self.pending = Some((record.len(), 0, Instant::now() + SEND_WAIT));
            self.payload = match pki.last_text_sequence() {
                Some(seq) => Payload::Text(Some(seq)),
                None => Payload::Control,
            };
            return Ok(true);
        }
        if let Some(record) = self.native.as_mut().and_then(native::Session::next) {
            timeout(HOST_WAIT, data.write_all(&record)).await??;
            self.pending = Some((record.len(), 0, Instant::now() + SEND_WAIT));
            self.payload = Payload::Control;
            return Ok(true);
        }
        let Some(tag) = self.native.as_ref().and_then(native::Session::tx_tag) else {
            return Ok(false);
        };
        let Some(chunk) = self.files.next_chunk(tag)? else {
            return Ok(false);
        };
        timeout(HOST_WAIT, data.write_all(chunk)).await??;
        self.pending = Some((chunk.len(), 0, Instant::now() + SEND_WAIT));
        self.payload = Payload::File;
        Ok(true)
    }

    async fn submit(
        &mut self,
        local: &str,
        control: &mut Control,
        data: &mut tokio::net::tcp::OwnedWriteHalf,
        ports: (u16, u16),
    ) -> io::Result<()> {
        let index = self.view.selected;
        let line = self.view.windows[index].draft.clone();
        if line.trim().is_empty() {
            return Ok(());
        }
        let (command, arguments) = line
            .split_once(|ch: char| ch.is_ascii_whitespace())
            .map_or((line.as_str(), ""), |(command, arguments)| {
                (command, arguments.trim())
            });
        let (option, value) = arguments
            .split_once(|ch: char| ch.is_ascii_whitespace())
            .map_or((arguments, ""), |(option, value)| (option, value.trim()));
        let encrypted = match (command, option) {
            ("/sendfile", "--encrypt") => Some((true, value)),
            ("/receivefile", "--encrypt") => Some((false, value)),
            _ => None,
        };
        if self.varac.is_some() && varac::unsupported(command) {
            self.view.log(
                index,
                "Unavailable in VarAC text mode. Use /help for text commands.",
            );
        } else if let Some((send, path)) = encrypted {
            self.encrypted_file(local, ports, control, index, send, path)
                .await?;
        } else if command == "/proof" || command == "/receipt-proof" {
            #[cfg(feature = "secure-transfer")]
            let result = self
                .pki
                .as_ref()
                .ok_or_else(|| io::Error::other("start chat with --pki"))
                .and_then(|pki| {
                    pki.export_proof(
                        &self.view.windows[index].peer,
                        Path::new(arguments),
                        command == "/receipt-proof",
                    )
                });
            #[cfg(not(feature = "secure-transfer"))]
            let result: io::Result<()> =
                Err(io::Error::other("PKI support is unavailable in this build"));
            let status = match result {
                Ok(()) if command == "/receipt-proof" => {
                    format!("Saved signed receipt to {arguments}")
                }
                Ok(()) => format!("Saved signed message to {arguments}"),
                Err(error) => format!("Proof export failed: {error}"),
            };
            self.view.log(index, status);
        } else if command == "/sendfile" {
            let path = arguments;
            let result = if self.signed_chat() {
                Err(io::Error::other(
                    "signed chat accepts only signed messages. Use a dedicated encrypted file session for files.",
                ))
            } else if path.is_empty() || path.starts_with("--") {
                Err(io::Error::other(
                    "use /sendfile PATH or /sendfile --encrypt PATH",
                ))
            } else if matches!(self.link, Link::Connected(active) if index == active) {
                if self.peer_present {
                    self.files.offer(Path::new(path))
                } else {
                    Err(io::Error::other("wait for Chat v2 ready"))
                }
            } else {
                Err(io::Error::other("select the connected peer to send a file"))
            };
            self.view.log(
                index,
                result.unwrap_or_else(|error| format!("File offer failed: {error}")),
            );
        } else if line == "/accept 1" || line.starts_with("/accept 1 ") {
            let path = line["/accept 1".len()..].trim();
            let result = if matches!(self.link, Link::Connected(active) if index == active) {
                self.files
                    .accept((!path.is_empty()).then(|| Path::new(path)))
            } else {
                Err(io::Error::other(
                    "select the connected peer to accept a file",
                ))
            };
            self.view.log(
                index,
                result.unwrap_or_else(|error| format!("File acceptance failed: {error}")),
            );
        } else if line.starts_with('/') && !line.starts_with("//") {
            let args: Vec<_> = line.split_ascii_whitespace().collect();
            match args.as_slice() {
                ["/help"] => {
                    let help = if self.varac.is_some() {
                        varac::HELP
                    } else {
                        HELP
                    };
                    for line in help.lines().skip(4) {
                        self.view.log(index, line);
                    }
                }
                ["/status"] => self.view.log(index, self.status()),
                ["/who"] => self.who(local, index),
                ["/ack"] => self.receipt(index),
                ["/encrypt"] => self.request_chat_encryption(index),
                ["/cert", arguments @ ..] => self.certificate_command(index, arguments),
                ["/transfers"] => {
                    let status = self.files.status();
                    let status = match self
                        .native
                        .as_ref()
                        .and_then(|session| self.decoder.partial_file_body(session))
                    {
                        Some((received, length)) => {
                            format!("{status} | {received} / {length} Base64 bytes received")
                        }
                        None => status,
                    };
                    self.view.log(index, status);
                }
                ["/reject", "1"] if matches!(self.link, Link::Connected(active) if active == index) =>
                {
                    let result = self.files.reject();
                    self.view
                        .log(index, result.unwrap_or_else(|error| error.to_string()));
                }
                ["/cancel", "1"]
                    if self.files.busy()
                        && matches!(self.link, Link::Connected(active) if active == index) =>
                {
                    if let Some(message) = self.files.cancel_at_record_boundary() {
                        self.view.log(index, message);
                    } else {
                        self.abort_file(control).await?;
                    }
                }
                ["/window", number] => {
                    if let Ok(window) = number.parse::<usize>()
                        && window < self.view.windows.len()
                    {
                        self.view.select(window);
                    } else {
                        self.view.log(index, "No such window");
                    }
                }
                ["/connect", peer]
                    if matches!(self.link, Link::Idle) && self.listen_change.is_none() =>
                {
                    match callsign(OsStr::new(peer)) {
                        Ok(peer) if peer != local => {
                            request(control, &format!("CONNECT {local} {peer}")).await?;
                            self.view.log(index, format!("Calling {peer}"));
                            self.link = Link::Dialing(peer, Instant::now() + LINK_WAIT);
                        }
                        _ => self.view.log(index, "Enter a valid remote callsign"),
                    }
                }
                ["/listen", value @ ("on" | "off")]
                    if matches!(self.link, Link::Idle) && self.listen_change.is_none() =>
                {
                    let on = *value == "on";
                    request(control, if on { "LISTEN ON" } else { "LISTEN OFF" }).await?;
                    self.listen_change = Some((on, Instant::now() + HOST_WAIT));
                }
                ["/disconnect"] => self.close(control).await?,
                ["/quit"] => {
                    self.quitting = true;
                    self.close(control).await?;
                }
                ["/connect", _] | ["/listen", _] => self.view.log(
                    index,
                    "Call and listen changes require an idle modem and valid arguments",
                ),
                _ => self
                    .view
                    .log(index, "Unknown command or invalid arguments. See /help."),
            }
        } else {
            if !matches!(self.link, Link::Connected(active) if active == index)
                || self.pending.is_some()
                || self.files.busy()
            {
                self.view.log(index, "Text kept as draft. Select the connected peer and wait for the transmit queue.");
                return Ok(());
            }
            let text = if line.starts_with("//") {
                &line[1..]
            } else {
                &line
            };
            #[cfg(feature = "secure-transfer")]
            let signed = if let Some(pki) = &mut self.pki {
                if let Err(error) = pki.send_text(text) {
                    self.view.log(index, error.format(local));
                    return Ok(());
                }
                self.view.log(index, pki.format_message(local, text));
                true
            } else {
                false
            };
            #[cfg(not(feature = "secure-transfer"))]
            let signed = false;
            if !signed {
                let encoded = if self.varac.is_some() {
                    varac::encode(text)
                } else {
                    self.native
                        .as_mut()
                        .filter(|_| self.peer_present)
                        .ok_or_else(|| {
                            io::Error::other("Text kept as draft. Wait for Chat v2 ready.")
                        })
                        .and_then(|session| session.send_text(text))
                };
                match encoded {
                    Ok(bytes) => {
                        timeout(HOST_WAIT, data.write_all(&bytes)).await??;
                        self.pending = Some((bytes.len(), 0, Instant::now() + SEND_WAIT));
                        self.payload =
                            Payload::Text(self.native.as_ref().map(native::Session::sent));
                        self.view.log(
                            index,
                            terminal::format_message(
                                local,
                                terminal::MessageProtection::Plain,
                                text,
                            ),
                        );
                    }
                    Err(error) => {
                        self.view.log(index, error.to_string());
                        return Ok(());
                    }
                }
            }
        }
        self.view.windows[index].draft.clear();
        if self.history.len() == 100 {
            self.history.pop_front();
        }
        self.history.push_back(line);
        self.recall = None;
        Ok(())
    }

    async fn encrypted_file(
        &mut self,
        _local: &str,
        _ports: (u16, u16),
        _control: &mut Control,
        index: usize,
        _send: bool,
        _path: &str,
    ) -> io::Result<()> {
        #[cfg(not(feature = "secure-transfer"))]
        self.view.log(
            index,
            "This build does not support encrypted file transfer.",
        );
        #[cfg(feature = "secure-transfer")]
        {
            let Some(config) = &self.secure_config else {
                self.view.log(
                    index,
                    "Start chat with --secure-config FILE to use encryption.",
                );
                return Ok(());
            };
            if _path.is_empty()
                || _path == "-"
                || self.secure_job.is_some()
                || self.listen_change.is_some()
                || self.files.busy()
                || !matches!(self.link, Link::Idle | Link::Connected(_))
            {
                self.view.log(
                    index,
                    "Use a file path when the modem is idle or connected.",
                );
                return Ok(());
            }
            let peer = self
                .link
                .window()
                .map(|window| self.view.windows[window].peer.as_str());
            match crate::secure_cli::ChatTransfer::prepare(
                _send,
                config,
                _path.into(),
                _local,
                peer,
                _ports,
            ) {
                Ok(job) => {
                    self.close(_control).await?;
                    self.secure_job = Some(job);
                    self.view
                        .log(index, "Handing off to the encrypted session.");
                }
                Err(error) => self
                    .view
                    .log(index, format!("Encrypted transfer setup failed: {error}")),
            }
        }
        Ok(())
    }

    fn signed_chat(&self) -> bool {
        #[cfg(feature = "secure-transfer")]
        return self.pki.is_some();
        #[cfg(not(feature = "secure-transfer"))]
        false
    }

    fn certificate_command(&mut self, index: usize, _arguments: &[&str]) {
        #[cfg(feature = "secure-transfer")]
        {
            let Some(pki) = &mut self.pki else {
                self.view
                    .log(index, "Start both clients with --pki FILE --enroll.");
                return;
            };
            if !matches!(self.link, Link::Connected(active) if active == index) {
                self.view
                    .log(index, "Select the connected peer to use /cert.");
                return;
            }
            let result = match _arguments {
                ["offer"] | ["offer", "--encrypt"] => pki
                    .offer_certificate(_arguments.len() == 2)
                    .map(|()| vec!["Public certificate offer queued.".into()]),
                ["inspect"] => pki.inspect_certificate(),
                ["accept", fingerprints @ ..] => {
                    let (replace, fingerprints) = match fingerprints {
                        ["replace", rest @ ..] => (true, rest),
                        _ => (false, fingerprints),
                    };
                    pki.accept_certificate(replace, fingerprints).map(|()| {
                        vec![
                            "Certificates saved to the shared PKI profile.".into(),
                            "Reconnect with --pki to verify the peer in chat.".into(),
                        ]
                    })
                }
                _ => Err(io::Error::other(
                    "use /cert offer [--encrypt], /cert inspect, or /cert accept [replace] SIGNING [ENCRYPTION]",
                )),
            };
            match result {
                Ok(lines) => {
                    for line in lines {
                        self.view.log(index, line);
                    }
                }
                Err(error) => self
                    .view
                    .log(index, format!("Certificate command failed: {error}")),
            }
        }
        #[cfg(not(feature = "secure-transfer"))]
        self.view.log(
            index,
            "Certificate enrollment requires a PKI-enabled build.",
        );
    }

    fn request_chat_encryption(&mut self, index: usize) {
        if !matches!(self.link, Link::Connected(active) if active == index) {
            self.view
                .log(index, "Select the connected peer to use /encrypt.");
            return;
        }
        #[cfg(feature = "secure-transfer")]
        if let Some(pki) = &mut self.pki {
            match pki.request_encryption() {
                Ok(message) => {
                    self.pki_deadline
                        .get_or_insert_with(|| VerificationTimer::new(Instant::now()));
                    self.view.log(index, message);
                }
                Err(error @ pki_chat::Failure::Input(_)) => {
                    self.view
                        .log(index, error.format(&self.view.windows[index].peer));
                }
                Err(error) => self.reject_pki(index, error),
            }
            return;
        }
        self.view
            .log(index, "Start chat with --pki to use /encrypt.");
    }

    fn detach_when_idle(&self) -> bool {
        let detach = self.quitting;
        #[cfg(feature = "secure-transfer")]
        let detach = detach || self.secure_job.is_some();
        detach && matches!(self.link, Link::Idle)
    }
}

async fn request(control: &mut Control, command: &str) -> io::Result<()> {
    timeout(HOST_WAIT, control.request(command)).await?
}

#[cfg(feature = "secure-transfer")]
async fn reset_after_failed_transfer(
    control: &mut Control,
    data: &mut TcpStream,
) -> io::Result<()> {
    timeout(HOST_WAIT, async {
        control.request("ABORT").await?;
        let (mut acknowledged, mut disconnected) = (false, false);
        while !acknowledged || !disconnected {
            match control.line().await?.as_str() {
                "OK" => acknowledged = true,
                "DISCONNECTED" => disconnected = true,
                "WRONG" => return Err(io::Error::other("modem rejected transfer reset")),
                _ => {}
            }
        }
        control.command("LISTEN OFF").await?;
        // The command and DATA streams are independent. Discard bytes already
        // queued by the abandoned transfer before resuming chat.
        let mut buffer = [0; 4096];
        while let Ok(result) = timeout(DATA_TAIL_WAIT, data.read(&mut buffer)).await {
            if result? == 0 {
                return Err(io::Error::other("modem DATA port closed after transfer"));
            }
        }
        Ok(())
    })
    .await?
}

async fn chat(
    local: &str,
    ports: (u16, u16),
    _secure_config: Option<OsString>,
    _pki_config: Option<OsString>,
    _encrypt: bool,
    _enroll: bool,
    (varac, bandwidth): (bool, Option<&'static str>),
) -> io::Result<()> {
    #[cfg(feature = "secure-transfer")]
    let station = if let Some(path) = _pki_config {
        let pki = crate::pki::Pki::load(Path::new(&path))?;
        if pki.callsign() != local {
            return Err(io::Error::other(
                "chat callsign does not match shared PKI configuration",
            ));
        }
        if bandwidth.is_some() && !pki.strict_chat() {
            return Err(io::Error::other(
                "--bandwidth requires an experimental strict chat profile",
            ));
        }
        if pki.strict_chat() {
            if _enroll || _secure_config.is_some() {
                return Err(io::Error::other(
                    "strict chat cannot use enrollment or file-transfer credentials",
                ));
            }
            pki.check()?;
        }
        Some(pki_chat::Session::new(pki, _encrypt, _enroll))
    } else {
        None
    };
    // A station launched with an explicit strict trust store may not
    // silently switch native chat to a legacy profile or plain mode.
    #[cfg(feature = "experimental-pq-chat")]
    let strict_selected = station.as_ref().is_some_and(pki_chat::Session::strict_chat);
    #[cfg(not(feature = "experimental-pq-chat"))]
    let strict_selected = false;
    if !varac && !strict_selected && std::env::var_os("LINKWISE_PQ_STATE").is_some() {
        return Err(io::Error::other(
            "LINKWISE_PQ_STATE requires strict native chat",
        ));
    }
    let (command_port, data_port) = ports;
    let (control, data) = timeout(HOST_WAIT, async {
        tokio::try_join!(
            TcpStream::connect((Ipv4Addr::LOCALHOST, command_port)),
            TcpStream::connect((Ipv4Addr::LOCALHOST, data_port)),
        )
    })
    .await?
    .map_err(|error| io::Error::other(format!("cannot attach to local modem: {error}")))?;
    let mut control = Control::new(control);
    let mut state = Chat::new();
    state.bandwidth = bandwidth.unwrap_or("500");
    if varac {
        state.varac = Some(varac::Peer::default());
    }
    #[cfg(feature = "secure-transfer")]
    {
        state.secure_config = _secure_config;
        state.pki = station;
        let mut data = data;
        while !state.quitting {
            data = attached(local, ports, &mut state, &mut control, data).await?;
            let Some(job) = state.secure_job.take() else {
                return Ok(());
            };
            if state.quitting {
                return Ok(());
            }
            println!("Linkwise encrypted file transfer in progress.");
            let status = match job.run(&mut control, &mut data).await {
                Ok(()) => "Encrypted file transfer complete.".into(),
                Err(error) => {
                    reset_after_failed_transfer(&mut control, &mut data)
                        .await
                        .map_err(|reset| {
                            io::Error::other(format!(
                                "Encrypted file transfer failed: {error}. Modem reset failed: {reset}"
                            ))
                        })?;
                    format!("Encrypted file transfer failed: {error}")
                }
            };
            state.view.log(state.view.selected, status);
            state.listening = false;
        }
        Ok(())
    }
    #[cfg(not(feature = "secure-transfer"))]
    attached(local, ports, &mut state, &mut control, data)
        .await
        .map(|_| ())
}

async fn attached(
    local: &str,
    ports: (u16, u16),
    chat: &mut Chat,
    control: &mut Control,
    data: TcpStream,
) -> io::Result<TcpStream> {
    // A lost host socket can end the terminal without any DISCONNECTED notice.
    match terminal_session(local, ports, chat, control, data).await {
        Err(error) if chat.incomplete() => Err(io::Error::new(
            error.kind(),
            format!("{error}. {}", Chat::INCOMPLETE),
        )),
        result => result,
    }
}

async fn terminal_session(
    local: &str,
    ports: (u16, u16),
    chat: &mut Chat,
    control: &mut Control,
    data: TcpStream,
) -> io::Result<TcpStream> {
    timeout(HOST_WAIT, async {
        for command in [format!("MYCALL {local}"), "P2P SESSION".into(), format!("BW{}",chat.bandwidth), "LISTEN OFF".into()] {
            control.command(&command).await?;
        }
        Ok::<_, io::Error>(())
    }).await.map_err(|_| io::Error::other("modem attachment timed out; check if it is occupied or awaiting a waveform peer"))?
        .map_err(|error| io::Error::other(format!("modem setup failed; check callsign, bandwidth, and whether another client owns it: {error}")))?;

    let _terminal = Terminal::enter()?;
    let (mut read, mut write) = data.into_split();
    let mut buffer = [0; 4096];
    let mut tick = interval(Duration::from_millis(25));
    tick.set_missed_tick_behavior(tokio::time::MissedTickBehavior::Skip);
    chat.view.log(
        0,
        "Attached to Linkwise modem. Use /connect CALL or /listen on.",
    );
    if chat.varac.is_some() {
        chat.view.log(
            0,
            "VarAC text mode. Use a regular BW500 channel. No automatic QSY.",
        );
        chat.view.log(
            0,
            "Call with /connect CALL or allow incoming calls with /listen on.",
        );
    }
    chat.view.draw(local, &chat.status())?;
    loop {
        let redraw = tokio::select! {
            biased;
            line = control.line() => {
                let line = line.map_err(|error| {
                    if chat.delivery_unconfirmed() {
                        io::Error::other(format!("{error}; delivery unconfirmed"))
                    } else {
                        error
                    }
                })?;
                chat.notice(local, &line)?;
                true
            }
            size = read.read(&mut buffer) => {
                let size = size?;
                if size == 0 {
                    return Err(io::Error::other("modem DATA port closed; delivery may be unconfirmed"));
                }
                chat.inbound(&buffer[..size])?;
                true
            }
            _ = tick.tick() => {
                let now = Instant::now();
                let mut redraw = chat.varac.as_mut().is_some_and(|mode| mode.expire(now));
                #[cfg(feature = "secure-transfer")]
                if chat.pki_recheck_at.is_some_and(|deadline| now >= deadline)
                    && let Link::Connected(index) = chat.link
                    && let Some(pki) = &mut chat.pki
                {
                    chat.pki_recheck_at = Some(now + REVOCATION_REFRESH);
                    if let Err(error) = pki.refresh_revocation() {
                        chat.reject_pki(index, error);
                        redraw = true;
                    }
                }
                #[cfg(feature = "secure-transfer")]
                if chat.pki_deadline.as_ref().is_some_and(|timer| timer.expired(now))
                    && let Some(index) = chat.link.window()
                {
                    let upgrading = chat.pki.as_ref().is_some_and(|pki| pki.upgrading());
                    let (reason, error) = if upgrading {
                        ("encryption upgrade", pki_chat::Failure::Encryption(io::Error::other("encryption upgrade timed out")))
                    } else {
                        ("peer verification", io::Error::other("peer authentication timed out").into())
                    };
                    chat.departure = Departure::TimedOut(reason);
                    chat.reject_pki(index, error);
                    redraw = true;
                }
                if let Link::Connected(index) = chat.link
                    && chat.native.as_ref().is_some_and(|s| s.expired(now))
                {
                    chat.view.log(index, "Chat v2 negotiation timed out.");
                    chat.native_rejected = true;
                    redraw = true;
                }
                if chat.expired_call(now) {
                    chat.close(control).await?;
                    redraw = true;
                }
                if matches!(chat.link, Link::ReceivingTail(_, deadline) if now >= deadline) {
                    chat.finish_disconnect();
                    redraw = true;
                }
                if matches!(chat.link, Link::Closing { deadline: Some(deadline), .. } if now >= deadline) {
                    let _ = request(control, "ABORT").await;
                    return Err(io::Error::other("disconnect timed out; delivery may be unconfirmed"));
                }
                if chat.drained() && let Link::Closing { ref mut deadline, .. } = chat.link
                    && deadline.is_none()
                {
                    request(control, "DISCONNECT").await?;
                    *deadline = Some(Instant::now() + CLOSE_WAIT);
                    redraw = true;
                }
                if chat.listen_change.is_some_and(|(_, deadline)| now >= deadline) {
                    return Err(io::Error::other("modem did not acknowledge listen change"));
                }
                if chat.transmit_timed_out(now) {
                    chat.departure = Departure::TimedOut("no transmit acknowledgments");
                    request(control, "ABORT").await?;
                    chat.link = Link::Closing {
                        window: chat.link.window(),
                        deadline: Some(Instant::now() + CLOSE_WAIT),
                    };
                    redraw = true;
                }
                if chat.files.expired(now) && matches!(chat.link, Link::Connected(_)) {
                    chat.view.log(chat.link.window().unwrap_or(0), "File transfer timed out.");
                    chat.abort_file(control).await?;
                    redraw = true;
                }
                // The Unix level-triggered reader needs a positive timeout.
                // Bound each batch so modem traffic still gets a turn during
                // a long paste. Never batch past a submitted line or exit.
                for _ in 0..64 {
                    if !event::poll(Duration::from_millis(1))? {
                        break;
                    }
                    match event::read()? {
                        Event::Key(key) if key.kind != KeyEventKind::Release => {
                            redraw = true;
                            let window = &mut chat.view.windows[chat.view.selected];
                            match key.code {
                                KeyCode::Char('c') if key.modifiers.contains(KeyModifiers::CONTROL) => {
                                    chat.quitting = true;
                                    chat.close(control).await?;
                                    break;
                                }
                                KeyCode::Char('u') if key.modifiers.contains(KeyModifiers::CONTROL) => {
                                    window.draft.clear();
                                    chat.recall = None;
                                }
                                KeyCode::Char(ch) if key.modifiers.contains(KeyModifiers::ALT) => {
                                    if let Some(index) = ch.to_digit(10) {
                                        chat.view.select(index as usize);
                                        chat.recall = None;
                                    }
                                }
                                KeyCode::Char(ch) if !ch.is_control() && !key.modifiers.contains(KeyModifiers::CONTROL) => {
                                    if window.draft.len() + ch.len_utf8() <= 4 * codec::MAX_TEXT {
                                        window.draft.push(ch);
                                        chat.recall = None;
                                    }
                                }
                                KeyCode::Backspace => { window.draft.pop(); chat.recall = None; }
                                KeyCode::PageUp => chat.view.page(true)?,
                                KeyCode::PageDown => chat.view.page(false)?,
                                KeyCode::Up if !chat.history.is_empty() => {
                                    let index = chat.recall.unwrap_or(chat.history.len()).saturating_sub(1);
                                    window.draft.clone_from(&chat.history[index]);
                                    chat.recall = Some(index);
                                }
                                KeyCode::Down if chat.recall.is_some() => {
                                    let index = chat.recall.unwrap() + 1;
                                    if let Some(value) = chat.history.get(index) {
                                        window.draft.clone_from(value);
                                        chat.recall = Some(index);
                                    } else {
                                        window.draft.clear();
                                        chat.recall = None;
                                    }
                                }
                                KeyCode::Enter if !chat.quitting => {
                                    chat.submit(local, control, &mut write, ports).await?;
                                    break;
                                }
                                _ => {}
                            }
                        }
                        Event::Resize(..) => redraw = true,
                        _ => {}
                    }
                }
                redraw
            }
        };
        if chat.detach_when_idle() {
            return read.reunite(write).map_err(io::Error::other);
        }
        if (chat.native_rejected || chat.verification_rejected())
            && let Link::Connected(index) = chat.link
        {
            let command = if chat.pending.is_none() {
                "DISCONNECT"
            } else {
                "ABORT"
            };
            request(control, command).await?;
            chat.link = Link::Closing {
                window: Some(index),
                deadline: Some(Instant::now() + CLOSE_WAIT),
            };
        }
        if chat.files.needs_abort() && matches!(chat.link, Link::Connected(_)) {
            chat.abort_file(control).await?;
        }
        let pumped = chat.pump_outbound(&mut write).await?;
        if let Link::Connected(index) = chat.link
            && !chat.peer_present
            && chat.pending.is_none()
            && chat.native.as_ref().is_some_and(|s| s.ready())
        {
            chat.peer_joined(index);
            chat.view.log(index, "Chat v2 ready");
        }
        if redraw || pumped {
            chat.view.draw(local, &chat.status())?;
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[cfg(feature = "secure-transfer")]
    #[test]
    fn paced_verification_needs_real_progress_and_keeps_an_absolute_deadline() {
        let start = Instant::now();
        let at = |seconds| start + Duration::from_secs(seconds);
        let mut timer = VerificationTimer::new(start);
        assert!(!timer.expired(at(91)));
        timer.progress(at(60));
        timer.progress(at(150));
        assert!(!timer.expired(at(207)));
        assert!(timer.expired(at(270)));
        timer.progress(at(271));
        assert!(timer.expired(at(271)));

        let mut timer = VerificationTimer::new(start);
        for t in (60..=1800).step_by(60) {
            timer.progress(at(t));
        }
        assert!(!timer.expired(at(1799)));
        assert!(timer.expired(at(1800)));

        let mut chat = Chat::new();
        chat.pki_deadline = Some(VerificationTimer::new(start));
        chat.pending = Some((8, 8, at(120)));
        chat.notice("AA1AA", "BUFFER 8").unwrap();
        assert_eq!(chat.pki_deadline.as_ref().unwrap().idle, at(120));
        chat.notice("AA1AA", "BUFFER 4").unwrap();
        assert!(chat.pki_deadline.as_ref().unwrap().idle >= at(120));
    }

    #[test]
    fn final_data_after_disconnect_stays_with_the_old_peer() {
        let mut chat = Chat::new();
        chat.listening = true;
        chat.varac = Some(varac::Peer::default());
        chat.notice("KN6MQS", "CONNECTED BB2BB KN6MQS 500").unwrap();
        chat.inbound(b"5 he").unwrap();
        chat.notice("KN6MQS", "DISCONNECTED").unwrap();
        assert!(matches!(chat.link, Link::ReceivingTail(1, _)));
        chat.inbound(b"llo").unwrap();
        assert!(chat.early_data.is_empty());
        chat.finish_disconnect();
        chat.notice("KN6MQS", "CONNECTED CC3CC KN6MQS 500").unwrap();
        assert!(matches!(chat.link, Link::Connected(2)));
        chat.inbound(b"5 world").unwrap();
    }

    #[test]
    fn who_labels_an_unsigned_peer_as_connected() {
        let mut chat = Chat::new();
        chat.listening = true;
        chat.varac = Some(varac::Peer::default());
        chat.notice("KN6MQS", "CONNECTED BB2BB KN6MQS 500").unwrap();
        chat.who("KN6MQS", 0);
        assert_eq!(
            chat.view.windows[0].scrollback().back().unwrap(),
            "Peer: BB2BB (connected)"
        );
    }

    #[test]
    fn only_acknowledgement_progress_extends_the_send_deadline() {
        let mut chat = Chat::new();
        let initial = Instant::now();
        chat.pending = Some((20, 0, initial));
        chat.notice("KN6MQS", "BUFFER 20").unwrap();
        chat.notice("KN6MQS", "BUFFER 20").unwrap();
        assert_eq!(chat.pending, Some((20, 20, initial)));
        chat.notice("KN6MQS", "BUFFER 10").unwrap();
        let (remaining, queued, resumed) = chat.pending.unwrap();
        assert_eq!((remaining, queued), (10, 10));
        assert!(resumed >= initial + SEND_WAIT);
        chat.notice("KN6MQS", "BUFFER 0").unwrap();
        assert!(chat.pending.is_none());
    }

    #[test]
    fn presence_distinguishes_idle_time_from_transmit_timeout() {
        let mut chat = Chat::new();
        chat.listening = true;
        chat.varac = Some(varac::Peer::default());
        chat.notice("KN6MQS", "CONNECTED BB2BB KN6MQS 500").unwrap();
        let now = Instant::now();
        assert!(!chat.transmit_timed_out(now + SEND_WAIT));
        chat.pending = Some((10, 10, now));
        assert!(chat.transmit_timed_out(now));
        chat.departure = Departure::TimedOut("no transmit acknowledgments");
        assert!(!chat.transmit_timed_out(now));
        chat.notice("KN6MQS", "DISCONNECTED").unwrap();
        chat.finish_disconnect();
        chat.notice("KN6MQS", "DISCONNECTED").unwrap();

        for index in [0, 1] {
            let lines = chat.view.windows[index].scrollback();
            assert_eq!(
                lines
                    .iter()
                    .filter(|line| line.ends_with("BB2BB joined the chat"))
                    .count(),
                1
            );
            assert_eq!(
                lines
                    .iter()
                    .filter(|line| line.ends_with("BB2BB timed out (no transmit acknowledgments)"))
                    .count(),
                1
            );
        }
        assert!(!chat.peer_present);
        assert!(
            chat.view.windows[1]
                .scrollback()
                .iter()
                .any(|line| line.starts_with("Delivery unconfirmed."))
        );
    }

    #[test]
    fn unanswered_call_names_the_peer_in_status() {
        let mut chat = Chat::new();
        let deadline = Instant::now() + LINK_WAIT;
        chat.link = Link::Dialing("BB2BB".into(), deadline);
        assert!(!chat.expired_call(deadline - Duration::from_secs(1)));
        assert!(chat.expired_call(deadline));
        assert!(
            chat.view.windows[0].scrollback()[0].ends_with("BB2BB timed out (call unanswered)")
        );
    }
}
