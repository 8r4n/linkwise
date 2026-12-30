//! A separate, owner-bound KISS data channel for an already admitted stream.
//! Only the public KISS data command is supported. Payloads are opaque.
//! The enclosing station authenticates the stream and retains all RF policy.

use super::session::Identity;
use std::{io, mem, time::Duration};
use tokio::{
    io::{AsyncRead, AsyncReadExt, AsyncWrite, AsyncWriteExt},
    sync::{mpsc, watch},
    time::timeout,
};

const FEND: u8 = 0xc0;
const FESC: u8 = 0xdb;
const TFEND: u8 = 0xdc;
const TFESC: u8 = 0xdd;
const WRITE_TIMEOUT: Duration = Duration::from_secs(5);

/// Linkwise resource limit, excluding the port/command octet and delimiters.
pub const MAX_PAYLOAD: usize = 2048;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Access {
    /// Only the station may supply frames.
    ReceiveOnly,
    /// Permit the host to submit frames for separate policy evaluation.
    Duplex,
}

/// One data frame tagged locally with the admitting session. The identity
/// never appears on the KISS wire. Avoid logging the payload.
pub struct Frame {
    identity: Identity,
    port: u8,
    payload: Vec<u8>,
}

fn validate(identity: Identity, port: u8) -> io::Result<()> {
    if identity.owner.is_nil() || identity.epoch.is_nil() || port > 15 {
        return Err(io::Error::new(
            io::ErrorKind::InvalidInput,
            "KISS requires an owner, epoch and four-bit port",
        ));
    }
    Ok(())
}

impl Frame {
    pub fn new(identity: Identity, port: u8, payload: &[u8]) -> io::Result<Self> {
        validate(identity, port)?;
        if !(1..=MAX_PAYLOAD).contains(&payload.len()) {
            return Err(io::Error::new(
                io::ErrorKind::InvalidInput,
                "invalid KISS payload length",
            ));
        }
        Ok(Self {
            identity,
            port,
            payload: payload.to_vec(),
        })
    }

    pub fn identity(&self) -> Identity {
        self.identity
    }

    pub fn port(&self) -> u8 {
        self.port
    }

    pub fn payload(&self) -> &[u8] {
        &self.payload
    }
}

#[derive(PartialEq, Eq)]
enum State {
    Start,
    Header,
    Payload,
    Closed,
}

/// Single-use attachment. Never share its input with command or DATA parsing.
pub struct Channel {
    identity: Identity,
    port: u8,
    access: Access,
    state: State,
    escaped: bool,
    payload: Vec<u8>,
}

impl Channel {
    pub fn new(identity: Identity, port: u8, access: Access) -> io::Result<Self> {
        validate(identity, port)?;
        Ok(Self {
            identity,
            port,
            access,
            state: State::Start,
            escaped: false,
            payload: Vec::new(),
        })
    }

    fn check(&self, identity: Identity) -> io::Result<()> {
        if self.state == State::Closed {
            return Err(io::Error::new(
                io::ErrorKind::NotConnected,
                "KISS channel closed",
            ));
        }
        if self.identity != identity {
            return Err(io::Error::new(
                io::ErrorKind::PermissionDenied,
                "wrong KISS owner or epoch",
            ));
        }
        Ok(())
    }

    /// Encode one station-to-host data frame. Escape the port byte too.
    pub fn encode(&self, frame: &Frame) -> io::Result<Vec<u8>> {
        self.check(frame.identity)?;
        if frame.port != self.port {
            return Err(io::Error::new(
                io::ErrorKind::PermissionDenied,
                "wrong KISS port",
            ));
        }
        let mut wire = Vec::with_capacity(2 * frame.payload.len() + 4);
        wire.push(FEND);
        for b in std::iter::once(self.port << 4).chain(frame.payload.iter().copied()) {
            match b {
                FEND => wire.extend([FESC, TFEND]),
                FESC => wire.extend([FESC, TFESC]),
                _ => wire.push(b),
            }
        }
        wire.push(FEND);
        Ok(wire)
    }

    /// Decode bytes from one admitted host. Emit each complete frame once.
    /// A framing or sink error retires this channel. Do not replay the chunk,
    /// since earlier frames in it may already have been delivered.
    pub fn push(
        &mut self,
        identity: Identity,
        input: &[u8],
        mut emit: impl FnMut(Frame) -> io::Result<()>,
    ) -> io::Result<()> {
        self.check(identity)?;
        for &byte in input {
            if let Err(error) = self.byte(byte, &mut emit) {
                self.state = State::Closed;
                self.payload.clear();
                return Err(error);
            }
        }
        Ok(())
    }

    fn byte(&mut self, byte: u8, emit: &mut impl FnMut(Frame) -> io::Result<()>) -> io::Result<()> {
        use io::ErrorKind::{InvalidData, PermissionDenied, Unsupported};
        if self.access == Access::ReceiveOnly {
            return Err(io::Error::new(PermissionDenied, "KISS host input disabled"));
        }
        let b = if self.escaped {
            self.escaped = false;
            match byte {
                TFEND => FEND,
                TFESC => FESC,
                _ => return Err(io::Error::new(InvalidData, "invalid KISS escape")),
            }
        } else if byte == FEND {
            if self.state == State::Payload {
                if self.payload.is_empty() {
                    return Err(io::Error::new(InvalidData, "empty KISS frame"));
                }
                emit(Frame {
                    identity: self.identity,
                    port: self.port,
                    payload: mem::take(&mut self.payload),
                })?;
            }
            self.state = State::Header;
            return Ok(());
        } else if self.state == State::Start {
            return Err(io::Error::new(
                InvalidData,
                "missing initial KISS delimiter",
            ));
        } else if byte == FESC {
            self.escaped = true;
            return Ok(());
        } else {
            byte
        };
        if self.state == State::Header {
            if b & 15 != 0 {
                return Err(io::Error::new(Unsupported, "unsupported KISS command"));
            }
            if b >> 4 != self.port {
                return Err(io::Error::new(PermissionDenied, "wrong KISS port"));
            }
            self.state = State::Payload;
        } else {
            if self.payload.len() == MAX_PAYLOAD {
                return Err(io::Error::new(InvalidData, "oversized KISS frame"));
            }
            self.payload.push(b);
        }
        Ok(())
    }

    /// Retire the attachment even on truncated input. No bytes cross epochs.
    pub fn close(&mut self) -> io::Result<()> {
        let partial = self.state == State::Payload || self.escaped;
        self.state = State::Closed;
        self.escaped = false;
        self.payload.clear();
        if partial {
            return Err(io::Error::new(
                io::ErrorKind::UnexpectedEof,
                "partial KISS frame",
            ));
        }
        Ok(())
    }

    /// Serve a pre-associated stream using fresh bounded queues for this epoch.
    /// Any change to the admission watch (including publisher loss) cancels
    /// the stream, even during a blocked write. Consumers must check the frame's
    /// identity again when dequeuing and perform independent station admission.
    pub async fn serve<S>(
        mut self,
        mut stream: S,
        mut active: watch::Receiver<Option<Identity>>,
        to_station: mpsc::Sender<Frame>,
        mut to_host: mpsc::Receiver<Frame>,
    ) -> io::Result<()>
    where
        S: AsyncRead + AsyncWrite + Unpin,
    {
        use io::ErrorKind::{BrokenPipe, PermissionDenied, TimedOut, WouldBlock};
        let revoked = || io::Error::new(PermissionDenied, "KISS admission ended");
        if self.state != State::Start {
            return Err(io::Error::new(
                io::ErrorKind::InvalidInput,
                "KISS stream requires a fresh channel",
            ));
        }
        if *active.borrow() != Some(self.identity) {
            return Err(revoked());
        }
        let closed = || io::Error::new(BrokenPipe, "KISS queue closed");
        let mut buf = [0; 1024];
        loop {
            tokio::select! {
                biased;
                _ = active.changed() => return Err(revoked()),
                _ = to_station.closed() => return Err(closed()),
                result = async {
                    tokio::select! {
                        count = stream.read(&mut buf) => {
                            let count = count?;
                            if count == 0 {
                                return Ok(false);
                            }
                            self.push(self.identity, &buf[..count], |frame| {
                                to_station.try_send(frame).map_err(|error| match error {
                                    mpsc::error::TrySendError::Closed(_) => closed(),
                                    mpsc::error::TrySendError::Full(_) => io::Error::new(WouldBlock, "KISS queue full"),
                                })
                            })?;
                        }
                        frame = to_host.recv() => {
                            let wire = self.encode(&frame.ok_or_else(closed)?)?;
                            timeout(WRITE_TIMEOUT, stream.write_all(&wire))
                                .await.map_err(|_| io::Error::new(TimedOut, "KISS write expired"))??;
                        }
                    }
                    Ok::<_, io::Error>(true)
                } => if !result? { return self.close(); }
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::ErrorKind;
    use tokio::{
        io::duplex,
        net::{TcpListener, TcpStream},
    };
    use uuid::Uuid;

    fn identity() -> Identity {
        Identity {
            owner: Uuid::new_v4(),
            epoch: Uuid::new_v4(),
        }
    }

    #[test]
    fn preserves_binary_and_separate_frames_at_every_boundary() {
        let id = identity();
        // Port 12 also needs escaping in the type octet (0xc0).
        let body = b"LISTEN ON\r\x00\xc0\xdb";
        let frame = Frame::new(id, 12, body).unwrap();
        let wire = b"\xc0\xdb\xdcLISTEN ON\r\x00\xdb\xdc\xdb\xdd\xc0";
        let two = [wire.as_slice(), wire.as_slice()].concat();
        for split in 0..=two.len() {
            let mut channel = Channel::new(id, 12, Access::Duplex).unwrap();
            assert_eq!(channel.encode(&frame).unwrap(), wire);
            let mut count = 0;
            for piece in [&two[..split], &two[split..]] {
                channel
                    .push(id, piece, |decoded| {
                        assert_eq!(decoded.identity(), id);
                        assert_eq!(decoded.port(), 12);
                        assert_eq!(decoded.payload(), body);
                        count += 1;
                        Ok(())
                    })
                    .unwrap();
            }
            assert_eq!(count, 2);
            channel.close().unwrap();
            assert_eq!(
                channel.encode(&frame).unwrap_err().kind(),
                ErrorKind::NotConnected
            );
        }
    }

    #[test]
    fn rejects_invalid_frames_and_never_emits_a_partial_suffix() {
        let id = identity();
        for bad in [
            &[1][..],
            &[FEND, 0, FEND],
            &[FEND, 0, FESC, 0],
            &[FEND, 0, FESC, FEND],
            &[FEND, 0x01, 12],
            &[FEND, 0xff],
            &[FEND, 0x10, 27],
            &[FEND, FESC, TFESC],
        ] {
            let mut channel = Channel::new(id, 0, Access::Duplex).unwrap();
            let bytes = [bad, &[FEND, 0, 7, FEND]].concat();
            channel.push(id, &bytes, |_| panic!()).unwrap_err();
            channel.push(id, &[], |_| panic!()).unwrap_err();
        }
        for cut in [
            &[FEND, 0][..],
            &[FEND, FESC],
            &[FEND, 0, 4, FESC],
            &[FEND, 0, 4],
        ] {
            let mut channel = Channel::new(id, 0, Access::Duplex).unwrap();
            channel.push(id, cut, |_| panic!()).unwrap();
            assert_eq!(
                channel.close().unwrap_err().kind(),
                ErrorKind::UnexpectedEof
            );
        }
    }

    #[test]
    fn checks_both_input_and_output_bounds() {
        let id = identity();
        let mut channel = Channel::new(id, 12, Access::Duplex).unwrap();
        let full = [FEND; MAX_PAYLOAD];
        let frame = Frame::new(id, 12, &full).unwrap();
        let mut wire = channel.encode(&frame).unwrap();
        assert_eq!(wire.len(), 2 * MAX_PAYLOAD + 4);
        let mut count = 0;
        for byte in &wire {
            channel
                .push(id, &[*byte], |f| {
                    assert_eq!(f.payload(), full);
                    count += 1;
                    Ok(())
                })
                .unwrap();
        }
        assert_eq!(count, 1);
        wire.insert(wire.len() - 1, 42);
        channel.push(id, &wire, |_| panic!()).unwrap_err();
        assert!(Frame::new(id, 12, &[]).is_err());
        assert!(Frame::new(id, 12, &[0; MAX_PAYLOAD + 1]).is_err());
        assert!(Frame::new(id, 16, &[0]).is_err());
        assert!(Channel::new(id, 16, Access::Duplex).is_err());
        for nil in [
            Identity {
                owner: Uuid::nil(),
                ..id
            },
            Identity {
                epoch: Uuid::nil(),
                ..id
            },
        ] {
            assert!(Frame::new(nil, 0, &[0]).is_err());
            assert!(Channel::new(nil, 0, Access::Duplex).is_err());
        }
    }

    #[test]
    fn checks_owner_epoch_port_and_observer_permissions() {
        let id = identity();
        let mut channel = Channel::new(id, 0, Access::ReceiveOnly).unwrap();
        for other in [
            Identity {
                owner: Uuid::new_v4(),
                ..id
            },
            Identity {
                epoch: Uuid::new_v4(),
                ..id
            },
        ] {
            let stale = Frame::new(other, 0, &[1]).unwrap();
            channel.encode(&stale).unwrap_err();
            channel.push(other, &[], |_| panic!()).unwrap_err();
        }
        channel
            .encode(&Frame::new(id, 1, &[1]).unwrap())
            .unwrap_err();
        let wire = channel.encode(&Frame::new(id, 0, &[1]).unwrap()).unwrap();
        assert_eq!(wire, [FEND, 0, 1, FEND]);
        let error = channel.push(id, &wire, |_| panic!()).unwrap_err();
        assert_eq!(error.kind(), ErrorKind::PermissionDenied);
    }

    #[tokio::test]
    async fn round_trip_over_one_isolated_tcp_stream() {
        timeout(Duration::from_secs(5), async {
            let listener = TcpListener::bind(("127.0.0.1", 0)).await.unwrap();
            let mut peer = TcpStream::connect(listener.local_addr().unwrap())
                .await
                .unwrap();
            let (stream, _) = listener.accept().await.unwrap();
            drop(listener);
            let id = identity();
            let (_owner, active) = watch::channel(Some(id));
            let (submitted, mut station) = mpsc::channel(1);
            let (received, host) = mpsc::channel(1);
            let channel = Channel::new(id, 0, Access::Duplex).unwrap();
            let task = tokio::spawn(channel.serve(stream, active, submitted, host));

            peer.write_all(&[FEND, 0, 1, FESC, TFEND, FEND])
                .await
                .unwrap();
            let incoming = station.recv().await.unwrap();
            assert_eq!(incoming.identity(), id);
            assert_eq!(incoming.payload(), [1, FEND]);
            received
                .send(Frame::new(id, 0, &[2, FESC]).unwrap())
                .await
                .unwrap();
            let mut reply = [0; 6];
            peer.read_exact(&mut reply).await.unwrap();
            assert_eq!(reply, [FEND, 0, 2, FESC, TFESC, FEND]);
            peer.shutdown().await.unwrap();
            task.await.unwrap().unwrap();
            assert!(station.recv().await.is_none());
        })
        .await
        .unwrap();
    }

    #[tokio::test]
    async fn full_queue_retires_only_the_kiss_attachment_without_replay() {
        let id = identity();
        let channel = Channel::new(id, 0, Access::Duplex).unwrap();
        let (_owner, active) = watch::channel(Some(id));
        let (submitted, mut station) = mpsc::channel(1);
        let (_received, host) = mpsc::channel(1);
        let (mut peer, stream) = duplex(16);
        peer.write_all(&[FEND, 0, 1, FEND, 0, 2, FEND, 0, 3, FEND])
            .await
            .unwrap();
        peer.shutdown().await.unwrap();
        let result = channel.serve(stream, active, submitted, host).await;
        assert_eq!(result.unwrap_err().kind(), ErrorKind::WouldBlock);
        assert_eq!(station.recv().await.unwrap().payload(), [1]);
        assert!(station.recv().await.is_none());
    }

    #[tokio::test(start_paused = true)]
    async fn stale_or_blocked_channels_expire() {
        let id = identity();
        for (admitted, expected) in [
            (None, ErrorKind::PermissionDenied),
            (Some(identity()), ErrorKind::PermissionDenied),
            (Some(id), ErrorKind::TimedOut),
        ] {
            let (_owner, active) = watch::channel(admitted);
            let (submitted, _station) = mpsc::channel(1);
            let (received, host) = mpsc::channel(1);
            let (mut peer, stream) = duplex(1);
            let channel = Channel::new(id, 0, Access::ReceiveOnly).unwrap();
            received
                .send(Frame::new(id, 0, &[9]).unwrap())
                .await
                .unwrap();
            let result = channel.serve(stream, active, submitted, host).await;
            assert_eq!(result.unwrap_err().kind(), expected);
            let mut data = Vec::new();
            peer.read_to_end(&mut data).await.unwrap();
            if expected == ErrorKind::TimedOut {
                assert_eq!(data, [FEND]);
            } else {
                assert!(data.is_empty());
            }
        }
    }

    #[tokio::test]
    async fn revocation_cancels_a_blocked_write() {
        let id = identity();
        let (owner, active) = watch::channel(Some(id));
        let (submitted, _station) = mpsc::channel(1);
        let (received, host) = mpsc::channel(1);
        let (mut peer, stream) = duplex(1);
        let channel = Channel::new(id, 0, Access::ReceiveOnly).unwrap();
        received
            .send(Frame::new(id, 0, &[7; 32]).unwrap())
            .await
            .unwrap();
        let task = tokio::spawn(channel.serve(stream, active, submitted, host));
        assert_eq!(peer.read_u8().await.unwrap(), FEND);
        owner.send(Some(identity())).unwrap();
        let error = timeout(Duration::from_secs(1), task)
            .await
            .unwrap()
            .unwrap()
            .unwrap_err();
        assert_eq!(error.kind(), ErrorKind::PermissionDenied);
        assert!(received.is_closed());
    }
}
