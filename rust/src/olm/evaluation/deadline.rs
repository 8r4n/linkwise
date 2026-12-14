//! Three-way deadline study. This evaluator is never built by default.
mod selector;

use super::{
    CHANNELS, Counts, LatentOutcome, POLICIES, Result, Split, World, bootstrap, hash, invalid,
    noise, number, run_case, save, seeds,
};
use chrono::{DateTime, Utc};
use selector::Estimates;
pub(super) use selector::Queue;
use serde::Deserialize;
use serde_json::{Value, json};
use std::{fs, io::Write, path::Path};

const PLAN: &str = include_str!("../../../tests/fixtures/station-deadline-v1.json");
pub(super) const CANDIDATE: &str = "deadline-reserve-v1";
const ARMS: [&str; 3] = [POLICIES[0], POLICIES[1], CANDIDATE];

#[derive(Deserialize)]
struct Family {
    id: String,
    domain: u64,
    connect_bp: [u64; 3],
    transfer_if_connected_bp: [u64; 3],
    service_bytes_per_second: [u64; 3],
}

impl Family {
    fn world(&self, seed: u64, bytes: u64) -> World {
        let channels = std::array::from_fn(|i| {
            let key = noise(seed ^ (self.domain << 32) ^ (bytes << 16) ^ ((i as u64) << 48));
            let connected = noise(key ^ 11) % 10000 < self.connect_bp[i];
            let transferred =
                connected && noise(key ^ 23) % 10000 < self.transfer_if_connected_bp[i];
            let setup = 1000 + noise(key ^ 37) % 2001;
            let service = (1000 * bytes).div_ceil(self.service_bytes_per_second[i]);
            LatentOutcome {
                duration_ms: (setup + service) as u32,
                modem_connected: connected,
                client_transfer: transferred,
                release_confirmed: true,
            }
        });
        World {
            family: format!("{}-{bytes}B", self.id),
            seed,
            channels,
        }
    }
}

fn totals(counts: &[Counts; 3]) -> Value {
    json!({(ARMS[0]):counts[0], (ARMS[1]):counts[1], (ARMS[2]):counts[2]})
}

pub(super) async fn run(manifest: &Value, split: Split, output: &Path) -> Result<Value> {
    // Reject edits before creating an evidence directory. All counts, rates,
    // channel identities and arithmetic bounds come from this frozen plan.
    if manifest != &serde_json::from_str::<Value>(PLAN)?
        || manifest["channels"] != json!(CHANNELS)
        || manifest["policies"] != json!(ARMS)
    {
        return Err(invalid("deadline study requires the exact frozen manifest").into());
    }
    let seed_ids = seeds(manifest, &format!("{}_seeds", split.name()))?;
    let families: Vec<Family> =
        serde_json::from_value(manifest[format!("{}_families", split.name())].clone())?;
    let sizes: Vec<u64> = serde_json::from_value(manifest["object_sizes_bytes"].clone())?;
    let estimates: Estimates = serde_json::from_value(manifest["estimates"].clone())?;
    let epoch: DateTime<Utc> = serde_json::from_value(manifest["evaluation_time"].clone())?;
    let cells = families.len() * sizes.len();
    fs::create_dir(output)?;
    save(&output.join("manifest.json"), manifest)?;
    let sources = json!({
        "manifest_default_bytes":hash(PLAN.as_bytes()),
        "manifest_canonical":hash(&serde_json::to_vec(manifest)?),
        "evaluator":hash(include_bytes!("../evaluation.rs")),
        "study":hash(include_bytes!("deadline.rs")),
        "selector":hash(include_bytes!("deadline/selector.rs")),
        "station":hash(include_bytes!("../../olm.rs")),
        "inventory":hash(include_bytes!("../inventory.rs")),
        "replay":hash(include_bytes!("../replay.rs")),
        "executable":hash(&fs::read(std::env::current_exe()?)?)
    });
    save(&output.join("source-hashes.json"), &sources)?;
    let mut worlds = fs::File::create_new(output.join("worlds.jsonl"))?;
    let mut cases = fs::File::create_new(output.join("cases.jsonl"))?;
    let mut overall: [Counts; 3] = Default::default();
    let mut breakdown = serde_json::Map::new();
    let mut differences = vec![[0i64; 2]; seed_ids.len()];
    for family in families {
        for &bytes in &sizes {
            let queue = Queue::new(
                &estimates,
                epoch,
                bytes,
                number(manifest, "deadline_ms")?,
                number(manifest, "session_limit_seconds")? * 1000,
                number(manifest, "observation_tick_ms")?,
            );
            let mut cell: [Counts; 3] = Default::default();
            for (&seed, delta) in seed_ids.iter().zip(&mut differences) {
                let world = family.world(seed, bytes);
                serde_json::to_writer(&mut worlds, &world)?;
                worlds.write_all(b"\n")?;
                let mut on_time = [0i64; 3];
                for (i, policy) in ARMS.iter().enumerate() {
                    let path = output
                        .join("raw")
                        .join(&world.family)
                        .join(seed.to_string())
                        .join(policy);
                    let case =
                        run_case(&world, policy, &path, epoch, manifest, Some(&queue)).await?;
                    on_time[i] = case.counts.deadline_local_client_transfers as i64;
                    overall[i].add(&case.counts);
                    cell[i].add(&case.counts);
                    serde_json::to_writer(&mut cases, &case)?;
                    cases.write_all(b"\n")?;
                }
                for (i, value) in delta.iter_mut().enumerate() {
                    *value += on_time[2] - on_time[i];
                }
            }
            breakdown.insert(format!("{}-{bytes}B", family.id), totals(&cell));
        }
    }
    let mut intervals = serde_json::Map::new();
    for (i, baseline) in POLICIES.iter().enumerate() {
        let per_seed: Vec<_> = differences
            .iter()
            .map(|d| d[i] as f64 / cells as f64)
            .collect();
        let (mean, lo, hi) = bootstrap(
            &per_seed,
            number(&manifest["uncertainty"], "resampling_seed")?,
        );
        intervals.insert((*baseline).to_owned(), json!({
            "mean_difference":mean, "ci95_lower":lo, "ci95_upper":hi, "seed_clusters":seed_ids.len()
        }));
    }
    let report = json!({
        "version":2, "experiment_id":manifest["experiment_id"], "split":split.name(),
        "scenario_triples":cells * seed_ids.len(), "policy_runs":cells * seed_ids.len() * ARMS.len(),
        "policies":totals(&overall), "families":breakdown,
        "candidate_minus_baseline_deadline_rate_per_offer":intervals,
        "uncertainty":manifest["uncertainty"], "source_hashes":sources,
        "evidence_hashes":{"worlds":hash(&fs::read(output.join("worlds.jsonl"))?),
                           "cases":hash(&fs::read(output.join("cases.jsonl"))?)},
        "scope":manifest["scope"]
    });
    save(&output.join("summary.json"), &report)?;
    Ok(report)
}

#[cfg(test)]
mod tests;
