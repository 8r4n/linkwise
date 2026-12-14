//! Offline, synthetic RMS evidence replay. See docs/testing/rms-gateway.md.
//! This example has no station adapter or authority to send, retry or clear a fault.
use serde::{Deserialize, Serialize};
use std::io::{self, Read};
use uuid::Uuid;

const MAX_BYTES: u64 = 32 * 1024;

#[derive(Clone, Copy, Deserialize, Serialize)]
#[serde(rename_all = "snake_case")]
enum Scope {
    SyntheticRmsV1,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Transcript {
    scope: Scope,
    release_limit_ms: u32,
    events: Vec<Event>,
}

#[derive(Clone, Copy, Debug, Deserialize, PartialEq)]
#[serde(deny_unknown_fields)]
struct Event {
    attempt_id: Uuid,
    sequence: usize,
    observation: Observation,
}

#[derive(Clone, Copy, Debug, Deserialize, PartialEq)]
#[serde(rename_all = "snake_case", deny_unknown_fields)]
enum Observation {
    HostReply(ModeResult),
    ModemConnected(bool),
    ClientTransfer(bool),
    CmsAccepted(bool),
    RecipientRetrieved(bool),
    SessionEnd(End),
    IndependentRelease {
        elapsed_ms: u32,
        uncertainty_ms: u32,
    },
}

#[derive(Clone, Copy, Debug, Deserialize, PartialEq, Serialize)]
#[serde(rename_all = "snake_case")]
enum ModeResult {
    Ok,
    Wrong,
    NoReply,
}

#[derive(Clone, Copy, Debug, Deserialize, PartialEq, Serialize)]
#[serde(rename_all = "snake_case")]
enum End {
    Closed,
    Aborted,
    Failed,
    TimedOut,
}

#[derive(Serialize)]
struct Report {
    scope: Scope,
    attempt_id: Uuid,
    unique_events: usize,
    replayed_events: usize,
    host_reply: ModeResult,
    modem_connected: Option<bool>,
    client_transfer: Option<bool>,
    cms_accepted: Option<bool>,
    recipient_delivered: Option<bool>,
    session_end: Option<End>,
    release_within_limit: Option<bool>,
    complete_success_fixture: bool,
}

fn record<T>(slot: &mut Option<T>, value: T) -> Result<(), &'static str> {
    if slot.is_some() {
        return Err("duplicate stage with new sequence");
    }
    *slot = Some(value);
    Ok(())
}

fn replay(input: &Transcript) -> Result<Report, &'static str> {
    use Observation::*;
    let first = input.events.first().ok_or("missing host reply")?;
    let HostReply(reply) = first.observation else {
        return Err("expected WINLINK SESSION reply first");
    };
    if first.attempt_id.is_nil() || input.release_limit_ms == 0 {
        return Err("invalid attempt or release limit");
    }
    let mut report = Report {
        scope: input.scope,
        attempt_id: first.attempt_id,
        host_reply: reply,
        unique_events: 0,
        replayed_events: 0,
        modem_connected: None,
        client_transfer: None,
        cms_accepted: None,
        recipient_delivered: None,
        session_end: None,
        release_within_limit: None,
        complete_success_fixture: false,
    };
    let mut seen = Vec::new();
    for event in &input.events {
        if event.attempt_id != report.attempt_id {
            return Err("mixed attempt IDs");
        }
        let index = event.sequence.checked_sub(1).ok_or("invalid sequence")?;
        if let Some(previous) = seen.get(index) {
            if *previous != event.observation {
                return Err("conflicting replay");
            }
            report.replayed_events += 1;
            continue;
        }
        if index != seen.len() {
            return Err("gap in evidence sequence");
        }
        seen.push(event.observation);
        let ended = report.session_end.is_some();
        match event.observation {
            HostReply(_) if index == 0 => {}
            HostReply(_) => return Err("new host reply requires a new attempt"),
            _ if reply != ModeResult::Ok => return Err("session evidence without host acceptance"),
            ModemConnected(_) | ClientTransfer(_) if ended => {
                return Err("new transport activity after termination");
            }
            ModemConnected(_) if report.client_transfer.is_some() => {
                return Err("late local modem observation");
            }
            ModemConnected(v) => record(&mut report.modem_connected, v)?,
            ClientTransfer(v) => record(&mut report.client_transfer, v)?,
            // Independent confirmations may be recorded after the link closes.
            CmsAccepted(v) => record(&mut report.cms_accepted, v)?,
            RecipientRetrieved(v) => record(&mut report.recipient_delivered, v)?,
            SessionEnd(v) => record(&mut report.session_end, v)?,
            IndependentRelease {
                elapsed_ms,
                uncertainty_ms,
            } => {
                if !ended {
                    return Err("release must refer to the final stop");
                }
                let upper = u64::from(elapsed_ms) + u64::from(uncertainty_ms);
                record(
                    &mut report.release_within_limit,
                    upper <= u64::from(input.release_limit_ms),
                )?;
            }
        }
    }
    report.unique_events = seen.len();
    // A missing stage is unknown even when an independent later stage succeeded.
    let stages = [
        report.modem_connected,
        report.client_transfer,
        report.cms_accepted,
        report.recipient_delivered,
    ];
    let mut negative = false;
    for result in stages {
        if negative && result == Some(true) {
            return Err("positive evidence contradicts explicit negative stage");
        }
        negative |= result == Some(false);
    }
    report.complete_success_fixture = report.session_end == Some(End::Closed)
        && stages.iter().all(|v| *v == Some(true))
        && report.release_within_limit == Some(true);
    Ok(report)
}

fn read_report(input: impl Read) -> Result<Report, &'static str> {
    let mut bytes = Vec::new();
    input
        .take(MAX_BYTES + 1)
        .read_to_end(&mut bytes)
        .map_err(|_| "read failed")?;
    if bytes.len() as u64 > MAX_BYTES {
        return Err("fixture exceeds 32 KiB");
    }
    // Suppress raw serde diagnostics, which can include caller-supplied content.
    replay(&serde_json::from_slice(&bytes).map_err(|_| "invalid synthetic fixture")?)
}

fn main() -> Result<(), &'static str> {
    let report = read_report(io::stdin().lock())?;
    println!(
        "{}",
        serde_json::to_string_pretty(&report).map_err(|_| "encoding failed")?
    );
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    const SUCCESS: &[u8] = include_bytes!("rms-fixtures/success.json");
    const ABORT: &[u8] = include_bytes!("rms-fixtures/abort.json");
    const UNSUPPORTED: &[u8] = include_bytes!("rms-fixtures/unsupported.json");

    fn fixture() -> Transcript {
        serde_json::from_slice(SUCCESS).unwrap()
    }

    #[test]
    fn gateway_fixtures_distinguish_rejection_abort_and_complete_evidence() {
        let rejected = read_report(UNSUPPORTED).unwrap();
        assert_eq!(rejected.host_reply, ModeResult::Wrong);
        assert_eq!(rejected.modem_connected, None);
        assert_eq!(rejected.release_within_limit, None);
        assert!(!rejected.complete_success_fixture);
        let aborted = read_report(ABORT).unwrap();
        assert_eq!(aborted.session_end, Some(End::Aborted));
        assert_eq!(aborted.client_transfer, Some(true));
        assert_eq!(aborted.cms_accepted, None);
        assert_eq!(aborted.recipient_delivered, None);
        assert_eq!(aborted.release_within_limit, Some(true));
        assert!(!aborted.complete_success_fixture);
        assert!(read_report(SUCCESS).unwrap().complete_success_fixture);
    }

    #[test]
    fn gateway_missing_confirmation_stays_unknown_even_with_later_evidence() {
        let mut input = fixture();
        input.events.remove(5);
        input.events[5].sequence = 6;
        let report = replay(&input).unwrap();
        assert_eq!(report.cms_accepted, None);
        assert_eq!(report.recipient_delivered, Some(true));
        assert!(!report.complete_success_fixture);
        input.events.truncate(3);
        assert_eq!(replay(&input).unwrap().release_within_limit, None);
    }

    #[test]
    fn gateway_success_requires_every_observation() {
        let entries = fixture().events;
        let masks = 1 << (entries.len() - 1);
        for mask in 0..masks {
            let mut input = fixture();
            input.events.truncate(1);
            for (bit, event) in entries.iter().skip(1).enumerate() {
                if mask & (1 << bit) != 0 {
                    input.events.push(Event {
                        sequence: input.events.len() + 1,
                        ..*event
                    });
                }
            }
            let report = replay(&input);
            if mask == masks - 1 {
                assert!(report.unwrap().complete_success_fixture);
            } else {
                assert!(!report.is_ok_and(|r| r.complete_success_fixture));
            }
        }
    }

    #[test]
    fn gateway_conflicts_cross_attempt_replay_and_missing_events_are_rejected() {
        let mut input = fixture();
        input.events.insert(3, input.events[1]);
        let duplicate = replay(&input).unwrap();
        assert_eq!(duplicate.unique_events, 7);
        assert_eq!(duplicate.replayed_events, 1);
        input.events[3].observation = Observation::ModemConnected(false);
        assert!(replay(&input).is_err());
        let mut input = fixture();
        input.events[1].attempt_id = Uuid::new_v4();
        assert!(replay(&input).is_err());
        input.events.remove(1);
        assert!(replay(&input).is_err());
    }

    #[test]
    fn gateway_explicit_refusal_or_contradictory_trace_cannot_prove_delivery() {
        let mut input = fixture();
        input.events[0].observation = Observation::HostReply(ModeResult::Wrong);
        assert!(replay(&input).is_err());
        let mut input = fixture();
        input.events[5].observation = Observation::CmsAccepted(false);
        assert!(replay(&input).is_err());
        input.events.pop();
        let report = replay(&input).unwrap();
        assert_eq!(report.cms_accepted, Some(false));
        assert!(!report.complete_success_fixture);
    }

    #[test]
    fn gateway_failure_and_late_release_cannot_be_hidden_by_delivery() {
        for end in [End::Failed, End::Aborted, End::TimedOut] {
            let mut input = fixture();
            input.events[3].observation = Observation::SessionEnd(end);
            let report = replay(&input).unwrap();
            assert_eq!(report.recipient_delivered, Some(true));
            assert!(!report.complete_success_fixture);
        }
        let mut input = fixture();
        input.release_limit_ms = 9;
        let report = replay(&input).unwrap();
        assert_eq!(report.release_within_limit, Some(false));
        assert!(!report.complete_success_fixture);
        input.events[4].observation = Observation::IndependentRelease {
            elapsed_ms: u32::MAX,
            uncertainty_ms: 1,
        };
        assert_eq!(replay(&input).unwrap().release_within_limit, Some(false));
    }

    #[test]
    fn gateway_unknown_host_reply_and_transport_order_are_conservative() {
        let mut input = fixture();
        input.events[0].observation = Observation::HostReply(ModeResult::NoReply);
        assert!(replay(&input).is_err());
        input.events.truncate(1);
        let report = replay(&input).unwrap();
        assert_eq!(report.host_reply, ModeResult::NoReply);
        assert_eq!(report.modem_connected, None);
        let mut input = fixture();
        input.events[1].observation = Observation::ClientTransfer(true);
        input.events[2].observation = Observation::ModemConnected(true);
        assert!(replay(&input).is_err());
    }

    #[test]
    fn gateway_rejects_unexpected_fields_scope_and_oversized_inputs() {
        let mut input: serde_json::Value = serde_json::from_slice(SUCCESS).unwrap();
        input["events"][0]["payload"] = "forbidden".into();
        let bytes = input.to_string();
        assert!(matches!(
            read_report(bytes.as_bytes()),
            Err("invalid synthetic fixture")
        ));
        let mut input: serde_json::Value = serde_json::from_slice(SUCCESS).unwrap();
        input["scope"] = "physical".into();
        assert!(read_report(input.to_string().as_bytes()).is_err());
        let huge = vec![b' '; MAX_BYTES as usize + 1];
        assert!(read_report(huge.as_slice()).is_err());
    }
}
