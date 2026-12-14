//! Exclusive loopback attachment for the legacy command/data streams.
use std::{future::Future, io, net::SocketAddr, time::Duration};

use tokio::{
    io::{AsyncReadExt, DuplexStream, Join, copy, duplex, join},
    net::{TcpListener, TcpStream, tcp::OwnedWriteHalf},
    sync::mpsc,
    time::sleep,
};

use super::{Channel, ModemPort, control_stream, data_stream, profile::HostProfile};

const WRITE_TIMEOUT: Duration = Duration::from_secs(5);
const READ_BUFFER: usize = 8 * 1024;

/// Preserve up to READ_BUFFER bytes from a half waiting for its mate.
/// Rejecting excess input bounds memory and keeps EOF observable.
#[derive(Debug)]
struct HostStream {
    socket: TcpStream,
    prefix: Vec<u8>,
}

impl From<TcpStream> for HostStream {
    fn from(socket: TcpStream) -> Self {
        Self {
            socket,
            prefix: Vec::new(),
        }
    }
}

impl HostStream {
    /// Drain currently readable input. EOF, reset, or the first byte over
    /// the unpaired limit retires the half. Never wait for a live peer.
    fn abandoned_now(&mut self) -> bool {
        let mut buf = [0; 1024];
        loop {
            let remaining = READ_BUFFER - self.prefix.len();
            let length = buf.len().min(remaining + 1);
            match self.socket.try_read(&mut buf[..length]) {
                Ok(n) if n > 0 && n <= remaining => self.prefix.extend_from_slice(&buf[..n]),
                Err(error) if error.kind() == io::ErrorKind::WouldBlock => return false,
                _ => return true,
            }
        }
    }

    async fn wait_for_abandonment(&mut self) {
        while self.socket.readable().await.is_ok() && !self.abandoned_now() {}
    }
}

pub struct Listener {
    profile: HostProfile,
    control: TcpListener,
    data: TcpListener,
    attach_timeout: Duration,
    cleanup_pending: bool,
}

// Host EOF and waveform cancellation can both beat the asynchronous
// duplicate rejectors. Retire the kernel queues before either endpoint can
// attach again, even when the caller drops the whole serve_either future.
struct DualEndpoint<'a>(&'a mut Listener);

impl Drop for DualEndpoint<'_> {
    fn drop(&mut self) {
        // An interrupted cleanup is retried before accepting anything else.
        let _ = self.0.discard_queued();
    }
}

fn discard_queue(socket: &TcpListener) -> io::Result<()> {
    // A nonblocking accept sees the actual backlog even before Tokio has
    // delivered a readiness notification. The duplicate shares that queue.
    #[cfg(not(windows))]
    let handle = std::os::fd::AsFd::as_fd(socket).try_clone_to_owned()?;
    #[cfg(windows)]
    let handle = std::os::windows::io::AsSocket::as_socket(socket).try_clone_to_owned()?;
    let queue = std::net::TcpListener::from(handle);
    queue.set_nonblocking(true)?;
    // Bound cleanup work even if a local client continuously reconnects.
    for _ in 0..256 {
        match queue.accept() {
            Ok(_) => {}
            Err(e) if e.kind() == io::ErrorKind::WouldBlock => return Ok(()),
            Err(e)
                if matches!(
                    e.kind(),
                    io::ErrorKind::ConnectionAborted
                        | io::ErrorKind::ConnectionReset
                        | io::ErrorKind::Interrupted
                ) => {}
            Err(e) => return Err(e),
        }
    }
    Err(io::Error::new(
        io::ErrorKind::WouldBlock,
        "host backlog still occupied",
    ))
}

impl Listener {
    /// These legacy sockets have no pairing credential. Limit deployment to
    /// one trusted local client, and keep the binding loopback-only. A half
    /// waiting for its mate may send up to 8 KiB. Excess input retires that
    /// half before it can enter the modem.
    pub async fn bind(
        control: SocketAddr,
        data: SocketAddr,
        attach_timeout: Duration,
    ) -> io::Result<Self> {
        Self::bind_profile(control, data, attach_timeout, HostProfile::default()).await
    }

    /// Fix the local command profile before either socket can be accepted.
    pub async fn bind_profile(
        control: SocketAddr,
        data: SocketAddr,
        attach_timeout: Duration,
        profile: HostProfile,
    ) -> io::Result<Self> {
        if !control.ip().is_loopback() || control.ip() != data.ip() || attach_timeout.is_zero() {
            return Err(io::Error::new(
                io::ErrorKind::InvalidInput,
                "command and data listeners require the same loopback IP and a nonzero timeout",
            ));
        }
        Ok(Self {
            profile,
            control: TcpListener::bind(control).await?,
            data: TcpListener::bind(data).await?,
            attach_timeout,
            cleanup_pending: false,
        })
    }

    pub fn addresses(&self) -> io::Result<(SocketAddr, SocketAddr)> {
        Ok((self.control.local_addr()?, self.data.local_addr()?))
    }

    fn discard_queued(&mut self) -> io::Result<()> {
        self.cleanup_pending = true;
        discard_queue(&self.control)?;
        discard_queue(&self.data)?;
        self.cleanup_pending = false;
        Ok(())
    }

    fn ready(&mut self) -> io::Result<&Self> {
        if self.cleanup_pending {
            self.discard_queued()?;
        }
        Ok(self)
    }

    async fn accept_half(&self, prefer_control: bool) -> io::Result<(HostStream, bool)> {
        let (preferred, other) = if prefer_control {
            (&self.control, &self.data)
        } else {
            (&self.data, &self.control)
        };
        tokio::select! {
            biased;
            socket = preferred.accept() => Ok((socket?.0.into(), prefer_control)),
            socket = other.accept() => Ok((socket?.0.into(), !prefer_control)),
        }
    }

    async fn accept_pair(&self) -> io::Result<(HostStream, HostStream)> {
        let mut next = None;
        loop {
            let (mut first, control_first) = match next.take() {
                Some(half) => half,
                None => self.accept_half(true).await?,
            };
            let deadline = sleep(self.attach_timeout);
            tokio::pin!(deadline);
            loop {
                let incoming = tokio::select! {
                    biased;
                    _ = &mut deadline => {
                        return Err(io::Error::new(io::ErrorKind::TimedOut, "host attachment expired"));
                    }
                    incoming = self.accept_half(!control_first) => incoming?,
                    _ = first.wait_for_abandonment() => break,
                };
                let (other, control_other) = incoming;
                if first.abandoned_now() {
                    // Abandonment raced the accept. Keep the new socket as the first
                    // half of the next pair with its own attachment deadline.
                    next = Some((other, control_other));
                    break;
                }
                if control_first == control_other {
                    continue;
                }
                return Ok(if control_first {
                    (first, other)
                } else {
                    (other, first)
                });
            }
        }
    }

    /// Serve one pair with command-channel heartbeats, then await cleanup.
    /// The listener's exclusive borrow prevents concurrent pair owners.
    pub async fn serve_one(
        &mut self,
        port: &dyn ModemPort,
        notices: mpsc::Receiver<Vec<u8>>,
        received: mpsc::Receiver<Vec<u8>>,
    ) -> io::Result<()> {
        let pair = self.ready()?.accept_pair().await?;
        serve_pair_inner(
            pair,
            port,
            notices,
            received,
            self.profile,
            Some(self),
            None,
        )
        .await
    }

    // Expiry retires only this endpoint's orphan. Keep the other endpoint's
    // in-progress attachment and deadline alive in its own select branch.
    async fn await_complete_pair(&self) -> io::Result<(HostStream, HostStream)> {
        loop {
            match self.accept_pair().await {
                Err(e) if e.kind() == io::ErrorKind::TimedOut => continue,
                result => return result,
            }
        }
    }

    /// Let one of two trusted local endpoints attach to the same engine.
    /// Only a *complete* pair can win. Pending halves on the other endpoint
    /// are dropped and all competing sockets are refused for this session.
    pub async fn serve_either(
        &mut self,
        other: &mut Self,
        port: &dyn ModemPort,
        notices: mpsc::Receiver<Vec<u8>>,
        received: mpsc::Receiver<Vec<u8>>,
    ) -> io::Result<()> {
        let left = DualEndpoint(self);
        let right = DualEndpoint(other);
        let a = left.0.ready()?;
        let b = right.0.ready()?;
        let (pair, owner, inactive) = tokio::select! {
            pair = a.await_complete_pair() => (pair?, a, b),
            pair = b.await_complete_pair() => (pair?, b, a),
        };
        serve_pair_inner(
            pair,
            port,
            notices,
            received,
            owner.profile,
            Some(owner),
            Some(inactive),
        )
        .await
    }
}

/// Serve a single pair of already associated loopback streams. The caller
/// owns the authentication and must stop accepting replacement sockets.
pub async fn serve_pair(
    control: TcpStream,
    data: TcpStream,
    port: &dyn ModemPort,
    notices: mpsc::Receiver<Vec<u8>>,
    received: mpsc::Receiver<Vec<u8>>,
) -> io::Result<()> {
    serve_bound_pair(
        control,
        data,
        port,
        notices,
        received,
        HostProfile::default(),
    )
    .await
}

pub(super) async fn serve_bound_pair(
    control: TcpStream,
    data: TcpStream,
    port: &dyn ModemPort,
    notices: mpsc::Receiver<Vec<u8>>,
    received: mpsc::Receiver<Vec<u8>>,
    profile: HostProfile,
) -> io::Result<()> {
    if !control.peer_addr()?.ip().is_loopback() || !data.peer_addr()?.ip().is_loopback() {
        return Err(io::Error::new(
            io::ErrorKind::InvalidInput,
            "associated command and data peers must be loopback",
        ));
    }
    serve_pair_inner(
        (control.into(), data.into()),
        port,
        notices,
        received,
        profile,
        None,
        None,
    )
    .await
}

async fn serve_pair_inner(
    (control, data): (HostStream, HostStream),
    port: &dyn ModemPort,
    notices: mpsc::Receiver<Vec<u8>>,
    received: mpsc::Receiver<Vec<u8>>,
    profile: HostProfile,
    listener: Option<&Listener>,
    inactive: Option<&Listener>,
) -> io::Result<()> {
    let (channel, result) = tokio::select! {
        biased;
        result = read_ahead(control, |stream| {
            control_stream(stream, port, notices, Some(WRITE_TIMEOUT), true, profile)
        }) => (Channel::Control, result),
        result = read_ahead(data, |stream| {
            data_stream(stream, port, received, Some(WRITE_TIMEOUT))
        }) => (Channel::Data, result),
        result = reject_duplicates(listener.map(|l| &l.control)) => (Channel::Control, result),
        result = reject_duplicates(listener.map(|l| &l.data)) => (Channel::Data, result),
        result = reject_duplicates(inactive.map(|l| &l.control)) => (Channel::Control, result),
        result = reject_duplicates(inactive.map(|l| &l.data)) => (Channel::Data, result),
    };
    // Both stream futures and sockets were dropped before ownership cleanup.
    port.closed(channel).await;
    port.closed(match channel {
        Channel::Control => Channel::Data,
        Channel::Data => Channel::Control,
    })
    .await;
    result
}

async fn reject_duplicates(listener: Option<&TcpListener>) -> io::Result<()> {
    let Some(listener) = listener else {
        return std::future::pending().await;
    };
    loop {
        drop(listener.accept().await?);
    }
}

/// Keep polling the socket for EOF or reset while the protocol handler is
/// awaiting a backend reply or a blocked write. Buffering remains bounded.
async fn read_ahead<F>(
    stream: HostStream,
    handle: impl FnOnce(Join<DuplexStream, OwnedWriteHalf>) -> F,
) -> io::Result<()>
where
    F: Future<Output = io::Result<()>>,
{
    let (socket, writer) = stream.socket.into_split();
    let mut socket = stream.prefix.as_slice().chain(socket);
    let (reader, mut buffer) = duplex(READ_BUFFER);
    tokio::select! {
        biased;
        result = copy(&mut socket, &mut buffer) => result.map(|_| ()),
        result = handle(join(reader, writer)) => result,
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::{api::Command, host::Reply};
    use async_trait::async_trait;
    use std::sync::Mutex;
    use tokio::{
        io::{AsyncReadExt, AsyncWriteExt},
        time::timeout,
    };

    struct Port {
        echo: mpsc::Sender<Vec<u8>>,
        closed: Mutex<Vec<Channel>>,
        pending_command: Option<mpsc::Sender<()>>,
    }

    #[async_trait]
    impl ModemPort for Port {
        async fn command(&self, command: Command) -> Reply {
            if let Some(entered) = &self.pending_command {
                entered.send(()).await.unwrap();
                return std::future::pending().await;
            }
            match command {
                Command::Version => Reply::Version("BENCH".into()),
                _ => Reply::Wrong,
            }
        }

        async fn data(&self, bytes: &[u8]) -> io::Result<()> {
            self.echo.try_send(bytes.to_vec()).map_err(io::Error::other)
        }

        async fn closed(&self, channel: Channel) {
            self.closed.lock().unwrap().push(channel);
        }
    }

    async fn serve_dual_once(a: &mut Listener, b: &mut Listener) {
        let (echo, received) = mpsc::channel(4);
        let (_notices, rx) = mpsc::channel(1);
        let port = Port {
            echo,
            closed: Mutex::default(),
            pending_command: None,
        };
        a.serve_either(b, &port, rx, received).await.unwrap();
        assert_eq!(port.closed.lock().unwrap().len(), 2);
    }

    async fn expect_closed(stream: &mut TcpStream) {
        match stream.read(&mut [0]).await {
            Ok(0) => {}
            Err(e) if e.kind() == io::ErrorKind::ConnectionReset => {}
            result => panic!("expected closed socket, got {result:?}"),
        }
    }

    #[tokio::test]
    async fn expiring_an_orphan_preserves_the_other_endpoints_waiting_half() {
        timeout(Duration::from_secs(5), async {
            let local = SocketAddr::from(([127, 0, 0, 1], 0));
            let mut a = Listener::bind(local, local, Duration::from_millis(50))
                .await
                .unwrap();
            let mut b =
                Listener::bind_profile(local, local, Duration::from_secs(3), HostProfile::VaracV1)
                    .await
                    .unwrap();
            let orphan_address = a.addresses().unwrap().1;
            let (control, data) = b.addresses().unwrap();
            let server = tokio::spawn(async move { serve_dual_once(&mut a, &mut b).await });
            let mut ctl = TcpStream::connect(control).await.unwrap();
            ctl.write_all(b"VERSION\r").await.unwrap();
            wait_for_first_half(control).await;
            let mut orphan = TcpStream::connect(orphan_address).await.unwrap();
            expect_closed(&mut orphan).await;
            let _data = TcpStream::connect(data).await.unwrap();
            let mut version = [0; 23];
            ctl.read_exact(&mut version).await.unwrap();
            assert_eq!(&version, b"VERSION BENCH VARAC-V1\r");
            drop(ctl);
            server.await.unwrap();
        })
        .await
        .unwrap();
    }

    #[tokio::test]
    async fn queued_competitors_are_retired_on_eof_and_waveform_cancellation() {
        timeout(Duration::from_secs(5), async {
            let local = SocketAddr::from(([127, 0, 0, 1], 0));
            let mut a = Listener::bind(local, local, Duration::from_secs(3))
                .await
                .unwrap();
            let mut b =
                Listener::bind_profile(local, local, Duration::from_secs(3), HostProfile::VaracV1)
                    .await
                    .unwrap();
            let active = a.addresses().unwrap();
            let alternate = b.addresses().unwrap();
            for cancel in [true, false] {
                let mut serving = Box::pin(serve_dual_once(&mut a, &mut b));
                let mut ctl = TcpStream::connect(active.0).await.unwrap();
                let mut data = TcpStream::connect(active.1).await.unwrap();
                ctl.write_all(b"VERSION\r").await.unwrap();
                let mut version = [0; 14];
                tokio::select! {
                    _ = &mut serving => panic!("owner detached early"),
                    result = ctl.read_exact(&mut version) => result.unwrap(),
                };
                assert_eq!(&version, b"VERSION BENCH\r");

                // Don't poll the server while the competing sockets enter
                // the kernel queues. Their readiness races host shutdown.
                let mut queued = Vec::new();
                for address in [active.0, active.1, alternate.0, alternate.1] {
                    let mut stream = TcpStream::connect(address).await.unwrap();
                    stream.write_all(b"VERSION\r").await.unwrap();
                    queued.push(stream);
                }
                if cancel {
                    drop(serving);
                    expect_closed(&mut ctl).await;
                } else {
                    drop(ctl);
                    serving.await;
                }
                expect_closed(&mut data).await;
                for mut stream in queued {
                    expect_closed(&mut stream).await;
                }
            }
        })
        .await
        .unwrap();
    }

    #[tokio::test]
    async fn distinct_profile_halves_cannot_pair_or_leak_into_the_next_session() {
        timeout(Duration::from_secs(5), async {
            let local = SocketAddr::from(([127, 0, 0, 1], 0));
            let mut default = Listener::bind(local, local, Duration::from_secs(3))
                .await
                .unwrap();
            let mut chat =
                Listener::bind_profile(local, local, Duration::from_secs(3), HostProfile::VaracV1)
                    .await
                    .unwrap();
            let a = default.addresses().unwrap();
            let b = chat.addresses().unwrap();
            let server = tokio::spawn(async move {
                for _ in 0..3 {
                    serve_dual_once(&mut default, &mut chat).await;
                }
            });
            for (active, inactive, expected) in [
                (b, a, "VERSION BENCH VARAC-V1\r"),
                (a, b, "VERSION BENCH\r"),
                (b, a, "VERSION BENCH VARAC-V1\r"),
            ] {
                let mut wrong_data = TcpStream::connect(inactive.1).await.unwrap();
                wrong_data
                    .write_all(b"must never cross the session boundary")
                    .await
                    .unwrap();
                wait_for_first_half(inactive.1).await;
                let mut ctl = TcpStream::connect(active.0).await.unwrap();
                ctl.write_all(b"VERSION\r").await.unwrap();
                wait_for_first_half(active.0).await;
                let mut data = TcpStream::connect(active.1).await.unwrap();
                let mut version = vec![0; expected.len()];
                ctl.read_exact(&mut version).await.unwrap();
                assert_eq!(version, expected.as_bytes());
                expect_closed(&mut wrong_data).await;
                let mut competitor = TcpStream::connect(inactive.0).await.unwrap();
                expect_closed(&mut competitor).await;
                let bytes = b"\x00\xc0VERSION\r\xdb";
                data.write_all(bytes).await.unwrap();
                let mut output = [0u8; 11];
                data.read_exact(&mut output).await.unwrap();
                assert_eq!(&output[..], &bytes[..]);
                drop(ctl);
                assert_eq!(data.read(&mut [0]).await.unwrap(), 0);
            }
            server.await.unwrap();
        })
        .await
        .unwrap();
    }

    #[tokio::test]
    async fn exclusive_pair_accepts_data_first_and_closes_both_channels() {
        timeout(Duration::from_secs(3), async {
            let address = SocketAddr::from(([127, 0, 0, 1], 0));
            let mut listener = Listener::bind(address, address, Duration::from_secs(1))
                .await
                .unwrap();
            let (control_address, data_address) = listener.addresses().unwrap();
            let (_notice, notices) = mpsc::channel(4);
            let (echo, received) = mpsc::channel(4);
            let server = tokio::spawn(async move {
                let port = Port {
                    echo,
                    closed: Mutex::new(Vec::new()),
                    pending_command: None,
                };
                listener.serve_one(&port, notices, received).await.unwrap();
                port.closed.into_inner().unwrap()
            });
            let mut data = TcpStream::connect(data_address).await.unwrap();
            let mut control = TcpStream::connect(control_address).await.unwrap();
            control.write_all(b"VERSION\r").await.unwrap();
            let mut reply = [0; 14];
            control.read_exact(&mut reply).await.unwrap();
            assert_eq!(&reply, b"VERSION BENCH\r");

            let mut duplicate = TcpStream::connect(control_address).await.unwrap();
            let mut single = [0];
            match duplicate.read(&mut single).await {
                Ok(0) => {}
                Err(error) if error.kind() == io::ErrorKind::ConnectionReset => {}
                result => panic!("unexpected duplicate connection result: {result:?}"),
            }

            let bytes = [0, 255, 13, 10, 1];
            data.write_all(&bytes).await.unwrap();
            let mut echo = [0; 5];
            data.read_exact(&mut echo).await.unwrap();
            assert_eq!(echo, bytes);
            drop(data);
            assert_eq!(control.read(&mut single).await.unwrap(), 0);
            let closed = server.await.unwrap();
            assert!(matches!(
                closed.as_slice(),
                [Channel::Data, Channel::Control]
            ));
        })
        .await
        .unwrap();
    }

    // Seeing the extra same-channel socket close proves the server has
    // retained the first half. This synchronizes the test without a sleep.
    async fn wait_for_first_half(address: SocketAddr) {
        let mut duplicate = TcpStream::connect(address).await.unwrap();
        match duplicate.read(&mut [0]).await {
            Ok(0) => {}
            Err(error) if error.kind() == io::ErrorKind::ConnectionReset => {}
            result => panic!("duplicate half remained open: {result:?}"),
        }
    }

    #[tokio::test]
    async fn orphaned_first_half_cannot_claim_a_new_pair() {
        timeout(Duration::from_secs(5), async {
            for control_first in [true, false] {
                for early in [Vec::new(), vec![0xff; 17]] {
                    let address = SocketAddr::from(([127, 0, 0, 1], 0));
                    let mut listener = Listener::bind(address, address, Duration::from_secs(2))
                        .await
                        .unwrap();
                    let (control_address, data_address) = listener.addresses().unwrap();
                    let (_notice, notices) = mpsc::channel(4);
                    let (echo, received) = mpsc::channel(4);
                    let server = tokio::spawn(async move {
                        let port = Port {
                            echo,
                            closed: Mutex::new(Vec::new()),
                            pending_command: None,
                        };
                        listener.serve_one(&port, notices, received).await.unwrap();
                        assert_eq!(port.closed.into_inner().unwrap().len(), 2);
                    });
                    let (first, mate) = if control_first {
                        (control_address, data_address)
                    } else {
                        (data_address, control_address)
                    };
                    let mut stale = TcpStream::connect(first).await.unwrap();
                    stale.write_all(&early).await.unwrap();
                    wait_for_first_half(first).await;
                    stale.shutdown().await.unwrap();
                    // A server-side close before the two-second deadline
                    // demonstrates retirement even in the absence of a mate.
                    let closed = timeout(Duration::from_millis(500), stale.read(&mut [0]))
                        .await
                        .unwrap();
                    assert!(
                        matches!(closed, Ok(0))
                            || closed.is_err_and(|e| e.kind() == io::ErrorKind::ConnectionReset)
                    );
                    drop(stale);

                    // The replacement arrives in the opposite socket order.
                    let mut replacement = TcpStream::connect(mate).await.unwrap();
                    let payload = [0, 255, 13, 10, 1];
                    replacement
                        .write_all(if control_first {
                            &payload
                        } else {
                            b"VERSION\r"
                        })
                        .await
                        .unwrap();
                    let counterpart = TcpStream::connect(first).await.unwrap();
                    let (mut control, mut data) = if control_first {
                        (counterpart, replacement)
                    } else {
                        (replacement, counterpart)
                    };
                    if control_first {
                        control.write_all(b"VERSION\r").await.unwrap();
                    } else {
                        data.write_all(&payload).await.unwrap();
                    }
                    let mut reply = [0; 14];
                    control.read_exact(&mut reply).await.unwrap();
                    assert_eq!(&reply, b"VERSION BENCH\r");
                    let mut got = [0; 5];
                    data.read_exact(&mut got).await.unwrap();
                    assert_eq!(got, payload);
                    drop((control, data));
                    server.await.unwrap();
                }
            }
        })
        .await
        .unwrap();
    }

    #[tokio::test]
    async fn exact_unpaired_limit_arrives_once_in_order() {
        timeout(Duration::from_secs(4), async {
            let address = SocketAddr::from(([127, 0, 0, 1], 0));
            let mut listener = Listener::bind(address, address, Duration::from_secs(2))
                .await
                .unwrap();
            let (control_address, data_address) = listener.addresses().unwrap();
            let (_notice, notices) = mpsc::channel(4);
            let (echo, received) = mpsc::channel(8);
            let server = tokio::spawn(async move {
                let port = Port {
                    echo,
                    closed: Mutex::new(Vec::new()),
                    pending_command: None,
                };
                listener.serve_one(&port, notices, received).await.unwrap();
            });
            let mut data = TcpStream::connect(data_address).await.unwrap();
            let payload: Vec<_> = (0..READ_BUFFER).map(|i| (i % 251) as u8).collect();
            data.write_all(&payload).await.unwrap();
            wait_for_first_half(data_address).await;
            let _control = TcpStream::connect(control_address).await.unwrap();
            let mut got = vec![0; payload.len()];
            data.read_exact(&mut got).await.unwrap();
            assert_eq!(got, payload);
            drop(data);
            server.await.unwrap();
        })
        .await
        .unwrap();
    }

    #[tokio::test]
    async fn excess_unpaired_input_retires_the_half_before_admission() {
        timeout(Duration::from_secs(4), async {
            let address = SocketAddr::from(([127, 0, 0, 1], 0));
            let listener = Listener::bind(address, address, Duration::from_secs(2))
                .await
                .unwrap();
            let (control_address, data_address) = listener.addresses().unwrap();
            let server = tokio::spawn(async move {
                let (control, data) = listener.accept_pair().await.unwrap();
                (
                    control.socket.peer_addr().unwrap(),
                    data.socket.peer_addr().unwrap(),
                )
            });
            let mut excess = TcpStream::connect(data_address).await.unwrap();
            excess
                .write_all(&vec![0xaa; READ_BUFFER + 1])
                .await
                .unwrap();
            assert_eq!(excess.read(&mut [0; 1]).await.unwrap(), 0);
            let fresh_control = TcpStream::connect(control_address).await.unwrap();
            let fresh_data = TcpStream::connect(data_address).await.unwrap();
            assert_eq!(
                server.await.unwrap(),
                (
                    fresh_control.local_addr().unwrap(),
                    fresh_data.local_addr().unwrap()
                )
            );
        })
        .await
        .unwrap();
    }

    #[tokio::test]
    async fn sustained_data_drains_a_bounded_echo_queue() {
        timeout(Duration::from_secs(5), async {
            let address = SocketAddr::from(([127, 0, 0, 1], 0));
            let mut listener = Listener::bind(address, address, Duration::from_secs(1))
                .await
                .unwrap();
            let (control_address, data_address) = listener.addresses().unwrap();
            let (_notice, notices) = mpsc::channel(1);
            let (echo, received) = mpsc::channel(1);
            let mut control = TcpStream::connect(control_address).await.unwrap();
            let mut data = TcpStream::connect(data_address).await.unwrap();
            let initial = vec![0xee; 2 * READ_BUFFER];
            data.write_all(&initial).await.unwrap();
            let server = tokio::spawn(async move {
                let port = Port {
                    echo,
                    closed: Mutex::new(Vec::new()),
                    pending_command: None,
                };
                listener.serve_one(&port, notices, received).await
            });

            let (mut reader, mut writer) = data.into_split();
            let mut echoed = vec![0; initial.len()];
            reader.read_exact(&mut echoed).await.unwrap();
            assert_eq!(echoed, initial);
            control.write_all(b"VERSION\r").await.unwrap();
            let mut reply = [0; 14];
            control.read_exact(&mut reply).await.unwrap();
            assert_eq!(&reply, b"VERSION BENCH\r");
            let payload: Vec<_> = (0..256 * 1024).map(|i| (i % 251) as u8).collect();
            let mut reply = vec![0; payload.len()];
            tokio::try_join!(writer.write_all(&payload), reader.read_exact(&mut reply)).unwrap();
            assert_eq!(reply, payload);
            drop((reader, writer));
            server.await.unwrap().unwrap();
        })
        .await
        .unwrap();
    }

    #[tokio::test]
    async fn command_eof_detaches_pair_during_a_pending_backend_reply() {
        timeout(Duration::from_secs(2), async {
            let address = SocketAddr::from(([127, 0, 0, 1], 0));
            let mut listener = Listener::bind(address, address, Duration::from_secs(1))
                .await
                .unwrap();
            let (control_address, data_address) = listener.addresses().unwrap();
            let (_notice, notices) = mpsc::channel(1);
            let (echo, received) = mpsc::channel(1);
            let (entered, mut pending) = mpsc::channel(1);
            let server = tokio::spawn(async move {
                let port = Port {
                    echo,
                    closed: Mutex::new(Vec::new()),
                    pending_command: Some(entered),
                };
                listener.serve_one(&port, notices, received).await.unwrap();
                port.closed.into_inner().unwrap()
            });

            let mut control = TcpStream::connect(control_address).await.unwrap();
            let mut data = TcpStream::connect(data_address).await.unwrap();
            control.write_all(b"VERSION\r").await.unwrap();
            assert_eq!(pending.recv().await, Some(()));
            drop(control);

            assert_eq!(data.read(&mut [0]).await.unwrap(), 0);
            assert!(matches!(
                server.await.unwrap().as_slice(),
                [Channel::Control, Channel::Data]
            ));
        })
        .await
        .unwrap();
    }

    #[tokio::test]
    async fn incomplete_pair_expires_without_entering_the_backend() {
        let address = SocketAddr::from(([127, 0, 0, 1], 0));
        let listener = Listener::bind(address, address, Duration::from_millis(25))
            .await
            .unwrap();
        let (control, _) = listener.addresses().unwrap();
        let mut half = TcpStream::connect(control).await.unwrap();
        let error = listener.accept_pair().await.unwrap_err();
        assert_eq!(error.kind(), io::ErrorKind::TimedOut);
        assert_eq!(half.read(&mut [0]).await.unwrap(), 0);
    }
}
