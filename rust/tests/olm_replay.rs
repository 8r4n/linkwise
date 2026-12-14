use chrono::{TimeDelta, Utc};
use linkwise::{
    olm::{Error, Olm, Outcome, RankingInputs},
    radio::SimulatedRadio,
};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::{fs, path::PathBuf, sync::Arc, time::Duration};
use tempfile::TempDir;
use uuid::Uuid;

#[cfg(feature = "station-evaluation")]
#[path = "olm_replay/inventory_fallback.rs"]
mod inventory_fallback;

const ALPHA: &str = "ALPHA/VARA-HF/PUBLIC/7100000/7101500/500";
const BETA: &str = "BETA/VARA-HF/PUBLIC/7200000/7201500/500";

struct Fixture {
    directory: TempDir,
}
impl Fixture {
    fn new(kind: &str) -> Self {
        let f = Self {
            directory: tempfile::tempdir().unwrap(),
        };
        let now = Utc::now() - TimeDelta::seconds(2);
        f.write("station.json", &json!({"version":1,"inventory_path":"inventory.json","forecast_path":"forecast.json","journal_dir":"journal","refresh_seconds":1,"inventory_max_age_seconds":3600,"report_max_age_seconds":3600,"service_codes":["PUBLIC"],"dial_ranges":[{"min_hz":7000000,"max_hz":7300000}],"shadow":{"scenario_path":"scenario.json","prepare_seconds":6,"grant_seconds":2,"session_seconds":3,"cooldown_seconds":30,"switch_cost_bp":1000}}));
        let channel = |name, hz: u64| json!({"gateway":name,"protocol":"VARA-HF","service_code":"PUBLIC","dial_hz":hz,"center_hz":hz+1500,"bandwidth_hz":if kind=="no_route" {2300}else{500},"reported_at":now});
        f.write("inventory.json", &json!({"version":1,"source":"replay-test","as_of":now,"complete":true,"channels":[channel("ALPHA",7100000),channel("BETA",7200000)]}));
        let forecast = |channel_id, reliability_bp| json!({"channel_id":channel_id,"model":"VOACAP","model_revision":"pinned-1","inputs_id":"path-immutable-1","issued_at":now,"valid_from":now,"valid_until":now+TimeDelta::hours(1),"reliability_bp":reliability_bp});
        f.write(
            "forecast.json",
            &json!({"version":1,"forecasts":[forecast(ALPHA,7000),forecast(BETA,6000)]}),
        );
        f.write("scenario.json", &json!({"version":1,"channels":{ALPHA:{"duration_ms":5,"modem_connected":true,"client_transfer":false,"release_confirmed":true},BETA:{"duration_ms":5,"modem_connected":true,"client_transfer":true,"release_confirmed":true}}}));
        if kind == "wait" {
            fs::remove_file(f.path("inventory.json")).unwrap();
        }
        f
    }
    fn path(&self, name: &str) -> PathBuf {
        self.directory.path().join(name)
    }
    fn write(&self, name: &str, value: &Value) {
        fs::write(self.path(name), serde_json::to_vec(value).unwrap()).unwrap();
    }
    fn open(&self) -> Arc<Olm> {
        Olm::open(
            &self.path("station.json"),
            Some(Arc::new(SimulatedRadio::from_env())),
        )
        .unwrap()
    }
    fn modify_ranking(&self, id: Uuid, mutate: impl FnOnce(&mut Value)) {
        for entry in fs::read_dir(self.path("journal")).unwrap() {
            let path = entry.unwrap().path();
            if path.extension().and_then(|s| s.to_str()) != Some("json") {
                continue;
            }
            let mut record: Value = serde_json::from_slice(&fs::read(&path).unwrap()).unwrap();
            if record["event"]["type"] == "ranking"
                && record["event"]["data"]["id"] == id.to_string()
            {
                mutate(&mut record["event"]["data"]);
                fs::write(path, serde_json::to_vec(&record).unwrap()).unwrap();
                return;
            }
        }
        panic!("ranking not found");
    }
}
async fn rank(olm: &Olm) -> (Uuid, Value) {
    let page = serde_json::to_value(olm.rank(None, 0, 100).await.unwrap()).unwrap();
    (
        serde_json::from_value(page["ranking_id"].clone()).unwrap(),
        page,
    )
}

#[tokio::test]
async fn replay_recomputes_select_wait_and_no_route_after_source_and_profile_changes() {
    for action in ["select", "wait", "no_route"] {
        let f = Fixture::new(action);
        let olm = f.open();
        let (id, original) = rank(&olm).await;
        assert_eq!(original["decision"]["action"], action);
        let first = serde_json::to_value(olm.replay_ranking(id).await.unwrap()).unwrap();
        assert_eq!(first["status"], "matched");
        assert!(
            !serde_json::to_string(&first["inputs"])
                .unwrap()
                .contains(f.directory.path().to_str().unwrap())
        );
        drop(olm);
        let _ = fs::remove_file(f.path("inventory.json"));
        let _ = fs::remove_file(f.path("forecast.json"));
        let mut config: Value =
            serde_json::from_slice(&fs::read(f.path("station.json")).unwrap()).unwrap();
        config["shadow"]["switch_cost_bp"] = json!(777);
        f.write("station.json", &config);
        let restarted = f.open();
        let replay = serde_json::to_value(restarted.replay_ranking(id).await.unwrap()).unwrap();
        assert_eq!(replay["status"], "matched");
        assert_eq!(replay["matched"], true);
        assert_eq!(replay["recorded"], original);
        assert_eq!(replay["recomputed"], original);
        assert_eq!(replay["inputs_id"], first["inputs_id"]);
        assert!(matches!(
            restarted.rank(Some(id), 0, 100).await,
            Err(Error::Invalid(_))
        ));
        assert!(restarted.prepare(id, ALPHA).await.is_err());
    }
}

#[tokio::test(start_paused = true)]
async fn replay_keeps_cooldown_and_last_success_when_future_attempts_change_them() {
    let f = Fixture::new("select");
    let olm = f.open();
    let mut rankings = Vec::new();
    for channel in [BETA, ALPHA, BETA, BETA, BETA] {
        let (id, _) = rank(&olm).await;
        let p = olm.prepare(id, channel).await.unwrap();
        let g = olm.authorize(p.prepared_id).await.unwrap();
        let a = olm.start(p.prepared_id, g.grant_id).await.unwrap();
        tokio::time::advance(Duration::from_millis(10)).await;
        for _ in 0..20 {
            tokio::task::yield_now().await;
            if olm.attempt(a.attempt_id).await.unwrap().outcome != Outcome::Active {
                break;
            }
        }
        assert_ne!(
            olm.attempt(a.attempt_id).await.unwrap().outcome,
            Outcome::Active
        );
        let (rank_id, page) = rank(&olm).await;
        rankings.push((rank_id, page));
    }
    assert_eq!(rankings[0].1["entries"][0]["switching_penalty_bp"], 1000);
    assert!(
        rankings[1].1["entries"]
            .as_array()
            .unwrap()
            .iter()
            .any(|e| e["exclusions"] == json!(["previous_attempt_in_cooldown"]))
    );
    let last = rankings.last().unwrap().0;
    let capture = serde_json::to_value(olm.replay_ranking(last).await.unwrap()).unwrap();
    assert_eq!(
        capture["inputs"]["prior_attempts"]
            .as_array()
            .unwrap()
            .len(),
        2
    );
    drop(olm);
    let olm = f.open();
    for (id, page) in rankings {
        let replay = serde_json::to_value(olm.replay_ranking(id).await.unwrap()).unwrap();
        assert_eq!(replay["status"], "matched");
        assert_eq!(replay["recomputed"], page);
    }
}

#[tokio::test]
async fn replay_rejects_corrupted_inputs_and_detects_recorded_output_tampering() {
    let f = Fixture::new("select");
    let olm = f.open();
    let (id, _) = rank(&olm).await;
    drop(olm);
    f.modify_ranking(id, |r| {
        r["replay"]["inputs"]["evaluated_at"] = json!("2000-01-01T00:00:00Z")
    });
    let olm = f.open();
    assert!(matches!(
        olm.replay_ranking(id).await,
        Err(Error::Invalid("ranking input fingerprint mismatch"))
    ));
    drop(olm);
    let f = Fixture::new("select");
    let olm = f.open();
    let (id, _) = rank(&olm).await;
    drop(olm);
    f.modify_ranking(id, |r| r["entries"][0]["rank"] = json!(999));
    let olm = f.open();
    let replay = serde_json::to_value(olm.replay_ranking(id).await.unwrap()).unwrap();
    assert_eq!(replay["status"], "mismatch");
    assert_eq!(replay["matched"], false);
}

#[tokio::test]
async fn legacy_and_unavailable_implementation_are_explicit_not_false_replays() {
    for legacy in [true, false] {
        let f = Fixture::new("select");
        let olm = f.open();
        let (id, _) = rank(&olm).await;
        drop(olm);
        f.modify_ranking(id, |r| {
            if legacy {
                r.as_object_mut().unwrap().remove("replay");
            } else {
                r["replay"]["inputs"]["version"] = json!(2);
                let input: RankingInputs =
                    serde_json::from_value(r["replay"]["inputs"].clone()).unwrap();
                r["replay"]["inputs_id"] = json!(format!(
                    "{:x}",
                    Sha256::digest(serde_json::to_vec(&input).unwrap())
                ));
            }
        });
        let olm = f.open();
        let replay = serde_json::to_value(olm.replay_ranking(id).await.unwrap()).unwrap();
        assert_eq!(replay["status"], "unavailable");
        assert!(replay["matched"].is_null());
        assert_eq!(
            replay["reason"],
            if legacy {
                "legacy_ranking_has_no_frozen_inputs"
            } else {
                "ranking_implementation_version_unavailable"
            }
        );
    }
}

#[cfg(feature = "station-evaluation")]
#[tokio::test(start_paused = true)]
async fn evaluator_clock_advances_all_observations_and_rejects_non_scripted_profiles() {
    let f = Fixture::new("select");
    let epoch = Utc::now();
    let olm = Olm::open_for_evaluation(
        &f.path("station.json"),
        Arc::new(SimulatedRadio::from_env()),
        epoch,
    )
    .unwrap();
    let (_, first) = rank(&olm).await;
    tokio::time::advance(Duration::from_secs(2)).await;
    let (_, second) = rank(&olm).await;
    let first: chrono::DateTime<Utc> =
        serde_json::from_value(first["evaluated_at"].clone()).unwrap();
    let second: chrono::DateTime<Utc> =
        serde_json::from_value(second["evaluated_at"].clone()).unwrap();
    assert_eq!(second - first, TimeDelta::seconds(2));
    drop(olm);
    let mut config: Value =
        serde_json::from_slice(&fs::read(f.path("station.json")).unwrap()).unwrap();
    config["shadow"] = Value::Null;
    f.write("station.json", &config);
    assert!(matches!(
        Olm::open_for_evaluation(
            &f.path("station.json"),
            Arc::new(SimulatedRadio::from_env()),
            epoch
        ),
        Err(Error::Denied(_))
    ));
}

#[tokio::test]
async fn replay_scopes_forecast_values_but_preserves_full_source_validation() {
    #[derive(serde::Serialize)]
    struct SourceDocument {
        version: u8,
        forecasts: Vec<linkwise::olm::Forecast>,
    }
    for invalid in [false, true] {
        let fixture = Fixture::new("select");
        let mut source: Value =
            serde_json::from_slice(&fs::read(fixture.path("forecast.json")).unwrap()).unwrap();
        let mut unrelated = source["forecasts"][0].clone();
        unrelated["channel_id"] = json!("SECRET/VARA-HF/PRIVATE/7300000/7301500/500");
        unrelated["inputs_id"] = json!("private-never-visible");
        if invalid {
            unrelated["model"] = json!("unsupported-private-model");
        }
        source["forecasts"].as_array_mut().unwrap().push(unrelated);
        fixture.write("forecast.json", &source);
        let document = SourceDocument {
            version: 1,
            forecasts: serde_json::from_value(source["forecasts"].clone()).unwrap(),
        };
        let source_id = format!(
            "{:x}",
            Sha256::digest(serde_json::to_vec(&document).unwrap())
        );
        let service = fixture.open();
        let (id, page) = rank(&service).await;
        let result = serde_json::to_value(service.replay_ranking(id).await.unwrap()).unwrap();
        assert_eq!(result["status"], "matched");
        assert_eq!(result["inputs"]["forecast_source_document_id"], source_id);
        assert_ne!(result["inputs"]["forecast_document_id"], source_id);
        assert_eq!(
            result["inputs"]["forecast_document"]["forecasts"]
                .as_array()
                .unwrap()
                .len(),
            2
        );
        let public_inputs = serde_json::to_string(&result["inputs"]).unwrap();
        assert!(
            !public_inputs.contains("SECRET") && !public_inputs.contains("private-never-visible")
        );
        if invalid {
            assert_eq!(page["forecast_warning"], "invalid forecast");
            assert!(
                page["entries"]
                    .as_array()
                    .unwrap()
                    .iter()
                    .all(|entry| entry["utility_bp"].is_null())
            );
        } else {
            assert!(page["forecast_warning"].is_null());
        }
        drop(service);
        fs::remove_file(fixture.path("forecast.json")).unwrap();
        let restarted = fixture.open();
        let replay = serde_json::to_value(restarted.replay_ranking(id).await.unwrap()).unwrap();
        assert_eq!(replay["status"], "matched");
        assert_eq!(replay["recomputed"], page);
    }
}
