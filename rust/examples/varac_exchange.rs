//! Audit one externally verified BW500 session transcript from stdin.
//! See rust/docs/chat.md for prerequisites, event semantics and limits.
//! Raw frames cannot establish these events. This tool does not decode RF,
//! authenticate the producer, infer conversation text or verify delivery.

use serde::Deserialize;
use serde_json::{Value, json};
use std::io::{self, BufRead, Read};

#[derive(Debug, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
struct Session {
    segment: String,
    attempt: String,
    dial_hz: u64,
    bandwidth_hz: u16,
    mode: String,
    caller: String,
    responder: String,
}

impl Session {
    fn valid(&self) -> bool {
        self.dial_hz != 0
            && self.bandwidth_hz == 500
            && self.mode == "USB"
            && self.caller != self.responder
            && [&self.segment, &self.attempt, &self.caller, &self.responder]
                .iter()
                .all(|s| {
                    (1..=64).contains(&s.len())
                        && s.bytes()
                            .all(|c| c.is_ascii_alphanumeric() || b"-_.".contains(&c))
                })
    }
}

#[derive(Debug, Clone, Copy, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
enum Side {
    Caller,
    Responder,
}

#[derive(Debug, Deserialize, PartialEq, Eq)]
#[serde(tag = "kind", rename_all = "snake_case", deny_unknown_fields)]
enum Event {
    Request,
    Established,
    Data { id: u64, bytes: u32, sha256: String },
    Ack { id: u64 },
    Close,
    Gap,
    Retune,
    Abort,
}

#[derive(Debug, Deserialize)]
#[serde(deny_unknown_fields)]
struct Record {
    session: Session,
    ordinal: u64,
    sample: u64,
    side: Side,
    event: Event,
}

#[derive(Default)]
struct Trace {
    session: Option<Session>,
    previous: Option<u64>,
    count: u64,
    established: bool,
    pending: Option<(Side, Event)>,
    acknowledged: [u64; 2],
    closed: [bool; 2],
}

impl Trace {
    fn observe(&mut self, record: Record, max_gap: u64) -> Result<(), &'static str> {
        let Record {
            session,
            ordinal,
            sample,
            side,
            event,
        } = record;
        if !session.valid() || self.session.as_ref().is_some_and(|key| key != &session) {
            return Err("inconsistent session");
        }
        if self.count.checked_add(1) != Some(ordinal)
            || self
                .previous
                .is_some_and(|last| sample <= last || sample - last > max_gap)
        {
            return Err("missing or out-of-order event");
        }
        self.session = Some(session);
        self.previous = Some(sample);
        self.count = ordinal;
        let here = side as usize;
        let peer = 1 - here;
        match event {
            Event::Gap | Event::Retune | Event::Abort => return Err("interrupted session"),
            Event::Request if !self.established && side == Side::Caller => (),
            Event::Established if ordinal > 1 && !self.established && side == Side::Responder => {
                self.established = true;
            }
            Event::Data {
                id,
                bytes,
                ref sha256,
            } if self.established && !self.closed.contains(&true) => {
                if id != self.acknowledged[here] + 1
                    || bytes == 0
                    || sha256.len() != 64
                    || !sha256.bytes().all(|b| b.is_ascii_hexdigit())
                {
                    return Err("invalid DATA");
                }
                if let Some((origin, original)) = &self.pending {
                    if *origin != side || original != &event {
                        return Err("conflicting retry or unacknowledged turn");
                    }
                } else {
                    self.pending = Some((side, event));
                }
            }
            Event::Ack { id } => match self.pending.take() {
                Some((origin, Event::Data { id: expected, .. }))
                    if origin != side && id == expected =>
                {
                    self.acknowledged[peer] += 1;
                }
                _ => return Err("unmatched ACK"),
            },
            Event::Close if self.established && self.pending.is_none() && !self.closed[here] => {
                self.closed[here] = true;
            }
            _ => return Err("unexpected event"),
        }
        Ok(())
    }

    fn summary(&self) -> Value {
        let status = if self.closed == [true, true] && !self.acknowledged.contains(&0) {
            "complete_bidirectional_modem_exchange"
        } else if self.count > 0 {
            "partial"
        } else {
            "unknown"
        };
        json!({
            "status": status, "records": self.count,
            "caller_blocks_acked": self.acknowledged[0],
            "responder_blocks_acked": self.acknowledged[1],
            "cms_acceptance": "unknown", "recipient_delivery": "unknown"
        })
    }
}

// Defer the only report until EOF, so a malformed suffix invalidates the trace.
fn audit(mut input: impl BufRead, max_gap: u64) -> Result<Value, &'static str> {
    let mut trace = Trace::default();
    let mut line = Vec::new();
    loop {
        line.clear();
        let n = input
            .by_ref()
            .take(4097)
            .read_until(b'\n', &mut line)
            .map_err(|_| "read error")?;
        if n == 0 {
            return Ok(trace.summary());
        }
        if n > 4096 {
            return Err("oversized record");
        }
        let row = serde_json::from_slice(&line).map_err(|_| "invalid record")?;
        trace.observe(row, max_gap)?;
    }
}

fn main() -> Result<(), &'static str> {
    let mut args = std::env::args().skip(1);
    let max_gap = args
        .next()
        .and_then(|s| s.parse().ok())
        .filter(|n| *n != 0 && args.next().is_none())
        .ok_or("usage: varac_exchange MAX_GAP_SAMPLES < verified-session.jsonl")?;
    println!("{}", audit(io::stdin().lock(), max_gap)?);
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn trace() -> Vec<Value> {
        let mut rows = Vec::new();
        for (side, event) in [
            ("caller", json!({"kind":"request"})),
            ("caller", json!({"kind":"request"})),
            ("responder", json!({"kind":"established"})),
            (
                "caller",
                json!({"kind":"data","id":1,"bytes":2,"sha256":"a".repeat(64)}),
            ),
            (
                "caller",
                json!({"kind":"data","id":1,"bytes":2,"sha256":"a".repeat(64)}),
            ),
            ("responder", json!({"kind":"ack","id":1})),
            (
                "responder",
                json!({"kind":"data","id":1,"bytes":3,"sha256":"b".repeat(64)}),
            ),
            ("caller", json!({"kind":"ack","id":1})),
            ("caller", json!({"kind":"close"})),
            ("responder", json!({"kind":"close"})),
        ] {
            let ordinal = rows.len() + 1;
            rows.push(json!({
                "session": {"segment":"s","attempt":"a","dial_hz":7105000,"bandwidth_hz":500,
                            "mode":"USB","caller":"A","responder":"B"},
                "ordinal":ordinal, "sample":100*ordinal, "side":side, "event":event
            }));
        }
        rows
    }

    fn check(rows: &[Value]) -> Result<Value, &'static str> {
        let data = rows
            .iter()
            .map(Value::to_string)
            .collect::<Vec<_>>()
            .join("\n");
        audit(data.as_bytes(), 100)
    }

    #[test]
    fn explicit_bidirectional_evidence_is_required_and_retries_count_once() {
        let rows = trace();
        assert_eq!(check(&[]).unwrap()["status"], "unknown");
        for stop in 1..rows.len() {
            assert_eq!(check(&rows[..stop]).unwrap()["status"], "partial");
        }
        let summary = check(&rows).unwrap();
        assert_eq!(summary["status"], "complete_bidirectional_modem_exchange");
        assert_eq!(summary["caller_blocks_acked"], 1);
        assert_eq!(summary["responder_blocks_acked"], 1);
        assert_eq!(summary["cms_acceptance"], "unknown");
        assert_eq!(summary["recipient_delivery"], "unknown");
        let mut one_way = rows;
        one_way[6]["event"] = json!({"kind":"close"});
        one_way[7]["event"] = json!({"kind":"close"});
        assert_eq!(check(&one_way[..8]).unwrap()["status"], "partial");
    }

    #[test]
    fn discontinuous_or_conflicting_evidence_cannot_complete() {
        for (path, replacement) in [
            ("/4/event/sha256", json!("c".repeat(64))),
            ("/4/session/segment", json!("other")),
            ("/4/session/caller", json!("C")),
            ("/4/session/responder", json!("C")),
            ("/4/session/dial_hz", json!(7106000)),
            ("/4/session/mode", json!("LSB")),
            ("/4/session/attempt", json!("b")),
            ("/4/ordinal", json!(6)),
            ("/4/sample", json!(400)),
            ("/9/sample", json!(1001)),
            ("/5/event/id", json!(2)),
            ("/5/side", json!("caller")),
            ("/4/event", json!({"kind":"gap"})),
            ("/4/event", json!({"kind":"retune"})),
            ("/4/event", json!({"kind":"abort"})),
            ("/4/event", json!({"kind":"vmail_waiting"})),
            ("/9/side", json!("caller")),
        ] {
            let mut rows = trace();
            let (index, field) = path[1..].split_once('/').unwrap();
            *rows[index.parse::<usize>().unwrap()]
                .pointer_mut(&format!("/{field}"))
                .unwrap() = replacement;
            assert!(check(&rows).is_err(), "{path}");
        }
        let mut rows = trace();
        rows.push(json!({"control":0, "payload_hex":"50"}));
        assert!(check(&rows).is_err());
        assert!(audit(&[b' '; 4097][..], 100).is_err());
    }
}
