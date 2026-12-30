//! One-use loopback command and DATA attachment for a managed modem.

use super::{ModemPort, profile::HostProfile, tcp};
use sha2::{Digest, Sha256};
use std::{io, net::Ipv4Addr, time::Duration};
use tokio::{
    io::AsyncReadExt,
    net::{TcpListener, TcpStream},
    sync::mpsc,
    time::{Instant, timeout, timeout_at},
};

const PREFIX_SIZE: usize = 65;
const PREFIX_TIMEOUT: Duration = Duration::from_secs(1);

/// Proof shared privately by the supervisor and one managed modem child.
/// The supervisor supplies a fresh secret for each child, including on restart.
pub struct Capability([u8; 32]);

impl Capability {
    /// Read the existing wire format (64 hex digits and LF) from the private
    /// startup pipe. Retain only its digest for checking socket prefixes.
    pub fn read_from(mut input: impl io::Read) -> io::Result<Self> {
        let mut prefix = [0; PREFIX_SIZE];
        input.read_exact(&mut prefix)?;
        let (newline, digits) = prefix.split_last().expect("fixed-size capability");
        if *newline != b'\n' || !digits.iter().all(u8::is_ascii_hexdigit) {
            return Err(io::Error::new(
                io::ErrorKind::InvalidInput,
                "managed modem capability must be 64 hexadecimal digits and a newline",
            ));
        }
        Ok(Self(Sha256::digest(prefix).into()))
    }

    /// Consume one loopback listener, accepting the first socket that proves
    /// possession before the shared attachment deadline. The virtual audio
    /// cable uses the same proof and deadline as the host pair.
    pub async fn accept_socket(
        &self,
        listener: TcpListener,
        deadline: Instant,
    ) -> io::Result<TcpStream> {
        if !listener.local_addr()?.ip().is_loopback() {
            return Err(io::Error::new(
                io::ErrorKind::InvalidInput,
                "managed modem attachment requires a loopback listener",
            ));
        }
        let expired =
            || io::Error::new(io::ErrorKind::TimedOut, "managed modem attachment expired");
        timeout_at(deadline, async {
            loop {
                let (mut stream, _) = listener.accept().await?;
                let mut prefix = [0; PREFIX_SIZE];
                if !matches!(
                    timeout(PREFIX_TIMEOUT, stream.read_exact(&mut prefix)).await,
                    Ok(Ok(_))
                ) {
                    continue;
                }
                let digest = Sha256::digest(prefix);
                let difference = digest
                    .iter()
                    .zip(&self.0)
                    .fold(0, |bits, (actual, expected)| bits | (actual ^ expected));
                if difference == 0 {
                    // Tokio may poll an already-ready socket before its deadline timer.
                    if Instant::now() >= deadline {
                        return Err(expired());
                    }
                    return Ok(stream);
                }
            }
        })
        .await
        .map_err(|_| expired())?
    }
}

/// Both endpoints belong to the same capability from the time they are bound.
pub struct HostReservation<'a> {
    owner: &'a Capability,
    profile: HostProfile,
    control: TcpListener,
    data: TcpListener,
}

impl<'a> HostReservation<'a> {
    pub async fn bind(owner: &'a Capability) -> io::Result<Self> {
        Self::bind_profile(owner, HostProfile::default()).await
    }

    /// Pin the dialect to the supervisor's reservation before opening sockets.
    pub async fn bind_profile(owner: &'a Capability, profile: HostProfile) -> io::Result<Self> {
        let loopback = (Ipv4Addr::LOCALHOST, 0);
        let (control, data) =
            tokio::try_join!(TcpListener::bind(loopback), TcpListener::bind(loopback))?;
        Ok(Self {
            owner,
            profile,
            control,
            data,
        })
    }

    /// Ports for the supervisor's readiness record, in command, DATA order.
    pub fn ports(&self) -> io::Result<(u16, u16)> {
        Ok((
            self.control.local_addr()?.port(),
            self.data.local_addr()?.port(),
        ))
    }

    /// Consume the reservation. Failure or cancellation drops any half-pair.
    pub async fn accept(self, deadline: Instant) -> io::Result<ReservedPair> {
        let (control, data) = tokio::try_join!(
            self.owner.accept_socket(self.control, deadline),
            self.owner.accept_socket(self.data, deadline)
        )?;
        Ok(ReservedPair {
            control,
            data,
            profile: self.profile,
        })
    }
}

/// A pair whose command and DATA sockets proved possession of one capability.
pub struct ReservedPair {
    profile: HostProfile,
    control: TcpStream,
    data: TcpStream,
}

impl ReservedPair {
    /// Serve both channels for one modem session. An EOF ends the attachment.
    pub async fn serve(
        self,
        port: &dyn ModemPort,
        notices: mpsc::Receiver<Vec<u8>>,
        received: mpsc::Receiver<Vec<u8>>,
    ) -> io::Result<()> {
        tcp::serve_bound_pair(
            self.control,
            self.data,
            port,
            notices,
            received,
            self.profile,
        )
        .await
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use tokio::io::AsyncWriteExt;

    fn prefix(digit: u8) -> [u8; PREFIX_SIZE] {
        let mut bytes = [digit; PREFIX_SIZE];
        bytes[PREFIX_SIZE - 1] = b'\n';
        bytes
    }

    async fn connect(port: u16, prefix: &[u8], early: &[u8]) -> TcpStream {
        let mut socket = TcpStream::connect((Ipv4Addr::LOCALHOST, port))
            .await
            .unwrap();
        let mut wire = prefix.to_vec();
        wire.extend_from_slice(early);
        socket.write_all(&wire).await.unwrap();
        socket
    }

    #[tokio::test]
    async fn missing_mate_expires_the_reservation_and_releases_its_sockets() {
        let secret = prefix(b'a');
        let owner = Capability::read_from(&secret[..]).unwrap();
        let reservation = HostReservation::bind(&owner).await.unwrap();
        let (control, data) = reservation.ports().unwrap();
        // Queue a valid command socket and a partial DATA proof before starting
        // the clock. Neither can acquire a fresh deadline of its own.
        let mut command = connect(control, &secret, &[]).await;
        let mut partial = connect(data, &secret[..1], &[]).await;
        let deadline = Instant::now() + Duration::from_millis(50);
        assert!(matches!(
            reservation.accept(deadline).await,
            Err(error) if error.kind() == io::ErrorKind::TimedOut
        ));
        assert_eq!(command.read(&mut [0]).await.unwrap(), 0);
        assert_eq!(partial.read(&mut [0]).await.unwrap(), 0);
        for port in [control, data] {
            assert!(
                TcpStream::connect((Ipv4Addr::LOCALHOST, port))
                    .await
                    .is_err()
            );
        }
    }

    #[tokio::test]
    async fn ready_proofs_cannot_revive_an_expired_reservation() {
        let secret = prefix(b'a');
        let owner = Capability::read_from(&secret[..]).unwrap();
        let reservation = HostReservation::bind(&owner).await.unwrap();
        let (control, data) = reservation.ports().unwrap();
        let _command = connect(control, &secret, &[]).await;
        let _data = connect(data, &secret, &[]).await;
        assert!(matches!(
            reservation.accept(Instant::now()).await,
            Err(error) if error.kind() == io::ErrorKind::TimedOut
        ));
    }

    #[tokio::test]
    async fn host_pair_rejects_another_owner_and_a_retired_capability() {
        const CONTROL: &[u8; 8] = b"VERSION\r";
        const DATA: &[u8; 4] = &[0, 255, 13, 10];
        timeout(Duration::from_secs(5), async {
            let a = prefix(b'a');
            let b = prefix(b'b');
            let owner_a = Capability::read_from(&a[..]).unwrap();
            let owner_b = Capability::read_from(&b[..]).unwrap();
            let first = HostReservation::bind(&owner_a).await.unwrap();
            let next = HostReservation::bind(&owner_b).await.unwrap();
            let (control, data) = first.ports().unwrap();
            let (next_control, next_data) = next.ports().unwrap();
            let deadline = Instant::now() + Duration::from_secs(4);
            let server = async {
                let mut pair = first.accept(deadline).await.unwrap();
                let mut command = [0; CONTROL.len()];
                let mut bytes = [0; DATA.len()];
                pair.control.read_exact(&mut command).await.unwrap();
                pair.data.read_exact(&mut bytes).await.unwrap();
                assert_eq!(&command, CONTROL);
                assert_eq!(&bytes, DATA);
                drop(pair);

                let mut pair = next.accept(deadline).await.unwrap();
                pair.data.read_exact(&mut bytes).await.unwrap();
                assert_eq!(&bytes, DATA);
            };
            let clients = async {
                let mut command = connect(control, &a, CONTROL).await;
                let mut other_owner = connect(data, &b, &[]).await;
                assert_eq!(other_owner.read(&mut [0]).await.unwrap(), 0);
                let _bytes = connect(data, &a, DATA).await;
                // EOF proves the first reservation has already retired.
                assert_eq!(command.read(&mut [0]).await.unwrap(), 0);

                let mut stale = connect(next_control, &a, &[]).await;
                assert_eq!(stale.read(&mut [0]).await.unwrap(), 0);
                let _bytes = connect(next_data, &b, DATA).await;
                let _command = connect(next_control, &b, &[]).await;
            };
            tokio::join!(server, clients);
        })
        .await
        .unwrap();
    }
}
