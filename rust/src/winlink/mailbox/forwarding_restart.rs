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
    assert_eq!(marker(&sender, id).unwrap(), "ambiguous\n");
    let view = open(&sender).schedule("W1AW").unwrap();
    assert_eq!((view.held, view.unresolved_data, view.ready), (1, 1, 0));
    let status = open(&sender).message_status(id).unwrap();
    assert_eq!(status.attempts, Some(2));
    assert_eq!(status.peer_accepted, None);
    assert_eq!(status.recipient_retrieved, None);
    assert_eq!(
        fs::read(sender.join("outbox").join(message_filename(id).unwrap())).unwrap(),
        envelope
    );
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

#[test]
fn delay_and_attempt_budget_survive_reopen_without_starving_new_work() {
    let root = tempfile::tempdir().unwrap();
    let path = root.path();
    let mut sender = open(path);
    sender.test_time = Some(100);
    let wire = envelope("A", vec!["W1AW"], vec![]);
    sender.enqueue(&wire).unwrap();
    assert_eq!(sender.message_status("A").unwrap().state, "queued");
    assert_eq!(sender.schedule("N0CALL").unwrap().ready, 0);
    for (t, delay) in [
        (100, Some(0)),
        (100, Some(60)),
        (160, Some(300)),
        (460, None),
    ] {
        let mut sender = open(path);
        sender.test_time = Some(t);
        let outgoing = sender.outgoing("W1AW", &[]).unwrap();
        assert_eq!(outgoing, std::slice::from_ref(&wire));
        sender.before_offer(&outgoing).unwrap();
        sender.defer("A").unwrap();
        let mut reopened = open(path);
        reopened.test_time = Some(t);
        let view = reopened.schedule("W1AW").unwrap();
        match delay {
            Some(0) => assert_eq!(view.ready, 1),
            Some(d) => {
                assert_eq!(
                    (view.waiting, view.next_retry_utc_seconds),
                    (1, Some(t + d))
                );
                for before in [t - 1, t + d - 1] {
                    reopened.test_time = Some(before);
                    assert!(reopened.outgoing("W1AW", &[]).unwrap().is_empty());
                    assert!(reopened.before_offer(&outgoing).is_err());
                }
            }
            None => {
                assert_eq!(view.exhausted, 1);
                assert_eq!(reopened.message_status("A").unwrap().state, "exhausted");
                reopened.test_time = Some(1_000_000);
                assert!(reopened.before_offer(&outgoing).is_err());
            }
        }
    }
    let fresh = envelope("B", vec!["W1AW"], vec![]);
    sender.enqueue(&fresh).unwrap();
    assert_eq!(sender.outgoing("W1AW", &[]).unwrap(), [fresh]);
    assert_eq!(sender.message_status("A").unwrap().attempts, Some(4));
}

#[test]
fn reservation_excludes_a_second_session_before_greeting_but_allows_submission() {
    let root = tempfile::tempdir().unwrap();
    let mut first = open(root.path());
    let lease = first.reserve_forwarding().unwrap();
    let mut second = open(root.path());
    second
        .enqueue(&envelope("B", vec!["W1AW"], vec![]))
        .unwrap();
    drop(first);
    let mut stream = Wire {
        input: b"",
        output: vec![],
    };
    let config = Settings {
        local_call: "N0CALL",
        peer_call: "W1AW",
        max_message_bytes: LIMIT,
        max_compressed_bytes: LIMIT,
    };
    assert!(session::exchange(&mut stream, Role::Listener, config, &mut second).is_err());
    assert!(stream.output.is_empty());
    assert!(second.reserve_forwarding().is_err());
    drop(lease);
    let _new = second.reserve_forwarding().unwrap();
    assert_eq!(second.schedule("W1AW").unwrap().ready, 1);
}

#[test]
fn interrupted_proposal_and_possible_data_have_distinct_evidence() {
    for data_started in [false, true] {
        let root = tempfile::tempdir().unwrap();
        let mut sender = open(root.path());
        sender
            .enqueue(&envelope("TEST", vec!["W1AW"], vec![]))
            .unwrap();
        let wires = sender.outgoing("W1AW", &[]).unwrap();
        sender.before_offer(&wires).unwrap();
        if data_started {
            sender.before_data("TEST").unwrap();
        }
        drop(sender);
        let mut reopened = open(root.path());
        let status = reopened.message_status("TEST").unwrap();
        assert_eq!(
            status.state,
            if data_started {
                "ambiguous"
            } else {
                "interrupted"
            }
        );
        assert_eq!(status.peer_accepted, None);
        assert_eq!(
            reopened.schedule("W1AW").unwrap().unresolved_data,
            usize::from(data_started)
        );
        assert_eq!(reopened.outgoing("W1AW", &[]).unwrap(), wires);
        exchange(
            root.path(),
            Role::Caller,
            b"[Peer-1-B2F$]\rW1AW>\rFS -\rFF\r",
            Ok(()),
        );
        let terminal = reopened.message_status("TEST").unwrap();
        assert_eq!(
            terminal.peer_accepted,
            if data_started { None } else { Some(false) }
        );
        assert_eq!(terminal.recipient_retrieved, None);
    }
}

#[test]
fn corrupt_history_or_replaced_recipient_stops_dispatch() {
    for mode in ["malformed", "missing", "extra", "envelope", "marker"] {
        let root = tempfile::tempdir().unwrap();
        let mut sender = open(root.path());
        let wire = envelope("TEST", vec!["W1AW"], vec![]);
        sender.enqueue(&wire).unwrap();
        sender.before_offer(&[wire]).unwrap();
        sender.defer("TEST").unwrap();
        let filename = message_filename("TEST").unwrap();
        let folder = root.path().join("attempts").join(&filename);
        match mode {
            "malformed" => fs::write(folder.join("1.json"), b"oops").unwrap(),
            "missing" => fs::remove_file(folder.join("1.json")).unwrap(),
            "extra" => fs::write(folder.join("9.json"), b"{}").unwrap(),
            "envelope" => fs::write(
                root.path().join("outbox").join(&filename),
                envelope("TEST", vec!["K2XYZ"], vec![]),
            )
            .unwrap(),
            "marker" => {
                fs::write(root.path().join("finished").join(&filename), b"confirmed\n").unwrap()
            }
            _ => unreachable!(),
        }
        let mut reopened = open(root.path());
        assert!(reopened.message_status("TEST").is_err());
        if mode != "marker" {
            assert!(
                reopened
                    .outgoing(if mode == "envelope" { "K2XYZ" } else { "W1AW" }, &[])
                    .is_err()
            );
        }
    }
}

#[test]
fn write_failure_prevents_offer_or_data_and_records_contain_no_mail() {
    let root = tempfile::tempdir().unwrap();
    let mut sender = open(root.path());
    let wire = envelope("SECRET", vec!["W1AW"], vec![]);
    sender.enqueue(&wire).unwrap();
    let attempts = root.path().join("attempts");
    let name = attempts.join(message_filename("SECRET").unwrap());
    fs::write(name.join("2.json"), b"collision").unwrap();
    assert!(sender.before_offer(std::slice::from_ref(&wire)).is_err());
    fs::remove_file(name.join("2.json")).unwrap();
    sender.before_offer(&[wire]).unwrap();
    let record = fs::read_to_string(name.join("1.json")).unwrap();
    let status = serde_json::to_string(&sender.message_status("SECRET").unwrap()).unwrap();
    for value in ["SECRET", "W1AW", "N0CALL", "Offline recovery", "Bench"] {
        assert!(!record.contains(value) && !status.contains(value));
    }
    fs::write(name.join("3.json"), b"collision").unwrap();
    assert!(sender.before_data("SECRET").is_err());
}

#[test]
fn legacy_refusal_does_not_prove_peer_rejection() {
    let root = tempfile::tempdir().unwrap();
    let sender = open(root.path());
    fs::write(
        root.path()
            .join("finished")
            .join(message_filename("OLD").unwrap()),
        b"rejected\n",
    )
    .unwrap();
    let status = sender.message_status("OLD").unwrap();
    assert_eq!(status.attempts, None);
    assert_eq!(status.peer_accepted, None);
    assert_eq!(status.state, "legacy_refusal");
}

#[test]
fn failed_connect_charges_a_reservation_and_does_not_double_charge_a_real_offer() {
    let root = tempfile::tempdir().unwrap();
    let mut sender = open(root.path());
    sender.test_time = Some(10);
    sender
        .enqueue(&envelope("X", vec!["W1AW"], vec![]))
        .unwrap();
    // Process drops the mailbox before reaching the greeting twice.
    drop(sender.reserve_due("W1AW").unwrap().unwrap());
    let mut sender = open(root.path());
    sender.test_time = Some(11);
    drop(sender.reserve_due("W1AW").unwrap().unwrap());
    let mut sender = open(root.path());
    sender.test_time = Some(70);
    assert_eq!(sender.message_status("X").unwrap().attempts, Some(2));
    assert!(sender.reserve_due("W1AW").unwrap().is_none());
    let mut sender = open(root.path());
    sender.test_time = Some(71);
    let mut session_box = sender.reserve_due("W1AW").unwrap().unwrap();
    assert!(session_box.outgoing("K2XYZ", &[]).is_err());
    let mut stream = Wire {
        input: b"[Peer-1-B2F$]\rW1AW>\rFS +\rFF\r",
        output: vec![],
    };
    session::exchange(
        &mut stream,
        Role::Caller,
        Settings {
            local_call: "N0CALL",
            peer_call: "W1AW",
            max_message_bytes: LIMIT,
            max_compressed_bytes: LIMIT,
        },
        &mut session_box,
    )
    .unwrap();
    drop(session_box);
    let status = open(root.path()).message_status("X").unwrap();
    assert_eq!(status.attempts, Some(3));
    assert_eq!(status.peer_accepted, Some(true));
}

#[test]
fn legacy_pending_mail_cannot_turn_a_lost_ack_into_rejection() {
    let root = tempfile::tempdir().unwrap();
    let sender = open(root.path());
    let path = root
        .path()
        .join("outbox")
        .join(message_filename("OLD").unwrap());
    let wire = envelope("OLD", vec!["W1AW"], vec![]);
    fs::write(&path, &wire).unwrap();
    assert_eq!(sender.message_status("OLD").unwrap().state, "ambiguous");
    exchange(
        root.path(),
        Role::Caller,
        b"[Peer-1-B2F$]\rW1AW>\rFS -\rFF\r",
        Ok(()),
    );
    assert_eq!(sender.message_status("OLD").unwrap().peer_accepted, None);
    assert_eq!(sender.schedule("W1AW").unwrap().held, 1);
    assert_eq!(fs::read(path).unwrap(), wire);
}

#[test]
fn queued_identity_is_reserved_and_publication_can_resume_after_a_crash() {
    let root = tempfile::tempdir().unwrap();
    let missing = root.path().join("missing");
    assert!(DirectoryMailbox::open_existing(&missing, LIMIT).is_err());
    assert!(!missing.exists());
    let mut sender = open(root.path());
    let wire = envelope("AA", vec!["W1AW"], vec![]);
    let replaced = envelope("AA", vec!["K2XYZ"], vec![]);
    let guard = sender.lock_file("outbox.lock").unwrap();
    assert!(open(root.path()).enqueue(&wire).is_err());
    drop(guard);
    super::History::read(root.path(), "AA", &wire)
        .unwrap()
        .submit(sender.clock())
        .unwrap();
    assert!(sender.enqueue(&replaced).is_err());
    sender.enqueue(&wire).unwrap();
    assert!(sender.enqueue(&wire).is_err());
    sender.before_offer(std::slice::from_ref(&wire)).unwrap();
    let guard = sender.lock_file("outbox.lock").unwrap();
    // A different submission cannot block a terminal acknowledgment.
    sender.finish("AA", session::Delivery::Rejected).unwrap();
    drop(guard);
    assert!(sender.enqueue(&wire).is_err());
    assert_eq!(
        sender.message_status("AA").unwrap().peer_accepted,
        Some(false)
    );
}

#[test]
fn a_new_submission_without_an_attempt_is_not_legacy_evidence() {
    let root = tempfile::tempdir().unwrap();
    let sender = open(root.path());
    sender
        .enqueue(&envelope("NEW", vec!["W1AW"], vec![]))
        .unwrap();
    let path = root
        .path()
        .join("finished")
        .join(message_filename("NEW").unwrap());
    for marker in ["confirmed\n", "rejected\n", "ambiguous\n"] {
        fs::write(&path, marker).unwrap();
        assert!(sender.message_status("NEW").is_err());
    }
}
