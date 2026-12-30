//! Experimental TLS-first chat. The modem conveys binary TLS fragments.
//! A statement is independently verifiable with the two provisioned certificates.
#[cfg(any(unix, windows))]
pub(crate) mod demo;
mod history;
use super::{ChatTls, Failure, Pki, Receipts, Session, State, codec, invalid};
use aws_lc_rs::digest::{Context, SHA256};
use base64::{Engine, engine::general_purpose::STANDARD};
pub(crate) use history::{archive_chat, verify_chat_history};
use serde::{Deserialize, Serialize};
use std::{collections::VecDeque, io, path::Path};

const TAG: &[u8] = b"\0LW3";
pub(super) const MAX_WIRE: usize = 2304 + TAG.len();
const SUITE: &[u8] = b"linkwise-chat/3\0TLS13-P256MLKEM768-AES256GCM-SHA384-MLDSA65\0";
const MESSAGE: &str = "linkwise/chat/message/3";
const RECEIPT: &str = "linkwise/chat/receipt/3";
const HEADER: usize = 1 + 8 + 8 + 32;
const SIGNATURE: usize = 3309;
const MAX_RECORD: usize = HEADER + codec::MAX_TEXT + SIGNATURE;
const WINDOW: usize = 256;
type Hash = [u8; 32];
const EMPTY: Hash = [0; 32];

pub(super) fn wire(chunk: &[u8]) -> io::Result<Vec<u8>> {
    if !(1..=MAX_WIRE - TAG.len()).contains(&chunk.len()) {
        return Err(invalid("invalid strict TLS fragment length"));
    }
    codec::encode_record(&[TAG, chunk].concat())
}

fn binding(caller: (&str, Hash), responder: (&str, Hash)) -> io::Result<Vec<u8>> {
    let mut result = SUITE.to_vec();
    for (station, leaf) in [caller, responder] {
        result.push(u8::try_from(station.len()).map_err(|_| invalid("invalid callsign"))?);
        result.extend_from_slice(station.as_bytes());
        result.extend_from_slice(&leaf);
    }
    Ok(result)
}

// The PKI also length-prefixes the domain, sender, recipient and payload.
fn payload(session: Hash, caller: bool, sender: Hash, recipient: Hash, body: &[u8]) -> Vec<u8> {
    [
        SUITE,
        &session,
        &[u8::from(caller)],
        &sender,
        &recipient,
        body,
    ]
    .concat()
}

fn commit(previous: Hash, record: &[u8]) -> Hash {
    let mut hash = Context::new(&SHA256);
    hash.update(b"linkwise/chat/accepted/3\0");
    hash.update(&previous);
    hash.update(record);
    hash.finish().as_ref().try_into().expect("SHA-256 length")
}

struct Statement<'a> {
    sequence: u64,
    through: u64,
    commitment: Hash,
    text: Option<&'a str>,
}

impl Statement<'_> {
    fn domain(&self) -> &'static str {
        if self.text.is_some() {
            MESSAGE
        } else {
            RECEIPT
        }
    }

    fn body(&self) -> Vec<u8> {
        let mut out = vec![if self.text.is_some() { b'M' } else { b'R' }];
        out.extend_from_slice(&self.sequence.to_be_bytes());
        out.extend_from_slice(&self.through.to_be_bytes());
        out.extend_from_slice(&self.commitment);
        out.extend_from_slice(self.text.unwrap_or_default().as_bytes());
        out
    }
}

fn parse(record: &[u8]) -> io::Result<(Statement<'_>, &[u8], &[u8])> {
    if !(HEADER + SIGNATURE..=MAX_RECORD).contains(&record.len()) {
        return Err(invalid("invalid strict chat record length"));
    }
    let (body, signature) = record.split_at(record.len() - SIGNATURE);
    let sequence = u64::from_be_bytes(body[1..9].try_into().unwrap());
    let through = u64::from_be_bytes(body[9..17].try_into().unwrap());
    let commitment: Hash = body[17..HEADER].try_into().unwrap();
    if (through == 0) != (commitment == EMPTY) {
        return Err(invalid("invalid receipt commitment"));
    }
    let text = match body[0] {
        b'M' if sequence != 0 => {
            let text =
                std::str::from_utf8(&body[HEADER..]).map_err(|_| invalid("invalid UTF-8"))?;
            codec::validate(text)?;
            Some(text)
        }
        b'R' if sequence == 0 && through != 0 && body.len() == HEADER => None,
        _ => return Err(invalid("invalid strict chat statement")),
    };
    Ok((
        Statement {
            sequence,
            through,
            commitment,
            text,
        },
        body,
        signature,
    ))
}

fn verify<'a>(
    pki: &Pki,
    from: &str,
    caller: bool,
    session: Hash,
    raw: &'a [u8],
) -> io::Result<Statement<'a>> {
    let (local, peer) = pki.chat_key_ids(from)?;
    let (statement, body, signature) = parse(raw)?;
    pki.strict_verify(
        statement.domain(),
        from,
        &payload(session, caller, peer, local, body),
        signature,
    )?;
    Ok(statement)
}

#[derive(Clone, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Proof {
    version: u8,
    sender: String,
    recipient: String,
    sender_is_caller: bool,
    session: String,
    record: String,
}

const PROFILE: &str = "p256_mlkem768_mldsa65";

fn decode(value: &str) -> io::Result<Vec<u8>> {
    STANDARD
        .decode(value)
        .map_err(|_| invalid("invalid proof encoding"))
}

impl Proof {
    fn contents(&self) -> io::Result<(Hash, Vec<u8>)> {
        if self.version != 3 {
            return Err(invalid("wrong proof version"));
        }
        let session = decode(&self.session)?
            .try_into()
            .map_err(|_| invalid("invalid proof session"))?;
        Ok((session, decode(&self.record)?))
    }

    fn report(&self, verified: &Statement<'_>, trust: &str) -> serde_json::Value {
        serde_json::json!({
            "version": 3, "verified_sender": self.sender, "recipient": self.recipient,
            "sender_is_caller": self.sender_is_caller, "session": self.session,
            "profile": PROFILE, "signature_algorithm": "ML-DSA-65", "trust": trust,
            "kind": if verified.text.is_some() { "message" } else { "receipt" },
            "message": { "sequence": verified.sequence, "text": verified.text,
                "through": verified.through, "commitment": STANDARD.encode(verified.commitment) }
        })
    }
}

pub(crate) fn verify_proof(pki: &Pki, data: &[u8]) -> io::Result<serde_json::Value> {
    let proof: Proof = serde_json::from_slice(data)?;
    if proof.recipient != pki.callsign() || !pki.has_peer(&proof.sender) {
        return Err(invalid("wrong proof stations"));
    }
    let (session, record) = proof.contents()?;
    let verified = verify(pki, &proof.sender, proof.sender_is_caller, session, &record)?;
    Ok(proof.report(&verified, "current_profile"))
}

#[derive(Default)]
pub(super) struct Evidence {
    message: Option<Proof>,
    receipt: Option<Proof>,
}

impl Evidence {
    pub(super) fn export(&self, peer: &str, path: &Path, receipt: bool) -> io::Result<()> {
        let proof = if receipt {
            &self.receipt
        } else {
            &self.message
        };
        let proof = proof
            .as_ref()
            .filter(|p| p.sender == peer)
            .ok_or_else(|| invalid("no matching verified proof for this peer"))?;
        Session::save_proof(path, proof)
    }
}

#[derive(Clone)]
pub(super) struct Stream {
    session: Hash,
    sent: u64,
    received: u64,
    head: Hash,
    // Index zero is the confirmed prefix. Bound memory even if the peer never replies.
    pending: VecDeque<Hash>,
}

impl Stream {
    fn new(session: Hash) -> Self {
        Self {
            session,
            sent: 0,
            received: 0,
            head: EMPTY,
            pending: VecDeque::from([EMPTY]),
        }
    }

    pub(super) fn received(&self) -> u64 {
        self.received
    }
    pub(super) fn sent(&self) -> u64 {
        self.sent
    }

    fn accept(
        &mut self,
        receipts: &mut Receipts,
        st: &Statement<'_>,
        record: &[u8],
    ) -> io::Result<()> {
        if st.text.is_some() && self.received.checked_add(1) != Some(st.sequence) {
            return Err(invalid("invalid strict message sequence"));
        }
        let index = st
            .through
            .checked_sub(receipts.confirmed)
            .and_then(|i| usize::try_from(i).ok())
            .ok_or_else(|| invalid("stale signed receipt"))?;
        if self.pending.get(index) != Some(&st.commitment) {
            return Err(invalid("signed receipt does not match sent messages"));
        }
        if st.text.is_none() && index == 0 {
            return Err(invalid("duplicate standalone receipt"));
        }
        if st.through != 0 {
            receipts.confirm(st.through, self.sent)?;
            self.pending.drain(..index);
        }
        if st.text.is_some() {
            self.received = st.sequence;
            self.head = commit(self.head, record);
        }
        Ok(())
    }
}

impl Session {
    pub(super) fn start_strict(&mut self) -> Result<(), Failure> {
        let (local, peer) = self.pki.chat_key_ids(&self.peer)?;
        let a = (self.pki.callsign(), local);
        let b = (self.peer.as_str(), peer);
        let context = if self.caller {
            binding(a, b)
        } else {
            binding(b, a)
        }?;
        self.tls = Some(
            ChatTls::new(&self.pki, &self.peer, self.caller, context)
                .map_err(Failure::Encryption)?,
        );
        self.state = State::Binding;
        self.evidence = Evidence::default();
        Ok(())
    }

    pub(super) fn send_strict(&mut self, text: Option<&str>) -> io::Result<()> {
        let State::Bound(stream) = &mut self.state else {
            return Err(invalid("wait for peer verification"));
        };
        let channel = self
            .tls
            .as_mut()
            .ok_or_else(|| invalid("missing strict TLS channel"))?;
        if !channel.ready() || channel.wants_write() || stream.received != self.receipts.delivered {
            return Err(invalid("strict chat is busy"));
        }
        let sequence = if let Some(line) = text {
            codec::validate(line)?;
            if stream.pending.len() > WINDOW {
                return Err(invalid("wait for peer receipts"));
            }
            stream
                .sent
                .checked_add(1)
                .ok_or_else(|| invalid("signed sequence exhausted"))?
        } else {
            0
        };
        let st = Statement {
            sequence,
            through: self.receipts.delivered,
            commitment: stream.head,
            text,
        };
        let mut record = st.body();
        let (local, peer) = self.pki.chat_key_ids(&self.peer)?;
        let signed = payload(stream.session, self.caller, local, peer, &record);
        let signature = self.pki.strict_sign(st.domain(), &self.peer, &signed)?;
        if signature.len() != SIGNATURE {
            return Err(invalid("invalid ML-DSA-65 signature length"));
        }
        record.extend_from_slice(&signature);
        channel.send(&codec::encode_record(&record)?)?;
        if text.is_some() {
            stream.sent = sequence;
            stream
                .pending
                .push_back(commit(*stream.pending.back().unwrap(), &record));
            self.tls_text_sequence = Some(sequence);
        }
        self.receipts.queued = st.through;
        Ok(())
    }

    pub(super) fn receive_strict(&mut self, wire: &[u8]) -> Result<Vec<String>, Failure> {
        let chunk = wire
            .strip_prefix(TAG)
            .filter(|c| !c.is_empty() && wire.len() <= MAX_WIRE)
            .ok_or_else(|| invalid("expected a strict TLS fragment"))?;
        let channel = self
            .tls
            .as_mut()
            .ok_or_else(|| invalid("missing strict TLS channel"))?;
        let plaintext = channel.receive(chunk).map_err(Failure::Encryption)?;
        let mut messages = Vec::new();
        if matches!(self.state, State::Binding) && channel.ready() {
            self.pki.refresh_revocation(Some(&self.peer))?;
            self.state = State::Bound(Box::new(Stream::new(channel.session_id()?)));
            messages.push(format!("Verified peer: {}", self.peer));
            messages.push(format!(
                "Encryption enabled. TLS 1.3 with {}.",
                channel.key_exchange()
            ));
        }
        if plaintext.is_empty() {
            return Ok(messages);
        }
        let State::Bound(stream) = &mut self.state else {
            return Err(invalid("early strict chat data").into());
        };
        let mut records = Vec::new();
        self.protected_records
            .push_bounded(&plaintext, MAX_RECORD, |r| records.push(r.to_vec()))?;
        if records.is_empty() {
            return Ok(messages);
        }
        // Publish the entire batch or none of it. A malformed trailing
        // statement must not advance an acknowledgment or leave a proof.
        self.pki.refresh_revocation(Some(&self.peer))?;
        let mut accepted = stream.as_ref().clone();
        let mut receipts = self.receipts.clone();
        let mut evidence = Evidence::default();
        for record in records {
            let st = verify(&self.pki, &self.peer, !self.caller, stream.session, &record)?;
            accepted.accept(&mut receipts, &st, &record)?;
            let proof = Proof {
                version: 3,
                sender: self.peer.clone(),
                recipient: self.pki.callsign().into(),
                sender_is_caller: !self.caller,
                session: STANDARD.encode(stream.session),
                record: STANDARD.encode(&record),
            };
            if st.through != 0 {
                evidence.receipt = Some(proof.clone());
            }
            if let Some(text) = st.text {
                messages.push(super::format_message(
                    &self.peer,
                    super::MessageProtection::Encrypted,
                    text,
                ));
                evidence.message = Some(proof);
            }
        }
        **stream = accepted;
        self.receipts = receipts;
        if evidence.message.is_some() {
            self.evidence.message = evidence.message;
        }
        if evidence.receipt.is_some() {
            self.evidence.receipt = evidence.receipt;
        }
        Ok(messages)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn message(text: &str) -> Vec<u8> {
        let mut raw = Statement {
            sequence: 1,
            through: 0,
            commitment: EMPTY,
            text: Some(text),
        }
        .body();
        raw.extend([0x5a; SIGNATURE]);
        raw
    }

    #[test]
    fn strict_binary_bounds_and_every_split() {
        let raw = message(&"x".repeat(codec::MAX_TEXT));
        assert_eq!(raw.len(), MAX_RECORD);
        assert!(parse(&raw).is_ok());
        let packet = codec::encode_record(&raw).unwrap();
        for split in 0..=packet.len() {
            let mut decoder = codec::Decoder::default();
            let mut seen = 0;
            for part in [&packet[..split], &packet[split..]] {
                decoder
                    .push_bounded(part, MAX_RECORD, |body| {
                        assert_eq!(body, raw);
                        seen += 1;
                    })
                    .unwrap();
            }
            assert!(!decoder.incomplete());
            assert_eq!(seen, 1);
        }
        let mut decoder = codec::Decoder::default();
        assert!(
            decoder
                .push_bounded(b"4383 ", MAX_RECORD, |_| panic!())
                .is_err()
        );
        assert!(wire(&[0; 2305]).is_err() && wire(&[]).is_err());
        let wire = wire(&[1; 2304]).unwrap();
        let mut count = 0;
        decoder = codec::Decoder::default();
        decoder
            .push_bounded(&[&wire[..], &wire].concat(), MAX_WIRE, |body| {
                assert_eq!(body.len(), MAX_WIRE);
                assert!(body.starts_with(TAG));
                count += 1;
            })
            .unwrap();
        assert_eq!(count, 2);
    }

    #[test]
    fn strict_statement_has_only_one_encoding_per_kind() {
        for invalid in ["", "\n", " ", "a\u{7f}", &"x".repeat(1025)] {
            assert!(parse(&message(invalid)).is_err());
        }
        let raw = message("valid");
        for n in [0, 1, HEADER, SIGNATURE, SIGNATURE + HEADER] {
            assert!(parse(&raw[..n]).is_err());
        }
        for (offset, value) in [
            (0, b'X'),
            (0, b'R'),
            (8, 0),
            (16, 1),
            (17, 1),
            (HEADER, 0xff),
        ] {
            let mut corrupted = raw.clone();
            corrupted[offset] = value;
            assert!(parse(&corrupted).is_err());
        }
    }

    #[test]
    fn strict_acknowledgments_commit_to_accepted_bytes_and_order() {
        let mut received = Stream::new([42; 32]);
        let mut receipts = Receipts::default();
        let raw = message("first");
        let (first, _, _) = parse(&raw).unwrap();
        received.accept(&mut receipts, &first, &raw).unwrap();
        assert_eq!(receipts.delivered, 0);
        assert_ne!(received.head, commit(EMPTY, &message("other")));
        assert!(received.accept(&mut receipts, &first, &raw).is_err());
        assert_eq!(received.received(), 1);
        assert_eq!(received.head, commit(EMPTY, &raw));
        let mut sent = Stream::new([42; 32]);
        sent.sent = 2;
        let next = commit(received.head, &message("another"));
        sent.pending.extend([received.head, next]);
        let mut receipt = Statement {
            sequence: 0,
            through: 1,
            commitment: next,
            text: None,
        };
        assert!(sent.accept(&mut receipts, &receipt, b"").is_err());
        assert!(receipts.take().is_none());
        receipt.through = u64::MAX;
        assert!(sent.accept(&mut receipts, &receipt, b"").is_err());
        receipt.through = 2;
        sent.accept(&mut receipts, &receipt, b"").unwrap();
        assert_eq!(receipts.take(), Some(2));
        assert_eq!(sent.pending.len(), 1);
        assert!(sent.accept(&mut receipts, &receipt, b"").is_err());
        receipt.through = 1;
        receipt.commitment = received.head;
        assert!(sent.accept(&mut receipts, &receipt, b"").is_err());
        let reply = Statement {
            sequence: 1,
            through: 2,
            commitment: next,
            text: Some("ok"),
        };
        sent.accept(&mut receipts, &reply, b"signed reply").unwrap();
        assert!(receipts.take().is_none());
        assert_eq!(sent.received(), 1);
        assert!(!receipts.due());
    }

    #[test]
    fn binding_and_signed_context_separate_roles_keys_and_sessions() {
        let a = ("AA1AA", [1; 32]);
        let b = ("BB2BB", [2; 32]);
        assert_ne!(binding(a, b).unwrap(), binding(b, a).unwrap());
        let signed = payload([3; 32], true, a.1, b.1, b"data");
        assert_ne!(signed, payload([3; 32], false, a.1, b.1, b"data"));
        assert_ne!(signed, payload([3; 32], true, b.1, a.1, b"data"));
        assert_ne!(signed, payload([4; 32], true, a.1, b.1, b"data"));
    }
}
