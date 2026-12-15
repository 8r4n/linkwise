//! Length-prefixed DATA records, independent of TCP read and RF frame boundaries.
use std::io;

pub const MAX_TEXT: usize = 1024;
const MAX_RECORD: usize = 64 * 1024 - 1;

pub fn encode(text: &str) -> io::Result<Vec<u8>> {
    validate(text)?;
    encode_record(text.as_bytes())
}

pub(super) fn validate(text: &str) -> io::Result<()> {
    if text.trim().is_empty() || text.len() > MAX_TEXT || text.chars().any(char::is_control) {
        return Err(io::Error::new(
            io::ErrorKind::InvalidInput,
            "enter 1–1024 bytes of text without control characters",
        ));
    }
    Ok(())
}

pub(super) fn encode_record(body: &[u8]) -> io::Result<Vec<u8>> {
    if !(1..=MAX_RECORD).contains(&body.len()) {
        return Err(io::Error::new(
            io::ErrorKind::InvalidInput,
            "invalid chat record length",
        ));
    }
    let mut record = format!("{} ", body.len()).into_bytes();
    record.extend_from_slice(body);
    Ok(record)
}

#[derive(Default)]
pub struct Decoder {
    digits: usize,
    size: usize,
    body: Option<Vec<u8>>,
}

impl Decoder {
    pub(super) fn incomplete(&self) -> bool {
        // The length digits are retained until the body has been delivered.
        self.digits != 0
    }

    pub(super) fn partial_file_body(
        &self,
        session: &super::native::Session,
    ) -> Option<(usize, usize)> {
        let partial = self.body.as_ref()?;
        let received = session.file_body(partial)?.strip_prefix(b"<SFB>")?.len();
        Some((received, received + self.size - partial.len()))
    }

    pub fn push(&mut self, bytes: &[u8], record: impl FnMut(&[u8])) -> io::Result<()> {
        self.push_bounded(bytes, MAX_RECORD, record)
    }

    pub(super) fn push_bounded(
        &mut self,
        bytes: &[u8],
        limit: usize,
        mut record: impl FnMut(&[u8]),
    ) -> io::Result<()> {
        for &byte in bytes {
            if let Some(body) = &mut self.body {
                body.push(byte);
                if body.len() == self.size {
                    record(body);
                    *self = Self::default();
                }
            } else if byte.is_ascii_digit() && self.digits < 5 {
                self.digits += 1;
                self.size = self.size * 10 + usize::from(byte - b'0');
            } else if byte == b' ' && (1..=MAX_RECORD.min(limit)).contains(&self.size) {
                self.body = Some(Vec::with_capacity(self.size));
            } else {
                return Err(io::Error::new(
                    io::ErrorKind::InvalidData,
                    "invalid chat record length",
                ));
            }
        }
        Ok(())
    }
}

pub fn display(bytes: &[u8]) -> String {
    let mut chars = String::from_utf8_lossy(bytes)
        .chars()
        .map(|ch| if ch.is_control() { ' ' } else { ch })
        .take(4097)
        .collect::<String>();
    if let Some((index, _)) = chars.char_indices().nth(4096) {
        chars.truncate(index);
        chars.push('…');
    }
    chars
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::chat_cli::Chat;

    #[test]
    fn incomplete_records_warn_only_after_the_tail_drains() {
        let wire = b"5 first10 secondline";
        for split in 7..=wire.len() {
            for complete in [false, true] {
                let mut chat = Chat::new();
                chat.listening = true;
                chat.varac = Some(crate::chat_cli::varac::Peer::default());
                chat.notice("AA1AA", "CONNECTED BB2BB AA1AA 500").unwrap();
                chat.inbound(&wire[..split]).unwrap();
                chat.notice("AA1AA", "DISCONNECTED").unwrap();
                let warning = "Incomplete incoming record discarded.";
                assert!(
                    chat.view.windows[1]
                        .scrollback()
                        .iter()
                        .all(|s| s != warning)
                );
                if complete {
                    chat.inbound(&wire[split..]).unwrap();
                }
                chat.finish_disconnect();
                let lines = chat.view.windows[1].scrollback();
                let partial = !complete && split > 7 && split < wire.len();
                assert_eq!(
                    lines.iter().filter(|s| *s == warning).count(),
                    usize::from(partial)
                );
                assert_eq!(
                    lines.iter().any(|s| s.ends_with("secondline")),
                    complete || split == wire.len()
                );
                assert!(!chat.decoder.incomplete());
                chat.notice("AA1AA", "CONNECTED CC3CC AA1AA 500").unwrap();
                chat.inbound(b"5 fresh").unwrap();
                assert!(
                    chat.view.windows[2]
                        .scrollback()
                        .back()
                        .unwrap()
                        .ends_with("fresh")
                );
            }
        }
    }

    #[test]
    fn stock_capture_matches_at_every_read_boundary() {
        let alpha = "Alpha confirms stock text 123.";
        let bravo = "Bravo confirms stock text 456.";
        let captured = b"15 de BB2BB <S:VC>4 &IT&30 Alpha confirms stock text 123.30 Bravo confirms stock text 456.";
        assert_eq!(encode(alpha).unwrap(), b"30 Alpha confirms stock text 123.");
        assert_eq!(encode(bravo).unwrap(), b"30 Bravo confirms stock text 456.");
        for split in 0..=captured.len() {
            let mut decoder = Decoder::default();
            let mut records = Vec::new();
            decoder
                .push(&captured[..split], |record| records.push(display(record)))
                .unwrap();
            decoder
                .push(&captured[split..], |record| records.push(display(record)))
                .unwrap();
            assert_eq!(records, ["de BB2BB <S:VC>", "&IT&", alpha, bravo]);
        }
    }

    #[test]
    fn framing_and_terminal_text_are_bounded() {
        assert!(Decoder::default().push(b"65536 ", |_| {}).is_err());
        assert!(Decoder::default().push(b"x ", |_| {}).is_err());
        assert!(encode("").is_err());
        assert!(encode(&"a".repeat(MAX_TEXT + 1)).is_err());
        assert!(encode("\u{1b}[2J").is_err());
        assert_eq!(display(b"a\x1b\n\xff"), "a  \u{fffd}");
    }
}
