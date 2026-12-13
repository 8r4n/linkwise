//! Frozen, payload-free station ranking inputs and independent historical replay.
//!
//! Paths are replaced by logical labels before capture. Replay performs no source
//! acquisition and grants no execution authority. Forecasts are model inputs, not
//! observed transfer outcomes. Hashes detect corruption; they are not signatures.
use super::inventory::{ForecastFile, forecast_file, forecasts};
use super::*;

const INPUT_VERSION: u8 = 1;
const POLICY: &str = "station-eligibility-v1";

#[derive(Clone, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct PriorAttempt {
    attempt_id: Uuid,
    channel_id: String,
    ended_at: DateTime<Utc>,
    outcome: Outcome,
}

/// Complete values actually consumed by one ranking evaluation. Filesystem
/// locations and scenario outcomes are deliberately absent from the bundle.
#[derive(Clone, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct RankingInputs {
    version: u8,
    profile_id: String,
    configuration_id: String,
    configuration: Config,
    evaluated_at: DateTime<Utc>,
    ranker_version: String,
    policy_version: String,
    implementation_id: String,
    inventory: Option<Snapshot>,
    inventory_refresh_failed: bool,
    forecast_source_document_id: Option<String>,
    forecast_document_id: Option<String>,
    forecast_document: Option<ForecastFile>,
    forecast_warning: Option<String>,
    supported_channel_ids: BTreeSet<String>,
    prior_attempts: Vec<PriorAttempt>,
}

#[derive(Clone, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub(super) struct ReplayEnvelope {
    inputs_id: String,
    inputs: RankingInputs,
}

impl ReplayEnvelope {
    pub fn new(inputs: RankingInputs) -> Result<Self> {
        Ok(Self {
            inputs_id: fingerprint(&inputs)?,
            inputs,
        })
    }

    fn verify(&self, profile_id: &str) -> Result<()> {
        if self.inputs.profile_id != profile_id || fingerprint(&self.inputs)? != self.inputs_id {
            return Err(Error::Invalid("ranking input fingerprint mismatch"));
        }
        if fingerprint(&self.inputs.configuration)? != self.inputs.configuration_id {
            return Err(Error::Invalid("ranking configuration fingerprint mismatch"));
        }
        if let Some(snapshot) = &self.inputs.inventory {
            snapshot.verify_fingerprint()?;
        }
        if self
            .inputs
            .forecast_document
            .as_ref()
            .map(fingerprint)
            .transpose()?
            != self.inputs.forecast_document_id
        {
            return Err(Error::Invalid("ranking forecast fingerprint mismatch"));
        }
        Ok(())
    }
}

#[derive(Clone, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum ReplayStatus {
    Matched,
    Mismatch,
    Unavailable,
}

#[derive(Serialize)]
pub struct RankingReplay {
    pub ranking_id: Uuid,
    pub profile_id: String,
    pub status: ReplayStatus,
    pub matched: Option<bool>,
    pub reason: Option<String>,
    pub inputs_id: Option<String>,
    pub inputs: Option<RankingInputs>,
    pub recorded: RankingPage,
    pub recomputed: Option<RankingPage>,
}

fn implementation_id() -> Result<String> {
    fingerprint(&(
        include_str!("replay.rs"),
        include_str!("inventory.rs"),
        include_str!("../olm.rs"),
    ))
}

fn captured_config(config: &Config) -> Config {
    let mut captured = config.clone();
    captured.inventory_path = "captured-inventory".into();
    captured.forecast_path = config
        .forecast_path
        .as_ref()
        .map(|_| "captured-forecast".into());
    captured.journal_dir = "captured-journal".into();
    if let Some(shadow) = &mut captured.shadow {
        shadow.scenario_path = shadow
            .scenario_path
            .as_ref()
            .map(|_| "captured-scripted-backend".into());
        if let Some(virtual_bw500) = &mut shadow.virtual_bw500 {
            virtual_bw500.modem_path = "captured-modem".into();
            virtual_bw500.waveform_profile = "captured-waveform-profile".into();
        }
    }
    captured
}

pub(super) fn capture(service: &Olm, state: &State, now: DateTime<Utc>) -> Result<RankingInputs> {
    let configuration = captured_config(&service.config);
    // Parse once. Both the live computation and all later replays consume this
    // same immutable document rather than reopening the provider's current file.
    let (document, warning) = match &service.config.forecast_path {
        Some(path) => match forecast_file(path) {
            Ok(document) => {
                let warning = forecasts(&document, now).err().map(|e| e.to_string());
                (Some(document), warning)
            }
            Err(error) => (None, Some(error.to_string())),
        },
        None => (None, Some("forecast_source_unconfigured".into())),
    };
    let forecast_source_document_id = document.as_ref().map(fingerprint).transpose()?;
    let visible_channel_ids: BTreeSet<_> = state
        .inventory
        .as_ref()
        .into_iter()
        .flat_map(Snapshot::channels)
        .map(Channel::id)
        .collect();
    // Preserve validation of the entire source above, then retain only values
    // already visible to this profile. Unrelated provider rows are hash-only
    // provenance and never become observable through a replay response.
    let document = document.map(|source| source.scoped(&visible_channel_ids));
    let mut relevant = BTreeMap::new();
    if let (Some(snapshot), Some(shadow)) = (&state.inventory, &service.config.shadow) {
        let channel_ids: BTreeSet<_> = snapshot.channels().iter().map(Channel::id).collect();
        let mut last_success: Option<&Attempt> = None;
        let mut cooling_attempts: BTreeMap<&str, &Attempt> = BTreeMap::new();
        for attempt in state.attempts.values().filter(|a| a.ended_at.is_some()) {
            if attempt.outcome == Outcome::Completed {
                // Equal terminal times retain the first UUID in BTreeMap order.
                if last_success.is_none_or(|last| last.ended_at < attempt.ended_at) {
                    last_success = Some(attempt);
                }
            } else if channel_ids.contains(&attempt.channel_id)
                && cooling(
                    attempt.ended_at.expect("terminal attempt"),
                    now,
                    shadow.cooldown_seconds,
                )
            {
                let selected = cooling_attempts
                    .entry(&attempt.channel_id)
                    .or_insert(attempt);
                if selected.ended_at < attempt.ended_at {
                    *selected = attempt;
                }
            }
        }
        for attempt in cooling_attempts.into_values().chain(last_success) {
            relevant.insert(
                attempt.attempt_id,
                PriorAttempt {
                    attempt_id: attempt.attempt_id,
                    channel_id: attempt.channel_id.clone(),
                    ended_at: attempt.ended_at.expect("terminal attempt"),
                    outcome: attempt.outcome,
                },
            );
        }
    }
    Ok(RankingInputs {
        version: INPUT_VERSION,
        profile_id: service.profile_id.clone(),
        configuration_id: fingerprint(&configuration)?,
        configuration,
        evaluated_at: now,
        ranker_version: RANKER.into(),
        policy_version: POLICY.into(),
        implementation_id: implementation_id()?,
        inventory: state.inventory.clone(),
        inventory_refresh_failed: state.refresh_error.is_some(),
        forecast_source_document_id,
        forecast_document_id: document.as_ref().map(fingerprint).transpose()?,
        forecast_document: document,
        forecast_warning: warning,
        supported_channel_ids: state
            .inventory
            .as_ref()
            .into_iter()
            .flat_map(Snapshot::channels)
            .filter(|channel| service.supports_channel(channel))
            .map(Channel::id)
            .collect(),
        // At most one active cooldown per visible channel plus one last success.
        // Old/irrelevant attempts remain in the journal, outside each replay bundle.
        prior_attempts: relevant.into_values().collect(),
    })
}

pub(super) fn evaluate(inputs: &RankingInputs, ranking_id: Uuid) -> Result<Ranking> {
    let config = &inputs.configuration;
    let now = inputs.evaluated_at;
    let mut ranking = Ranking {
        id: ranking_id,
        evaluated_at: now,
        snapshot_id: inputs.inventory.as_ref().map(|s| s.id.clone()),
        method: inputs.ranker_version.clone(),
        decision: Decision::Wait {
            reason: "inventory_unavailable".into(),
        },
        forecast_warning: inputs.forecast_warning.clone(),
        entries: Vec::new(),
        replay: None,
    };
    let Some(snapshot) = &inputs.inventory else {
        return Ok(ranking);
    };
    let mut forecasts = if inputs.forecast_warning.is_none() {
        inputs
            .forecast_document
            .as_ref()
            .map(|file| forecasts(file, now))
            .transpose()?
            .unwrap_or_default()
    } else {
        BTreeMap::new()
    };
    let (mut cooled, mut last_success) = (BTreeSet::new(), None);
    if let Some(shadow) = &config.shadow {
        for attempt in &inputs.prior_attempts {
            if attempt.outcome == Outcome::Completed {
                if last_success.is_none_or(|last: &PriorAttempt| last.ended_at < attempt.ended_at) {
                    last_success = Some(attempt);
                }
            } else if cooling(attempt.ended_at, now, shadow.cooldown_seconds) {
                cooled.insert(&attempt.channel_id);
            }
        }
    }
    for channel in snapshot.channels() {
        let id = channel.id();
        let mut reasons = exclusions(
            channel,
            snapshot,
            config,
            now,
            inputs.inventory_refresh_failed,
        );
        if !inputs.supported_channel_ids.contains(&id) {
            reasons.push("managed_bw500_peer_unsupported");
        }
        if cooled.contains(&id) {
            reasons.push("previous_attempt_in_cooldown");
        }
        let forecast = forecasts.remove(&id);
        let penalty = config
            .shadow
            .as_ref()
            .filter(|_| {
                forecast.is_some() && last_success.is_some_and(|last| last.channel_id != id)
            })
            .map_or(0, |shadow| shadow.switch_cost_bp);
        ranking.entries.push(Candidate {
            channel_id: id,
            channel: channel.clone(),
            rank: None,
            exclusions: reasons.into_iter().map(str::to_owned).collect(),
            utility_bp: forecast
                .as_ref()
                .map(|f| i32::from(f.reliability_bp) - i32::from(penalty)),
            forecast,
            switching_penalty_bp: penalty,
        });
    }
    ranking.entries.sort_by(|a, b| {
        b.exclusions
            .is_empty()
            .cmp(&a.exclusions.is_empty())
            .then(b.utility_bp.cmp(&a.utility_bp))
            .then(b.channel.reported_at.cmp(&a.channel.reported_at))
            .then(a.channel_id.cmp(&b.channel_id))
    });
    for (index, entry) in ranking
        .entries
        .iter_mut()
        .take_while(|entry| entry.exclusions.is_empty())
        .enumerate()
    {
        entry.rank = Some(index + 1);
    }
    ranking.decision = if let Some(first) = ranking.entries.first().filter(|e| e.rank.is_some()) {
        Decision::Select {
            channel_id: first.channel_id.clone(),
        }
    } else if snapshot.stale(config, now) || !snapshot.complete() || inputs.inventory_refresh_failed
    {
        Decision::Wait {
            reason: "inventory_stale_or_partial".into(),
        }
    } else if ranking
        .entries
        .iter()
        .any(|e| e.exclusions == ["previous_attempt_in_cooldown"])
    {
        Decision::Wait {
            reason: "channel_cooldown".into(),
        }
    } else {
        Decision::NoRoute
    };
    Ok(ranking)
}

impl Olm {
    /// Independently recompute a retained ranking without acquiring current
    /// provider data or authorizing preparation under a historic profile.
    pub async fn replay_ranking(&self, id: Uuid) -> Result<RankingReplay> {
        let local = self.local.lock().await;
        let sequence = local
            .state
            .replay_rankings
            .get(&id)
            .ok_or(Error::Invalid("unknown ranking ID"))?;
        let record: Record<Event> = local.journal.load(*sequence)?;
        let Event::Ranking(ranking) = record.event else {
            return Err(Error::Invalid("invalid station ranking record"));
        };
        if ranking.id != id {
            return Err(Error::Invalid("invalid station ranking record"));
        }
        let recorded = Self::page_for_profile(&ranking, &record.profile_id, 0, usize::MAX);
        let mut report = RankingReplay {
            ranking_id: id,
            profile_id: record.profile_id.clone(),
            status: ReplayStatus::Unavailable,
            matched: None,
            reason: None,
            inputs_id: None,
            inputs: None,
            recorded,
            recomputed: None,
        };
        let Some(envelope) = &ranking.replay else {
            report.reason = Some("legacy_ranking_has_no_frozen_inputs".into());
            return Ok(report);
        };
        envelope.verify(&record.profile_id)?;
        report.inputs_id = Some(envelope.inputs_id.clone());
        report.inputs = Some(envelope.inputs.clone());
        if envelope.inputs.version != INPUT_VERSION
            || envelope.inputs.ranker_version != RANKER
            || envelope.inputs.policy_version != POLICY
            || envelope.inputs.implementation_id != implementation_id()?
        {
            report.reason = Some("ranking_implementation_version_unavailable".into());
            return Ok(report);
        }
        let recomputed = evaluate(&envelope.inputs, id)?;
        // Comparison covers every entry, including pages beyond the MCP page cap.
        let original_output = (
            &ranking.evaluated_at,
            &ranking.snapshot_id,
            &ranking.method,
            &ranking.decision,
            &ranking.forecast_warning,
            &ranking.entries,
        );
        let replay_output = (
            &recomputed.evaluated_at,
            &recomputed.snapshot_id,
            &recomputed.method,
            &recomputed.decision,
            &recomputed.forecast_warning,
            &recomputed.entries,
        );
        let matched =
            serde_json::to_value(original_output)? == serde_json::to_value(replay_output)?;
        report.status = if matched {
            ReplayStatus::Matched
        } else {
            ReplayStatus::Mismatch
        };
        report.matched = Some(matched);
        report.reason = (!matched).then(|| "recorded_output_differs_from_recomputation".into());
        report.recomputed = Some(Self::page_for_profile(
            &recomputed,
            &record.profile_id,
            0,
            usize::MAX,
        ));
        Ok(report)
    }
}
