//! Uncompressed VARA HF DATA containers from published frame-layout observations.
//!
//! The session selects the full-frame control field from its outstanding bytes.
//! Closing frames carry the rate requested for the peer’s next delivery.

use super::{bw500, coding};

pub(super) const BW500_LEVEL5_FRAME_BYTES: usize = 93;
pub(super) const BW500_LEVEL6_FRAME_BYTES: usize = 135;

#[derive(Debug, PartialEq, Eq)]
pub struct Frame {
    pub payload: Vec<u8>,
    pub field: u8,
    /// Level at which the sender of a closing frame will receive the peer's
    /// next delivery. Intermediate full frames carry no receive request.
    pub next_receive_level: Option<u8>,
}

// Body lengths include the control byte and exclude the two-byte CRC.
#[derive(Clone, Copy)]
enum Layout {
    LowRate(usize),
    HighRateBw500(usize),
    Negotiated { size: usize, wire_ceiling: u8 },
}

impl Layout {
    fn bw500(level: u8) -> Option<Self> {
        match level {
            1 => Some(Self::LowRate(10)),
            2 => Some(Self::LowRate(23)),
            3 => Some(Self::LowRate(35)),
            4 => Some(Self::LowRate(44)),
            5 => Some(Self::HighRateBw500(BW500_LEVEL5_FRAME_BYTES - 2)),
            6 => Some(Self::HighRateBw500(BW500_LEVEL6_FRAME_BYTES - 2)),
            7 => Some(Self::HighRateBw500(super::bw500_ofdm::FRAME_BYTES - 2)),
            _ => None,
        }
    }

    fn body_size(self) -> usize {
        match self {
            Self::LowRate(size) | Self::HighRateBw500(size) | Self::Negotiated { size, .. } => size,
        }
    }

    fn accepts_receive_level(self, level: u8) -> bool {
        let last = match self {
            Self::LowRate(_) => 4,
            Self::HighRateBw500(_) => 13,
            Self::Negotiated { wire_ceiling, .. } => wire_ceiling,
        };
        (1..=last).contains(&level)
    }

    fn has_delimiter_only(self) -> bool {
        matches!(
            self,
            Self::LowRate(35 | 44) | Self::HighRateBw500(_) | Self::Negotiated { .. }
        )
    }
}

/// Uncompressed DATA layout for a negotiated bandwidth and host level.
/// Frame sizes include a control byte and a two-byte CRC.
#[derive(Clone, Copy)]
pub struct DataMode(Layout);

impl DataMode {
    pub fn new(bandwidth_hz: u16, level: u8) -> Option<Self> {
        use super::{bw500_tone::Level, wide_level4};

        let ceiling = match bandwidth_hz {
            500 => 13,
            2300 | 2750 => 14,
            _ => return None,
        };
        let frame_bytes = match (bandwidth_hz, level) {
            (500, 1..=7) => Layout::bw500(level)?.body_size() + 2,
            (_, 1) => wide_level4::FLOOR_FRAME_BYTES,
            (_, 2) => wide_level4::ROBUST_FRAME_BYTES,
            (_, 3) => wide_level4::LOWER_FRAME_BYTES,
            (_, 4) => wide_level4::FRAME_BYTES,
            (_, level) if (1..=ceiling).contains(&level) => Level::new(bandwidth_hz, level)
                .map(|tone| tone.frame_bytes())
                .or_else(|| super::ofdm::frame_bytes(bandwidth_hz, level))?,
            _ => return None,
        };
        // A closing peer may name any rate on its own band, including a wide
        // return rate above our transmit ceiling. The session resolves it.
        let wire_ceiling = match bandwidth_hz {
            500 => 13,
            2300 => 16,
            _ => 17,
        };
        Some(Self(Layout::Negotiated {
            size: frame_bytes - 2,
            wire_ceiling,
        }))
    }

    pub fn full_payload_bytes(self) -> usize {
        self.0.body_size() - 1
    }

    pub fn full(self, payload: &[u8], field: u8) -> Option<Vec<u8>> {
        full_body(self.0.body_size(), payload, field)
    }

    pub fn short(self, payload: &[u8], caller: &str, next_receive_level: u8) -> Option<Vec<u8>> {
        if next_receive_level > 14 {
            return None;
        }
        short_body(self.0, payload, caller, next_receive_level)
    }

    pub fn decode(self, wire: &[u8], caller: &str) -> Option<Frame> {
        decode_wire(self.0, wire, caller)
    }

    pub fn decode_received(self, frame: &bw500::Frame, caller: &str) -> Option<Frame> {
        if frame.payload.len() != self.full_payload_bytes() {
            return None;
        }
        decode_body(self.0, &frame.payload, frame.control, caller)
    }
}

fn checksum(mut body: Vec<u8>) -> Vec<u8> {
    body.extend(coding::crc(&body).to_be_bytes());
    body
}

pub(super) fn bw500_full_payload_bytes(level: u8) -> Option<usize> {
    Some(Layout::bw500(level)?.body_size() - 1)
}

pub fn full(level: u8, payload: &[u8], field: u8) -> Option<Vec<u8>> {
    full_body(Layout::bw500(level)?.body_size(), payload, field)
}

fn full_body(size: usize, payload: &[u8], field: u8) -> Option<Vec<u8>> {
    if payload.len() != size - 1 || field & 3 != 1 {
        return None;
    }
    let mut body = payload.to_vec();
    body.push(field);
    Some(checksum(body))
}

pub fn short(level: u8, payload: &[u8], caller: &str, next_receive_level: u8) -> Option<Vec<u8>> {
    short_body(Layout::bw500(level)?, payload, caller, next_receive_level)
}

fn short_body(
    layout: Layout,
    payload: &[u8],
    caller: &str,
    next_receive_level: u8,
) -> Option<Vec<u8>> {
    let size = layout.body_size();
    let delimiter_only = layout.has_delimiter_only() && payload.len() == size - 3;
    let unpadded = matches!(layout, Layout::LowRate(44) | Layout::Negotiated { .. })
        && payload.len() == size - 2;
    if (payload.len() > size - 4 && !delimiter_only && !unpadded)
        || !layout.accepts_receive_level(next_receive_level)
    {
        return None;
    }
    // Validate the callsign through the same packed identity contract as setup.
    super::setup::LinkSetup {
        caller: caller.into(),
        high_speed: false,
        requested_level: 4,
    }
    .encode(super::setup::Profile::Bw500)?;
    if unpadded {
        let mut body = payload.to_vec();
        body.extend([next_receive_level, 0x83]);
        return Some(checksum(body));
    }
    let key = coding::crc(caller.to_ascii_uppercase().as_bytes()).to_be_bytes()[0];
    // If the key is itself the delimiter, a final 14 14 could encode
    // either a keyed trailer or a one-byte-longer delimiter-only payload.
    if matches!(layout, Layout::HighRateBw500(_) | Layout::Negotiated { .. })
        && key == 0x14
        && (payload.len() == size - 4 || (delimiter_only && payload.last() == Some(&0x14)))
    {
        return None;
    }
    if delimiter_only {
        let mut body = payload.to_vec();
        body.extend([0x14, next_receive_level, 0x82]);
        return Some(checksum(body));
    }
    let mut body = vec![0; size];
    body[..payload.len()].copy_from_slice(payload);
    body[payload.len()] = 0x14;
    body[payload.len() + 1] = key;
    body[size - 2] = next_receive_level;
    body[size - 1] = 0x82;
    Some(checksum(body))
}

pub fn decode(level: u8, bytes: &[u8], caller: &str) -> Option<Frame> {
    decode_wire(Layout::bw500(level)?, bytes, caller)
}

fn decode_wire(layout: Layout, bytes: &[u8], caller: &str) -> Option<Frame> {
    let size = layout.body_size();
    if bytes.len() != size + 2 || coding::crc(&bytes[..size]).to_be_bytes() != bytes[size..] {
        return None;
    }
    decode_body(layout, &bytes[..size - 1], bytes[size - 1], caller)
}

/// Build one complete level-4 DATA frame for BW2300 or BW2750.
pub fn wide_full(payload: &[u8], field: u8) -> Option<[u8; super::wide_level4::FRAME_BYTES]> {
    full_body(super::wide_level4::FRAME_BYTES - 2, payload, field)?
        .try_into()
        .ok()
}

/// Maximum uncompressed payload in a wide level-4 closing frame.
pub const WIDE_SHORT_BYTES: usize = super::wide_level4::FRAME_BYTES - 6;

pub const WIDE_FULL_BYTES: usize = super::wide_level4::FRAME_BYTES - 3;
pub const WIDE_LOWER_FULL_BYTES: usize = super::wide_level4::LOWER_FRAME_BYTES - 3;

pub const WIDE_ROBUST_FULL_BYTES: usize = super::wide_level4::ROBUST_FRAME_BYTES - 3;

pub fn wide_lower_delivery_frame<const FRAME_BYTES: usize>(
    index: usize,
    bytes: &[u8],
    caller: &str,
) -> Option<[u8; FRAME_BYTES]> {
    let size = FRAME_BYTES - 2;
    let block = size - 1;
    let start = index.checked_mul(block)?;
    let remainder = bytes.get(start..)?;
    if remainder.len() >= block {
        let field = if block == WIDE_ROBUST_FULL_BYTES && remainder.len() >= block + WIDE_FULL_BYTES
        {
            0x95
        } else {
            0x89
        };
        full_body(size, &remainder[..block], field)?
    } else {
        short_body(Layout::LowRate(size), remainder, caller, 4)?
    }
    .try_into()
    .ok()
}

pub fn wide_lower_fits(length: usize, block: usize) -> bool {
    length % block <= block - 3
}

/// Limit a fixed-level over to two full blocks and one closing block.
pub fn wide_delivery_prefix(length: usize) -> usize {
    let length = length.min(2 * WIDE_FULL_BYTES + WIDE_SHORT_BYTES);
    let blocks = length / WIDE_FULL_BYTES;
    blocks * WIDE_FULL_BYTES + (length % WIDE_FULL_BYTES).min(WIDE_SHORT_BYTES)
}

pub fn wide_delivery_frame(
    index: usize,
    bytes: &[u8],
    caller: &str,
) -> Option<[u8; super::wide_level4::FRAME_BYTES]> {
    let fields: &[u8] = match bytes.len() / WIDE_FULL_BYTES {
        0 => &[],
        1 => &[0x89],
        2 => &[0x8d, 0x89],
        _ => return None,
    };
    let start = index.checked_mul(WIDE_FULL_BYTES)?;
    if let Some(&field) = fields.get(index) {
        return wide_full(bytes.get(start..start + WIDE_FULL_BYTES)?, field);
    }
    if index == fields.len() {
        return wide_short(bytes.get(start..)?, caller);
    }
    None
}

/// Build a closing wide level-4 frame carrying up to 86 payload bytes.
pub fn wide_short(payload: &[u8], caller: &str) -> Option<[u8; super::wide_level4::FRAME_BYTES]> {
    short_body(
        Layout::LowRate(super::wide_level4::FRAME_BYTES - 2),
        payload,
        caller,
        4,
    )?
    .try_into()
    .ok()
}

/// Interpret a wide level-4 uncompressed DATA container after demodulation.
pub fn decode_wide(bytes: &[u8; super::wide_level4::FRAME_BYTES], caller: &str) -> Option<Frame> {
    decode_wire(
        Layout::LowRate(super::wide_level4::FRAME_BYTES - 2),
        bytes,
        caller,
    )
}

/// Interpret a wide frame body after the waveform decoder verifies the CRC.
pub fn decode_wide_received(body: &[u8], field: u8, caller: &str) -> Option<Frame> {
    if !matches!(
        body.len(),
        WIDE_FULL_BYTES | WIDE_LOWER_FULL_BYTES | WIDE_ROBUST_FULL_BYTES
    ) {
        return None;
    }
    decode_body(Layout::LowRate(body.len() + 1), body, field, caller)
}

/// Interpret a DATA frame after the BW500 waveform decoder has verified its CRC.
/// The receiver exposes the body and control byte without the wire checksum.
pub fn decode_received(level: u8, frame: &bw500::Frame, caller: &str) -> Option<Frame> {
    let layout = Layout::bw500(level)?;
    if frame.payload.len() + 1 != layout.body_size() {
        return None;
    }
    decode_body(layout, &frame.payload, frame.control, caller)
}

fn decode_body(layout: Layout, body: &[u8], field: u8, caller: &str) -> Option<Frame> {
    if field & 3 == 1 {
        return Some(Frame {
            payload: body.to_vec(),
            field,
            next_receive_level: None,
        });
    }
    let (&next_receive_level, payload) = body.split_last()?;
    // In an uncompressed session the two low bits identify the block kind.
    // The upper bits can vary even on the closing frame (e.g. stock 0x96).
    if !layout.accepts_receive_level(next_receive_level) {
        return None;
    }
    if field & 3 == 3 {
        return Some(Frame {
            payload: payload.to_vec(),
            field,
            next_receive_level: Some(next_receive_level),
        });
    }
    if field & 3 != 2 {
        return None;
    }
    let key = coding::crc(caller.to_ascii_uppercase().as_bytes()).to_be_bytes()[0];
    let delimiter_only = layout.has_delimiter_only() && payload.last() == Some(&0x14);
    if delimiter_only
        && matches!(layout, Layout::HighRateBw500(_) | Layout::Negotiated { .. })
        && key == 0x14
        && payload.ends_with(&[0x14, 0x14])
    {
        return None;
    }
    let mut endings = payload.windows(2).enumerate().filter(|&(i, trailer)| {
        trailer == [0x14, key] && payload[i + 2..].iter().all(|&value| value == 0)
    });
    let end = match endings.next() {
        Some((end, _)) => end,
        // Stock uses a delimiter without the callsign key when the
        // closing payload leaves only one byte before the rate.
        None if delimiter_only => payload.len() - 1,
        None => return None,
    };
    if endings.next().is_some() {
        return None;
    }
    Some(Frame {
        payload: payload[..end].to_vec(),
        field,
        next_receive_level: Some(next_receive_level),
    })
}

/// Level-4 payload bytes in a full BW500 frame.
pub const FULL_LEVEL4_BYTES: usize = 43;
/// The largest delivery representable by the qualified transmit layouts.
pub const MAX_PLANNED_BYTES: usize = 4 * FULL_LEVEL4_BYTES + 31;

/// Bounded BW500 caller layouts observed against stock VARA. Each plan
/// finishes with a short frame, including an empty close when applicable.
pub struct TransmitPlan {
    full_fields: &'static [u8],
    full_level: u8,
    closing_level: u8,
}

impl TransmitPlan {
    pub fn new(length: usize) -> Option<Self> {
        if (1..=42).contains(&length) {
            return Some(Self {
                full_fields: &[],
                full_level: 4,
                closing_level: 4,
            });
        }
        if (75..=85).contains(&length) {
            return Some(Self {
                full_fields: &[0x89],
                full_level: 4,
                closing_level: 4,
            });
        }
        let blocks = length / FULL_LEVEL4_BYTES;
        let remainder = length % FULL_LEVEL4_BYTES;
        // Keep level 4 when the closing payload is too large for
        // the padded level-3 form.
        if (32..=42).contains(&remainder) && matches!(blocks, 2 | 3) {
            return Some(Self {
                full_fields: if blocks == 2 {
                    &[0x8d, 0x89]
                } else {
                    &[0x91, 0x8d, 0x89]
                },
                full_level: 4,
                closing_level: 4,
            });
        }
        if length == MAX_PLANNED_BYTES {
            return Some(Self {
                full_fields: &[0x95, 0x91, 0x8d, 0x89],
                full_level: 4,
                closing_level: 4,
            });
        }
        if remainder > 31 {
            return None;
        }
        let full_fields: &'static [u8] = match blocks {
            1 => &[0x81],
            2 => &[0x8d, 0x81],
            3 => &[0x91, 0x8d, 0x81],
            4 => &[0x95, 0x91, 0x8d, 0x81],
            _ => return None,
        };
        Some(Self {
            full_fields,
            full_level: 4,
            closing_level: 3,
        })
    }

    /// Select the largest qualified first delivery from a nonempty stream.
    pub fn prefix(length: usize) -> Option<(usize, Self)> {
        (1..=length.min(MAX_PLANNED_BYTES))
            .rev()
            .find_map(|length| Self::new(length).map(|plan| (length, plan)))
    }

    /// Select the largest qualified level-3 delivery from a nonempty stream.
    pub fn level3_prefix(length: usize) -> Option<(usize, Self)> {
        (1..=length.min(MAX_PLANNED_BYTES))
            .rev()
            .find_map(|length| Self::level3_retry(length).map(|plan| (length, plan)))
    }

    /// Repacketize an entirely unacknowledged delivery after a rate-4 NAK.
    /// The five-full-frame layout was observed on stock VARA, including its
    /// repeated first field and final full frame that retains level 3.
    pub fn level3_retry(length: usize) -> Option<Self> {
        let full_fields: &'static [u8] = match length {
            1..=32 => &[],
            34..=66 => &[0x89],
            68..=100 => &[0x8d, 0x89],
            102..=134 => &[0x91, 0x8d, 0x89],
            136..=168 => &[0x95, 0x91, 0x8d, 0x89],
            170..=202 => &[0x99, 0x99, 0x95, 0x91, 0x89],
            _ => return None,
        };
        Some(Self {
            full_fields,
            full_level: 3,
            closing_level: 3,
        })
    }

    /// Retry only bytes beyond the acknowledged level-4 prefix.
    pub fn level3_retry_after_prefix(&self, index: usize, length: usize) -> Option<(usize, Self)> {
        if self.full_level != 4 || index == 0 {
            return None;
        }
        let acknowledged = index.checked_mul(self.full_payload_bytes())?;
        if index != 1 || length != 200 {
            return Some((
                acknowledged,
                Self::level3_retry(length.checked_sub(acknowledged)?)?,
            ));
        }
        Some((
            acknowledged,
            Self {
                full_fields: &[0x95, 0x91, 0x91, 0x81],
                full_level: 3,
                closing_level: 3,
            },
        ))
    }

    /// Resume at level 4 after a rate-increase acknowledgment of the
    /// first level-3 retry block.
    pub fn level4_retry_continuation(&self, index: usize, length: usize) -> Option<(usize, Self)> {
        if self.full_level != 3 || index != 0 {
            return None;
        }
        let full_fields: &'static [u8] = match length {
            200 => &[0x91, 0x8d, 0x89],
            157 => &[0x8d, 0x89],
            _ => {
                return Some((
                    self.full_payload_bytes(),
                    Self::new(length.checked_sub(self.full_payload_bytes())?)?,
                ));
            }
        };
        Some((
            self.full_payload_bytes(),
            Self {
                full_fields,
                full_level: 4,
                closing_level: 4,
            },
        ))
    }

    pub fn full_payload_bytes(&self) -> usize {
        Layout::bw500(self.full_level)
            .expect("known DATA record")
            .body_size()
            - 1
    }

    pub fn full_frames(&self) -> usize {
        self.full_fields.len()
    }

    pub fn closes_at_level3(&self) -> bool {
        self.closing_level == 3
    }

    pub fn encode(&self, index: usize, bytes: &[u8], caller: &str) -> Option<(u8, Vec<u8>)> {
        let block = self.full_payload_bytes();
        let start = index.checked_mul(block)?;
        if let Some(&field) = self.full_fields.get(index) {
            let payload = bytes.get(start..start.checked_add(block)?)?;
            return Some((self.full_level, full(self.full_level, payload, field)?));
        }
        if index != self.full_fields.len() {
            return None;
        }
        Some((
            self.closing_level,
            short(self.closing_level, bytes.get(start..)?, caller, 4)?,
        ))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn negotiated_data_preserves_full_blocks_and_closes_at_every_supported_level() {
        for (hz, ceiling) in [(500, 13), (2300, 14), (2750, 14)] {
            for n in 1..=ceiling {
                let mode = DataMode::new(hz, n).unwrap();
                let cap = mode.full_payload_bytes();
                let bytes: Vec<_> = (0..cap).map(|i| (i % 256) as u8).collect();
                let wire = mode.full(&bytes, 0x8d).unwrap();
                assert_eq!(mode.decode(&wire, "W9SSJ").unwrap().payload, bytes);
                for len in [0, 1, cap / 2, cap - 3, cap - 2, cap - 1] {
                    let mut wire = mode.short(&bytes[..len], "W9SSJ", ceiling).unwrap();
                    let decoded = mode.decode(&wire, "W9SSJ").unwrap();
                    assert_eq!(
                        decoded.payload,
                        bytes[..len],
                        "{hz} Hz level {n}, {len} bytes"
                    );
                    assert_eq!(decoded.next_receive_level, Some(ceiling));
                    wire[0] ^= 1;
                    assert!(mode.decode(&wire, "W9SSJ").is_none());
                }
            }
            assert!(DataMode::new(hz, ceiling + 1).is_none());
        }
    }

    #[test]
    fn reads_a_wide_peers_return_level_above_the_local_transmit_ceiling() {
        for (hz, max) in [(2300, 16), (2750, 17)] {
            let mode = DataMode::new(hz, 14).unwrap();
            let wire = mode.short(b"return", "W9SSJ", 14).unwrap();
            let mut body = wire[..wire.len() - 2].to_vec();
            let rate = body.len() - 2;
            body[rate] = max;
            assert_eq!(
                mode.decode(&checksum(body.clone()), "W9SSJ")
                    .unwrap()
                    .next_receive_level,
                Some(max)
            );
            body[rate] = max + 1;
            assert!(mode.decode(&checksum(body), "W9SSJ").is_none());
            assert!(mode.short(b"return", "W9SSJ", max).is_none());
        }
    }

    #[test]
    fn reads_the_monitored_level7_close_and_the_level6_va2ops_retry() {
        // W9SSJ's K5DAT-13 TX monitor and the VA2OPS receive fixture have
        // independently decoded wire CRCs and the same next-delivery level.
        for (level, size, payload, field, crc) in [
            (7, 197, &b"FQ\r"[..], 0x82, [0x48, 0x75]),
            (6, 135, &b"5 <AWQ>"[..], 0x42, [0x18, 0xaf]),
        ] {
            let mut wire = vec![0; size];
            wire[..payload.len()].copy_from_slice(payload);
            wire[payload.len()..payload.len() + 2].copy_from_slice(&[0x14, 0xf6]);
            wire[size - 4..].copy_from_slice(&[5, field, crc[0], crc[1]]);
            let expected = Frame {
                payload: payload.to_vec(),
                field,
                next_receive_level: Some(5),
            };
            let received = bw500::Frame {
                payload: wire[..size - 3].to_vec(),
                control: field,
            };
            assert_eq!(decode_received(level, &received, "W9SSJ"), Some(expected));
            assert_eq!(
                decode(level, &wire, "W9SSJ"),
                decode_received(level, &received, "W9SSJ")
            );
            assert!(decode(level, &wire, "VA2OPS").is_none());
            if field == 0x82 {
                assert_eq!(short(level, payload, "W9SSJ", 5), Some(wire.clone()));
            }
            wire[0] ^= 1;
            assert!(decode(level, &wire, "W9SSJ").is_none());
        }
        // The recorded ladder's L7 closing counter frame instead advertises 7.
        let counter: Vec<_> = (241..=255).collect();
        let wire = short(7, &counter, "N0CALL", 7).unwrap();
        assert_eq!(&wire[15..17], &[0x14, 0x09]);
        assert_eq!(&wire[193..], &[7, 0x82, 0xb4, 0xa4]);
    }

    #[test]
    fn high_speed_frames_preserve_full_and_delimiter_only_payloads() {
        for (level, block) in [(5, 90), (6, 132), (7, 194)] {
            let payload: Vec<_> = (35..).take(block).collect();
            let wire = full(level, &payload, 0x99).unwrap();
            assert_eq!(wire.len(), block + 3);
            assert_eq!(
                decode(level, &wire, ""),
                Some(Frame {
                    payload: payload.clone(),
                    field: 0x99,
                    next_receive_level: None,
                })
            );
            if level == 7 {
                assert_eq!(&wire[194..], &[0x99, 0x94, 0xca]);
            }
            let short_payload = &payload[..block - 2];
            let closing = short(level, short_payload, "N0CALL", 13).unwrap();
            assert_eq!(&closing[block - 2..=block], &[0x14, 13, 0x82]);
            assert_eq!(
                decode(level, &closing, "N0CALL"),
                Some(Frame {
                    payload: short_payload.to_vec(),
                    field: 0x82,
                    next_receive_level: Some(13),
                })
            );
            assert!(short(level, &payload[..block - 1], "N0CALL", 7).is_none());
            for invalid in [0, 14] {
                assert!(short(level, b"data", "N0CALL", invalid).is_none());
            }
        }
        assert!(short(4, b"data", "N0CALL", 5).is_none());
    }

    #[test]
    fn rejects_an_ambiguous_high_speed_delimiter() {
        // This callsign's CRC high byte is itself 0x14. With no zero fill,
        // a keyed trailer and a payload ending in 14 have identical bytes.
        let mut body = vec![0x5a; 87];
        assert!(short(5, &body, "W982A", 7).is_none());
        body.push(0x14);
        assert!(short(5, &body, "W982A", 7).is_none());
        body.extend([0x14, 7, 0x82]);
        assert!(decode(5, &checksum(body), "W982A").is_none());
    }

    #[test]
    fn wide_level4_delivery_preserves_bytes_across_frame_boundaries() {
        for length in [1, 85, 86, 87, 88, 89, 90, 175, 176, 177, 178, 203, 264, 265] {
            let payload: Vec<_> = (0..length).map(|index| index as u8).collect();
            let mut pending = payload.as_slice();
            let mut received = Vec::new();
            while !pending.is_empty() {
                let size = wide_delivery_prefix(pending.len());
                let frames = size / WIDE_FULL_BYTES;
                for index in 0..=frames {
                    let wire = wide_delivery_frame(index, &pending[..size], "KN6MQS").unwrap();
                    let frame = decode_wide(&wire, "KN6MQS").unwrap();
                    assert_eq!(frame.next_receive_level, (index == frames).then_some(4));
                    received.extend(frame.payload);
                }
                pending = &pending[size..];
            }
            assert_eq!(received, payload, "payload length {length}");
        }
    }

    #[test]
    fn decodes_stock_bw500_level4_unpadded_close() {
        let payload = b"N6MQS ()\rFD EM YB4CEFWBEHGH 21307 21037 0\r";
        let mut body = payload.to_vec();
        body.extend([4, 0x83]);
        let frame = decode(4, &checksum(body), "KN6MQS").unwrap();
        assert_eq!(frame.payload, payload);
        assert_eq!(frame.next_receive_level, Some(4));
    }

    #[test]
    fn decodes_stock_bw500_level3_unpadded_close() {
        let payload = [
            0xb9, 0x7b, 0xef, 0xfe, 0x83, 0x87, 0xec, 0xd1, 0x63, 0xfe, 0xe4, 0xe9, 0xb3, 0xe7,
            0x2f, 0x5e, 0xbe, 0x7a, 0xfd, 0xe6, 0x2d, 0x67, 0x7f, 0x06, 0, 0xb5, 0x55, 0x10, 0x10,
            0xb8, 0x01, 0, 0,
        ];
        let mut body = payload.to_vec();
        body.extend([4, 0x83]);
        let frame = decode(3, &checksum(body), "KN6MQS").unwrap();
        assert_eq!(frame.payload, payload);
        assert_eq!(frame.next_receive_level, Some(4));
    }

    #[test]
    fn decodes_stock_bw500_level4_delimiter_only_close() {
        let payload = b"6MQS ()\rFD EM L5TFGLOYFTZM 21308 21039 0\r";
        let mut wire = payload.to_vec();
        wire.extend([0x14, 4, 0x82, 0x20, 0xa9]);
        let frame = decode(4, &wire, "KN6MQS").unwrap();
        assert_eq!(short(4, payload, "KN6MQS", 4).unwrap(), wire);
        assert_eq!(frame.payload, payload);
        assert_eq!(frame.next_receive_level, Some(4));
    }

    #[test]
    fn transmit_plan_preserves_exact_payload_and_rejects_unqualified_lengths() {
        for len in [0, 204, 215] {
            assert!(TransmitPlan::new(len).is_none(), "{len}");
        }
        for len in [
            1, 40, 41, 42, 43, 74, 75, 80, 84, 85, 86, 93, 129, 172, 200, 203,
        ] {
            let payload: Vec<_> = (0..len as u8).collect();
            let plan = TransmitPlan::new(len).unwrap();
            let mut received = Vec::new();
            for index in 0..=plan.full_frames() {
                let (level, wire) = plan.encode(index, &payload, "W1AW").unwrap();
                let frame = decode(level, &wire, "W1AW").unwrap();
                assert_eq!(
                    frame.next_receive_level.is_some(),
                    index == plan.full_frames()
                );
                received.extend(frame.payload);
            }
            assert_eq!(received, payload);
        }
    }

    #[test]
    fn accepts_stock_responder_reconnect_close_with_changing_upper_field_bits() {
        // BW500, Windows VARA HF 4.9.3. The stock station answered a fresh
        // connection and sent this closing over on the original host sockets.
        let payload = b"fresh link\x00\xff";
        let mut body = [0; 44];
        body[..12].copy_from_slice(payload);
        body[12..14].copy_from_slice(&[0x14, 0x85]);
        body[42..].copy_from_slice(&[4, 0x96]);
        let wire = [body.as_slice(), &[0xbe, 0xb3]].concat();
        assert_eq!(
            decode(4, &wire, "KN6MQS"),
            Some(Frame {
                payload: payload.to_vec(),
                field: 0x96,
                next_receive_level: Some(4),
            })
        );
        assert!(decode(4, &wire, "W1A").is_none());
    }

    #[test]
    fn accepts_stock_short_frame_with_0x42_control() {
        // Windows VARA HF 4.9.1, Ubuntu responder capture.
        let payload: Vec<_> = (172..200).collect();
        let mut wire = short(4, &payload, "KN6MQS", 4).unwrap();
        wire.truncate(44);
        wire[43] = 0x42;
        let decoded = decode(4, &checksum(wire), "KN6MQS").unwrap();
        assert_eq!(decoded.payload, payload);
        assert_eq!(decoded.field, 0x42);
        assert_eq!(decoded.next_receive_level, Some(4));
    }

    #[test]
    fn accepts_stock_bw500_express_end_of_proposals() {
        // The stock caller sent this after Express stored the P2P message.
        let mut payload = vec![0; 43];
        payload[..5].copy_from_slice(&[b'F', b'F', b'\r', 0x14, 0x85]);
        payload[42] = 4;
        let frame = bw500::Frame {
            payload,
            control: 0x02,
        };
        let decoded = decode_received(4, &frame, "KN6MQS").unwrap();
        assert_eq!(decoded.payload, b"FF\r");
        assert_eq!(decoded.next_receive_level, Some(4));
        assert!(decode_received(4, &frame, "W1A").is_none());
    }

    #[test]
    fn accepts_stock_bw500_level3_delimiter_only_close() {
        let input: Vec<u8> = (0..32).collect();
        let mut payload = input.clone();
        payload.extend([0x14, 4]);
        let frame = bw500::Frame {
            payload,
            control: 0x82,
        };
        let decoded = decode_received(3, &frame, "W6WW").unwrap();
        assert_eq!(decoded.payload, input);
        assert_eq!(decoded.next_receive_level, Some(4));
        let mut expected_wire = frame.payload;
        expected_wire.push(frame.control);
        assert_eq!(
            short(3, &input, "W6WW", 4).unwrap(),
            checksum(expected_wire)
        );
        let bytes: Vec<u8> = (0..100).collect();
        let plan = TransmitPlan::level3_retry(bytes.len()).unwrap();
        assert_eq!(plan.full_frames(), 2);
        let (level, closing) = plan.encode(2, &bytes, "W6WW").unwrap();
        assert_eq!(
            decode(level, &closing, "W6WW").unwrap().payload,
            bytes[68..]
        );
    }

    #[test]
    fn uses_stock_level4_close_for_the_164_byte_delivery() {
        let input: Vec<u8> = (0..164).collect();
        let (length, plan) = TransmitPlan::prefix(input.len()).unwrap();
        assert_eq!(length, input.len());
        let mut received = Vec::new();
        for (index, field) in [0x91, 0x8d, 0x89, 0x82].into_iter().enumerate() {
            let (level, wire) = plan.encode(index, &input, "KN6MQS").unwrap();
            assert_eq!(level, 4);
            let frame = decode(level, &wire, "KN6MQS").unwrap();
            assert_eq!(frame.field, field);
            assert_eq!(frame.next_receive_level, (index == 3).then_some(4));
            received.extend(frame.payload);
        }
        assert_eq!(received, input);
    }

    #[test]
    fn returns_to_level4_after_stock_acknowledges_a_34_byte_retry() {
        let retry = TransmitPlan::level3_retry(160).unwrap();
        let (acknowledged, continuation) = retry.level4_retry_continuation(0, 160).unwrap();
        assert_eq!(acknowledged, 34);
        let input: Vec<u8> = (0..126).collect();
        let mut received = Vec::new();
        for (index, field) in [0x8d, 0x89, 0x82].into_iter().enumerate() {
            let (level, wire) = continuation.encode(index, &input, "KN6MQS").unwrap();
            assert_eq!(level, 4);
            let frame = decode(level, &wire, "KN6MQS").unwrap();
            assert_eq!(frame.field, field);
            received.extend(frame.payload);
        }
        assert_eq!(received, input);
    }

    #[test]
    fn reassembles_the_documented_200_byte_delivery_without_padding() {
        let input: Vec<u8> = (0..200).collect();
        let mut received = Vec::new();
        for (index, field) in [0x95, 0x91, 0x8d, 0x81].into_iter().enumerate() {
            let wire = full(4, &input[index * 43..(index + 1) * 43], field).unwrap();
            received.extend(decode(4, &wire, "W9SSJ").unwrap().payload);
        }
        let wire = short(3, &input[172..], "W9SSJ", 4).unwrap();
        assert_eq!(&wire[28..35], &[0x14, 0xf6, 0, 0, 0, 4, 0x82]);
        let close = decode(3, &wire, "W9SSJ").unwrap();
        assert_eq!(close.next_receive_level, Some(4));
        let received_frame = bw500::Frame {
            payload: wire[..34].to_vec(),
            control: wire[34],
        };
        assert_eq!(
            decode_received(3, &received_frame, "W9SSJ"),
            Some(Frame {
                payload: input[172..].to_vec(),
                field: 0x82,
                next_receive_level: Some(4),
            })
        );
        assert!(decode_received(4, &received_frame, "W9SSJ").is_none());
        received.extend(close.payload);
        assert_eq!(received, input);
    }

    #[test]
    fn rejects_corruption_wrong_session_and_unsupported_short_forms() {
        let mut wire = short(4, b"message", "W9SSJ", 4).unwrap();
        assert!(decode(4, &wire, "W1AW").is_none());
        wire[0] ^= 1;
        assert!(decode(4, &wire, "W9SSJ").is_none());
        assert!(short(4, &[0; 43], "W9SSJ", 4).is_none());
        assert!(full(4, &[0; 43], 0x82).is_none());
        assert!(short(4, b"x", "not_a_call", 4).is_none());
    }
}
