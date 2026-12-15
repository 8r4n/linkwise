//! Text peer mode. The local modem still uses the ordinary Linkwise host.
//! See docs/testing/varac-chat.md for the limited interoperability evidence.
use super::{codec, terminal};
use std::{io, time::Duration};
use tokio::time::Instant;

pub(super) const HELP: &str = "Usage: linkwise chat --varac LOCAL [COMMAND_PORT DATA_PORT]
VarAC text mode over a local Linkwise BW500 modem. Listening starts off.
Agree on a regular channel with the other operator. QSY is manual.

  /connect CALL      Call a station, then send the first line
  /listen on|off     Allow or stop incoming calls while idle
  /who               Show the current peer
  /status            Show link, listen and queue status
  /window N          Select a window (also Alt+0–9)
  /disconnect        Drain and leave the call
  /quit              Disconnect and exit (also Ctrl-C)
  /help              Show this help

Enter sends up to 1024 printable ASCII bytes. Use // for a leading slash.
Ctrl-U clears a draft. Up and Down recall text. Page Up and Down scroll.
Plain text only. No file transfers, certificates or automatic replies.";

#[derive(Default)]
pub(super) struct Peer {
    // A local display timeout only. It never initiates a modem action.
    typing_until: Option<Instant>,
    sign_on_seen: bool,
}

enum Record<'a> {
    Typing,
    Qsy,
    SignOn(&'a [u8]),
    Service,
    Text,
}

fn classify(body: &[u8]) -> Record<'_> {
    match body {
        b"&IT&" => Record::Typing,
        b"<Q>" => Record::Qsy,
        b"<SFRD>" | b"<SFOK>" | b"<SFAB>" => Record::Service,
        _ if [
            b"<SF:".as_slice(),
            b"<SFB>",
            b"~LWP1~",
            super::native::PREFIX,
        ]
        .iter()
        .any(|prefix| body.starts_with(prefix)) =>
        {
            Record::Service
        }
        _ => {
            if let Some(call) = body
                .strip_prefix(b"de ")
                .and_then(|s| s.strip_suffix(b" <S:VC>"))
                && (1..=12).contains(&call.len())
                && call.iter().all(|b| b.is_ascii_alphanumeric() || *b == b'-')
            {
                return Record::SignOn(call);
            }
            Record::Text
        }
    }
}

pub(super) fn unsupported(command: &str) -> bool {
    matches!(
        command,
        "/sendfile"
            | "/receivefile"
            | "/accept"
            | "/reject"
            | "/transfers"
            | "/cancel"
            | "/proof"
            | "/cert"
            | "/ack"
            | "/encrypt"
    )
}

/// Send only operator text. Never synthesize a sign-on, typing traffic or a
/// filler line to try to advance a half-duplex turn.
pub(super) fn encode(text: &str) -> io::Result<Vec<u8>> {
    if !text.as_bytes().iter().all(|b| matches!(b, b' '..=b'~')) {
        return Err(io::Error::new(
            io::ErrorKind::InvalidInput,
            "VarAC text mode accepts printable ASCII. Edit the draft or clear it with Ctrl-U.",
        ));
    }
    if !matches!(classify(text.as_bytes()), Record::Text) {
        return Err(io::Error::new(
            io::ErrorKind::InvalidInput,
            "Reserved VarAC record. Edit the draft or clear it with Ctrl-U.",
        ));
    }
    codec::encode(text)
}

impl Peer {
    pub(super) fn typing(&self) -> bool {
        self.typing_until.is_some()
    }

    pub(super) fn expire(&mut self, now: Instant) -> bool {
        if self.typing_until.is_some_and(|until| now >= until) {
            self.typing_until = None;
            return true;
        }
        false
    }

    /// The connected callsign always comes from the modem. A sign-on is
    /// unverified metadata and cannot replace that identity.
    pub(super) fn receive(&mut self, peer: &str, body: &[u8]) -> Option<String> {
        self.typing_until = None;
        match classify(body) {
            Record::Typing => {
                self.typing_until = Some(Instant::now() + Duration::from_secs(8));
                None
            }
            Record::SignOn(call) if !call.eq_ignore_ascii_case(peer.as_bytes()) => {
                Some("Ignored a sign-on that did not match the connected peer.".into())
            }
            Record::SignOn(_) => {
                if std::mem::replace(&mut self.sign_on_seen, true) {
                    None
                } else {
                    Some(format!("VarAC sign-on from {peer} (unverified)"))
                }
            }
            Record::Qsy => Some(
                "VarAC requested a frequency change. Coordinate manually. The radio is unchanged."
                    .into(),
            ),
            Record::Service => {
                Some("Unsupported service in VarAC text mode. No reply sent.".into())
            }
            Record::Text => Some(terminal::format_message(
                peer,
                terminal::MessageProtection::Plain,
                &codec::display(body),
            )),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::chat_cli::{Chat, Link};
    use std::ffi::OsString;

    fn incoming() -> Chat {
        let mut chat = Chat::new();
        chat.listening = true;
        chat.varac = Some(Peer::default());
        chat
    }

    #[test]
    fn peer_mode_uses_the_existing_byte_count_and_rejects_control_records() {
        assert_eq!(encode("Clear now?").unwrap(), b"10 Clear now?");
        assert_eq!(encode("/status").unwrap(), b"7 /status");
        assert_eq!(encode(&"a".repeat(1024)).unwrap().len(), 1029);
        assert!(encode(&"a".repeat(1025)).is_err());
        assert!(codec::encode("café").is_ok());
        for text in [
            "",
            " ",
            "café",
            "a\tb",
            "x\x1b",
            "&IT&",
            "<Q>",
            "de AA1AA <S:VC>",
            "<SF:offer>",
            "<SFB>data",
            "<SFRD>",
            "<SFOK>",
            "<SFAB>",
            "~LWP1~private",
        ] {
            assert!(encode(text).is_err(), "{text:?}");
        }
        assert!(encode("I received <Q> earlier").is_ok());
    }

    #[test]
    fn split_and_combined_records_reach_the_correct_window_once() {
        let wire = b"15 de BB2BB <S:VC>4 &IT&5 Hello8 Reply 423 <Q>";
        for split in 0..=wire.len() {
            let mut chat = incoming();
            chat.inbound(&wire[..split]).unwrap();
            chat.notice("AA1AA", "CONNECTED BB2BB AA1AA 500").unwrap();
            chat.inbound(&wire[split..]).unwrap();
            let lines = chat.view.windows[1].scrollback();
            for needle in [
                "VarAC sign-on from BB2BB",
                "Hello",
                "Reply 42",
                "VarAC requested a frequency change",
            ] {
                assert_eq!(
                    lines.iter().filter(|line| line.contains(needle)).count(),
                    1,
                    "split {split}: {needle}"
                );
            }
            assert!(lines.iter().all(|line| !line.contains("&IT&")));
            assert!(!chat.status().contains("typing"));
            assert!(chat.pending.is_none());
        }
    }

    #[test]
    fn file_and_pki_input_never_enqueues_a_reply_or_claims_verification() {
        let mut chat = incoming();
        chat.notice("AA1AA", "CONNECTED BB2BB AA1AA 500").unwrap();
        for body in [
            "<SF:untrusted>",
            "<SFB>bytes",
            "<SFRD>",
            "<SFAB>",
            "<SFOK>",
            "~LWP1~key",
            "\0LW2H",
        ] {
            chat.inbound(&codec::encode_record(body.as_bytes()).unwrap())
                .unwrap();
            assert!(!chat.files.busy());
            assert!(chat.files.next_chunk([0; 8]).unwrap().is_none());
            assert!(chat.pending.is_none());
            assert!(
                chat.view.windows[1]
                    .scrollback()
                    .back()
                    .unwrap()
                    .starts_with("Unsupported service")
            );
        }
        chat.inbound(b"15 de CC3CC <S:VC>15 de BB2BB <S:VC>15 de BB2BB <S:VC>")
            .unwrap();
        let lines = chat.view.windows[1].scrollback();
        assert_eq!(
            lines.iter().filter(|s| s.contains("VarAC sign-on")).count(),
            1
        );
        assert!(lines.iter().any(|s| s.contains("did not match")));
        assert_eq!(chat.view.windows[1].peer, "BB2BB");
        assert!(matches!(chat.link, Link::Connected(1)));
    }

    #[test]
    fn typing_expires_and_a_partial_line_never_follows_a_new_peer() {
        let mut chat = incoming();
        chat.notice("AA1AA", "CONNECTED BB2BB AA1AA 500").unwrap();
        chat.inbound(b"4 &IT&").unwrap();
        assert!(chat.status().contains("peer typing"));
        assert!(
            chat.varac
                .as_mut()
                .unwrap()
                .expire(Instant::now() + Duration::from_secs(9))
        );
        assert!(!chat.status().contains("peer typing"));
        chat.inbound(b"4 &IT&7 parti").unwrap();
        chat.notice("AA1AA", "DISCONNECTED").unwrap();
        chat.finish_disconnect();
        assert!(!chat.status().contains("peer typing"));
        chat.notice("AA1AA", "CONNECTED CC3CC AA1AA 500").unwrap();
        chat.inbound(b"15 de CC3CC <S:VC>6 Hi\x1b!\n?").unwrap();
        let lines = chat.view.windows[2].scrollback();
        assert!(
            lines
                .iter()
                .all(|s| !s.contains("parti") && !s.contains('\x1b'))
        );
        assert!(lines.iter().any(|s| s.ends_with("Hi ! ?")));
    }

    #[tokio::test]
    async fn invalid_or_incompatible_flags_fail_before_opening_sockets() {
        for options in [
            "--varac --pki no-such-file",
            "--secure-config missing --varac",
            "--varac --encrypt",
            "--varac --enroll",
            "--varac --varac",
            "--pki --varac",
            "--secure-config --varac",
            "--varac --unknown",
        ] {
            let mut args: Vec<_> = options
                .split_ascii_whitespace()
                .map(OsString::from)
                .collect();
            args.push("AA1AA".into());
            let error = crate::chat_cli::run(&args).await.unwrap_err();
            assert_eq!(error.status, 2);
            assert!(
                error.source.to_string().contains("VarAC")
                    || error.source.to_string().contains("--varac")
                    || error.source.to_string().contains("chat option")
            );
        }
    }
}
