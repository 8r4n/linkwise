//! Linkwise plaintext chat v2. The session tag detects stale or reflected
//! records. Only the separate PKI mode authenticates the peer.
use super::{LINK_WAIT, codec};
use flate2::{Compression, Decompress, FlushDecompress, Status, write::DeflateEncoder};
use sha2::{Digest, Sha256};
use std::io::{self, Write};
use tokio::time::Instant;
use uuid::Uuid;

pub(super) const PREFIX: &[u8] = b"\0LW2";
const DEFLATE: u8 = 1;
type Tag = [u8; 8];

enum Phase {
    Listening,
    Calling(Tag),
    Ready { tx: Tag, rx: Tag, caps: u8 },
}

pub(super) struct Session {
    phase: Phase,
    deadline: Instant,
    outgoing: Option<Vec<u8>>,
    sent: u32,
    received: u32,
    advertised: u32,
    confirmed: u32,
}

#[derive(Debug, Default, PartialEq)]
pub(super) struct Updates {
    pub text: Option<String>,
    pub confirmed: Option<u32>,
}

fn invalid() -> io::Error {
    io::Error::new(
        io::ErrorKind::InvalidData,
        "invalid or incompatible Linkwise chat v2 record",
    )
}

fn nonce() -> Tag {
    Uuid::new_v4().as_bytes()[..8].try_into().unwrap()
}

fn record(kind: u8, fields: &[&[u8]]) -> io::Result<Vec<u8>> {
    let mut body = PREFIX.to_vec();
    body.push(kind);
    for field in fields {
        body.extend_from_slice(field);
    }
    codec::encode_record(&body)
}

pub(super) fn file_record(tag: Tag, body: &[u8]) -> io::Result<Vec<u8>> {
    record(b'F', &[&tag, body])
}

fn inflate(payload: &[u8]) -> io::Result<String> {
    let mut plain = [0; codec::MAX_TEXT + 1];
    let mut decoder = Decompress::new(false);
    let result = decoder
        .decompress(payload, &mut plain, FlushDecompress::Finish)
        .map_err(|_| invalid())?;
    let len = decoder.total_out() as usize;
    if result != Status::StreamEnd
        || decoder.total_in() as usize != payload.len()
        || len > codec::MAX_TEXT
    {
        return Err(invalid());
    }
    String::from_utf8(plain[..len].to_vec()).map_err(|_| invalid())
}

impl Session {
    pub fn new(caller: bool) -> Self {
        let (phase, outgoing) = if caller {
            let challenge = nonce();
            (
                Phase::Calling(challenge),
                Some(record(b'H', &[&[DEFLATE], &challenge]).expect("fixed length hello")),
            )
        } else {
            (Phase::Listening, None)
        };
        Self {
            phase,
            outgoing,
            deadline: Instant::now() + LINK_WAIT,
            sent: 0,
            received: 0,
            advertised: 0,
            confirmed: 0,
        }
    }

    pub fn tx_tag(&self) -> Option<Tag> {
        match self.phase {
            Phase::Ready { tx, .. } => Some(tx),
            _ => None,
        }
    }

    pub fn file_body<'a>(&self, bytes: &'a [u8]) -> Option<&'a [u8]> {
        let Phase::Ready { rx, .. } = self.phase else {
            return None;
        };
        bytes
            .strip_prefix(PREFIX)?
            .strip_prefix(b"F")?
            .strip_prefix(&rx)
    }

    pub fn ready(&self) -> bool {
        matches!(self.phase, Phase::Ready { .. }) && self.outgoing.is_none()
    }

    pub fn expired(&self, now: Instant) -> bool {
        !matches!(self.phase, Phase::Ready { .. }) && now >= self.deadline
    }

    pub fn next(&mut self) -> Option<Vec<u8>> {
        self.outgoing.take()
    }

    pub fn sent(&self) -> u64 {
        u64::from(self.sent)
    }

    pub fn unconfirmed(&self) -> bool {
        self.sent > self.confirmed
    }

    pub fn receipt_due(&self) -> bool {
        self.received > self.advertised
    }

    pub fn queue_receipt(&mut self) -> io::Result<()> {
        let Phase::Ready { tx, .. } = self.phase else {
            return Err(invalid());
        };
        if !self.receipt_due() || self.outgoing.is_some() {
            return Err(invalid());
        }
        self.outgoing = Some(record(b'R', &[&tx, &self.received.to_be_bytes()])?);
        self.advertised = self.received;
        Ok(())
    }

    pub fn send_text(&mut self, text: &str) -> io::Result<Vec<u8>> {
        let Phase::Ready { tx, caps, .. } = self.phase else {
            return Err(invalid());
        };
        codec::validate(text)?;
        let seq = self.sent.checked_add(1).ok_or_else(invalid)?;
        let mut body = text.as_bytes();
        let mut kind = b'T';
        let compressed;
        if caps & DEFLATE != 0 && body.len() > 4 {
            let mut encoder = DeflateEncoder::new(Vec::new(), Compression::fast());
            encoder.write_all(body)?;
            compressed = encoder.finish()?;
            if compressed.len() < body.len() {
                kind = b'Z';
                body = &compressed;
            }
        }
        let bytes = record(
            kind,
            &[&tx, &seq.to_be_bytes(), &self.received.to_be_bytes(), body],
        )?;
        self.sent = seq;
        self.advertised = self.received;
        Ok(bytes)
    }

    fn establish(&mut self, caller: &[u8], listener: &[u8], caps: u8, calling: bool) {
        let digest = Sha256::new()
            .chain_update(PREFIX)
            .chain_update(caller)
            .chain_update(listener)
            .chain_update([caps])
            .finalize();
        let a = digest[..8].try_into().unwrap();
        let b = digest[8..16].try_into().unwrap();
        let (tx, rx) = if calling { (a, b) } else { (b, a) };
        self.phase = Phase::Ready { tx, rx, caps };
    }

    pub fn receive(&mut self, bytes: &[u8]) -> io::Result<Updates> {
        let (&kind, fields) = bytes
            .strip_prefix(PREFIX)
            .and_then(|b| b.split_first())
            .ok_or_else(invalid)?;
        let mut updates = Updates::default();
        match (&self.phase, kind) {
            (Phase::Listening, b'H') if fields.len() == 9 => {
                let caps = fields[0] & DEFLATE;
                let challenge = &fields[1..];
                let answer = nonce();
                self.outgoing = Some(record(b'A', &[&[caps], challenge, &answer])?);
                self.establish(challenge, &answer, caps, false);
            }
            (Phase::Calling(challenge), b'A')
                if fields.len() == 17
                    && fields[0] & !DEFLATE == 0
                    && fields[1..9] == *challenge =>
            {
                self.establish(&fields[1..9], &fields[9..], fields[0], true);
            }
            (Phase::Ready { rx, caps, .. }, _) => {
                let payload = fields.strip_prefix(rx).ok_or_else(invalid)?;
                let (seq, through, text) = match kind {
                    b'R' if payload.len() == 4 => {
                        let through = u32::from_be_bytes(payload.try_into().unwrap());
                        if through == 0 {
                            return Err(invalid());
                        }
                        (None, through, None)
                    }
                    b'T' | b'Z' if (9..=8 + codec::MAX_TEXT).contains(&payload.len()) => {
                        let seq = u32::from_be_bytes(payload[..4].try_into().unwrap());
                        let through = u32::from_be_bytes(payload[4..8].try_into().unwrap());
                        if seq == 0 {
                            return Err(invalid());
                        }
                        if seq <= self.received {
                            return Ok(updates);
                        }
                        if self.received.checked_add(1) != Some(seq) {
                            return Err(invalid());
                        }
                        let raw = &payload[8..];
                        let text = if kind == b'T' {
                            std::str::from_utf8(raw).map_err(|_| invalid())?.to_owned()
                        } else if caps & DEFLATE != 0 {
                            inflate(raw)?
                        } else {
                            return Err(invalid());
                        };
                        codec::validate(&text)?;
                        (Some(seq), through, Some(text))
                    }
                    _ => return Err(invalid()),
                };
                if through > self.sent {
                    return Err(invalid());
                }
                if through > self.confirmed {
                    self.confirmed = through;
                    updates.confirmed = Some(through);
                }
                if let Some(seq) = seq {
                    self.received = seq;
                    updates.text = text;
                }
            }
            _ => return Err(invalid()),
        }
        Ok(updates)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::chat_cli::{Chat, Link};

    fn body(record: &[u8]) -> &[u8] {
        let i = record.iter().position(|b| *b == b' ').unwrap();
        assert_eq!(
            std::str::from_utf8(&record[..i]).unwrap(),
            (record.len() - i - 1).to_string()
        );
        &record[i + 1..]
    }

    fn pair() -> (Session, Session) {
        let mut a = Session::new(true);
        let mut b = Session::new(false);
        let hello = a.next().unwrap();
        assert_eq!(hello.len(), 17);
        b.receive(body(&hello)).unwrap();
        let answer = b.next().unwrap();
        assert_eq!(answer.len(), 25);
        a.receive(body(&answer)).unwrap();
        assert!(a.ready() && b.ready());
        (a, b)
    }

    #[test]
    fn agreement_required_and_no_fallback() {
        let mut a = Session::new(true);
        let mut b = Session::new(false);
        assert!(a.send_text("hello").is_err());
        assert!(b.receive(b"hello").is_err());
        assert!(b.receive(b"<SFAB>").is_err());
        assert!(b.expired(Instant::now() + LINK_WAIT));
        b.receive(body(&a.next().unwrap())).unwrap();
        let answer = b.next().unwrap();
        let mut mismatched = body(&answer).to_vec();
        mismatched[6] ^= 1;
        assert!(a.receive(&mismatched).is_err());
        mismatched[6] ^= 1;
        mismatched[5] = 2;
        assert!(a.receive(&mismatched).is_err());
        assert!(!a.ready());
        a.receive(body(&answer)).unwrap();
        assert!(a.receive(body(&answer)).is_err());
        assert!(!a.expired(Instant::now() + LINK_WAIT));
    }

    #[test]
    fn combined_and_split_literals_cannot_trigger_file_or_typing_controls() {
        let lines = [
            "&IT&",
            "<SFAB>",
            "<SFRD>",
            "<SFOK>",
            "<SF:bad>",
            "<SFB>data",
            "~LWP1~",
            "text with &IT&",
            "café",
        ];
        let (mut sender, receiver) = pair();
        let mut stream = Vec::new();
        for line in lines {
            stream.extend(sender.send_text(line).unwrap());
        }
        for split in 0..=stream.len() {
            let mut chat = Chat::new();
            chat.listening = true;
            chat.notice("AA1AA", "CONNECTED BB2BB AA1AA 500").unwrap();
            let Phase::Ready { rx, tx, caps } = receiver.phase else {
                unreachable!()
            };
            chat.native.as_mut().unwrap().phase = Phase::Ready { rx, tx, caps };
            chat.inbound(&stream[..split]).unwrap();
            chat.inbound(&stream[split..]).unwrap();
            assert!(!chat.native_rejected && !chat.files.busy());
            let log = chat.view.windows[1].scrollback();
            assert_eq!(log.len(), lines.len() + 1);
            for (display, line) in log.iter().skip(1).zip(lines) {
                assert!(display.ends_with(line));
            }
        }
    }

    #[test]
    fn replies_repair_lost_receipts_without_ack_loops() {
        let (mut a, mut b) = pair();
        let first = a.send_text("one").unwrap();
        assert_eq!(body(&first).len(), 21 + 3);
        b.receive(body(&first)).unwrap();
        assert!(b.next().is_none() && a.unconfirmed());
        b.queue_receipt().unwrap();
        let lost = b.next().unwrap();
        assert_eq!(lost.len(), 20);
        assert!(b.queue_receipt().is_err());
        assert!(a.unconfirmed());
        assert_eq!(b.receive(body(&first)).unwrap(), Updates::default());
        let second = a.send_text("two").unwrap();
        b.receive(body(&second)).unwrap();
        let reply = b.send_text("ok").unwrap();
        let update = a.receive(body(&reply)).unwrap();
        assert_eq!(
            update,
            Updates {
                text: Some("ok".into()),
                confirmed: Some(2)
            }
        );
        assert_eq!(a.receive(body(&lost)).unwrap(), Updates::default());
        a.queue_receipt().unwrap();
        let ack = a.next().unwrap();
        assert_eq!(b.receive(body(&ack)).unwrap().confirmed, Some(1));
        assert_eq!(b.receive(body(&ack)).unwrap(), Updates::default());
        assert!(!b.unconfirmed() && !a.unconfirmed() && !b.receipt_due());
        assert!(b.next().is_none());
    }

    #[test]
    fn reject_gaps_wrong_direction_stale_calls_bad_receipts_and_invalid_text_atomically() {
        let (mut a, mut b) = pair();
        let (mut new_a, mut new_b) = pair();
        let msg = a.send_text("valid").unwrap();
        assert!(a.receive(body(&msg)).is_err());
        assert!(new_b.receive(body(&msg)).is_err());
        assert!(b.receive(body(&a.send_text("gap").unwrap())).is_err());
        for (at, value) in [(4, b'?'), (16, 0), (20, 1), (21, b'\n'), (21, 255)] {
            let mut m = body(&msg).to_vec();
            m[at] = value;
            assert!(b.receive(&m).is_err());
            assert!(!b.receipt_due());
        }
        b.receive(body(&msg)).unwrap();
        b.queue_receipt().unwrap();
        let ack = b.next().unwrap();
        new_a.send_text("new").unwrap();
        assert!(new_a.receive(body(&ack)).is_err());
        for value in [0, 3] {
            let mut bad = body(&ack).to_vec();
            *bad.last_mut().unwrap() = value;
            assert!(a.receive(&bad).is_err());
            assert_eq!(a.confirmed, 0);
        }
        assert!(a.send_text("\n").is_err());
        assert!(a.send_text(&"a".repeat(1025)).is_err());
        assert_eq!(a.sent, 2);
    }

    #[test]
    fn bounded_compression_requires_agreement_and_an_exact_stream() {
        let (mut a, mut b) = pair();
        let text = "é".repeat(codec::MAX_TEXT / 2);
        let msg = a.send_text(&text).unwrap();
        let compressed = body(&msg);
        assert_eq!(compressed[4], b'Z');
        assert!(compressed.len() < text.len());
        let mut trailing = compressed.to_vec();
        trailing.push(42);
        assert!(b.receive(&trailing).is_err());
        assert!(b.receive(&compressed[..compressed.len() - 1]).is_err());
        let mut encoder = DeflateEncoder::new(Vec::new(), Compression::fast());
        encoder.write_all(&[b'x'; codec::MAX_TEXT + 1]).unwrap();
        assert!(inflate(&encoder.finish().unwrap()).is_err());
        assert_eq!(b.receive(compressed).unwrap().text.unwrap(), text);

        let mut a = Session::new(true);
        let mut b = Session::new(false);
        let mut hello = body(&a.next().unwrap()).to_vec();
        hello[5] = 0;
        b.receive(&hello).unwrap();
        a.receive(body(&b.next().unwrap())).unwrap();
        let plain = a.send_text(&text).unwrap();
        assert_eq!(body(&plain)[4], b'T');
        let mut bad = body(&plain)[..21].to_vec();
        bad[4] = b'Z';
        bad.extend_from_slice(&compressed[21..]);
        assert!(b.receive(&bad).is_err());
        assert_eq!(b.receive(body(&plain)).unwrap().text.unwrap(), text);
    }

    #[test]
    fn files_are_separate_session_bound_and_count_only_payload_bytes() {
        let (a, b) = pair();
        let file = file_record(a.tx_tag().unwrap(), b"<SFB>YWJj").unwrap();
        assert_eq!(b.file_body(body(&file)), Some(b"<SFB>YWJj".as_slice()));
        assert!(a.file_body(body(&file)).is_none());
        assert!(pair().1.file_body(body(&file)).is_none());
        let mut decoder = codec::Decoder::default();
        decoder
            .push(&file[..file.len() - 1], |_| unreachable!())
            .unwrap();
        assert_eq!(decoder.partial_file_body(&b), Some((3, 4)));
        decoder.push(&file[file.len() - 1..], |_| {}).unwrap();
        assert!(decoder.partial_file_body(&b).is_none());
    }

    #[test]
    fn no_return_turn_reports_unknown_and_retains_draft_without_replay() {
        let (mut a, _) = pair();
        a.send_text("sent").unwrap();
        let mut chat = Chat::new();
        let index = chat.view.peer("BB2BB");
        chat.link = Link::Connected(index);
        chat.native = Some(a);
        chat.peer_joined(index);
        chat.who("AA1AA", index);
        assert_eq!(
            chat.view.windows[index].scrollback().back().unwrap(),
            "Peer: BB2BB (connected)"
        );
        chat.view.windows[index].draft = "kept".into();
        chat.finish_disconnect();
        let window = &chat.view.windows[index];
        assert!(
            window
                .scrollback()
                .back()
                .unwrap()
                .contains("Delivery unconfirmed")
        );
        assert_eq!(window.draft, "kept");
        chat.listening = true;
        chat.notice("AA1AA", "CONNECTED BB2BB AA1AA 500").unwrap();
        let session = chat.native.as_mut().unwrap();
        assert!(!session.unconfirmed() && session.next().is_none());
    }
}
