//! Sender for one caller-originated DATA delivery on an established BW500 bench link.
//! The peer requests the following frame's rate in its intermediate answer.
//! The closing DATA frame carries a separate rate for the peer's next delivery.
//! See the [measured answer indices](https://github.com/sstjohn/hfmodem/blob/f6b6cf4e07eac6f5d33b631b94b048847bac3658/docs/protocols/vara/evidence/ACK-LEVEL-REQUEST.md)
//! and [session training sequence](https://github.com/sstjohn/hfmodem/blob/f6b6cf4e07eac6f5d33b631b94b048847bac3658/docs/protocols/vara/evidence/LEAD-GENERATORS.md).

use super::{
    coding::Random24,
    control::{self, Bandwidth, Bw500IntermediateReply as Reply},
    data,
    setup::{LinkSetup, Profile},
};

const FIRST_LEVEL: u8 = 4;
const LAST_LEVEL: u8 = 7;

/// Caller training sequence for BW500 single-frame bursts, starting at the
/// end of control frames 0 and 1 (E1). Short controls consume no draws.
pub struct Lead {
    random: Random24,
}

impl Lead {
    pub fn caller(caller: &str) -> Option<Self> {
        Self::station(Bandwidth::Hz500, caller, false)
    }

    /// Both station streams are keyed to the original calling station.
    pub fn station(bandwidth: Bandwidth, caller: &str, responder: bool) -> Option<Self> {
        Some(Self {
            random: control::lead_stream(bandwidth, caller, responder)?,
        })
    }

    /// Advance once before the first DATA burst of each host delivery.
    pub fn begin_delivery(&mut self) {
        self.random.advance();
    }

    /// Return the pre-burst generator state and consume its draws. Count each
    /// keyed setup and each DATA attempt, including a transmission later NAKed.
    pub fn take_burst(&mut self, level: u8) -> Option<u32> {
        let draws = match level {
            4 | 5 => 18,
            6 => 27,
            7 => 44,
            _ => return None,
        };
        Some(self.take_draws(draws))
    }

    /// Current position after all previously keyed setup or DATA attempts.
    pub fn state(&self) -> u32 {
        self.random.0
    }

    /// Consume the training cells of one keyed burst, including a retry.
    pub fn take_draws(&mut self, draws: usize) -> u32 {
        let state = self.random.0;
        for _ in 0..draws {
            self.random.advance();
        }
        state
    }
}

/// One transmission and its local reply-window token.
pub struct PreparedFrame {
    pub token: u64,
    pub level: u8,
    pub offset: usize,
    pub payload_len: usize,
    pub closing: bool,
    pub wire: Vec<u8>,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Answer {
    Continue {
        next_level: u8,
    },
    Retry {
        next_level: u8,
    },
    Closed,
    /// The peer delivered the outstanding bytes and requested an unavailable rate.
    UnsupportedLevel {
        requested: u8,
    },
}

#[derive(Clone, Copy)]
enum State {
    Ready(u8),
    Waiting {
        token: u64,
        level: u8,
        payload_len: usize,
        closing: bool,
    },
    Finished,
}

pub struct Delivery<'a> {
    caller: &'a str,
    called: &'a str,
    bytes: &'a [u8],
    next_receive_level: u8,
    offset: usize,
    next_token: u64,
    state: State,
}

impl<'a> Delivery<'a> {
    /// Begin the caller's first delivery after setup and the transmit-turn grant.
    /// The peer starts listening at level 4. The supplied return level is written
    /// into the closing DATA frame once the payload has been sent.
    pub fn caller(
        caller: &'a str,
        called: &'a str,
        bytes: &'a [u8],
        next_receive_level: u8,
    ) -> Option<Self> {
        if bytes.is_empty() || !(FIRST_LEVEL..=LAST_LEVEL).contains(&next_receive_level) {
            return None;
        }
        LinkSetup {
            caller: caller.into(),
            high_speed: true,
            requested_level: FIRST_LEVEL,
        }
        .encode(Profile::Bw500)?;
        Reply::SameLevel.tones(called, true)?;
        Some(Self {
            caller,
            called,
            bytes,
            next_receive_level,
            offset: 0,
            next_token: 0,
            state: State::Ready(FIRST_LEVEL),
        })
    }

    pub fn acknowledged_bytes(&self) -> usize {
        self.offset
    }

    /// Build one frame at the peer's requested rate. The bench supplies the
    /// full-frame control field from its scenario. Its general sequencing law
    /// is still unknown. A closing frame uses the measured short format.
    /// Returns `None` without consuming bytes if the remainder or return level
    /// cannot be represented in that format at the requested transmit level.
    /// If the remaining bytes or advertised return level do not fit a known
    /// closing layout at this rate, this returns `None` with the bytes pending.
    pub fn prepare(&mut self, full_field: u8) -> Option<PreparedFrame> {
        let State::Ready(level) = self.state else {
            return None;
        };
        let remaining = &self.bytes[self.offset..];
        let full_len = data::bw500_full_payload_bytes(level)?;
        let closing = remaining.len() < full_len;
        let payload_len = remaining.len().min(full_len);
        let wire = if closing {
            data::short(level, remaining, self.caller, self.next_receive_level)?
        } else {
            data::full(level, &remaining[..full_len], full_field)?
        };
        let token = self.next_token;
        self.next_token = token.checked_add(1)?;
        self.state = State::Waiting {
            token,
            level,
            payload_len,
            closing,
        };
        Some(PreparedFrame {
            token,
            level,
            offset: self.offset,
            payload_len,
            closing,
            wire,
        })
    }

    /// Match the called station's complete reply in this transmission's receive
    /// window. Silence, unrelated controls and stale tokens leave it pending.
    pub fn answer(&mut self, token: u64, audio: &[f32], estimated_start: usize) -> Option<Answer> {
        let State::Waiting {
            token: expected,
            level,
            payload_len,
            closing,
        } = self.state
        else {
            return None;
        };
        if expected != token {
            return None;
        }
        let matches = |reply: Reply| {
            reply
                .find(self.called, true, audio, estimated_start)
                .is_some()
        };
        if matches(Reply::NotDelivered) {
            // The NAK carries no target level. For this bench, retry one level
            // lower, bounded by its lowest implemented rate, at the same offset.
            let next_level = (level - 1).max(FIRST_LEVEL);
            self.state = State::Ready(next_level);
            return Some(Answer::Retry { next_level });
        }
        if closing {
            control::find_connected_ack(Bandwidth::Hz500, self.caller, audio, estimated_start)?;
            self.offset += payload_len;
            self.state = State::Finished;
            return Some(Answer::Closed);
        }
        let (_, step) = Reply::LEVEL_STEPS
            .into_iter()
            .find(|(reply, _)| matches(*reply))?;
        let next_level = level.checked_add_signed(step)?;
        self.offset += payload_len;
        if !(FIRST_LEVEL..=LAST_LEVEL).contains(&next_level) {
            self.state = State::Finished;
            return Some(Answer::UnsupportedLevel {
                requested: next_level,
            });
        }
        self.state = State::Ready(next_level);
        Some(Answer::Continue { next_level })
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    const CALLER: &str = "W9SSJ";
    const CALLED: &str = "KC9GHZ";

    fn answer_audio(reply: Reply) -> Vec<f32> {
        reply.synthesize(CALLED, true).unwrap()
    }

    #[test]
    fn training_state_matches_the_pinned_reference_across_retries_and_deliveries() {
        // hfmodem f6b6cf4: vara_frames.lead_state("W9SSJ", False, "500"),
        // then advance the same stream by the LEAD-GENERATORS cost for each over.
        let mut lead = Lead::caller(CALLER).unwrap();
        assert_eq!(lead.take_burst(4), Some(5_131_204));
        assert_eq!(lead.take_burst(4), Some(8_889_454)); // setup retry
        lead.begin_delivery();
        for (level, start) in [
            (4, 8_120_843),
            (5, 11_703_725),
            (6, 1_743_071),
            (7, 102_696),
            (6, 1_402_836),
        ] {
            assert_eq!(lead.take_burst(level), Some(start));
        }
        assert_eq!(lead.take_burst(8), None);
        lead.begin_delivery();
        assert_eq!(lead.take_burst(5), Some(8_364_848));
    }

    #[test]
    fn gears_up_then_repacketizes_a_rejected_close_without_replaying_the_prefix() {
        let bytes: Vec<_> = (0..445).map(|i| (37 * i + 13) as u8).collect();
        let mut tx = Delivery::caller(CALLER, CALLED, &bytes, 5).unwrap();
        let mut received = Vec::new();
        for (level, reply, expected) in [
            (4, Reply::IncreaseOne, Answer::Continue { next_level: 5 }),
            (5, Reply::IncreaseOne, Answer::Continue { next_level: 6 }),
            (6, Reply::IncreaseOne, Answer::Continue { next_level: 7 }),
            (7, Reply::NotDelivered, Answer::Retry { next_level: 6 }),
            (6, Reply::DecreaseOne, Answer::Continue { next_level: 5 }),
        ] {
            let frame = tx.prepare(0x99).unwrap();
            assert_eq!((frame.level, frame.offset), (level, received.len()));
            assert_eq!(frame.closing, level == 7);
            if reply != Reply::NotDelivered {
                let parsed = data::decode(level, &frame.wire, CALLER).unwrap();
                assert_eq!(parsed.next_receive_level, None);
                received.extend(parsed.payload);
            }
            assert_eq!(
                tx.answer(frame.token, &answer_audio(reply), 0),
                Some(expected)
            );
            assert_eq!(tx.acknowledged_bytes(), received.len());
        }
        let frame = tx.prepare(0x99).unwrap();
        assert!(frame.closing);
        assert_eq!((frame.level, frame.offset, frame.payload_len), (5, 397, 48));
        let parsed = data::decode(frame.level, &frame.wire, CALLER).unwrap();
        assert_eq!(parsed.next_receive_level, Some(5));
        received.extend(parsed.payload);
        assert_eq!(received, bytes);
        assert_eq!(
            tx.answer(frame.token, &answer_audio(Reply::SameLevel), 0),
            None
        );
        let wrong_role = control::caller_data_ack(Bandwidth::Hz500, CALLER).unwrap();
        assert_eq!(tx.answer(frame.token, &wrong_role, 0), None);
        let final_ack = control::synthesize_connected_ack(Bandwidth::Hz500, CALLER).unwrap();
        assert_eq!(tx.answer(frame.token, &final_ack, 0), Some(Answer::Closed));
        assert_eq!(tx.acknowledged_bytes(), bytes.len());
        assert!(tx.prepare(0x99).is_none());
        assert_eq!(tx.answer(frame.token, &final_ack, 0), None);
    }

    #[test]
    fn waits_for_the_correct_role_key_and_window_and_stops_at_an_unsupported_step() {
        let mut tx = Delivery::caller(CALLER, CALLED, &[0x42; 220], 4).unwrap();
        let first = tx.prepare(0x99).unwrap();
        assert!(tx.prepare(0x99).is_none());
        for unrelated in [
            vec![0.0; 16_416],
            Reply::IncreaseTwo.synthesize(CALLER, true).unwrap(),
            Reply::IncreaseTwo.synthesize(CALLED, false).unwrap(),
            control::synthesize_connected_ack(Bandwidth::Hz500, CALLER).unwrap(),
        ] {
            assert_eq!(tx.answer(first.token, &unrelated, 0), None);
        }
        assert_eq!(tx.acknowledged_bytes(), 0);
        let up = answer_audio(Reply::IncreaseTwo);
        assert_eq!(
            tx.answer(first.token, &up, 0),
            Some(Answer::Continue { next_level: 6 })
        );
        let second = tx.prepare(0x95).unwrap();
        assert_eq!(second.offset, 43);
        assert_eq!(tx.answer(first.token, &up, 0), None);
        assert_eq!(
            tx.answer(second.token, &up, 0),
            Some(Answer::UnsupportedLevel { requested: 8 })
        );
        assert_eq!(tx.acknowledged_bytes(), 175);
        assert!(tx.prepare(0x91).is_none());
    }

    #[test]
    fn exact_full_payload_requires_an_empty_close() {
        let mut tx = Delivery::caller(CALLER, CALLED, &[0x57; 43], 4).unwrap();
        assert!(tx.prepare(0x82).is_none());
        let full = tx.prepare(0x81).unwrap();
        assert!(!full.closing);
        assert_eq!(
            tx.answer(full.token, &answer_audio(Reply::SameLevel), 0),
            Some(Answer::Continue { next_level: 4 })
        );
        let close = tx.prepare(0x99).unwrap();
        assert!(close.closing);
        assert_eq!(close.payload_len, 0);
        let parsed = data::decode(4, &close.wire, CALLER).unwrap();
        assert_eq!(parsed.next_receive_level, Some(4));
        assert!(parsed.payload.is_empty());
    }
}
