//! DATA offsets, fit hints and reply ownership on a negotiated high-speed link.
//! The caller's callsign keys the closing trailer in both directions.
use linkwise::modem::{bw500_connected::Lead, control::Bw500IntermediateReply, data::DataMode};

pub(super) struct Session {
    pub lead: Lead,
    pub next_transmit: u8,
    pub next_receive: u8,
    pub max: u8,
    pub transfer: Option<Transfer>,
    // The second field selects the alternate query for even numbered full overs.
    pub last_reply: Option<(Bw500IntermediateReply, bool)>,
    pub last_full_audio: Option<[u8; 32]>,
    pub query_grace_used: bool,
}

impl Session {
    /// A higher request names the peer's preferred rate. Send at our supported
    /// ceiling and wait for a fresh DATA answer before retiring any new bytes.
    pub(super) fn available(requested: u8, max: u8) -> u8 {
        if requested > max {
            eprintln!("Peer requested DATA level {requested}; attempting configured ceiling {max}");
        }
        requested.clamp(1, max)
    }
}

pub(super) struct Transfer {
    pub level: u8,
    pub offset: usize,
    pub length: usize,
    pub outstanding: Option<Over>,
    pub retries: u8,
    top_singles: u8,
    late_answers: u8,
}

pub(super) struct Over {
    pub wires: Vec<Vec<u8>>,
    pub closing: bool,
    count: usize,
}

impl Transfer {
    pub fn new(level: u8, length: usize) -> Self {
        Self {
            level,
            offset: 0,
            length,
            outstanding: None,
            retries: 0,
            top_singles: 0,
            late_answers: 0,
        }
    }

    /// The field gives the peer a payload-fit hint for what follows this full
    /// frame. Test one-frame fits before two-frame fits, using the strict
    /// delimiter boundary and host-level capacities from hfmodem arq/phy.py.
    fn field(&self, width: u16, remaining: usize, ceiling: u8) -> u8 {
        let fits = |level, count| {
            DataMode::new(width, level)
                .is_some_and(|mode| remaining < count * mode.full_payload_bytes())
        };
        for (count, same_code) in [(1, 2), (2, 1)] {
            if fits(self.level - 1, count) {
                return 0x81;
            }
            if fits(self.level, count) {
                return 0x81 | same_code << 2;
            }
            for step in 1..=4 {
                let level = self.level + step;
                if level <= ceiling && fits(level, count) {
                    return 0x81 | ((step + 2) << 2);
                }
            }
        }
        0x99
    }

    pub fn prepare(&mut self, width: u16, max: u8, caller: &str, pending: &[u8]) -> Option<&Over> {
        let mode = DataMode::new(width, self.level)?;
        let capacity = mode.full_payload_bytes();
        let bytes = pending.get(self.offset..self.length)?;
        let closing = bytes.len() < capacity;
        let mut count = bytes.len().min(capacity);
        let mut wires = Vec::new();
        if closing {
            // Some delimiter/key combinations have two possible lengths. End
            // this delivery one or more bytes earlier and queue its suffix.
            let (len, wire) = (0..=count).rev().find_map(|len| {
                mode.short(&bytes[..len], caller, self.level)
                    .map(|wire| (len, wire))
            })?;
            count = len;
            self.length = self.offset + count;
            wires.push(wire);
        } else {
            let field = self.field(width, bytes.len() - capacity, max);
            wires.push(mode.full(&bytes[..capacity], field)?);
            // Recorded top-rate OFDM links key pairs after six delivered
            // single bursts when at least two full payloads remain.
            let double = width == 500 && self.level == 13;
            if double && self.level == max && self.top_singles >= 6 && bytes.len() >= 2 * capacity {
                count += capacity;
                let field = self.field(width, bytes.len() - count, max);
                wires.push(mode.full(&bytes[capacity..count], field)?);
            }
        }
        self.outstanding = Some(Over {
            wires,
            count,
            closing,
        });
        self.outstanding.as_ref()
    }

    pub fn delivered(&mut self, next_level: u8, max: u8) {
        let over = self
            .outstanding
            .take()
            .expect("DATA answer requires a keyed over");
        self.offset += over.count;
        self.top_singles = if next_level == max && self.level == max {
            self.top_singles.saturating_add(1)
        } else {
            0
        };
        self.retries = 0;
        self.level = next_level;
    }

    // A virtual cable preserves order within each direction. A delayed
    // direct ACK can cross one or both queries, whose expanded replies
    // lack a sequence number. Never credit those to the following over,
    // even when it too has timed out. A fresh direct answer drains the
    // ambiguity. If a reply was lost, prefer exhausting the bounded
    // queries to guessing which bytes the peer accepted.
    fn accept_answer(&mut self, phase: Phase, expanded: bool, greeting: bool) -> bool {
        if expanded {
            if phase == Phase::DataAck && !greeting {
                return false;
            }
            if self.late_answers > 0 {
                self.late_answers -= 1;
                return false;
            }
        }
        self.late_answers = match phase {
            // Suppress one late or duplicated answer after a query.
            // A direct ACK can cross both scheduled queries.
            Phase::IntermediateQueryLong if !expanded => 2,
            Phase::IntermediateQueryShort | Phase::IntermediateQueryLong => 1,
            _ => 0,
        };
        true
    }

    pub fn rejected(&mut self) -> bool {
        self.retries += 1;
        self.top_singles = 0;
        self.outstanding = None;
        let previous = self.level;
        self.level = self.level.saturating_sub(1).max(1);
        previous > 1 || self.retries <= 2
    }
}

use super::{Audio, Engine, HOST_BATCH_WINDOW, Instant, Message, Phase, control, io};

impl Engine<'_> {
    pub(super) async fn rate_answer(
        &mut self,
        samples: &[f32],
        start: usize,
        cable: &mut Audio,
    ) -> io::Result<bool> {
        use Bw500IntermediateReply as Reply;
        let link = self.session.as_ref().unwrap();
        let caller_sends = link.caller == self.local;
        let bw = self.mode.bandwidth();
        let virtual_rates = self.virtual_rates(cable);
        let direct = |reply: Reply| {
            reply
                .find_on(&link.called, caller_sends, samples, start, bw)
                .is_some()
        };
        let session_control =
            |message: Message| message.find_on(&link.called, samples, start, bw).is_some();
        let expanded = |step| {
            session_control(Message::DataReply {
                responder: caller_sends,
                step,
            })
        };
        let querying = self.phase != Phase::DataAck;
        let rates = self.rates.as_mut().unwrap();
        let tx = rates.transfer.as_mut().expect("answer requires a delivery");
        let closing = tx
            .outstanding
            .as_ref()
            .expect("answer requires a keyed over")
            .closing;
        let direct_nak = direct(Reply::NotDelivered);
        let expanded_nak = !direct_nak && expanded(Reply::NotDelivered);
        let nak = direct_nak
            || expanded_nak
            || querying
                && (session_control(Message::QueryMissingData)
                    || session_control(Message::Bw500DataNakQuery))
            || !caller_sends && session_control(Message::Bw500CallerDataNak);
        let reconfirm = self.retry_on_confirm
            && session_control(Message::ConfirmAt(link.responder_first_level.max(4)));
        if nak || reconfirm {
            if virtual_rates {
                if nak && !tx.accept_answer(self.phase, expanded_nak, self.retry_on_confirm) {
                    return Ok(true);
                }
                // send_over will count the retry. Its query must still
                // refer to the same unacknowledged full over.
                if !closing {
                    self.intermediate_transmissions -= 1;
                }
            }
            if nak && !tx.rejected() {
                self.fail_delivery(cable, "peer refused the negotiated DATA retries")
                    .await?;
                return Ok(true);
            }
        } else if closing {
            let ack = if caller_sends {
                control::find_connected_ack(bw, &link.caller, samples, start)
            } else {
                control::find_caller_data_ack(bw, &link.caller, samples, start)
            };
            if ack.is_none() {
                return Ok(false);
            }
            rates.next_transmit = tx.level;
            self.retry_on_confirm = false;
            self.acknowledge_delivery(cable).await?;
            return Ok(true);
        } else {
            let answer = Reply::LEVEL_STEPS.into_iter().find_map(|(reply, step)| {
                if direct(reply) {
                    Some((step, false))
                } else {
                    expanded(reply).then_some((step, true))
                }
            });
            let Some((step, from_query)) = answer.or_else(|| {
                (!virtual_rates && querying && session_control(Message::Bw500IntermediateQueryAck))
                    .then_some((0, true))
            }) else {
                return Ok(false);
            };
            let Some(next) = tx.level.checked_add_signed(step) else {
                return Ok(false);
            };
            if virtual_rates && !tx.accept_answer(self.phase, from_query, self.retry_on_confirm) {
                // The control was consumed. Do not scan it again as a
                // different candidate from the same virtual waveform.
                return Ok(true);
            }
            tx.delivered(Session::available(next, rates.max), rates.max);
            self.report_buffer()?;
        }
        self.retry_on_confirm = false;
        self.send_over(cable).await?;
        Ok(true)
    }

    pub(super) fn receive_rates(&mut self, samples: &[f32]) -> io::Result<Option<Vec<f32>>> {
        use Bw500IntermediateReply as Reply;
        let link = self.session.as_ref().unwrap();
        let responder = link.called == self.local;
        let bw = self.mode.bandwidth();
        let width = self.mode.width();
        let rates = self.rates.as_ref().unwrap();
        let codec = &self.mode.rates().unwrap().codecs;
        let expected = rates.next_receive;
        let decoded = codec
            .decode_burst_at(samples, expected)
            .map_err(io::Error::other)?;
        let nak = Reply::NotDelivered.synthesize_on(&link.called, responder, bw);
        let Some((level, mut frames)) = decoded
            .filter(|(lv, frames)| (1..=rates.max).contains(lv) && (1..=2).contains(&frames.len()))
        else {
            if self.phase == Phase::Receiving {
                self.rejected_over = true;
                self.rates.as_mut().unwrap().next_receive = expected.saturating_sub(1).max(1);
                self.transition(Phase::Receiving);
                return Ok(nak);
            }
            return Ok(None);
        };
        let closing_ack = if responder {
            control::synthesize_connected_ack(bw, &link.caller)
        } else {
            control::caller_data_ack(bw, &link.caller)
        };
        if matches!(
            self.phase,
            Phase::Received | Phase::Collecting | Phase::TurnGrant
        ) {
            if self
                .last_received
                .as_ref()
                .is_some_and(|(prev, body)| *prev == level && Some(body) == frames.last())
            {
                return Ok(closing_ack);
            }
            if !self.returned_turn {
                return Ok(None);
            }
        }
        // The same full DATA body can legitimately follow itself. The measured
        // training sequence changes per keying. An exact cable-record replay
        // retains that training, so it can recover the original rate verdict.
        let fingerprint = (level >= 4).then(|| {
            use sha2::{Digest, Sha256};
            let mut h = Sha256::new();
            let first = samples.iter().position(|&s| s != 0.0).unwrap_or(0);
            let last = samples.iter().rposition(|&s| s != 0.0).unwrap_or(first);
            for sample in &samples[first..=last] {
                h.update(sample.to_le_bytes());
            }
            <[u8; 32]>::from(h.finalize())
        });
        if self.phase == Phase::Receiving
            && self.last_received.is_some()
            && fingerprint.is_some()
            && rates.last_full_audio == fingerprint
            && let Some((step, _)) = rates.last_reply
        {
            self.rejected_over = false;
            return Ok(step.synthesize_on(&link.called, responder, bw));
        }
        let mode = DataMode::new(width, level).expect("checked DATA level");
        let mut bytes = Vec::new();
        let mut requested = None;
        for raw in &frames {
            if requested.is_some() {
                self.rejected_over = true;
                return Ok(nak);
            }
            let Some(frame) = mode.decode_received(raw, &link.caller) else {
                self.rejected_over = true;
                return Ok(nak);
            };
            bytes.extend(frame.payload);
            requested = frame.next_receive_level;
        }
        if bytes.len() > super::MAX_RATE_PAYLOAD - self.receive_bytes.len() {
            return Err(io::Error::new(
                io::ErrorKind::InvalidData,
                "delivery exceeds receive buffer",
            ));
        }
        if self.phase == Phase::ConfirmAck {
            self.connected()?;
        }
        let role = if responder { "responder" } else { "caller" };
        eprintln!("BW{width} virtual {role} accepted DATA level {level}");
        let alternate =
            self.last_received.is_some() && rates.last_reply.is_some_and(|(_, last)| !last);
        self.receive_bytes.extend(bytes);
        self.last_received = Some((level, frames.pop().unwrap()));
        self.rejected_over = false;
        let rates = self.rates.as_mut().unwrap();
        rates.last_full_audio = fingerprint;
        if let Some(level) = requested {
            rates.last_reply = None;
            rates.next_transmit = Session::available(level, rates.max);
            if !self.receive_bytes.is_empty() {
                self.received
                    .try_send(std::mem::take(&mut self.receive_bytes))
                    .map_err(io::Error::other)?;
            }
            self.phase = Phase::Received;
            self.returned_turn = false;
            self.deadline = (!self.pending.is_empty()).then(|| Instant::now() + HOST_BATCH_WINDOW);
            return Ok(closing_ack);
        }
        let step = if level < rates.max {
            Reply::IncreaseOne
        } else {
            Reply::SameLevel
        };
        rates.last_reply = Some((step, alternate));
        rates.query_grace_used = false;
        rates.next_receive = (level + 1).min(rates.max);
        let answer = if self.phase == Phase::ConfirmAck && !responder {
            Message::DataReply {
                responder: false,
                step,
            }
            .synthesize_on(&link.called, bw)
        } else {
            step.synthesize_on(&link.called, responder, bw)
        };
        self.transition(Phase::Receiving);
        Ok(answer)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn query_answers_cannot_retire_the_next_over() {
        use Phase::{DataAck, IntermediateQueryLong as Long, IntermediateQueryShort as Short};

        for (phase, expanded) in [(Short, false), (Long, false), (Short, true), (Long, true)] {
            let payload = [0; 130];
            let mut tx = Transfer::new(4, payload.len());
            tx.prepare(500, 4, "W9SSJ", &payload).unwrap();
            assert!(tx.accept_answer(phase, expanded, false));
            tx.delivered(4, 4);
            tx.prepare(500, 4, "W9SSJ", &payload).unwrap();
            assert!(!tx.accept_answer(DataAck, true, false));
            assert!(!tx.accept_answer(Short, true, false));
            // Only a direct ACK crossing both queries can leave two
            // expanded answers outstanding on the ordered virtual cable.
            assert_eq!(
                tx.accept_answer(Long, true, false),
                phase != Long || expanded
            );
            assert_eq!(tx.offset, 43);
            assert!(tx.outstanding.is_some());
        }
    }

    #[test]
    fn greeting_and_fresh_direct_answers_preserve_query_recovery() {
        use Phase::{DataAck, IntermediateQueryShort as Short};

        let mut tx = Transfer::new(4, 130);
        assert!(!tx.accept_answer(DataAck, true, false));
        assert!(tx.accept_answer(DataAck, true, true));
        assert!(tx.accept_answer(Short, true, false));
        assert!(tx.accept_answer(DataAck, false, false));
        assert!(tx.accept_answer(Short, true, false));
    }

    #[test]
    fn fit_hints_match_the_pinned_reference_at_strict_capacity_boundaries() {
        // hfmodem f6b6cf4, hfmodem.kestrel.arq.phy.fit_code; capacities
        // exclude the final 3 wire bytes, including at the OFDM levels.
        for (width, level, remaining, max, expected) in [
            (500, 4, 0, 7, 0x81),
            (500, 4, 33, 7, 0x81),
            (500, 4, 34, 7, 0x89),
            (500, 4, 42, 7, 0x89),
            (500, 4, 43, 7, 0x8d),
            (500, 4, 90, 7, 0x91),
            (500, 5, 530, 7, 0x99),
            (500, 7, 193, 7, 0x89),
            (500, 7, 194, 7, 0x81),
            (2300, 12, 1700, 14, 0x8d),
            (2750, 14, 3300, 14, 0x81),
        ] {
            let tx = Transfer::new(level, remaining);
            assert_eq!(tx.field(width, remaining, max), expected);
        }
    }
    #[test]
    fn rejected_double_over_preserves_both_full_blocks_for_repacketization() {
        let mode = DataMode::new(500, 13).unwrap();
        let block = mode.full_payload_bytes();
        let payload: Vec<_> = (0..(10 * block + 21))
            .map(|i| (i * 73 + i / 29) as u8)
            .collect();
        let mut tx = Transfer::new(13, payload.len());
        for _ in 0..6 {
            assert_eq!(
                tx.prepare(500, 13, "W9SSJ", &payload).unwrap().wires.len(),
                1
            );
            tx.delivered(13, 13);
        }
        assert_eq!(tx.offset, 6 * block);
        let pair = tx.prepare(500, 13, "W9SSJ", &payload).unwrap();
        assert_eq!(pair.wires.len(), 2);
        for (i, wire) in pair.wires.iter().enumerate() {
            assert_eq!(
                mode.decode(wire, "W9SSJ").unwrap().payload,
                payload[(6 + i) * block..(7 + i) * block]
            );
        }
        assert!(tx.rejected());
        assert_eq!((tx.offset, tx.level), (6 * block, 12));
        let next = tx.prepare(500, 13, "W9SSJ", &payload).unwrap();
        let fallback = DataMode::new(500, 12).unwrap();
        assert_eq!(next.wires.len(), 1);
        assert_eq!(
            fallback.decode(&next.wires[0], "W9SSJ").unwrap().payload,
            payload[6 * block..6 * block + fallback.full_payload_bytes()]
        );
    }
}
