//! Offline evaluator for the production station contracts.
//!
//! This module is compiled only by `station-evaluation`. It owns the synthetic
//! world and paused clock. Policy selectors see a ranking and, for the deadline
//! study, a public queue estimate. They never receive a world. The ordinary MCP
//! server does not expose evaluator controls. See the benchmark manifest and
//! docs/testing/station-policy-evaluation.md for scope and reproduction.
mod deadline;

use super::{Candidate, Decision, Olm, Outcome};
use crate::radio::SimulatedRadio;
use chrono::{DateTime, TimeDelta, Utc};
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::{collections::BTreeSet, fs, io, io::Write, path::Path, sync::Arc, time::Duration};
use tokio::time::Instant;
use uuid::Uuid;

pub const DEFAULT_MANIFEST: &str =
    include_str!("../../tests/fixtures/station-policy-benchmark-v1.json");
const CHANNELS: [&str; 3] = [
    "ALPHA/VARA-HF/PUBLIC/7100000/7101500/500",
    "BETA/VARA-HF/PUBLIC/7200000/7201500/500",
    "GAMMA/VARA-HF/PUBLIC/7300000/7301500/500",
];
const FAMILIES: [&str; 6] = [
    "accurate_prior",
    "misleading_prior",
    "stale_then_fresh",
    "input_and_eligibility",
    "cooldown_failures",
    "deadline_pressure",
];
const POLICIES: [&str; 2] = ["production-rank-v1", "freshest-eligible-v1"];
type Result<T> = std::result::Result<T, Box<dyn std::error::Error + Send + Sync>>;

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum Split {
    Development,
    Heldout,
}
impl Split {
    pub fn name(self) -> &'static str {
        match self {
            Self::Development => "development",
            Self::Heldout => "heldout",
        }
    }
}
fn invalid(message: &str) -> io::Error {
    io::Error::new(io::ErrorKind::InvalidInput, message)
}
fn hash(bytes: &[u8]) -> String {
    format!("{:x}", Sha256::digest(bytes))
}
fn save(path: &Path, value: &impl Serialize) -> Result<()> {
    let mut file = fs::OpenOptions::new()
        .write(true)
        .create_new(true)
        .open(path)?;
    serde_json::to_writer_pretty(&mut file, value)?;
    file.write_all(b"\n")?;
    Ok(())
}
fn write_input(path: &Path, value: &Value) -> Result<()> {
    fs::write(path, serde_json::to_vec(value)?)?;
    Ok(())
}
fn number(manifest: &Value, key: &str) -> Result<u64> {
    manifest[key]
        .as_u64()
        .ok_or_else(|| invalid("manifest requires unsigned integer fields").into())
}
fn seeds(manifest: &Value, key: &str) -> Result<Vec<u64>> {
    let values = manifest[key]
        .as_array()
        .ok_or_else(|| invalid("manifest requires seed arrays"))?;
    let seeds: Vec<u64> = values
        .iter()
        .map(|x| x.as_u64().ok_or_else(|| invalid("invalid seed")))
        .collect::<std::result::Result<_, _>>()?;
    if seeds.is_empty()
        || seeds.len() > 256
        || seeds.iter().copied().collect::<BTreeSet<_>>().len() != seeds.len()
    {
        return Err(invalid("seed lists must be nonempty, unique and bounded to 256").into());
    }
    Ok(seeds)
}
fn validate(manifest: &Value) -> Result<()> {
    if manifest["version"] != 1
        || manifest["generator_version"] != "station-world-v1"
        || manifest["baseline_policy"] != POLICIES[0]
        || manifest["comparison_policy"] != POLICIES[1]
    {
        return Err(invalid("unsupported experiment or policy version").into());
    }
    let families: Vec<_> = manifest["families"]
        .as_array()
        .ok_or_else(|| invalid("missing families"))?
        .iter()
        .map(|x| x["id"].as_str().unwrap_or(""))
        .collect();
    if families != FAMILIES || manifest["channels"] != json!(CHANNELS) {
        return Err(invalid("world-v1 fixes families and channel identities").into());
    }
    let dev = seeds(manifest, "development_seeds")?;
    if seeds(manifest, "heldout_seeds")?
        .iter()
        .any(|x| dev.contains(x))
    {
        return Err(invalid("development and held-out seeds overlap").into());
    }
    // Changes to timing or policy constants require a new generator version.
    for (name, expected) in [
        ("attempt_budget", 3),
        ("deadline_ms", 30000),
        ("wait_step_ms", 5000),
        ("observation_tick_ms", 1),
        ("session_limit_seconds", 20),
        ("cooldown_seconds", 20),
        ("switch_cost_bp", 200),
        ("inventory_max_age_seconds", 120),
        ("report_max_age_seconds", 120),
    ] {
        if number(manifest, name)? != expected {
            return Err(invalid("world-v1 timing and budgets are fixed").into());
        }
    }
    if manifest["forecast_reliability_bp"] != json!([9000, 6500, 4000])
        || manifest["uncertainty"]["replicates"] != 10000
        || manifest["uncertainty"]["confidence_percent"] != 95
        || manifest["uncertainty"]["resampling_seed"] != 20261213
    {
        return Err(invalid("world-v1 prior and uncertainty procedure are fixed").into());
    }
    let _: DateTime<Utc> = serde_json::from_value(manifest["evaluation_time"].clone())?;
    Ok(())
}
fn noise(mut x: u64) -> u64 {
    x = x.wrapping_add(0x9e3779b97f4a7c15);
    x = (x ^ (x >> 30)).wrapping_mul(0xbf58476d1ce4e5b9);
    x = (x ^ (x >> 27)).wrapping_mul(0x94d049bb133111eb);
    x ^ (x >> 31)
}
#[derive(Clone, Serialize)]
struct LatentOutcome {
    duration_ms: u32,
    modem_connected: bool,
    client_transfer: bool,
    release_confirmed: bool,
}
#[derive(Serialize)]
struct World {
    family: String,
    seed: u64,
    channels: [LatentOutcome; 3],
}
impl World {
    fn new(family: &str, seed: u64) -> Self {
        let domain = FAMILIES
            .iter()
            .position(|x| *x == family)
            .expect("validated family") as u64;
        let channels = std::array::from_fn(|index| {
            let key = noise(
                seed ^ domain.wrapping_mul(0x517cc1b727220a95)
                    ^ (index as u64 + 1).wrapping_mul(0x6eed0e9da4d94a4f),
            );
            let (connection, transfer) = match family {
                "accurate_prior" => ([9500, 8000, 6000][index], [9000, 8000, 6000][index]),
                "misleading_prior" => ([3500, 8500, 9000][index], [5000, 9000, 9000][index]),
                _ => (8000, 8500),
            };
            let mut connected = noise(key ^ 11) % 10000 < connection;
            let mut transferred = connected && noise(key ^ 23) % 10000 < transfer;
            let mut duration_ms = 4000 + (noise(key ^ 37) % 6000) as u32;
            if family == "cooldown_failures" {
                connected = index != 1;
                transferred = index == 2;
                duration_ms = [2000, 2000, 6000][index];
            }
            if family == "deadline_pressure" {
                connected = true;
                transferred = true;
                duration_ms = [25000, 14000, 12000 + (noise(key ^ 41) % 12000) as u32][index];
            }
            LatentOutcome {
                duration_ms,
                modem_connected: connected,
                client_transfer: transferred,
                release_confirmed: true,
            }
        });
        Self {
            family: family.into(),
            seed,
            channels,
        }
    }
    fn scenario(&self) -> Value {
        let channels: serde_json::Map<String, Value> = CHANNELS
            .iter()
            .zip(&self.channels)
            .map(|(id, outcome)| ((*id).into(), json!(outcome)))
            .collect();
        json!({"version":1,"channels":channels})
    }
    fn inputs(&self, directory: &Path, base: DateTime<Utc>, elapsed_ms: u64) -> Result<()> {
        let mut partial = false;
        let mut unavailable = false;
        let mut unsupported = false;
        let mut aged_reports = false;
        let mut source_at = base - TimeDelta::seconds(5);
        if self.family == "stale_then_fresh" {
            source_at = if self.seed.is_multiple_of(2) && elapsed_ms >= 10000 {
                base + TimeDelta::seconds(10)
            } else {
                base - TimeDelta::seconds(500)
            };
        }
        if self.family == "input_and_eligibility" {
            match self.seed % 4 {
                0 => unavailable = true,
                1 => {
                    partial = elapsed_ms < 10000;
                    unsupported = !partial;
                    if !partial {
                        source_at = base + TimeDelta::seconds(10);
                    }
                }
                2 => {
                    partial = elapsed_ms < 5000;
                    unavailable = (5000..10000).contains(&elapsed_ms);
                    if elapsed_ms >= 10000 {
                        source_at = base + TimeDelta::seconds(10);
                    }
                }
                _ => aged_reports = true,
            }
        }
        let inventory_path = directory.join("inventory.json");
        if unavailable {
            match fs::remove_file(&inventory_path) {
                Ok(()) => {}
                Err(e) if e.kind() == io::ErrorKind::NotFound => {}
                Err(e) => return Err(e.into()),
            }
        } else {
            let channels: Vec<Value> = (0..3).map(|index| {
                let dial = 7100000 + index as u64 * 100000;
                let age = if aged_reports { 500 } else { 25 - index as i64 * 10 };
                json!({"gateway":(["ALPHA","BETA","GAMMA"][index]),"protocol":"VARA-HF","service_code":"PUBLIC","dial_hz":dial,"center_hz":dial+1500,"bandwidth_hz":if unsupported {2300}else{500},"reported_at":source_at-TimeDelta::seconds(age)})
            }).collect();
            write_input(
                &inventory_path,
                &json!({"version":1,"source":"synthetic station inventory","as_of":source_at,"complete":!partial,"channels":channels}),
            )?;
        }
        let forecast_path = directory.join("forecast.json");
        if self.family == "input_and_eligibility" && self.seed % 4 == 2 {
            match fs::remove_file(&forecast_path) {
                Ok(()) => {}
                Err(e) if e.kind() == io::ErrorKind::NotFound => {}
                Err(e) => return Err(e.into()),
            }
        } else {
            let forecasts: Vec<Value> = CHANNELS.iter().enumerate().map(|(index,id)| json!({"channel_id":id,"model":"VOACAP","model_revision":"synthetic-prior-station-world-v1","inputs_id":"synthetic-planning-prior-v1","issued_at":base-TimeDelta::minutes(1),"valid_from":base-TimeDelta::minutes(1),"valid_until":base+TimeDelta::hours(1),"reliability_bp":([9000,6500,4000][index])})).collect();
            write_input(&forecast_path, &json!({"version":1,"forecasts":forecasts}))?;
        }
        Ok(())
    }
}

/// The station ranking input. The latent world and evaluator controls are absent.
#[derive(Deserialize)]
struct StationObservation {
    ranking_id: Uuid,
    evaluated_at: DateTime<Utc>,
    method: String,
    decision: Decision,
    forecast_warning: Option<String>,
    entries: Vec<Candidate>,
}
fn select(policy: &str, observation: &StationObservation) -> Option<String> {
    let Decision::Select { channel_id } = &observation.decision else {
        return None;
    };
    if policy == POLICIES[0] {
        return Some(channel_id.clone());
    }
    observation
        .entries
        .iter()
        .filter(|x| x.rank.is_some())
        .min_by(|a, b| {
            b.channel
                .reported_at
                .cmp(&a.channel.reported_at)
                .then(a.channel_id.cmp(&b.channel_id))
        })
        .map(|x| x.channel_id.clone())
}
#[derive(Default, Clone, Serialize)]
struct Counts {
    offered: usize,
    admitted: usize,
    rejected: usize,
    deadline_local_client_transfers: usize,
    expired: usize,
    attempts: usize,
    connected: usize,
    connection_known: usize,
    client_transfers: usize,
    transfer_known: usize,
    late_client_transfers: usize,
    timed_out: usize,
    failed: usize,
    waits: usize,
    no_route: usize,
    replayed_rankings: usize,
}
impl Counts {
    fn add(&mut self, other: &Self) {
        self.offered += other.offered;
        self.admitted += other.admitted;
        self.rejected += other.rejected;
        self.deadline_local_client_transfers += other.deadline_local_client_transfers;
        self.expired += other.expired;
        self.attempts += other.attempts;
        self.connected += other.connected;
        self.connection_known += other.connection_known;
        self.client_transfers += other.client_transfers;
        self.transfer_known += other.transfer_known;
        self.late_client_transfers += other.late_client_transfers;
        self.timed_out += other.timed_out;
        self.failed += other.failed;
        self.waits += other.waits;
        self.no_route += other.no_route;
        self.replayed_rankings += other.replayed_rankings;
    }
}
#[derive(Serialize)]
struct CaseRun {
    family: String,
    seed: u64,
    policy: String,
    counts: Counts,
    trace_sha256: String,
    trace: Vec<Value>,
    cms_acceptance: Option<bool>,
    recipient_delivery: Option<bool>,
    physical_measurement: bool,
}
async fn run_case(
    world: &World,
    policy: &str,
    directory: &Path,
    start_at: DateTime<Utc>,
    manifest: &Value,
    queue: Option<&deadline::Queue>,
) -> Result<CaseRun> {
    fs::create_dir_all(directory)?;
    world.inputs(directory, start_at, 0)?;
    write_input(&directory.join("scenario.json"), &world.scenario())?;
    write_input(
        &directory.join("station.json"),
        &json!({"version":1,"inventory_path":"inventory.json","forecast_path":"forecast.json","journal_dir":"journal","refresh_seconds":5,"inventory_max_age_seconds":number(manifest,"inventory_max_age_seconds")?,"report_max_age_seconds":number(manifest,"report_max_age_seconds")?,"service_codes":["PUBLIC"],"dial_ranges":[{"min_hz":7000000,"max_hz":7400000}],"shadow":{"scenario_path":"scenario.json","prepare_seconds":6,"grant_seconds":2,"session_seconds":number(manifest,"session_limit_seconds")?,"cooldown_seconds":number(manifest,"cooldown_seconds")?,"switch_cost_bp":number(manifest,"switch_cost_bp")?}}),
    )?;
    let began = Instant::now();
    let service = Olm::open_for_evaluation(
        &directory.join("station.json"),
        Arc::new(SimulatedRadio::from_env()),
        start_at,
    )?;
    let mut counts = Counts {
        offered: 1,
        admitted: 1,
        ..Counts::default()
    };
    let mut trace = Vec::new();
    let mut rankings = Vec::new();
    let mut delivered = false;
    while counts.attempts < number(manifest, "attempt_budget")? as usize
        && began.elapsed().as_millis() < u128::from(number(manifest, "deadline_ms")?)
    {
        let elapsed_ms = began.elapsed().as_millis() as u64;
        world.inputs(directory, start_at, elapsed_ms)?;
        let observation: StationObservation =
            serde_json::from_value(serde_json::to_value(service.rank(None, 0, 100).await?)?)?;
        rankings.push(observation.ranking_id);
        let remaining = number(manifest, "attempt_budget")? as usize - counts.attempts;
        let selected = if policy == deadline::CANDIDATE {
            queue
                .ok_or_else(|| invalid("deadline policy requires queue information"))?
                .select(&observation, remaining)
        } else {
            select(policy, &observation)
        };
        let mut event = json!({"event":"observation","elapsed_ms":elapsed_ms,"evaluated_at":observation.evaluated_at,"ranker":observation.method,"decision":observation.decision,"forecast_warning":observation.forecast_warning.as_ref().map(|warning| if warning.contains("No such file") {"forecast_file_unavailable"}else{warning.as_str()}),"entries":observation.entries,"policy_selected":selected});
        if let Some(queue) = queue {
            event["queue"] = json!(queue);
            event["remaining_attempts"] = json!(remaining);
        }
        trace.push(event);
        if let Some(channel) = selected {
            let prepared = service.prepare(observation.ranking_id, &channel).await?;
            let grant = service.authorize(prepared.prepared_id).await?;
            let started = service.start(prepared.prepared_id, grant.grant_id).await?;
            counts.attempts += 1;
            let index = CHANNELS
                .iter()
                .position(|x| *x == channel)
                .ok_or_else(|| invalid("policy selected unknown channel"))?;
            let duration_ms = u64::from(world.channels[index].duration_ms)
                .min(number(manifest, "session_limit_seconds")? * 1000);
            // Tokio timers round deadlines to their millisecond delivery tick.
            // Charge the same fixed observation tick to both policies so a
            // fractional initial Instant cannot change settling or timestamps.
            tokio::time::advance(Duration::from_millis(
                duration_ms + number(manifest, "observation_tick_ms")?,
            ))
            .await;
            let mut terminal = None;
            for _ in 0..1000 {
                tokio::task::yield_now().await;
                let attempt = service.attempt(started.attempt_id).await?;
                if attempt.outcome != Outcome::Active {
                    terminal = Some(attempt);
                    break;
                }
            }
            let attempt = terminal.ok_or_else(|| {
                invalid("scripted attempt did not settle at its virtual deadline")
            })?;
            counts.connection_known += usize::from(attempt.modem_connected.is_some());
            counts.connected += usize::from(attempt.modem_connected == Some(true));
            counts.transfer_known += usize::from(attempt.client_transfer.is_some());
            counts.client_transfers += usize::from(attempt.client_transfer == Some(true));
            counts.failed += usize::from(attempt.outcome == Outcome::Failed);
            counts.timed_out += usize::from(attempt.outcome == Outcome::TimedOut);
            let completed_ms = (attempt
                .ended_at
                .ok_or_else(|| invalid("terminal time missing"))?
                - start_at)
                .num_milliseconds();
            delivered = attempt.client_transfer == Some(true)
                && completed_ms <= number(manifest, "deadline_ms")? as i64;
            counts.deadline_local_client_transfers += usize::from(delivered);
            counts.late_client_transfers +=
                usize::from(attempt.client_transfer == Some(true) && !delivered);
            if attempt.release_confirmed != Some(true)
                || attempt.cms_accepted.is_some()
                || attempt.recipient_delivered.is_some()
            {
                return Err(
                    invalid("simulated station boundary or release invariant violated").into(),
                );
            }
            trace.push(json!({"event":"attempt","channel_id":attempt.channel_id,"started_ms":(attempt.started_at-start_at).num_milliseconds(),"ended_ms":completed_ms,"outcome":attempt.outcome,"modem_connected":attempt.modem_connected,"client_transfer":attempt.client_transfer,"release_confirmed":attempt.release_confirmed,"deadline_local_client_transfer":delivered,"cms_accepted":attempt.cms_accepted,"recipient_delivered":attempt.recipient_delivered}));
            if attempt.client_transfer == Some(true) {
                break;
            }
        } else {
            match observation.decision {
                Decision::NoRoute => {
                    counts.no_route += 1;
                    break;
                }
                Decision::Wait { .. } => counts.waits += 1,
                Decision::Select { .. } => {
                    return Err(invalid("eligible policy choice missing").into());
                }
            }
            let remaining = number(manifest, "deadline_ms")?.saturating_sub(elapsed_ms);
            tokio::time::advance(Duration::from_millis(
                number(manifest, "wait_step_ms")?.min(remaining),
            ))
            .await;
        }
    }
    counts.expired = usize::from(!delivered);
    service.shutdown().await?;
    drop(service);
    // Independent recomputation after restart, with both mutable input files gone.
    for name in ["inventory.json", "forecast.json"] {
        match fs::remove_file(directory.join(name)) {
            Ok(()) => {}
            Err(e) if e.kind() == io::ErrorKind::NotFound => {}
            Err(e) => return Err(e.into()),
        }
    }
    let restarted_at = start_at + TimeDelta::milliseconds(began.elapsed().as_millis() as i64);
    let restarted = Olm::open_for_evaluation(
        &directory.join("station.json"),
        Arc::new(SimulatedRadio::from_env()),
        restarted_at,
    )?;
    for id in rankings {
        let replay = serde_json::to_value(restarted.replay_ranking(id).await?)?;
        if replay["status"] != "matched" || replay["matched"] != true {
            return Err(invalid(
                "historical ranking failed independent replay after restart/input removal",
            )
            .into());
        }
        counts.replayed_rankings += 1;
    }
    restarted.shutdown().await?;
    let trace_sha256 = hash(&serde_json::to_vec(&trace)?);
    Ok(CaseRun {
        family: world.family.clone(),
        seed: world.seed,
        policy: policy.into(),
        counts,
        trace_sha256,
        trace,
        cms_acceptance: None,
        recipient_delivery: None,
        physical_measurement: false,
    })
}
fn paired_interval(pairs: &[(u64, String, [usize; 2])], seed_ids: &[u64]) -> Value {
    let mut per_seed = Vec::new();
    for seed in seed_ids {
        let difference: i64 = pairs
            .iter()
            .filter(|x| x.0 == *seed)
            .map(|x| x.2[0] as i64 - x.2[1] as i64)
            .sum();
        per_seed.push(difference as f64 / FAMILIES.len() as f64);
    }
    let (mean, lower, upper) = bootstrap(&per_seed, 20261213);
    json!({"metric":"production-rank-v1 minus freshest-eligible-v1 deadline local client transfer rate","mean_difference":mean,"ci95_lower":lower,"ci95_upper":upper,"seed_clusters":seed_ids.len(),"scenario_pairs":pairs.len(),"replicates":10000,"resampling_seed":20261213,"method":"paired seed-cluster percentile bootstrap with all six families retained per sampled seed; order statistics250and9750 of10000","scope":"Synthetic seed realizations within six prespecified families; no field confidence claim"})
}

fn bootstrap(per_seed: &[f64], mut rng: u64) -> (f64, f64, f64) {
    let mean = per_seed.iter().sum::<f64>() / per_seed.len() as f64;
    let mut bootstrap = Vec::with_capacity(10000);
    for _ in 0..10000 {
        let mut total = 0.0;
        for _ in per_seed {
            rng = noise(rng);
            total += per_seed[(rng % per_seed.len() as u64) as usize];
        }
        bootstrap.push(total / per_seed.len() as f64);
    }
    bootstrap.sort_by(f64::total_cmp);
    (mean, bootstrap[249], bootstrap[9749])
}

/// Run one split. The caller must use a current-thread Tokio runtime with time
/// paused. The output directory must not exist. All station journals are retained.
pub async fn run(manifest: &Value, split: Split, output: &Path) -> Result<Value> {
    if manifest["version"] == 2 {
        return deadline::run(manifest, split, output).await;
    }
    validate(manifest)?;
    fs::create_dir(output)?;
    let manifest_bytes = serde_json::to_vec(manifest)?;
    save(&output.join("manifest.json"), manifest)?;
    let seed_ids = seeds(manifest, &format!("{}_seeds", split.name()))?;
    let start_at: DateTime<Utc> = serde_json::from_value(manifest["evaluation_time"].clone())?;
    let source_hashes = json!({"evaluator":hash(include_bytes!("evaluation.rs")),"station":hash(include_bytes!("../olm.rs")),"inventory":hash(include_bytes!("inventory.rs")),"replay":hash(include_bytes!("replay.rs")),"manifest_canonical":hash(&manifest_bytes),"manifest_default_bytes":hash(DEFAULT_MANIFEST.as_bytes()),"executable":hash(&fs::read(std::env::current_exe()?)?)});
    save(&output.join("source-hashes.json"), &source_hashes)?;
    let mut worlds_file = fs::OpenOptions::new()
        .create_new(true)
        .write(true)
        .open(output.join("worlds.jsonl"))?;
    let mut cases_file = fs::OpenOptions::new()
        .create_new(true)
        .write(true)
        .open(output.join("cases.jsonl"))?;
    let mut total = [Counts::default(), Counts::default()];
    let mut families = serde_json::Map::new();
    let mut pairs = Vec::new();
    for family in FAMILIES {
        let mut by_policy = [Counts::default(), Counts::default()];
        for seed in &seed_ids {
            let world = World::new(family, *seed);
            serde_json::to_writer(&mut worlds_file, &world)?;
            worlds_file.write_all(b"\n")?;
            worlds_file.flush()?;
            let mut delivered = [0, 0];
            for (index, policy) in POLICIES.iter().enumerate() {
                let path = output
                    .join("raw")
                    .join(family)
                    .join(seed.to_string())
                    .join(policy);
                let case = run_case(&world, policy, &path, start_at, manifest, None).await?;
                total[index].add(&case.counts);
                by_policy[index].add(&case.counts);
                delivered[index] = case.counts.deadline_local_client_transfers;
                serde_json::to_writer(&mut cases_file, &case)?;
                cases_file.write_all(b"\n")?;
                cases_file.flush()?;
            }
            pairs.push((*seed, family.into(), delivered));
        }
        families.insert(
            family.into(),
            json!({(POLICIES[0]):by_policy[0],(POLICIES[1]):by_policy[1]}),
        );
    }
    let report = json!({"version":1,"experiment_id":manifest["experiment_id"],"split":split.name(),"scenario_pairs":pairs.len(),"policy_runs":pairs.len()*2,"policies":{(POLICIES[0]):total[0],(POLICIES[1]):total[1]},"families":families,"paired_uncertainty":paired_interval(&pairs,&seed_ids),"source_hashes":source_hashes,"evidence_hashes":{"worlds":hash(&fs::read(output.join("worlds.jsonl"))?),"cases":hash(&fs::read(output.join("cases.jsonl"))?)},"forecast_scope":"Synthetic VOACAP-shaped fields, not actual VOACAP runs or measured probabilities","delivery_scope":"Simulated local client transfer by deadline; CMS and recipient delivery unknown","realization_holdout":"Held-out seed realizations within the same six prespecified scenario families; no held-out family or field claim"});
    save(&output.join("summary.json"), &report)?;
    Ok(report)
}
