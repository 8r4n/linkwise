//! Offline recovery checks against the on-disk mailbox and B2F state machine.

use std::{
    fs,
    io::{self, BufRead, ErrorKind, Read, Write},
    path::Path,
};

use super::{DirectoryMailbox, message_filename};
use crate::winlink::{
    Message, mime,
    session::{self, Mailbox, Role, Settings},
};

const LIMIT: usize = 8192;

fn open(root: &Path) -> DirectoryMailbox {
    DirectoryMailbox::open(root, LIMIT).unwrap()
}

// Separate input and output so a test can cut the wire at an exact byte,
// close both mailboxes and replay the emitted bytes through the other role.
struct Wire<'a> {
    input: &'a [u8],
    output: Vec<u8>,
}

impl Read for Wire<'_> {
    fn read(&mut self, buf: &mut [u8]) -> io::Result<usize> {
        self.input.read(buf)
    }
}

impl BufRead for Wire<'_> {
    fn fill_buf(&mut self) -> io::Result<&[u8]> {
        Ok(self.input)
    }

    fn consume(&mut self, count: usize) {
        self.input.consume(count);
    }
}

impl Write for Wire<'_> {
    fn write(&mut self, buf: &[u8]) -> io::Result<usize> {
        self.output.write(buf)
    }

    fn flush(&mut self) -> io::Result<()> {
        Ok(())
    }
}

fn exchange(root: &Path, role: Role, input: &[u8], expected: Result<(), ErrorKind>) -> Vec<u8> {
    let (local_call, peer_call) = match role {
        Role::Caller => ("N0CALL", "W1AW"),
        Role::Listener => ("W1AW", "N0CALL"),
    };
    let settings = Settings {
        local_call,
        peer_call,
        max_message_bytes: LIMIT,
        max_compressed_bytes: LIMIT,
    };
    let mut wire = Wire {
        input,
        output: Vec::new(),
    };
    let result = session::exchange(&mut wire, role, settings, &mut open(root));
    assert_eq!(result.map_err(|e| e.kind()), expected);
    assert!(wire.input.is_empty());
    wire.output
}

fn marker(root: &Path, id: &str) -> io::Result<String> {
    fs::read_to_string(root.join("finished").join(message_filename(id)?))
}

#[test]
fn lost_ack_reopens_both_mailboxes_without_republishing_or_claiming_confirmation() {
    let root = tempfile::tempdir().unwrap();
    let sender = root.path().join("sender");
    let receiver = root.path().join("receiver");
    let envelope = mime::import(
        b"From: N0CALL@winlink.org\r\nTo: W1AW@winlink.org\r\nSubject: Restart\r\n\r\nBench\r\n",
        LIMIT,
    )
    .unwrap();
    let id = Message::decode(&envelope, LIMIT).unwrap().id;
    open(&sender).enqueue(&envelope).unwrap();

    // FS + accepts the proposal. Lose the next turn after the receiver
    // publishes the envelope. Both sessions see EOF instead of a clean quit.
    let lost = Err(ErrorKind::UnexpectedEof);
    let sent = exchange(&sender, Role::Caller, b"[Peer-1-B2F$]\rW1AW>\rFS +\r", lost);
    let reply = exchange(&receiver, Role::Listener, &sent, lost);
    assert!(reply.ends_with(b"FS +\rFF\r"));
    assert_eq!(open(&receiver).incoming(id).unwrap(), envelope);
    assert_eq!(
        open(&sender).outgoing("W1AW", &[]).unwrap(),
        std::slice::from_ref(&envelope)
    );
    assert_eq!(marker(&sender, id).unwrap_err().kind(), ErrorKind::NotFound);

    // A fresh caller offers the same MID. Check that the actual listener
    // agrees with the scripted refusal and receives no second DATA record.
    let retry = exchange(
        &sender,
        Role::Caller,
        b"[Peer-1-B2F$]\rW1AW>\rFS -\rFF\r",
        Ok(()),
    );
    assert!(sent.starts_with(retry.strip_suffix(b"FQ\r").unwrap()));
    let reply = exchange(&receiver, Role::Listener, &retry, Ok(()));
    assert!(reply.ends_with(b"FS -\rFF\r"));
    assert_eq!(fs::read_dir(receiver.join("inbox")).unwrap().count(), 1);
    assert_eq!(open(&receiver).incoming(id).unwrap(), envelope);
    assert_eq!(marker(&sender, id).unwrap(), "rejected\n");
    assert!(open(&sender).outgoing("W1AW", &[]).unwrap().is_empty());
    assert!(open(&sender).enqueue(&envelope).is_err());
}

fn envelope(id: &str, to: Vec<&str>, cc: Vec<&str>) -> Vec<u8> {
    Message {
        id,
        date: "2026/12/14 12:00",
        kind: "Private",
        from: "N0CALL",
        to,
        cc,
        subject: "Offline recovery",
        mbo: None,
        body: "Bench\r\n",
        attachments: vec![],
    }
    .encode(LIMIT)
    .unwrap()
}

#[test]
fn mixed_answers_persist_per_envelope_and_only_the_deferred_offer_retries() {
    let root = tempfile::tempdir().unwrap();
    let sender = root.path();
    let deferred = envelope("B", vec!["W1AW"], vec![]);
    let other = envelope("D", vec!["K2XYZ"], vec![]);
    for wire in [
        &envelope("A", vec!["W1AW"], vec![]),
        &deferred,
        &envelope("C", vec!["W1AW"], vec![]),
        &other,
    ] {
        open(sender).enqueue(wire).unwrap();
    }
    exchange(
        sender,
        Role::Caller,
        b"[Peer-1-B2F$]\rW1AW>\rFS +=-\rFF\r",
        Ok(()),
    );
    assert_eq!(marker(sender, "A").unwrap(), "confirmed\n");
    assert_eq!(marker(sender, "C").unwrap(), "rejected\n");
    assert_eq!(marker(sender, "B").unwrap_err().kind(), ErrorKind::NotFound);
    assert_eq!(open(sender).outgoing("W1AW", &[]).unwrap(), [deferred]);

    exchange(
        sender,
        Role::Caller,
        b"[Peer-1-B2F$]\rW1AW>\rFS +\rFF\r",
        Ok(()),
    );
    assert_eq!(marker(sender, "B").unwrap(), "confirmed\n");
    assert!(open(sender).outgoing("W1AW", &[]).unwrap().is_empty());
    assert_eq!(open(sender).outgoing("K2XYZ", &[]).unwrap(), [other]);
}

#[test]
fn a_partial_transfer_never_publishes_or_blocks_the_next_complete_attempt() {
    let root = tempfile::tempdir().unwrap();
    let sender = root.path().join("sender");
    let receiver = root.path().join("receiver");
    let data = envelope("PART", vec!["W1AW"], vec![]);
    open(&sender).enqueue(&data).unwrap();
    let lost = Err(ErrorKind::UnexpectedEof);
    let sent = exchange(&sender, Role::Caller, b"[Peer-1-B2F$]\rW1AW>\rFS +\r", lost);
    // Withhold the last checksum byte.
    exchange(&receiver, Role::Listener, &sent[..sent.len() - 1], lost);
    assert!(!open(&receiver).contains("PART").unwrap());
    assert_eq!(fs::read_dir(receiver.join("inbox")).unwrap().count(), 0);
    let retry = exchange(
        &sender,
        Role::Caller,
        b"[Peer-1-B2F$]\rW1AW>\rFS +\rFF\r",
        Ok(()),
    );
    assert_eq!(retry.strip_suffix(b"FQ\r").unwrap(), sent);
    let reply = exchange(&receiver, Role::Listener, &retry, Ok(()));
    assert!(reply.ends_with(b"FS +\rFF\r"));
    assert_eq!(open(&receiver).incoming("PART").unwrap(), data);
    assert_eq!(marker(&sender, "PART").unwrap(), "confirmed\n");
}

#[test]
fn no_direct_peer_gets_a_multi_recipient_envelope_after_reopen() {
    let root = tempfile::tempdir().unwrap();
    let sender = root.path();
    for wire in [
        envelope("TO", vec!["W1AW", "K2XYZ"], vec![]),
        envelope("CC", vec!["W1AW"], vec!["K2XYZ"]),
    ] {
        open(sender).enqueue(&wire).unwrap();
    }
    for peer in ["W1AW", "K2XYZ", "OTHER"] {
        assert!(open(sender).outgoing(peer, &[]).unwrap().is_empty());
    }
    assert_eq!(fs::read_dir(sender.join("outbox")).unwrap().count(), 2);
}

#[test]
fn an_incomplete_next_turn_cannot_finalize_an_accepted_proposal() {
    let root = tempfile::tempdir().unwrap();
    let sender = root.path();
    let data = envelope("PENDING", vec!["W1AW"], vec![]);
    open(sender).enqueue(&data).unwrap();
    // A full FF line would confirm this transfer. Lose the final CR.
    exchange(
        sender,
        Role::Caller,
        b"[Peer-1-B2F$]\rW1AW>\rFS +\rFF",
        Err(ErrorKind::InvalidData),
    );
    assert_eq!(
        marker(sender, "PENDING").unwrap_err().kind(),
        ErrorKind::NotFound
    );
    assert_eq!(open(sender).outgoing("W1AW", &[]).unwrap(), [data]);
}

#[test]
fn a_durable_finish_marker_prevents_reoffering_a_stale_outbox_file() {
    let root = tempfile::tempdir().unwrap();
    let sender = root.path();
    let data = envelope("DONE", vec!["W1AW"], vec![]);
    open(sender).enqueue(&data).unwrap();
    exchange(
        sender,
        Role::Caller,
        b"[Peer-1-B2F$]\rW1AW>\rFS +\rFF\r",
        Ok(()),
    );
    assert_eq!(marker(sender, "DONE").unwrap(), "confirmed\n");

    // Recreate the on-disk state between publishing the marker and unlinking
    // the outbox file. Its presence must not trigger a second proposal.
    let stale = sender
        .join("outbox")
        .join(message_filename("DONE").unwrap());
    fs::write(stale, &data).unwrap();
    assert!(open(sender).outgoing("W1AW", &[]).unwrap().is_empty());
    assert!(open(sender).enqueue(&data).is_err());
}

#[test]
fn unsupported_mime_recipients_are_rejected_without_echoing_private_fields() {
    for extra in [
        ", K2XYZ@winlink.org",
        "\r\nCc: K2XYZ@winlink.org",
        "\r\nBcc: K2XYZ@winlink.org",
    ] {
        let raw = format!(
            "From: N0CALL@winlink.org\r\nTo: W1AW@winlink.org{extra}\r\n\
             Subject: private-title\r\n\r\nprivate-body\r\n"
        );
        let err = mime::import(raw.as_bytes(), LIMIT).unwrap_err();
        assert_eq!(err.kind(), ErrorKind::InvalidData);
        for private in ["N0CALL", "W1AW", "K2XYZ", "private-title", "private-body"] {
            assert!(!err.to_string().contains(private));
        }
    }
}
