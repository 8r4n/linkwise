//! Synthetic operator inputs only. No generator, outcome or manifest argument.
use super::super::{CHANNELS, Decision, StationObservation};
use chrono::{DateTime, TimeDelta, Utc};
use serde::{Deserialize, Serialize};
use std::collections::BTreeMap;

#[derive(Deserialize)]
pub(super) struct Estimates {
    source: String,
    setup_ms: u64,
    bytes_per_second: [u64; 3],
}

#[derive(Serialize)]
pub(in super::super) struct Queue {
    source: String,
    offered_at: DateTime<Utc>,
    deadline_at: DateTime<Utc>,
    object_bytes: u64,
    estimated_service_ms: BTreeMap<&'static str, u64>,
    session_limit_ms: u64,
    observation_tick_ms: u64,
}

impl Queue {
    pub(super) fn new(
        estimates: &Estimates,
        offered_at: DateTime<Utc>,
        object_bytes: u64,
        deadline_ms: u64,
        session_limit_ms: u64,
        observation_tick_ms: u64,
    ) -> Self {
        let estimated_service_ms = CHANNELS
            .into_iter()
            .zip(estimates.bytes_per_second)
            .map(|(id, rate)| {
                (
                    id,
                    estimates.setup_ms + (1000 * object_bytes).div_ceil(rate),
                )
            })
            .collect();
        Self {
            source: estimates.source.clone(),
            offered_at,
            deadline_at: offered_at + TimeDelta::milliseconds(deadline_ms as i64),
            object_bytes,
            estimated_service_ms,
            session_limit_ms,
            observation_tick_ms,
        }
    }

    pub(in super::super) fn select(
        &self,
        observation: &StationObservation,
        remaining_attempts: usize,
    ) -> Option<String> {
        if !matches!(observation.decision, Decision::Select { .. })
            || remaining_attempts == 0
            || observation.evaluated_at < self.offered_at
            || observation.evaluated_at >= self.deadline_at
        {
            return None;
        }
        let budget = (self.deadline_at - observation.evaluated_at).num_milliseconds() as u64;
        let eligible: Vec<_> = observation
            .entries
            .iter()
            .filter(|entry| entry.exclusions.is_empty())
            .filter_map(|entry| {
                let id = entry.channel_id.as_str();
                Some((id, entry.rank?, self.estimated_service_ms.get(id).copied()?))
            })
            .collect();
        // At most three channels. A reserve is a planning preference, never
        // a grant to use the backup. A retry requires a new station decision.
        eligible
            .iter()
            .min_by_key(|&&(id, rank, service)| {
                let charge = service + self.observation_tick_ms;
                if service >= self.session_limit_ms || charge > budget {
                    return (2, service, rank);
                }
                let retry_fits = remaining_attempts > 1
                    && eligible.iter().any(|&(alt, _, next)| {
                        alt != id
                            && next < self.session_limit_ms
                            && charge + next + self.observation_tick_ms <= budget
                    });
                (u8::from(!retry_fits), 0, rank)
            })
            .map(|entry| entry.0.to_owned())
    }
}
