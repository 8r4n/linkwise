//! Host byte-stream transports. Session execution is supplied by a modem port;
//! this layer never manufactures CONNECTED, ACKs, or BUFFER advancement.

pub mod kiss;
pub mod profile;
pub mod reservation;
pub mod session;
pub mod tcp;

use crate::api::{Command, CommandDecoder};
use async_trait::async_trait;
use profile::HostProfile;
use std::{io, time::Duration};
use tokio::{
    io::{AsyncRead, AsyncReadExt, AsyncWrite, AsyncWriteExt},
    sync::mpsc,
    time::{Instant, MissedTickBehavior, interval_at},
};

const HOST_HEARTBEAT_INTERVAL: Duration = Duration::from_secs(60);

#[derive(Clone, Copy)]
pub enum Channel {
    Control,
    Data,
}

pub enum Reply {
    Ok,
    Wrong,
    Version(String),
}

impl Reply {
    fn bytes(self) -> io::Result<Vec<u8>> {
        let line = match self {
            Self::Ok => "OK".into(),
            Self::Wrong => "WRONG".into(),
            Self::Version(version)
                if version.bytes().all(|b| b.is_ascii_graphic() || b == b' ') =>
            {
                format!("VERSION {version}")
            }
            _ => {
                return Err(io::Error::new(
                    io::ErrorKind::InvalidData,
                    "invalid host reply",
                ));
            }
        };
        Ok(format!("{line}\r").into_bytes())
    }
}

/// One engine-owned client session. The owner pairs its command/data sockets
/// and serializes access before passing them to these stream handlers.
#[async_trait]
pub trait ModemPort: Send + Sync {
    async fn command(&self, command: Command) -> Reply;
    /// Accept all bytes with backpressure, or fail; never silently drop a suffix.
    async fn data(&self, bytes: &[u8]) -> io::Result<()>;
    /// The owner must abort/clean up session and PTT authority on channel loss.
    async fn closed(&self, channel: Channel);
}

/// Works with TcpStream or any other duplex byte stream. Notifications must
/// already be validated ASCII CR-delimited engine events, at most 1024 bytes.
/// A closed notification queue does not fabricate a disconnected event.
pub async fn control<S>(
    stream: S,
    port: &dyn ModemPort,
    notices: mpsc::Receiver<Vec<u8>>,
) -> io::Result<()>
where
    S: AsyncRead + AsyncWrite + Unpin,
{
    let result = control_stream(stream, port, notices, None, false, HostProfile::default()).await;
    port.closed(Channel::Control).await;
    result
}

async fn control_stream<S>(
    stream: S,
    port: &dyn ModemPort,
    mut notices: mpsc::Receiver<Vec<u8>>,
    write_timeout: Option<Duration>,
    send_heartbeat: bool,
    profile: HostProfile,
) -> io::Result<()>
where
    S: AsyncRead + AsyncWrite + Unpin,
{
    let (mut read, mut write) = tokio::io::split(stream);
    let mut decoder = CommandDecoder::default();
    let mut attachment = profile::Attachment::new(profile);
    let mut input = [0; 1024];
    let mut notifications_open = true;
    let mut heartbeat = interval_at(
        Instant::now() + HOST_HEARTBEAT_INTERVAL,
        HOST_HEARTBEAT_INTERVAL,
    );
    heartbeat.set_missed_tick_behavior(MissedTickBehavior::Skip);
    loop {
        tokio::select! {
            _ = heartbeat.tick(), if send_heartbeat => {
                write_bytes(&mut write, b"IAMALIVE\r", write_timeout).await?;
            }
            count = read.read(&mut input) => {
                let count = count?;
                if count == 0 { return Ok(()); }
                let mut commands = Vec::new();
                profile.decode(&mut decoder, &input[..count], |command| commands.push(command));
                for command in commands {
                    let reply = attachment.dispatch(port, command).await;
                    write_bytes(&mut write, &reply.bytes()?, write_timeout).await?;
                }
            }
            notice = notices.recv(), if notifications_open => {
                match notice {
                    None => notifications_open = false,
                    Some(notice) => {
                        if notice.len() > 1024 || notice.last() != Some(&b'\r')
                            || !notice[..notice.len()-1].iter().all(|b| b.is_ascii_graphic() || *b == b' ') {
                            return Err(io::Error::new(io::ErrorKind::InvalidData, "invalid modem notification"));
                        }
                        write_bytes(&mut write, &notice, write_timeout).await?;
                    }
                }
            }
        }
    }
}

/// Raw binary transport, without line splitting, KISS wrapping or text matching.
/// The engine owns bounded receive queues and reports send progress separately.
pub async fn data<S>(
    stream: S,
    port: &dyn ModemPort,
    received: mpsc::Receiver<Vec<u8>>,
) -> io::Result<()>
where
    S: AsyncRead + AsyncWrite + Unpin,
{
    let result = data_stream(stream, port, received, None).await;
    port.closed(Channel::Data).await;
    result
}

async fn data_stream<S>(
    stream: S,
    port: &dyn ModemPort,
    mut received: mpsc::Receiver<Vec<u8>>,
    write_timeout: Option<Duration>,
) -> io::Result<()>
where
    S: AsyncRead + AsyncWrite + Unpin,
{
    let (mut read, mut write) = tokio::io::split(stream);
    let mut input = [0; 4096];
    let mut receiving = true;
    loop {
        tokio::select! {
            // Drain queued output before accepting more input from a backend
            // that reserves bounded delivery space while handling each block.
            biased;
            bytes = received.recv(), if receiving => {
                match bytes {
                    Some(bytes) => write_bytes(&mut write, &bytes, write_timeout).await?,
                    None => receiving = false,
                }
            }
            count = read.read(&mut input) => {
                let count = count?;
                if count == 0 { return Ok(()); }
                port.data(&input[..count]).await?;
            }
        }
    }
}

async fn write_bytes(
    writer: &mut (impl AsyncWrite + Unpin),
    bytes: &[u8],
    deadline: Option<Duration>,
) -> io::Result<()> {
    match deadline {
        Some(duration) => tokio::time::timeout(duration, writer.write_all(bytes))
            .await
            .map_err(|_| io::Error::new(io::ErrorKind::TimedOut, "host write stalled"))?,
        None => writer.write_all(bytes).await,
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::sync::{Arc, Mutex};

    #[tokio::test(start_paused = true)]
    async fn paired_control_heartbeat_keeps_an_idle_client_alive() {
        let (mut client, server) = tokio::io::duplex(128);
        let (_, notices) = mpsc::channel(1);
        let server = tokio::spawn(async move {
            let port = Port::default();
            control_stream(
                server,
                &port,
                notices,
                Some(Duration::from_secs(5)),
                true,
                HostProfile::default(),
            )
            .await
        });
        let start = Instant::now();
        for elapsed in [60, 120] {
            let mut reply = [0; 9];
            tokio::time::timeout(Duration::from_secs(61), client.read_exact(&mut reply))
                .await
                .unwrap()
                .unwrap();
            assert_eq!(&reply, b"IAMALIVE\r");
            assert_eq!(start.elapsed(), Duration::from_secs(elapsed));
        }
        drop(client);
        server.await.unwrap().unwrap();
    }
    #[tokio::test(start_paused = true)]
    async fn bounded_writer_fails_when_the_peer_stops_reading() {
        let (mut writer, _peer) = tokio::io::duplex(1);
        let error = write_bytes(&mut writer, b"blocked", Some(Duration::from_secs(5)))
            .await
            .unwrap_err();
        assert_eq!(error.kind(), io::ErrorKind::TimedOut);
    }

    #[derive(Default)]
    struct Port {
        bytes: Mutex<Vec<u8>>,
        closed: Mutex<usize>,
    }
    #[async_trait]
    impl ModemPort for Port {
        async fn command(&self, command: Command) -> Reply {
            match command {
                Command::Version => Reply::Version("Linkwise bench".into()),
                _ => Reply::Ok,
            }
        }
        async fn data(&self, bytes: &[u8]) -> io::Result<()> {
            self.bytes.lock().unwrap().extend(bytes);
            Ok(())
        }
        async fn closed(&self, _: Channel) {
            *self.closed.lock().unwrap() += 1;
        }
    }

    #[tokio::test]
    async fn managed_profile_checks_identity_again_after_each_attachment() {
        use reservation::{Capability, HostReservation};
        use tokio::net::TcpStream;

        tokio::time::timeout(Duration::from_secs(5), async {
            let port = Port::default();
            for digit in *b"ab" {
                let mut prefix = [digit; 65];
                prefix[64] = b'\n';
                let owner = Capability::read_from(&prefix[..]).unwrap();
                let host = HostReservation::bind_profile(&owner, HostProfile::VaracV1).await.unwrap();
                let (command, data) = host.ports().unwrap();
                let mut client = TcpStream::connect(("127.0.0.1", command)).await.unwrap();
                let mut bytes = TcpStream::connect(("127.0.0.1", data)).await.unwrap();
                client.write_all(&prefix).await.unwrap();
                bytes.write_all(&prefix).await.unwrap();
                let pair = host.accept(Instant::now() + Duration::from_secs(3)).await.unwrap();
                let (_, notices) = mpsc::channel(1);
                let (_, received) = mpsc::channel(1);
                let request = async move {
                    client.write_all(b"VERSION\rCHAT ON\rLISTEN ON\rCONNECT AA1AA BB2BB\rCHAT OFF\rMYCALL AA1AA AA1AA-T\rCHAT ON\r").await.unwrap();
                    let expected = b"VERSION Linkwise bench VARAC-V1\rWRONG\rWRONG\rWRONG\rOK\rOK\rOK\r";
                    let mut reply = vec![0; expected.len()];
                    client.read_exact(&mut reply).await.unwrap();
                    assert_eq!(reply, expected);
                };
                let (result, ()) = tokio::join!(pair.serve(&port, notices, received), request);
                result.unwrap();
            }
            assert_eq!(*port.closed.lock().unwrap(), 4);
        }).await.unwrap();
    }

    #[tokio::test]
    async fn command_transport_handles_fragmented_input_and_calls_cleanup_on_eof() {
        let port = Arc::new(Port::default());
        let (mut client, server) = tokio::io::duplex(256);
        let (_, notices) = mpsc::channel(4);
        let backend = port.clone();
        let task = tokio::spawn(async move { control(server, &*backend, notices).await });
        client.write_all(b"VER").await.unwrap();
        client
            .write_all(b"SION\rBW500\rNOTSUPPORTED\r")
            .await
            .unwrap();
        let expected = b"VERSION Linkwise bench\rOK\rWRONG\r";
        let mut response = vec![0; expected.len()];
        client.read_exact(&mut response).await.unwrap();
        assert_eq!(response, expected);
        drop(client);
        task.await.unwrap().unwrap();
        assert_eq!(*port.closed.lock().unwrap(), 1);
    }

    #[tokio::test]
    async fn data_transport_preserves_binary_bytes_in_both_directions() {
        let port = Arc::new(Port::default());
        let (mut client, server) = tokio::io::duplex(512);
        let (send, received) = mpsc::channel(4);
        let backend = port.clone();
        let task = tokio::spawn(async move { data(server, &*backend, received).await });
        let bytes: Vec<_> = (0..=255).collect();
        client.write_all(&bytes).await.unwrap();
        send.send(bytes.clone()).await.unwrap();
        let mut output = [0; 256];
        client.read_exact(&mut output).await.unwrap();
        assert_eq!(output.as_slice(), bytes);
        drop(client);
        task.await.unwrap().unwrap();
        assert_eq!(*port.bytes.lock().unwrap(), bytes);
        assert_eq!(*port.closed.lock().unwrap(), 1);
    }
}
