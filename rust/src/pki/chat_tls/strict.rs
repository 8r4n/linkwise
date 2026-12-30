//! Experimental v3 mutual TLS over raw public keys (RFC 7250).
//! The existing station PKI validates both provisioned certificate chains and
//! revocation locally. Only their exact DER SubjectPublicKeyInfo values cross
//! TLS, which authenticates possession with ML-DSA-65 CertificateVerify.
use super::*;
use der::{Decode, Encode};
use rustls::{
    HandshakeKind,
    client::AlwaysResolvesClientRawPublicKeys,
    crypto::aws_lc_rs::{cipher_suite, default_provider, kx_group},
    server::{AlwaysResolvesServerRawPublicKeys, NoServerSessionStorage},
    sign::CertifiedKey,
};

const PROTOCOL: &[u8] = b"linkwise-chat/3";
const SCHEME: SignatureScheme = SignatureScheme::ML_DSA_65;
const SESSION_LABEL: &[u8] = b"EXPORTER-Linkwise-chat-v3-session-id";

impl ChatTls {
    // Only the in-memory setup demo uses raw keys without station certificates.
    #[cfg(any(unix, windows))]
    pub(in crate::pki) fn demo_channel(
        local: &aws_lc_rs::signature::PqdsaKeyPair,
        peer: &aws_lc_rs::signature::PqdsaKeyPair,
        peer_call: &str,
        caller: bool,
        transcript: &[u8],
    ) -> io::Result<Self> {
        use aws_lc_rs::{encoding::AsDer, signature::KeyPair};
        let tls = connect(
            local
                .public_key()
                .as_der()
                .map_err(other)?
                .as_ref()
                .to_vec(),
            PrivatePkcs8KeyDer::from(local.to_pkcs8v1().map_err(other)?.as_ref().to_vec()),
            peer.public_key().as_der().map_err(other)?.as_ref().to_vec(),
            peer_call,
            caller,
        )?;
        Ok(Self::start(
            Box::new(tls),
            transcript.to_vec(),
            caller,
            true,
        ))
    }

    pub(super) fn ensure_live(&self) -> io::Result<()> {
        if self.strict.as_ref().is_some_and(|p| p.failed) {
            return Err(other("strict TLS channel failed"));
        }
        Ok(())
    }

    // Keep each handshake flight on one half-duplex turn. Rustls queues a
    // compatibility CCS when the client parses ServerHello. Flush it with
    // the client Finished. Send the responder binding after the caller's.
    pub(super) fn wait_for_flight(&self) -> bool {
        self.strict.as_ref().is_some_and(|progress| {
            if self.caller {
                progress.handshake_bytes != 0 && self.connection.is_handshaking()
            } else {
                !self.connection.is_handshaking() && !self.ready
            }
        })
    }

    pub(crate) fn session_id(&self) -> io::Result<[u8; 32]> {
        if !self.ready || self.strict.is_none() {
            return Err(other("strict chat session has not verified both bindings"));
        }
        // The transcript can identify this session without disclosing exporter bytes.
        let bytes = self.connection.export(SESSION_LABEL, &self.transcript)?;
        Ok(super::super::sha256(&bytes))
    }

    pub(crate) fn strict_incomplete(&self) -> bool {
        self.strict.as_ref().is_some_and(|p| {
            !self.ready || !p.binding_sent || p.header_used != 0 || p.remaining != 0
        })
    }
}

/// Track complete outer TLS records for disconnect diagnostics only. Rustls
/// parses and authenticates the bytes. Never allocate from a wire length.
#[derive(Default)]
pub(super) struct Progress {
    header: [u8; 5],
    header_used: usize,
    remaining: usize,
    handshake_bytes: usize,
    pub(super) failed: bool,
    pub(super) binding_sent: bool,
}

impl Progress {
    pub(super) fn track(&mut self, mut wire: &[u8], ready: bool) -> io::Result<()> {
        if !ready {
            self.handshake_bytes += wire.len();
            if self.handshake_bytes > MAX_PENDING_BYTES {
                return Err(other("strict chat handshake exceeds byte limit"));
            }
        }
        while !wire.is_empty() {
            if self.remaining > 0 {
                let n = self.remaining.min(wire.len());
                self.remaining -= n;
                wire = &wire[n..];
            } else {
                let n = (self.header.len() - self.header_used).min(wire.len());
                self.header[self.header_used..self.header_used + n].copy_from_slice(&wire[..n]);
                self.header_used += n;
                wire = &wire[n..];
                if self.header_used == self.header.len() {
                    self.remaining = u16::from_be_bytes([self.header[3], self.header[4]]) as usize;
                    self.header_used = 0;
                }
            }
        }
        Ok(())
    }
}

fn spki(cert: &CertificateDer<'_>) -> io::Result<Vec<u8>> {
    x509_cert::Certificate::from_der(cert.as_ref())
        .map_err(other)?
        .tbs_certificate
        .subject_public_key_info
        .to_der()
        .map_err(other)
}

pub(super) fn connection(
    local: &CertificateDer<'_>,
    key: &[u8],
    peer: &CertificateDer<'_>,
    callsign: &str,
    caller: bool,
) -> io::Result<StrictTls> {
    connect(
        spki(local)?,
        super::super::identity::private_key(true, key)?,
        spki(peer)?,
        callsign,
        caller,
    )
}

fn connect(
    local: Vec<u8>,
    key: PrivatePkcs8KeyDer<'static>,
    peer: Vec<u8>,
    callsign: &str,
    caller: bool,
) -> io::Result<StrictTls> {
    let mut provider = default_provider();
    provider.cipher_suites = vec![cipher_suite::TLS13_AES_256_GCM_SHA384];
    provider.kx_groups = vec![kx_group::SECP256R1MLKEM768];
    let key = provider
        .key_provider
        .load_private_key(PrivateKeyDer::Pkcs8(key))
        .map_err(other)?;
    if local == peer
        || key.public_key().as_deref() != Some(&local)
        || key.choose_scheme(&[SCHEME]).is_none()
    {
        return Err(other(
            "strict TLS requires a distinct matching ML-DSA-65 station key",
        ));
    }
    let identity = Arc::new(CertifiedKey::new(vec![CertificateDer::from(local)], key));
    let verifier = Arc::new(VerifiedPeer {
        certificate: CertificateDer::from(peer),
        scheme: SCHEME,
        algorithms: provider.signature_verification_algorithms,
    });
    let mut channel = if caller {
        let mut config = ClientConfig::builder_with_provider(Arc::new(provider))
            .with_protocol_versions(&[&rustls::version::TLS13])
            .map_err(other)?
            .dangerous()
            .with_custom_certificate_verifier(verifier)
            .with_client_cert_resolver(Arc::new(AlwaysResolvesClientRawPublicKeys::new(identity)));
        config.resumption = Resumption::disabled();
        config.enable_early_data = false;
        config.enable_sni = false;
        config.alpn_protocols = vec![PROTOCOL.to_vec()];
        config.max_fragment_size = Some(1024);
        if !config.fips() {
            return Err(other("strict TLS client failed the FIPS provider check"));
        }
        let name = ServerName::try_from(format!(
            "{}.radio.linkwise.invalid",
            callsign.to_ascii_lowercase()
        ))
        .map_err(other)?;
        Connection::Client(ClientConnection::new(Arc::new(config), name).map_err(other)?)
    } else {
        let mut config = ServerConfig::builder_with_provider(Arc::new(provider))
            .with_protocol_versions(&[&rustls::version::TLS13])
            .map_err(other)?
            .with_client_cert_verifier(verifier)
            .with_cert_resolver(Arc::new(AlwaysResolvesServerRawPublicKeys::new(identity)));
        config.session_storage = Arc::new(NoServerSessionStorage {});
        config.send_tls13_tickets = 0;
        config.max_early_data_size = 0;
        config.alpn_protocols = vec![PROTOCOL.to_vec()];
        config.max_fragment_size = Some(1024);
        if !config.fips() {
            return Err(other("strict TLS server failed the FIPS provider check"));
        }
        Connection::Server(ServerConnection::new(Arc::new(config)).map_err(other)?)
    };
    channel.set_buffer_limit(Some(MAX_PENDING_BYTES));
    Ok(StrictTls(channel))
}

pub(super) struct StrictTls(Connection);

impl WireTls for StrictTls {
    fn next(&mut self) -> io::Result<Option<Vec<u8>>> {
        self.0.next()
    }

    fn wants_write(&self) -> bool {
        self.0.wants_write()
    }

    fn is_handshaking(&self) -> bool {
        self.0.is_handshaking()
    }

    fn write_plain(&mut self, bytes: &[u8]) -> io::Result<()> {
        // A whole v3 statement fits below this limit. Avoid partial writes
        // into rustls' bounded queue, including record overhead.
        if bytes.len() > MAX_PENDING_BYTES / 2 {
            return Err(other("strict chat application write exceeds byte limit"));
        }
        self.0.write_plain(bytes)
    }

    fn export(&self, label: &[u8], context: &[u8]) -> io::Result<[u8; 32]> {
        self.0.export(label, context)
    }

    fn receive(&mut self, bytes: &[u8]) -> io::Result<Vec<u8>> {
        self.0.receive(bytes)
    }

    fn check_profile(&self) -> io::Result<()> {
        if self.0.protocol_version() != Some(ProtocolVersion::TLSv1_3)
            || self.0.negotiated_cipher_suite().map(|s| s.suite())
                != Some(CipherSuite::TLS13_AES_256_GCM_SHA384)
            || self.0.negotiated_key_exchange_group().map(|g| g.name())
                != Some(NamedGroup::secp256r1MLKEM768)
            || self.0.alpn_protocol() != Some(PROTOCOL)
            || self.0.handshake_kind() != Some(HandshakeKind::Full)
            || !matches!(self.0.peer_certificates(), Some([_]))
        {
            return Err(other("strict TLS profile verification failed"));
        }
        Ok(())
    }

    fn key_exchange(&self) -> &'static str {
        "P-256 + ML-KEM-768, ML-DSA-65"
    }
}

#[cfg(test)]
mod acvp;

#[cfg(test)]
mod tests {
    use super::*;
    use aws_lc_rs::{
        encoding::AsDer,
        signature::{KeyPair, ML_DSA_65_SIGNING, PqdsaKeyPair},
    };

    // These tests exercise the wire protocol independently of X.509 provisioning.
    struct Station {
        spki: Vec<u8>,
        key: PrivatePkcs8KeyDer<'static>,
    }

    impl Station {
        fn generate() -> Self {
            let key = PqdsaKeyPair::generate(&ML_DSA_65_SIGNING).unwrap();
            Self {
                spki: key.public_key().as_der().unwrap().as_ref().to_vec(),
                key: PrivatePkcs8KeyDer::from(key.to_pkcs8v1().unwrap().as_ref().to_vec()),
            }
        }

        fn start(&self, peer: &Self, caller: bool, context: &[u8]) -> ChatTls {
            let tls = connect(
                self.spki.clone(),
                self.key.clone_key(),
                peer.spki.clone(),
                if caller { "AB2CD" } else { "AB1CD" },
                caller,
            )
            .unwrap();
            ChatTls::start(Box::new(tls), context.to_vec(), caller, true)
        }
    }

    fn handshake(a: &mut ChatTls, b: &mut ChatTls) -> io::Result<()> {
        assert!(a.session_id().is_err() && b.session_id().is_err());
        assert!(a.strict_incomplete() && b.strict_incomplete());
        assert!(a.send(b"early").is_err() && b.send(b"early").is_err());
        let mut bytes = [0; 2];
        let mut chunks = [0; 2];
        for i in 0..32 {
            let direction = i % 2;
            let (sender, receiver) = if direction == 0 {
                (&mut *a, &mut *b)
            } else {
                (&mut *b, &mut *a)
            };
            while let Some(wire) = sender.next()? {
                assert!((1..=WIRE_CHUNK).contains(&wire.len()));
                chunks[direction] += 1;
                bytes[direction] += wire.len();
                assert!(bytes[direction] <= MAX_PENDING_BYTES);
                for part in wire.chunks(193) {
                    assert!(receiver.receive(part)?.is_empty());
                    if !receiver.ready() {
                        assert!(receiver.session_id().is_err());
                    }
                }
            }
            if a.ready() && b.ready() && !a.wants_write() && !b.wants_write() {
                assert!(!a.strict_incomplete() && !b.strict_incomplete());
                eprintln!("strict TLS caller/responder bytes {bytes:?}, chunks {chunks:?}");
                return Ok(());
            }
        }
        panic!("strict TLS handshake stalled");
    }

    #[test]
    fn strict_tls_session_is_fresh_and_binds_both_directions() {
        let alice = Station::generate();
        let bob = Station::generate();
        let mut prior = None;
        for _ in 0..2 {
            let mut a = alice.start(&bob, true, b"context");
            let mut b = bob.start(&alice, false, b"context");
            handshake(&mut a, &mut b).unwrap();
            let id = a.session_id().unwrap();
            assert_eq!(id, b.session_id().unwrap());
            assert_ne!(prior.replace(id), Some(id));
            assert_eq!(a.key_exchange(), "P-256 + ML-KEM-768, ML-DSA-65");
            assert!(a.send(&vec![1; MAX_PENDING_BYTES]).is_err());
            assert!(!a.wants_write());
            let data = vec![42; 5300];
            a.send(&data).unwrap();
            let mut received = Vec::new();
            while let Some(wire) = a.next().unwrap() {
                received.extend(b.receive(&wire[..2]).unwrap());
                assert!(b.strict_incomplete());
                received.extend(b.receive(&wire[2..]).unwrap());
            }
            assert!(!b.strict_incomplete());
            assert_eq!(data, received);
            b.send(b"answer").unwrap();
            assert_eq!(a.receive(&b.next().unwrap().unwrap()).unwrap(), b"answer");
            b.send(b"tamper").unwrap();
            let mut wire = b.next().unwrap().unwrap();
            *wire.last_mut().unwrap() ^= 1;
            a.send(b"queued before failure").unwrap();
            assert!(a.receive(&wire).is_err());
            assert!(!a.ready() && !a.wants_write());
            assert!(a.next().is_err() && a.session_id().is_err());
        }
    }

    #[test]
    fn strict_tls_rejects_wrong_pin_in_either_role_and_wrong_context() {
        let alice = Station::generate();
        let bob = Station::generate();
        let mallory = Station::generate();
        for (caller_pin, responder_pin, context) in [
            (&mallory, &alice, "context"),
            (&bob, &mallory, "context"),
            (&bob, &alice, "different"),
        ] {
            let mut a = alice.start(caller_pin, true, b"context");
            let mut b = bob.start(responder_pin, false, context.as_bytes());
            let err = handshake(&mut a, &mut b).unwrap_err();
            if context == "different" {
                assert!(err.to_string().contains("TLS binding"));
            }
            assert!(!a.ready() && !b.ready());
            let failed = if caller_pin.spki == mallory.spki {
                &mut a
            } else {
                &mut b
            };
            assert!(!failed.wants_write() && failed.next().is_err());
        }
    }

    fn deliver(from: &mut ChatTls, to: &mut ChatTls) {
        assert!(from.wants_write());
        while let Some(chunk) = from.next().unwrap() {
            assert!(to.receive(&chunk).unwrap().is_empty());
        }
    }

    #[test]
    fn no_interleaved_half_duplex_handshake_writes() {
        let alice = Station::generate();
        let bob = Station::generate();
        let mut a = alice.start(&bob, true, b"context");
        let mut b = bob.start(&alice, false, b"context");
        deliver(&mut a, &mut b);
        while let Some(chunk) = b.next().unwrap() {
            a.receive(&chunk).unwrap();
            if b.wants_write() {
                assert!(!a.wants_write());
                assert!(a.next().unwrap().is_none());
            }
        }
        deliver(&mut a, &mut b);
        deliver(&mut b, &mut a);
        assert!(a.ready() && b.ready());
    }

    #[test]
    fn only_release_coalesced_data_after_both_bindings() {
        let alice = Station::generate();
        let bob = Station::generate();
        let mut a = alice.start(&bob, true, b"context");
        let mut b = bob.start(&alice, false, b"context");
        deliver(&mut a, &mut b);
        deliver(&mut b, &mut a);
        deliver(&mut a, &mut b);
        assert!(b.ready() && !a.ready());
        let mut reply = b.next().unwrap().unwrap();
        b.send(b"after binding").unwrap();
        reply.extend(b.next().unwrap().unwrap());
        assert_eq!(a.receive(&reply).unwrap(), b"after binding");
        assert_eq!(a.session_id().unwrap(), b.session_id().unwrap());

        // Simulate a peer skipping ChatTls::send's check. A valid caller
        // binding cannot authorize application bytes before the reply.
        let mut a = alice.start(&bob, true, b"context");
        let mut b = bob.start(&alice, false, b"context");
        deliver(&mut a, &mut b);
        deliver(&mut b, &mut a);
        a.connection.write_plain(b"premature").unwrap();
        let mut flight = Vec::new();
        while let Some(chunk) = a.next().unwrap() {
            flight.extend(chunk);
        }
        let cut = flight.len() - 256;
        for part in flight[..cut].chunks(WIRE_CHUNK) {
            assert!(b.receive(part).unwrap().is_empty());
        }
        assert!(b.receive(&flight[cut..]).is_err());
        assert!(!b.ready() && !b.wants_write());
    }

    #[test]
    fn client_hello_offers_only_the_strict_profile() {
        let mut caller = Station::generate().start(&Station::generate(), true, b"context");
        let mut server = rustls::server::Acceptor::default();
        while let Some(wire) = caller.next().unwrap() {
            let mut unread = wire.as_slice();
            while !unread.is_empty() {
                assert!(server.read_tls(&mut unread).unwrap() > 0);
            }
        }
        let accepted = server.accept().unwrap().unwrap();
        let hello = accepted.client_hello();
        assert_eq!(hello.alpn().unwrap().collect::<Vec<_>>(), [PROTOCOL]);
        assert_eq!(hello.signature_schemes(), [SCHEME]);
        assert_eq!(
            hello.named_groups().unwrap(),
            [NamedGroup::secp256r1MLKEM768]
        );
        assert_eq!(
            hello.cipher_suites(),
            [CipherSuite::TLS13_AES_256_GCM_SHA384]
        );
    }

    #[test]
    fn rejects_same_identity_mismatched_key_and_excess_handshake_bytes() {
        let a = Station::generate();
        let b = Station::generate();
        let wrong = PqdsaKeyPair::generate(&aws_lc_rs::signature::ML_DSA_44_SIGNING).unwrap();
        let wrong_spki = wrong.public_key().as_der().unwrap().as_ref().to_vec();
        let wrong_key = PrivatePkcs8KeyDer::from(wrong.to_pkcs8v1().unwrap().as_ref().to_vec());
        assert!(connect(wrong_spki, wrong_key, b.spki.clone(), "AB2CD", true).is_err());
        assert!(connect(a.spki.clone(), a.key, a.spki.clone(), "AB2CD", true).is_err());
        assert!(connect(a.spki, b.key, b.spki, "AB2CD", true).is_err());
        let mut p = Progress::default();
        p.track(&vec![0; MAX_PENDING_BYTES], false).unwrap();
        assert!(p.track(&[0], false).is_err());
    }
}
