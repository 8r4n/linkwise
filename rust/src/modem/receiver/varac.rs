//! Conservative recognition of the two VarAC forms observed on BW500.
//! This annotates CRC-checked frames. It never creates a connected session.

use super::{ReceivedFrame, VaracObservation};

impl ReceivedFrame {
    /// Recognize the observed BW500 level-2 beacon and addressed VMail notice.
    /// Other forms remain unclassified, including generic KISS text.
    pub fn varac_observation(&self) -> Option<VaracObservation> {
        if self.level != 2 {
            return None;
        }
        match self.frame.payload.first()? {
            0x21 => beacon(self.kiss_generic_payload()?),
            0x50 if self.frame.control == 0 => waiting(&self.frame.payload),
            _ => None,
        }
    }
}

fn station(value: &[u8]) -> Option<String> {
    if !(3..=7).contains(&value.len())
        || !value.iter().any(u8::is_ascii_digit)
        || !value.iter().any(u8::is_ascii_uppercase)
        || !value
            .iter()
            .all(|c| c.is_ascii_uppercase() || c.is_ascii_digit())
    {
        return None;
    }
    std::str::from_utf8(value).ok().map(str::to_owned)
}

fn beacon(body: [u8; 20]) -> Option<VaracObservation> {
    // Keep K paired with the two observed prefixes. Accepting K in the
    // existing cross-product would silently recognize unverified 2BK.
    let prefix = matches!(
        &body[..3],
        [
            b'2',
            b'0' | b'1' | b'B',
            b'A' | b'C' | b'G' | b'I' | b'M' | b'O'
        ] | b"20K"
            | b"21K"
    );
    let grid = matches!(
        &body[3..9],
        [
            b'A'..=b'R',
            b'A'..=b'R',
            b'0'..=b'9',
            b'0'..=b'9',
            b'A'..=b'X',
            b'A'..=b'X'
        ]
    );
    if !prefix || !grid {
        return None;
    }
    let call = std::str::from_utf8(&body[9..]).ok()?.trim_end_matches(' ');
    Some(VaracObservation::Beacon {
        sender: station(call.as_bytes())?,
        locator: std::str::from_utf8(&body[3..9]).ok()?.to_owned(),
    })
}

struct Packed {
    bits: u128,
    remaining: u32,
}

impl Packed {
    fn take(&mut self, count: u32) -> Option<u8> {
        self.remaining = self.remaining.checked_sub(count)?;
        Some(((self.bits >> self.remaining) & ((1 << count) - 1)) as u8)
    }

    fn address(&mut self) -> Option<String> {
        let mut call = Vec::with_capacity(7);
        for _ in 0..7 {
            let symbol = self.take(6)?;
            match symbol {
                0 => break,
                1..=26 => call.push(b'A' + symbol - 1),
                27..=36 => call.push(b'0' + symbol - 27),
                _ => return None,
            }
        }
        // Only zero SSIDs were observed. Never silently strip a nonzero SSID.
        if self.take(4)? != 0 {
            return None;
        }
        station(&call)
    }
}

fn waiting(payload: &[u8]) -> Option<VaracObservation> {
    // Fixed offsets for the observed 16-byte compact form. A packed address
    // may itself contain 0x14. The byte following the delimiter is opaque.
    let [0x50, body @ .., 0x14, _, 0, 0, 0] = payload else {
        return None;
    };
    let mut data = Packed {
        bits: u128::from_be_bytes(body.try_into().ok()?),
        remaining: 128,
    };
    let recipient = data.address()?;
    let sender = data.address()?;
    if sender == recipient || data.take(1)? != 0 {
        return None;
    }
    for expected in b"<SMP>" {
        if data.take(7)? != *expected {
            return None;
        }
    }
    if data.remaining != 6 || data.take(6)? != 0x3f {
        return None;
    }
    Some(VaracObservation::VmailWaiting { sender, recipient })
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::modem::bw500;

    // Hand-packed synthetic K1ABC -> N0TEST, destination first, zero SSIDs.
    const SMP: [u8; 22] = [
        80, 57, 181, 5, 77, 64, 0, 183, 1, 8, 48, 0, 242, 156, 218, 15, 191, 20, 0, 0, 0, 0,
    ];
    const BEACON: [u8; 22] = [
        33, 100, 194, 124, 73, 204, 24, 65, 131, 57, 133, 72, 180, 234, 32, 64, 129, 2, 15, 20, 0,
        0,
    ];

    fn received(payload: &[u8]) -> ReceivedFrame {
        ReceivedFrame {
            level: 2,
            samples: 0..1,
            frame: bw500::Frame {
                payload: payload.to_vec(),
                control: 0,
            },
        }
    }

    #[test]
    fn notice_is_directed_and_distinct_from_generic_kiss() {
        let mut frame = received(&SMP);
        for opaque in [0, 0xfc] {
            frame.frame.payload[18] = opaque;
            assert_eq!(frame.kiss_generic_payload(), None);
            assert_eq!(
                frame.varac_observation(),
                Some(VaracObservation::VmailWaiting {
                    sender: "K1ABC".to_owned(),
                    recipient: "N0TEST".to_owned()
                })
            );
        }
    }

    #[test]
    fn delimiter_octet_inside_an_address_does_not_end_the_envelope() {
        let mut payload = SMP;
        payload[1..6].copy_from_slice(&[20, 22, 193, 8, 48]);
        assert_eq!(
            received(&payload).varac_observation(),
            Some(VaracObservation::VmailWaiting {
                sender: "K1ABC".to_owned(),
                recipient: "EA0ABC".to_owned(),
            })
        );
    }

    #[test]
    fn repeated_and_reversed_notices_cannot_form_a_transfer() {
        let reverse = [
            80, 45, 192, 66, 12, 0, 57, 181, 5, 77, 64, 0, 242, 156, 218, 15, 191, 20, 0, 0, 0, 0,
        ];
        for (start, payload, from, to) in [
            (0, SMP, "K1ABC", "N0TEST"),
            (0, SMP, "K1ABC", "N0TEST"),
            (480_000, reverse, "N0TEST", "K1ABC"),
        ] {
            let mut frame = received(&payload);
            frame.samples = start..start + 100;
            assert_eq!(
                frame.varac_observation(),
                Some(VaracObservation::VmailWaiting {
                    sender: from.to_owned(),
                    recipient: to.to_owned()
                })
            );
        }
    }

    #[test]
    fn malformed_notice_never_falls_back_to_a_beacon() {
        for len in 0..SMP.len() {
            assert_eq!(received(&SMP[..len]).varac_observation(), None);
        }
        let mut long = SMP.to_vec();
        long.push(0);
        assert_eq!(received(&long).varac_observation(), None);
        // Type, invalid six-bit symbol, destination SSID, source SSID, flag,
        // tag, pad bits, trailer and zero fill.
        for (offset, mask) in [
            (0, 1),
            (1, 0xc0),
            (6, 4),
            (11, 4),
            (11, 2),
            (11, 1),
            (13, 4),
            (16, 1),
            (17, 4),
            (19, 8),
            (21, 1),
        ] {
            let mut frame = received(&SMP);
            frame.frame.payload[offset] ^= mask;
            assert_eq!(frame.varac_observation(), None, "offset {offset}");
        }
        let mut frame = received(&SMP);
        frame.level = 3;
        assert_eq!(frame.varac_observation(), None);
        frame.level = 2;
        frame.frame.control = 0x82;
        assert_eq!(frame.varac_observation(), None);
    }

    #[test]
    fn k_status_is_bounded_to_two_observed_prefixes() {
        for prefix in [b"20K", b"21K"] {
            let mut body = *b"20KDN00AAN0TEST     ";
            body[..3].copy_from_slice(prefix);
            assert_eq!(
                beacon(body),
                Some(VaracObservation::Beacon {
                    sender: "N0TEST".to_owned(),
                    locator: "DN00AA".to_owned(),
                })
            );
            for (index, invalid) in [
                (3, b'S'),
                (5, b'A'),
                (7, b'Y'),
                (9, b' '),
                (11, b'/'),
                (13, b't'),
                (19, 0),
                (19, b'X'),
            ] {
                let mut damaged = body;
                damaged[index] = invalid;
                assert_eq!(beacon(damaged), None, "byte {index}");
            }
            for tail in [
                b"12345      ",
                b"NOCALL     ",
                b"K1         ",
                b"N0TOOLNG   ",
            ] {
                body[9..].copy_from_slice(tail);
                assert_eq!(beacon(body), None);
            }
        }
        for unknown in [b"2BK", b"22K", b"20J", b"21L", b"10K", b"20k"] {
            let mut body = *b"20KDN00AAN0TEST     ";
            body[..3].copy_from_slice(unknown);
            assert_eq!(beacon(body), None);
        }
    }

    #[test]
    fn beacon_uses_only_its_own_valid_locator_and_callsign() {
        let mut frame = received(&BEACON);
        for control in [0, 0x40, 0x80] {
            frame.frame.control = control;
            assert_eq!(
                frame.varac_observation(),
                Some(VaracObservation::Beacon {
                    sender: "N0TEST".to_owned(),
                    locator: "DN00AA".to_owned()
                })
            );
        }
        for (pos, ch) in [
            (0, b'1'),
            (3, b'S'),
            (5, b'A'),
            (8, b'Y'),
            (10, b' '),
            (19, 0),
        ] {
            let mut body = *b"20ODN00AAN0TEST     ";
            body[pos] = ch;
            assert_eq!(beacon(body), None);
        }
        assert_eq!(beacon(*b"ABCDEFGHIJKLMNOPQRST"), None);
        assert_eq!(beacon(*b"20ODN00AA12345      "), None);
    }
}
