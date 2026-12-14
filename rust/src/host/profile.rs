//! Explicit local host dialects. A profile never grants a station capability.
//! The default command decoder remains the public Linkwise v1 contract.

use super::{ModemPort, Reply};
use crate::api::{self, Command, CommandDecoder, Wrong};
use serde::{Deserialize, Serialize};
use std::{io, str::FromStr};

#[derive(Debug, Default, Clone, Copy, PartialEq, Eq, Deserialize, Serialize)]
#[serde(rename_all = "kebab-case")]
pub enum HostProfile {
    #[default]
    LinkwiseV1,
    /// Experimental connected-chat subset for an explicitly selected BW500 endpoint.
    VaracV1,
}

impl FromStr for HostProfile {
    type Err = io::Error;

    fn from_str(name: &str) -> io::Result<Self> {
        match name {
            "linkwise-v1" => Ok(Self::LinkwiseV1),
            "varac-v1" => Ok(Self::VaracV1),
            _ => Err(io::Error::new(
                io::ErrorKind::InvalidInput,
                "expected host profile linkwise-v1 or varac-v1",
            )),
        }
    }
}

impl HostProfile {
    /// Configurable widths, independent of the active session and peer limits.
    pub const fn bandwidths(self) -> &'static [u16] {
        match self {
            Self::LinkwiseV1 => &[500, 2300, 2750],
            Self::VaracV1 => &[500],
        }
    }

    pub(super) fn decode(
        self,
        decoder: &mut CommandDecoder,
        input: &[u8],
        report: impl FnMut(Result<Command, Wrong>),
    ) {
        match self {
            Self::LinkwiseV1 => decoder.push(input, report),
            Self::VaracV1 => decoder.push_with(input, chat_command, report),
        }
    }

    pub(super) fn reply(self, reply: Reply) -> Reply {
        match (self, reply) {
            // Preserve the actual implementation, route and bandwidth.
            (Self::VaracV1, Reply::Version(name)) => Reply::Version(format!("{name} VARAC-V1")),
            (_, other) => other,
        }
    }
}

/// Identity selection is scoped to one attachment. Passing this check
/// grants no station privileges. The modem still decides every request.
pub(super) struct Attachment {
    profile: HostProfile,
    identified: bool,
}

impl Attachment {
    pub(super) fn new(profile: HostProfile) -> Self {
        Self {
            profile,
            identified: profile == HostProfile::LinkwiseV1,
        }
    }

    pub(super) async fn dispatch(
        &mut self,
        port: &dyn ModemPort,
        request: Result<Command, Wrong>,
    ) -> Reply {
        let Ok(command) = request else {
            return Reply::Wrong;
        };
        if !self.identified && matches!(command, Command::Listen(true) | Command::Connect { .. }) {
            return Reply::Wrong;
        }
        let selects_call = matches!(command, Command::MyCall(_));
        let reply = port.command(command).await;
        if selects_call && matches!(reply, Reply::Ok) {
            self.identified = true;
        }
        self.profile.reply(reply)
    }
}

fn chat_command(line: &[u8]) -> Result<Command, Wrong> {
    let text = std::str::from_utf8(line).map_err(|_| Wrong)?;
    let mut fields = text.split_ascii_whitespace();
    match (fields.next(), fields.next(), fields.next(), fields.next()) {
        // This connected chat profile uses the existing incoming ARQ
        // listener, including all its idle and station admission checks.
        (Some(op), Some(value), None, None) if op.eq_ignore_ascii_case("CHAT") => {
            if value.eq_ignore_ascii_case("ON") {
                Ok(Command::Listen(true))
            } else if value.eq_ignore_ascii_case("OFF") {
                Ok(Command::Listen(false))
            } else {
                Err(Wrong)
            }
        }
        (Some(op), Some(primary), Some(tag), None) if op.eq_ignore_ascii_case("MYCALL") => {
            // The suffix is a host companion, never another RF identity.
            // Validate the primary with the canonical modem parser. The owner
            // must still check it against the configured local callsign.
            if !tag.eq_ignore_ascii_case(&format!("{primary}-T")) {
                return Err(Wrong);
            }
            api::parse(format!("MYCALL {primary}").as_bytes())
        }
        (Some(op), Some(_), Some(_), Some(_)) if op.eq_ignore_ascii_case("MYCALL") => Err(Wrong),
        _ => api::parse(line),
    }
}

/// Asynchronous notifications shared by the two host profiles. These are
/// produced only after the corresponding link or accounting transition.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum SessionEvent<'a> {
    Connected {
        caller: &'a str,
        called: &'a str,
        bandwidth: u16,
    },
    Buffer(usize),
    Disconnected,
}

impl SessionEvent<'_> {
    pub fn encode(self) -> io::Result<Vec<u8>> {
        let line = match self {
            Self::Connected {
                caller,
                called,
                bandwidth,
            } => {
                if ![caller, called]
                    .iter()
                    .all(|s| !s.is_empty() && s.bytes().all(|b| b.is_ascii_graphic()))
                {
                    return Err(io::Error::new(
                        io::ErrorKind::InvalidData,
                        "invalid host event identity",
                    ));
                }
                format!("CONNECTED {caller} {called} {bandwidth}\r")
            }
            Self::Buffer(n) => format!("BUFFER {n}\r"),
            Self::Disconnected => "DISCONNECTED\r".to_owned(),
        };
        Ok(line.into_bytes())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn decode(profile: HostProfile, chunks: &[&[u8]]) -> Vec<Result<Command, Wrong>> {
        let mut decoder = CommandDecoder::default();
        let mut result = vec![];
        for chunk in chunks {
            profile.decode(&mut decoder, chunk, |cmd| result.push(cmd));
        }
        result
    }

    #[test]
    fn profile_is_fixed_by_configuration_not_the_first_command() {
        use HostProfile::*;
        assert_eq!(
            "linkwise-v1".parse::<HostProfile>().unwrap(),
            HostProfile::default()
        );
        assert_eq!("varac-v1".parse::<HostProfile>().unwrap(), VaracV1);
        for invalid in ["", "auto", "varac", "varac-v2"] {
            assert!(invalid.parse::<HostProfile>().is_err());
        }
        let input = b"CHAT on\rMYCALL w1aw W1AW-t\rCHAT OFF\rLISTEN ON\rVERSION\r";
        for split in 0..=input.len() {
            let halves = [&input[..split], &input[split..]];
            assert_eq!(
                decode(VaracV1, &halves),
                [
                    Ok(Command::Listen(true)),
                    Ok(Command::MyCall(vec!["W1AW".into()])),
                    Ok(Command::Listen(false)),
                    Ok(Command::Listen(true)),
                    Ok(Command::Version)
                ]
            );
            assert_eq!(
                decode(LinkwiseV1, &halves),
                [
                    Err(Wrong),
                    Err(Wrong),
                    Err(Wrong),
                    Ok(Command::Listen(true)),
                    Ok(Command::Version)
                ]
            );
        }
    }

    #[test]
    fn malformed_and_unavailable_commands_never_become_successes() {
        let input=b"CHAT ON EXTRA\rMYCALL W1AW K1AA-T\rMYCALL W1AW W1AW-T A\rMYCALL W1AW-T W1AW-T-T\rCONNECT W1AW-T A\rLISTEN CQ\rIGNOREKISSDCD ON\rCHAT\n ON\rCHAT ON\r";
        let mut big = vec![b' '; 513];
        big.extend_from_slice(b"CHAT OFF\r");
        let mut decoded = decode(HostProfile::VaracV1, &[&big, input]);
        assert_eq!(decoded.pop(), Some(Ok(Command::Listen(true))));
        assert_eq!(decoded.len(), 9);
        assert!(decoded.iter().all(Result::is_err));
    }

    #[test]
    fn status_encoding_preserves_the_existing_wire_contract() {
        assert_eq!(
            SessionEvent::Connected {
                caller: "KN6MQS",
                called: "W1AW",
                bandwidth: 500
            }
            .encode()
            .unwrap(),
            b"CONNECTED KN6MQS W1AW 500\r"
        );
        assert_eq!(
            SessionEvent::Buffer(1024).encode().unwrap(),
            b"BUFFER 1024\r"
        );
        assert_eq!(
            SessionEvent::Disconnected.encode().unwrap(),
            b"DISCONNECTED\r"
        );
        assert!(
            SessionEvent::Connected {
                caller: "A\rABORT",
                called: "B",
                bandwidth: 500
            }
            .encode()
            .is_err()
        );
    }
}
