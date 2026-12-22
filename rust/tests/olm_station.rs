use chrono::{TimeDelta, Utc};
use linkwise::{
    olm::{Attempt, Error, InventorySummary, Olm, Outcome},
    radio::{ControlValue, RadioControlPort, SimulatedRadio},
};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::{
    fs,
    io::{BufRead, BufReader, Write},
    path::{Path, PathBuf},
    process::{Child, Command, Stdio},
    sync::{Arc, mpsc},
    thread,
    time::{Duration, Instant},
};
use tempfile::TempDir;
use uuid::Uuid;

const ALPHA: &str = "ALPHA/VARA-HF/PUBLIC/7100000/7101500/500";
const BETA: &str = "BETA/VARA-HF/PUBLIC/7200000/7201500/500";

struct Fixture {
    directory: TempDir,
    inventory: Value,
}

impl Fixture {
    fn new(scenario: Value) -> Self {
        let directory = tempfile::tempdir().unwrap();
        let as_of = Utc::now() - TimeDelta::seconds(5);
        let channel = |gateway, dial_hz: u64| {
            json!({
                "gateway": gateway,
                "protocol": "VARA-HF",
                "service_code": "PUBLIC",
                "dial_hz": dial_hz,
                "center_hz": dial_hz + 1500,
                "bandwidth_hz": 500,
                "reported_at": as_of,
            })
        };
        let inventory = json!({
            "version": 1,
            "source": "station test inventory",
            "as_of": as_of,
            "complete": true,
            "channels": [channel("BETA", 7_200_000), channel("ALPHA", 7_100_000)],
        });
        let forecast = |channel_id, reliability_bp| {
            json!({
                "channel_id": channel_id,
                "model": "VOACAP",
                "model_revision": "test-1",
                "inputs_id": "station-test-path",
                "issued_at": as_of,
                "valid_from": as_of,
                "valid_until": as_of + TimeDelta::hours(1),
                "reliability_bp": reliability_bp,
            })
        };
        let fixture = Self {
            directory,
            inventory,
        };
        fixture.write("inventory.json", &fixture.inventory);
        fixture.write(
            "forecast.json",
            &json!({ "version": 1, "forecasts": [forecast(BETA, 6200), forecast(ALPHA, 7800)] }),
        );
        fixture.write(
            "scenario.json",
            &json!({ "version": 1, "channels": scenario }),
        );
        fixture.write(
            "station.json",
            &json!({
                "version": 1,
                "inventory_path": "inventory.json",
                "forecast_path": "forecast.json",
                "journal_dir": "journal",
                "refresh_seconds": 15,
                "inventory_max_age_seconds": 3600,
                "report_max_age_seconds": 3600,
                "service_codes": ["PUBLIC"],
                "dial_ranges": [{ "min_hz": 7_000_000, "max_hz": 7_300_000 }],
                "shadow": {
                    "scenario_path": "scenario.json",
                    "prepare_seconds": 6,
                    "grant_seconds": 2,
                    "session_seconds": 3,
                    "cooldown_seconds": 30,
                    "switch_cost_bp": 200,
                },
            }),
        );
        fixture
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
}

fn simulated_result(duration_ms: u32, release_confirmed: bool) -> Value {
    json!({
        "duration_ms": duration_ms,
        "modem_connected": true,
        "client_transfer": true,
        "release_confirmed": release_confirmed,
    })
}

async fn rank(olm: &Olm) -> (Uuid, Value) {
    let result = serde_json::to_value(olm.rank(None, 0, 100).await.unwrap()).unwrap();
    let id = serde_json::from_value(result["ranking_id"].clone()).unwrap();
    (id, result)
}

async fn start(olm: &Arc<Olm>, channel: &str) -> Attempt {
    let (ranking, _) = rank(olm).await;
    let prepared = olm.prepare(ranking, channel).await.unwrap();
    let grant = olm.authorize(prepared.prepared_id).await.unwrap();
    olm.start(prepared.prepared_id, grant.grant_id)
        .await
        .unwrap()
}

async fn terminal(olm: &Olm, attempt_id: Uuid, elapsed: Duration) -> Attempt {
    tokio::time::advance(elapsed).await;
    tokio::time::timeout(Duration::from_millis(50), async {
        loop {
            let attempt = olm.attempt(attempt_id).await.unwrap();
            if attempt.outcome != Outcome::Active {
                return attempt;
            }
            tokio::time::sleep(Duration::from_millis(1)).await;
        }
    })
    .await
    .expect("the simulated attempt should reach a terminal state")
}

#[tokio::test]
async fn ranking_deduplicates_and_keeps_last_complete_snapshot_when_refresh_fails() {
    let fixture = Fixture::new(json!({}));
    let mut inventory = fixture.inventory.clone();
    let original = inventory["channels"][1].clone();
    let mut alternate = original.clone();
    alternate["dial_hz"] = json!(7_151_000);
    alternate["center_hz"] = json!(7_152_500);
    let mut unavailable = alternate.clone();
    unavailable["gateway"] = json!("CHARLIE");
    unavailable["dial_hz"] = Value::Null;
    unavailable["reported_at"] = Value::Null;
    inventory["channels"]
        .as_array_mut()
        .unwrap()
        .extend([original, alternate, unavailable]);
    fixture.write("inventory.json", &inventory);
    let olm = fixture.open();

    let summary = olm.refresh().await.unwrap();
    assert_eq!(summary.known_gateways, Some(3));
    assert_eq!(summary.known_channels, Some(4));
    assert_eq!(summary.freshly_reported_gateways, Some(2));
    assert_eq!(summary.eligible_channels, Some(3));
    assert!(!summary.stale);
    let (ranking, page) = rank(&olm).await;
    assert_eq!(page["snapshot_id"], json!(summary.snapshot_id));
    assert_eq!(
        page["decision"],
        json!({"action": "select", "channel_id": ALPHA})
    );
    assert_eq!(
        page["entries"][0]["forecast"]["inputs_id"],
        "station-test-path"
    );
    assert_eq!(page["entries"][0]["utility_bp"], 7800);
    assert_eq!(page["entries"][1]["channel_id"], BETA);
    assert!(page["entries"][2]["utility_bp"].is_null());
    assert_eq!(
        page["entries"][3]["exclusions"],
        json!(["report_unknown_or_stale", "dial_frequency_unknown"]),
    );
    assert!(page["entries"][3]["rank"].is_null());

    inventory["channels"].as_array_mut().unwrap().reverse();
    fixture.write("inventory.json", &inventory);
    let (_, reordered) = rank(&olm).await;
    assert_eq!(reordered["snapshot_id"], page["snapshot_id"]);
    assert_eq!(reordered["entries"], page["entries"]);

    let mut partial = inventory.clone();
    partial["complete"] = json!(false);
    partial["channels"] = json!([]);
    fixture.write("inventory.json", &partial);
    let summary = olm.refresh().await.unwrap();
    assert!(summary.stale);
    assert!(summary.refresh_error.is_some());
    assert_eq!(summary.known_channels, Some(4));
    assert_eq!(summary.eligible_channels, Some(0));
    let (_, waiting) = rank(&olm).await;
    assert_eq!(waiting["snapshot_id"], page["snapshot_id"]);
    assert_eq!(waiting["decision"]["action"], "wait");
    let old_page = serde_json::to_value(olm.rank(Some(ranking), 1, 1).await.unwrap()).unwrap();
    assert_eq!(old_page["entries"], json!([page["entries"][1]]));
    assert!(matches!(
        olm.prepare(ranking, ALPHA).await,
        Err(Error::Denied(_))
    ));

    drop(olm);
    let olm = fixture.open();
    let failed = olm.inventory().await;
    assert!(failed.stale);
    assert!(failed.refresh_error.is_some());
    assert_eq!(failed.known_channels, Some(4));
    let replayed = serde_json::to_value(olm.rank(Some(ranking), 1, 1).await.unwrap()).unwrap();
    assert_eq!(replayed, old_page);

    fixture.write("inventory.json", &inventory);
    let recovered = olm.refresh().await.unwrap();
    assert!(!recovered.stale);
    assert!(recovered.refresh_error.is_none());
    assert_eq!(recovered.eligible_channels, Some(3));

    drop(olm);
    fs::remove_file(fixture.path("inventory.json")).unwrap();
    let reopened = fixture.open();
    let disk_snapshot = reopened.refresh().await.unwrap();
    assert_eq!(disk_snapshot.snapshot_id, recovered.snapshot_id);
    assert!(disk_snapshot.stale);
    assert!(disk_snapshot.refresh_error.is_some());
    assert_eq!(disk_snapshot.known_channels, Some(4));
    assert_eq!(disk_snapshot.eligible_channels, Some(0));
}

#[tokio::test(start_paused = true)]
async fn scheduled_refresh_preserves_snapshot_and_recovers_from_invalid_import() {
    async fn inventory_when(
        olm: &Olm,
        ready: impl Fn(&InventorySummary) -> bool,
    ) -> InventorySummary {
        tokio::time::timeout(Duration::from_millis(50), async {
            loop {
                let summary = olm.inventory().await;
                if ready(&summary) {
                    return summary;
                }
                tokio::time::sleep(Duration::from_millis(1)).await;
            }
        })
        .await
        .expect("scheduler must publish the expected inventory state")
    }

    let fixture = Fixture::new(json!({}));
    let olm = fixture.open();
    let refresh = olm.start_refresh();
    let first = inventory_when(&olm, |summary| !summary.stale).await;
    assert_eq!(first.known_channels, Some(2));
    assert_eq!(first.eligible_channels, Some(2));

    fs::write(fixture.path("inventory.json"), b"{").unwrap();
    tokio::time::advance(Duration::from_secs(15)).await;
    let failed = inventory_when(&olm, |summary| summary.refresh_error.is_some()).await;
    assert_eq!(failed.snapshot_id, first.snapshot_id);
    assert!(failed.stale);
    assert_eq!(failed.known_channels, Some(2));
    assert_eq!(failed.eligible_channels, Some(0));

    fixture.write("inventory.json", &fixture.inventory);
    tokio::time::advance(Duration::from_secs(15)).await;
    let recovered = inventory_when(&olm, |summary| !summary.stale).await;
    assert_eq!(recovered.snapshot_id, first.snapshot_id);
    assert_eq!(recovered.eligible_channels, Some(2));
    assert!(recovered.refresh_error.is_none());
    refresh.abort();
    assert!(refresh.await.unwrap_err().is_cancelled());
}

#[tokio::test(start_paused = true)]
async fn one_use_grant_serializes_attempt_and_preserves_distinct_outcomes() {
    let fixture = Fixture::new(json!({ (ALPHA): simulated_result(250, true) }));
    let olm = fixture.open();
    assert!(matches!(
        Olm::open(
            &fixture.path("station.json"),
            Some(Arc::new(SimulatedRadio::from_env()))
        ),
        Err(Error::Busy(_)),
    ));
    let (ranking, _) = rank(&olm).await;
    let prepared = olm.prepare(ranking, ALPHA).await.unwrap();
    assert!(matches!(
        olm.prepare(ranking, BETA).await,
        Err(Error::Busy(_))
    ));
    let grant = olm.authorize(prepared.prepared_id).await.unwrap();
    assert_eq!(
        olm.authorize(prepared.prepared_id).await.unwrap().grant_id,
        grant.grant_id
    );
    assert!(matches!(
        olm.start(prepared.prepared_id, Uuid::new_v4()).await,
        Err(Error::Denied(_))
    ));

    let active = olm
        .start(prepared.prepared_id, grant.grant_id)
        .await
        .unwrap();
    assert_eq!(active.outcome, Outcome::Active);
    assert!(active.simulated);
    assert!(active.ended_at.is_none());
    assert!(active.release_confirmed.is_none());
    let repeated = olm
        .start(prepared.prepared_id, grant.grant_id)
        .await
        .unwrap();
    assert_eq!(repeated.attempt_id, active.attempt_id);
    assert_eq!(repeated.outcome, Outcome::Active);
    assert!(matches!(
        olm.prepare(ranking, BETA).await,
        Err(Error::Busy(_))
    ));

    let completed = terminal(&olm, active.attempt_id, Duration::from_millis(250)).await;
    assert_eq!(completed.outcome, Outcome::Completed);
    assert_eq!(completed.modem_connected, Some(true));
    assert_eq!(completed.client_transfer, Some(true));
    assert_eq!(completed.release_confirmed, Some(true));
    assert!(completed.cms_accepted.is_none());
    assert!(completed.recipient_delivered.is_none());
    assert!(matches!(
        olm.authorize(prepared.prepared_id).await,
        Err(Error::Denied(_))
    ));
    let repeated = olm
        .start(prepared.prepared_id, grant.grant_id)
        .await
        .unwrap();
    assert_eq!(repeated.attempt_id, completed.attempt_id);
    assert_eq!(repeated.outcome, Outcome::Completed);

    let other = start(&olm, BETA).await;
    assert_ne!(other.attempt_id, completed.attempt_id);
    assert_eq!(
        olm.abort(other.attempt_id).await.unwrap().outcome,
        Outcome::Aborted
    );
    assert_eq!(
        olm.abort(other.attempt_id).await.unwrap().outcome,
        Outcome::Aborted
    );
    let since = Utc::now() - TimeDelta::hours(1);
    let history = olm.history(since, 10).await;
    assert_eq!(history.len(), 2);
    assert_eq!(history[0].attempt_id, other.attempt_id);
    assert_eq!(history[1].attempt_id, completed.attempt_id);
    let metrics = olm.metrics(since).await;
    assert!(metrics.simulated);
    assert_eq!(metrics.attempted, 2);
    assert_eq!(metrics.modem_connected, 1);
    assert_eq!(metrics.modem_outcome_known, 1);
    assert_eq!(metrics.client_transfer_confirmed, 1);
    assert_eq!(metrics.client_outcome_known, 1);
    olm.shutdown().await.unwrap();
}

#[tokio::test(start_paused = true)]
async fn changed_readback_and_expired_grant_cannot_start_and_timeout_cools_down() {
    let fixture = Fixture::new(json!({ (BETA): simulated_result(8000, true) }));
    let radio = Arc::new(SimulatedRadio::from_env());
    let olm = Olm::open(&fixture.path("station.json"), Some(radio.clone())).unwrap();
    let (ranking, _) = rank(&olm).await;
    let prepared = olm.prepare(ranking, ALPHA).await.unwrap();
    let grant = olm.authorize(prepared.prepared_id).await.unwrap();
    radio
        .set_control(
            "frequency_hz",
            ControlValue::FrequencyHz(7_150_000),
            Some(prepared.state_revision),
        )
        .await
        .unwrap();
    assert!(matches!(
        olm.start(prepared.prepared_id, grant.grant_id).await,
        Err(Error::Denied(_))
    ));

    tokio::time::advance(Duration::from_secs(6)).await;
    let prepared = olm.prepare(ranking, BETA).await.unwrap();
    let grant = olm.authorize(prepared.prepared_id).await.unwrap();
    tokio::time::advance(Duration::from_secs(2)).await;
    assert!(matches!(
        olm.start(prepared.prepared_id, grant.grant_id).await,
        Err(Error::Denied(_))
    ));
    assert!(matches!(
        olm.authorize(prepared.prepared_id).await,
        Err(Error::Denied(_))
    ));

    tokio::time::advance(Duration::from_secs(4)).await;
    let active = start(&olm, BETA).await;
    let finished = terminal(&olm, active.attempt_id, Duration::from_secs(3)).await;
    assert_eq!(finished.outcome, Outcome::TimedOut);
    assert_eq!(finished.release_confirmed, Some(true));
    assert!(finished.modem_connected.is_none());
    assert!(finished.client_transfer.is_none());
    let (ranking, page) = rank(&olm).await;
    assert_eq!(
        page["entries"][1]["exclusions"],
        json!(["previous_attempt_in_cooldown"])
    );
    assert!(matches!(
        olm.prepare(ranking, BETA).await,
        Err(Error::Denied(_))
    ));
}

#[tokio::test(start_paused = true)]
async fn release_unconfirmed_inhibits_station_until_simulated_restart() {
    let fixture = Fixture::new(json!({ (ALPHA): simulated_result(10, false) }));
    let olm = fixture.open();
    let active = start(&olm, ALPHA).await;
    let finished = terminal(&olm, active.attempt_id, Duration::from_millis(10)).await;
    assert_eq!(finished.outcome, Outcome::ReleaseUnconfirmed);
    assert_eq!(finished.release_confirmed, Some(false));
    let (ranking, _) = rank(&olm).await;
    assert!(matches!(
        olm.prepare(ranking, BETA).await,
        Err(Error::Denied("station is inhibited"))
    ));
    assert_eq!(
        olm.abort(active.attempt_id).await.unwrap().outcome,
        Outcome::ReleaseUnconfirmed
    );
    olm.shutdown().await.unwrap();
    olm.shutdown().await.unwrap();
    // A published terminal attempt must also leave no worker retaining the
    // station manager and its exclusive journal lock after shutdown returns.
    assert_eq!(Arc::strong_count(&olm), 1);
    drop(olm);

    let restarted = fixture.open();
    assert_eq!(
        restarted.attempt(active.attempt_id).await.unwrap().outcome,
        Outcome::ReleaseUnconfirmed
    );
    let (ranking, _) = rank(&restarted).await;
    assert!(restarted.prepare(ranking, BETA).await.is_ok());
    restarted.shutdown().await.unwrap();
}

#[test]
fn restart_marks_open_attempt_interrupted_and_does_not_restore_grants() {
    let fixture = Fixture::new(json!({}));
    let runtime = || {
        tokio::runtime::Builder::new_current_thread()
            .enable_all()
            .start_paused(true)
            .build()
            .unwrap()
    };
    let before = runtime();
    let (prepared_id, grant_id, attempt_id, scenario_id) = before.block_on(async {
        let olm = fixture.open();
        let (ranking, _) = rank(&olm).await;
        let prepare = olm.prepare(ranking, ALPHA).await.unwrap();
        let grant = olm.authorize(prepare.prepared_id).await.unwrap();
        let attempt = olm
            .start(prepare.prepared_id, grant.grant_id)
            .await
            .unwrap();
        assert_eq!(attempt.outcome, Outcome::Active);
        (
            prepare.prepared_id,
            grant.grant_id,
            attempt.attempt_id,
            attempt.scenario_id,
        )
    });
    drop(before);
    fixture.write(
        "scenario.json",
        &json!({ "version": 1, "channels": { (BETA): simulated_result(150, true) } }),
    );

    let (unused_preparation, unused_grant) = runtime().block_on(async {
        let olm = fixture.open();
        let attempt = olm.attempt(attempt_id).await.unwrap();
        assert_eq!(attempt.outcome, Outcome::Interrupted);
        assert_eq!(attempt.scenario_id, scenario_id);
        assert!(attempt.ended_at.is_some());
        assert!(attempt.release_confirmed.is_none());
        let repeated = olm.start(prepared_id, grant_id).await.unwrap();
        assert_eq!(repeated.attempt_id, attempt_id);
        assert_eq!(repeated.outcome, Outcome::Interrupted);
        assert!(matches!(
            olm.start(prepared_id, Uuid::new_v4()).await,
            Err(Error::Denied(_))
        ));
        assert!(matches!(
            olm.authorize(prepared_id).await,
            Err(Error::Denied(_))
        ));
        let (ranking, _) = rank(&olm).await;
        let prepared = olm.prepare(ranking, BETA).await.unwrap();
        let grant = olm.authorize(prepared.prepared_id).await.unwrap();
        (prepared.prepared_id, grant.grant_id)
    });

    runtime().block_on(async {
        let olm = fixture.open();
        assert!(matches!(
            olm.start(unused_preparation, unused_grant).await,
            Err(Error::Denied(_))
        ));
        assert!(matches!(
            olm.authorize(unused_preparation).await,
            Err(Error::Denied(_))
        ));
        let active = start(&olm, BETA).await;
        assert_ne!(active.scenario_id, scenario_id);
        olm.shutdown().await.unwrap();
        assert_eq!(
            olm.attempt(active.attempt_id).await.unwrap().outcome,
            Outcome::Aborted
        );
    });
}

struct Mcp {
    child: Child,
    stdout: mpsc::Receiver<String>,
    id: u64,
}

impl Mcp {
    fn start(fixture: &Fixture) -> Self {
        Self::start_with_binary(fixture, Path::new(env!("CARGO_BIN_EXE_linkwise")))
    }

    fn start_with_binary(fixture: &Fixture, binary: &Path) -> Self {
        let process_temp = fixture.path("process-temp");
        fs::create_dir_all(&process_temp).unwrap();
        let mut command = Command::new(binary);
        command
            .env("LINKWISE_RADIO_BACKEND", "simulated")
            .env("LINKWISE_OLM_CONFIG", fixture.path("station.json"))
            .env("LINKWISE_AUDIT_PATH", fixture.path("radio.jsonl"))
            .env("TMPDIR", &process_temp)
            .env("TEMP", &process_temp)
            .env("TMP", &process_temp);
        Self::spawn(command)
    }

    fn bench(fixture: &Fixture) -> Self {
        Self::bench_scenario(fixture, "normal")
    }

    fn bench_scenario(fixture: &Fixture, scenario: &str) -> Self {
        let mut command = Command::new(env!("CARGO_BIN_EXE_linkwise"));
        command
            .env_remove("LINKWISE_OLM_CONFIG")
            .env("LINKWISE_RADIO_BACKEND", "simulated-bench")
            .env("LINKWISE_BENCH_SCENARIO", scenario)
            .env("LINKWISE_AUDIT_PATH", fixture.path("bench.jsonl"));
        let mut server = Self::spawn(command);
        server.initialize();
        server
    }

    fn spawn(mut command: Command) -> Self {
        let mut child = command
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .spawn()
            .unwrap();
        let (sender, stdout) = mpsc::channel();
        let stream = BufReader::new(child.stdout.take().unwrap());
        thread::spawn(move || {
            for line in stream.lines().map_while(Result::ok) {
                if sender.send(line).is_err() {
                    break;
                }
            }
        });
        Self {
            child,
            stdout,
            id: 0,
        }
    }

    fn send(&mut self, message: Value) {
        let stdin = self.child.stdin.as_mut().unwrap();
        writeln!(stdin, "{message}").unwrap();
        stdin.flush().unwrap();
    }

    fn request(&mut self, method: &str, params: Value) -> Value {
        self.id += 1;
        self.send(json!({"jsonrpc": "2.0", "id": self.id, "method": method, "params": params}));
        let deadline = Instant::now() + Duration::from_secs(5);
        loop {
            let line = self
                .stdout
                .recv_timeout(deadline.saturating_duration_since(Instant::now()))
                .expect(method);
            let reply: Value = serde_json::from_str(&line).unwrap();
            if reply["id"] == self.id {
                assert!(reply["error"].is_null(), "{method}: {reply}");
                return reply["result"].clone();
            }
        }
    }

    fn tool(&mut self, name: &str, arguments: Value, status: &str) -> Value {
        let reply = self.request("tools/call", json!({"name": name, "arguments": arguments}));
        let result: Value = if let Some(value) = reply.get("structuredContent") {
            value.clone()
        } else {
            serde_json::from_str(reply["content"][0]["text"].as_str().unwrap()).unwrap()
        };
        assert_eq!(result["status"], status, "{name}: {result}");
        result["data"].clone()
    }

    fn initialize(&mut self) {
        let initialized = self.request(
            "initialize",
            json!({
                "protocolVersion": "2025-06-18", "capabilities": {},
                "clientInfo": { "name": "station-integration-test", "version": "1" },
            }),
        );
        assert_eq!(initialized["protocolVersion"], "2025-06-18");
        self.send(json!({"jsonrpc": "2.0", "method": "notifications/initialized"}));
    }

    fn start_attempt(&mut self, channel_id: &str) -> (Value, Value) {
        let ranking = self.tool("link_rank_gateways", json!({}), "ok");
        assert_eq!(ranking["decision"]["channel_id"], channel_id);
        let prepared = self.tool(
            "link_prepare_candidate",
            json!({"ranking_id": ranking["ranking_id"], "channel_id": channel_id}),
            "ok",
        );
        let grant = self.tool(
            "link_request_session_authorization",
            json!({"prepared_id": prepared["prepared_id"]}),
            "ok",
        );
        let ids = json!({"prepared_id": prepared["prepared_id"], "grant_id": grant["grant_id"]});
        let active = self.tool("link_start_session", ids.clone(), "ok");
        assert_eq!(active["outcome"], "active");
        (active, ids)
    }

    fn terminal_attempt(&mut self, id: &Value, limit: Duration) -> Value {
        let deadline = Instant::now() + limit;
        loop {
            let attempt = self.tool("link_get_session", json!({"attempt_id": id}), "ok");
            if attempt["outcome"] != "active" {
                return attempt;
            }
            assert!(Instant::now() < deadline, "shadow attempt did not finish");
            thread::sleep(Duration::from_millis(25));
        }
    }

    fn close(&mut self) {
        drop(self.child.stdin.take());
        let deadline = Instant::now() + Duration::from_secs(5);
        loop {
            if let Some(status) = self.child.try_wait().unwrap() {
                assert!(status.success(), "MCP process returned {status}");
                return;
            }
            assert!(
                Instant::now() < deadline,
                "MCP did not close after stdin EOF"
            );
            thread::sleep(Duration::from_millis(10));
        }
    }
}

impl Drop for Mcp {
    fn drop(&mut self) {
        drop(self.child.stdin.take());
        let deadline = Instant::now() + Duration::from_secs(2);
        while matches!(self.child.try_wait(), Ok(None)) && Instant::now() < deadline {
            thread::sleep(Duration::from_millis(10));
        }
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}

#[test]
fn stdio_mcp_recomputes_a_retained_ranking_across_profile_changes() {
    let fixture = Fixture::new(json!({}));
    let mut mcp = Mcp::start(&fixture);
    mcp.initialize();
    let listing = mcp.request("tools/list", json!({}));
    let replay_tool = listing["tools"]
        .as_array()
        .unwrap()
        .iter()
        .find(|tool| tool["name"] == "link_replay_ranking")
        .expect("historical replay must be discoverable");
    assert_eq!(replay_tool["annotations"]["readOnlyHint"], true);
    assert!(!listing["tools"].as_array().unwrap().iter().any(|tool| {
        tool["name"]
            .as_str()
            .unwrap_or_default()
            .contains("evaluation")
    }));
    let ranking = mcp.tool("link_rank_gateways", json!({}), "ok");
    let id = ranking["ranking_id"].clone();
    let original_profile = ranking["profile_id"].clone();
    mcp.close();

    // The new profile and unavailable current provider file must not alter
    // the old decision, or make its historical handle executable now.
    let mut config: Value =
        serde_json::from_slice(&fs::read(fixture.path("station.json")).unwrap()).unwrap();
    config["report_max_age_seconds"] = json!(3599);
    fixture.write("station.json", &config);
    fs::remove_file(fixture.path("forecast.json")).unwrap();
    let mut restarted = Mcp::start(&fixture);
    restarted.initialize();
    let status = restarted.tool("link_get_status", json!({}), "ok");
    assert_ne!(status["profile_id"], original_profile);
    let replay = restarted.tool("link_replay_ranking", json!({"ranking_id": id}), "ok");
    assert_eq!(replay["status"], "matched");
    assert_eq!(replay["matched"], true);
    assert_eq!(replay["profile_id"], original_profile);
    assert_eq!(replay["recomputed"]["decision"], ranking["decision"]);
    assert_eq!(replay["recomputed"]["entries"], ranking["entries"]);
    restarted.tool(
        "link_prepare_candidate",
        json!({"ranking_id": id, "channel_id": ALPHA}),
        "invalid_request",
    );
    restarted.tool(
        "link_replay_ranking",
        json!({"ranking_id": "invalid-uuid"}),
        "invalid_request",
    );
    restarted.close();
}

#[test]
fn stdio_mcp_runs_a_shadow_session_with_radio_controls_gated() {
    let fixture = Fixture::new(json!({ (ALPHA): simulated_result(150, true) }));
    let mut mcp = Mcp::start(&fixture);
    mcp.initialize();
    let listing = mcp.request("tools/list", json!({}));
    assert!(
        listing["tools"]
            .as_array()
            .unwrap()
            .iter()
            .any(|tool| tool["name"] == "link_start_session")
    );

    let inventory = mcp.tool("winlink_refresh_inventory", json!({}), "ok");
    assert_eq!(inventory["eligible_channels"], 2);
    let summary = mcp.tool("winlink_get_inventory_summary", json!({}), "ok");
    assert_eq!(summary["eligible_channels"], 2);
    let channels = mcp.tool(
        "winlink_get_gateway_channels",
        json!({"gateway":"ALPHA"}),
        "ok",
    );
    assert_eq!(channels["channels"].as_array().unwrap().len(), 1);
    assert_eq!(mcp.tool("link_get_status", json!({}), "ok")["shadow"], true);
    let rank = mcp.tool("link_rank_gateways", json!({}), "ok");
    assert_eq!(rank["decision"]["channel_id"], ALPHA);
    let prepared = mcp.tool(
        "link_prepare_candidate",
        json!({"ranking_id": rank["ranking_id"], "channel_id": ALPHA}),
        "ok",
    );
    mcp.tool(
        "radio_set_control",
        json!({
            "control_id": "frequency_hz", "value": { "type": "frequency_hz", "value": 7_000_000 },
        }),
        "denied",
    );
    let grant = mcp.tool(
        "link_request_session_authorization",
        json!({"prepared_id": prepared["prepared_id"]}),
        "ok",
    );
    let ids = json!({"prepared_id": prepared["prepared_id"], "grant_id": grant["grant_id"]});
    let active = mcp.tool("link_start_session", ids.clone(), "ok");
    assert_eq!(active["outcome"], "active");
    assert_eq!(
        mcp.tool("link_start_session", ids, "ok")["attempt_id"],
        active["attempt_id"]
    );
    mcp.tool("radio_ptt_request", json!({"action": "key_up"}), "denied");
    assert_eq!(
        mcp.tool("radio_ptt_request", json!({"action": "key_down"}), "ok")["release_confirmed"],
        true
    );

    let final_attempt = mcp.terminal_attempt(&active["attempt_id"], Duration::from_secs(5));
    assert_eq!(final_attempt["outcome"], "completed");
    assert_eq!(final_attempt["client_transfer"], true);
    assert!(final_attempt["cms_accepted"].is_null());
    let history = mcp.tool("link_get_history", json!({"window_seconds": 60}), "ok");
    assert_eq!(history[0]["attempt_id"], active["attempt_id"]);
    let metrics = mcp.tool("link_get_metrics", json!({"window_seconds": 60}), "ok");
    assert_eq!(metrics["attempted"], 1);
    assert_eq!(metrics["client_transfer_confirmed"], 1);
    mcp.close();
}

fn managed_test_binaries() -> (PathBuf, PathBuf) {
    match (
        std::env::var_os("LINKWISE_STATION_TEST_CLI"),
        std::env::var_os("LINKWISE_STATION_TEST_MODEMD"),
    ) {
        (None, None) => (
            env!("CARGO_BIN_EXE_linkwise").into(),
            env!("CARGO_BIN_EXE_linkwise-modemd").into(),
        ),
        (Some(cli), Some(modem)) => {
            let (cli, modem) = (PathBuf::from(cli), PathBuf::from(modem));
            assert!(
                cfg!(all(
                    target_os = "linux",
                    any(target_arch = "aarch64", target_arch = "x86_64")
                )) && cli == Path::new("/usr/bin/linkwise")
                    && modem == Path::new("/usr/bin/linkwise-modemd"),
                "installed overrides require /usr/bin/linkwise and /usr/bin/linkwise-modemd on ARM64 or x86-64 Linux"
            );
            assert!(
                cli.is_file() && modem.is_file(),
                "installed executables are missing"
            );
            (cli, modem)
        }
        _ => panic!("set both LINKWISE_STATION_TEST_CLI and LINKWISE_STATION_TEST_MODEMD"),
    }
}

#[test]
#[ignore = "requires LINKWISE_BW500_PROFILE pointing to the reference waveform profile"]
fn managed_virtual_bw500_mcp_reaps_aborted_pair_and_verifies_both_transfers() {
    let (cli, modem) = managed_test_binaries();
    let waveform = std::env::var_os("LINKWISE_BW500_PROFILE")
        .expect("provide LINKWISE_BW500_PROFILE for the managed waveform test");
    let waveform = fs::canonicalize(waveform).unwrap();
    let profile_digest = format!("{:x}", Sha256::digest(fs::read(&waveform).unwrap()));
    let fixture = Fixture::new(json!({}));
    let mut config: Value =
        serde_json::from_slice(&fs::read(fixture.path("station.json")).unwrap()).unwrap();
    config["shadow"] = json!({
        "virtual_bw500": {
            "modem_path": modem,
            "waveform_profile": waveform,
            "local_call": "W1AW",
        },
        "prepare_seconds": 15,
        "grant_seconds": 8,
        "session_seconds": 120,
        "cooldown_seconds": 120,
        "switch_cost_bp": 200,
    });
    fixture.write("station.json", &config);

    let mut mcp = Mcp::start_with_binary(&fixture, &cli);
    let process_temp = fixture.path("process-temp");
    let private_directory_exists = || fs::read_dir(&process_temp).unwrap().next().is_some();
    mcp.initialize();
    let (aborting, ids) = mcp.start_attempt(ALPHA);
    assert_eq!(aborting["execution"], "virtual_bw500");
    assert!(aborting["virtual_proof"].is_null());
    assert_eq!(
        mcp.tool("link_start_session", ids, "ok")["attempt_id"],
        aborting["attempt_id"]
    );
    let deadline = Instant::now() + Duration::from_secs(20);
    loop {
        let status = mcp.tool("link_get_status", json!({}), "ok");
        assert_eq!(status["active_attempt_id"], aborting["attempt_id"]);
        if status["virtual_phase"] == "connected" {
            break;
        }
        assert!(
            Instant::now() < deadline,
            "managed modem pair did not connect: {status}"
        );
        thread::sleep(Duration::from_millis(10));
    }
    assert!(private_directory_exists());
    let abort_args = json!({"attempt_id": aborting["attempt_id"]});
    let connected = mcp.tool("link_get_session", abort_args.clone(), "ok");
    assert_eq!(connected["outcome"], "active");
    assert_eq!(connected["modem_connected"], true);
    let aborted = mcp.tool("link_abort_session", abort_args.clone(), "ok");
    assert_eq!(aborted["outcome"], "aborted", "{aborted}");
    assert_eq!(aborted["modem_connected"], true);
    assert_eq!(aborted["virtual_cleanup_confirmed"], true);
    assert_eq!(aborted["release_confirmed"], true);
    assert!(aborted["virtual_proof"].is_null());
    assert!(!private_directory_exists());
    assert_eq!(mcp.tool("link_abort_session", abort_args, "ok"), aborted);

    let (active, ids) = mcp.start_attempt(BETA);
    assert_ne!(active["attempt_id"], aborted["attempt_id"]);
    let finished = mcp.terminal_attempt(&active["attempt_id"], Duration::from_secs(125));
    assert_eq!(finished["outcome"], "completed", "{finished}");
    for field in [
        "simulated",
        "modem_connected",
        "client_transfer",
        "virtual_cleanup_confirmed",
        "release_confirmed",
    ] {
        assert_eq!(finished[field], true, "{field}: {finished}");
    }
    assert!(finished["cms_accepted"].is_null());
    assert!(finished["recipient_delivered"].is_null());
    assert_eq!(
        finished["virtual_proof"],
        json!({
            "caller_to_listener": {
                "bytes": 23,
                "sha256": "4f812c6d72171e6c110a653c17b6b89fd315cdadcfd1453d8c34fdf51d29705b",
            },
            "listener_to_caller": {
                "bytes": 26,
                "sha256": "4a78d83d7ca293654f047b461f02e6f475dbfb0066b146358f94cf5ee2fee7e6",
            },
            "waveform_profile_sha256": profile_digest,
        })
    );
    assert!(!private_directory_exists());
    assert_eq!(mcp.tool("link_start_session", ids, "ok"), finished);
    let metrics = mcp.tool("link_get_metrics", json!({"window_seconds": 300}), "ok");
    assert_eq!(metrics["attempted"], 2);
    assert_eq!(metrics["client_transfer_confirmed"], 1);
    mcp.close();
}

fn edit_journal_event(fixture: &Fixture, kind: &str, edit: impl FnOnce(&mut Value)) {
    for file in fs::read_dir(fixture.path("journal")).unwrap() {
        let path = file.unwrap().path();
        if path.extension().and_then(|ext| ext.to_str()) != Some("json") {
            continue;
        }
        let mut record: Value = serde_json::from_slice(&fs::read(&path).unwrap()).unwrap();
        if record["event"]["type"] == kind {
            edit(&mut record["event"]["data"]);
            fs::write(path, serde_json::to_vec(&record).unwrap()).unwrap();
            return;
        }
    }
    panic!("missing {kind} journal event");
}

#[tokio::test]
async fn shutdown_denies_new_preparations() {
    let fixture = Fixture::new(json!({}));
    let olm = fixture.open();
    let (ranking, _) = rank(&olm).await;
    olm.shutdown().await.unwrap();
    assert!(olm.status().await.closing);
    assert!(matches!(
        olm.prepare(ranking, ALPHA).await,
        Err(Error::Denied("station service is closing"))
    ));
}

#[tokio::test]
async fn preparation_and_replay_recheck_persisted_inventory() {
    let fixture = Fixture::new(json!({}));
    let radio = Arc::new(SimulatedRadio::from_env());
    let olm = Olm::open(&fixture.path("station.json"), Some(radio.clone())).unwrap();
    let (ranking, _) = rank(&olm).await;
    let before = radio.state().await.unwrap();
    edit_journal_event(&fixture, "ranking", |ranking| {
        ranking["entries"][0]["channel"]["dial_hz"] = json!(6_500_000);
    });
    assert!(matches!(
        olm.prepare(ranking, ALPHA).await,
        Err(Error::Denied(_))
    ));
    assert_eq!(
        radio.state().await.unwrap().state_revision,
        before.state_revision
    );
    drop(olm);

    edit_journal_event(&fixture, "inventory", |snapshot| {
        snapshot["data"]["channels"][0]["dial_hz"] = json!(6_500_000);
    });
    assert!(matches!(
        Olm::open(&fixture.path("station.json"), Some(radio)),
        Err(Error::Invalid("inventory snapshot fingerprint mismatch"))
    ));
}

#[tokio::test]
async fn refresh_journal_failure_blocks_preparation_even_with_cached_inventory() {
    let fixture = Fixture::new(json!({}));
    let olm = fixture.open();
    let (ranking, _) = rank(&olm).await;
    assert!(!olm.inventory().await.stale);

    fixture.write("inventory.json", &json!("invalid inventory"));
    let records = fs::read_dir(fixture.path("journal"))
        .unwrap()
        .filter(|file| {
            file.as_ref()
                .unwrap()
                .path()
                .extension()
                .is_some_and(|ext| ext == "json")
        })
        .count();
    fs::create_dir(fixture.path(&format!("journal/{:020}.json", records + 1))).unwrap();
    assert!(olm.refresh().await.is_err());
    let inventory = olm.inventory().await;
    assert!(inventory.stale);
    assert_eq!(inventory.eligible_channels, Some(0));
    assert!(olm.status().await.inhibited);
    assert!(matches!(
        olm.prepare(ranking, ALPHA).await,
        Err(Error::Denied(_))
    ));
}

#[test]
fn stdio_bench_one_shot_and_timeout() {
    let fixture = Fixture::new(json!({}));
    let mut client = Mcp::bench(&fixture);
    let status = client.tool("link_get_ptt_session", json!({}), "ok");
    assert_eq!(status["physical_key_up_enabled"], false);
    assert_eq!(status["independent_watchdog_active"], false);
    let bench = &status["simulated_bench"];
    assert_eq!(bench["phase"], "ready");
    let state = client.tool("radio_get_state", json!({}), "ok");
    assert_eq!(state["frequency_hz"], 7098500);
    assert_eq!(state["rf_power_fraction"], 0.0);
    let args = json!({"session_id": bench["session_id"], "expected_state_revision": state["state_revision"]});
    let permit = client.tool("link_request_ptt_permit", args.clone(), "ok");
    client.tool("link_request_ptt_permit", args, "denied");
    let key = json!({"action": "key_up", "session_id": bench["session_id"],
        "transmit_permit_id": permit["transmit_permit_id"]});
    let observation = client.tool("radio_ptt_request", key.clone(), "ok");
    assert_eq!(observation["observed_ptt_asserted"], true);
    assert_eq!(observation["release_confirmed"], false);
    client.tool("radio_ptt_request", key.clone(), "denied");
    thread::sleep(Duration::from_millis(
        permit["max_key_up_ms"].as_u64().unwrap() + 100,
    ));
    let down = client.tool("radio_get_ptt_state", json!({}), "ok");
    assert_eq!(down["route"], "simulated_bench");
    assert_eq!(down["observed_state"], false);
    assert_eq!(down["watchdog_active"], false);
    let status = client.tool("link_get_ptt_session", json!({}), "ok");
    assert_eq!(status["simulated_bench"]["phase"], "closed");
    assert_eq!(status["simulated_bench"]["stop"]["cause"], "watchdog");
    assert!(status["simulated_bench"]["stop"]["cutoff"].is_null());
    client.close();
    let mut restarted = Mcp::bench(&fixture);
    restarted.tool("radio_ptt_request", key, "denied");
    restarted.close();
    let audit = fs::read_to_string(fixture.path("bench.jsonl")).unwrap();
    assert!(audit.contains("ptt_permit_completed"));
    assert!(!audit.contains(permit["transmit_permit_id"].as_str().unwrap()));
}

#[test]
fn stdio_bench_audit_failure_blocks_issuance_and_key_up_but_never_release() {
    let fixture = Fixture::new(json!({}));
    let mut client = Mcp::bench(&fixture);
    let status = client.tool("link_get_ptt_session", json!({}), "ok");
    let id = &status["simulated_bench"]["session_id"];
    let args = json!({"session_id": id, "expected_state_revision": 0});
    let path = fixture.path("bench.jsonl");
    fs::create_dir(&path).unwrap();
    client.tool("link_request_ptt_permit", args.clone(), "audit_failure");
    fs::remove_dir(&path).unwrap();
    let permit = client.tool("link_request_ptt_permit", args, "ok");
    let key = json!({"action": "key_up", "session_id": id,
        "transmit_permit_id": permit["transmit_permit_id"]});
    fs::remove_file(&path).unwrap();
    fs::create_dir(&path).unwrap();
    client.tool("radio_ptt_request", key.clone(), "audit_failure");
    let release = client.tool(
        "radio_ptt_request",
        json!({"action":"key_down"}),
        "audit_failure",
    );
    assert_eq!(release["release_confirmed"], true);
    fs::remove_dir(&path).unwrap();
    client.tool("radio_ptt_request", key, "denied");
    client.close();
}

#[test]
fn stdio_bench_excludes_shadow_profiles() {
    let fixture = Fixture::new(json!({}));
    let rejected = Command::new(env!("CARGO_BIN_EXE_linkwise"))
        .env("LINKWISE_RADIO_BACKEND", "simulated-bench")
        .env("LINKWISE_OLM_CONFIG", fixture.path("station.json"))
        .output()
        .unwrap();
    assert_eq!(rejected.status.code(), Some(2));
    let mut client = Mcp::start(&fixture);
    client.initialize();
    let status = client.tool("link_get_ptt_session", json!({}), "ok");
    assert!(status["simulated_bench"].is_null());
    client.tool(
        "link_request_ptt_permit",
        json!({"session_id":"shadow", "expected_state_revision":0}),
        "denied",
    );
    client.close();
}

fn bench_key(client: &mut Mcp) -> Value {
    let session = client.tool("link_get_ptt_session", json!({}), "ok");
    let bench = &session["simulated_bench"];
    assert_eq!(session["physical_key_up_enabled"], false);
    assert_eq!(session["independent_watchdog_active"], false);
    let permit = client.tool(
        "link_request_ptt_permit",
        json!({"session_id": bench["session_id"], "expected_state_revision": 0}),
        "ok",
    );
    json!({"action": "key_up", "session_id": bench["session_id"],
        "transmit_permit_id": permit["transmit_permit_id"]})
}

#[test]
fn stdio_bench_apc_escalation_preserves_failure_and_blocks_replay() {
    for (scenario, outcome, requests, bank) in [
        ("stuck_ptt", "off_request_accepted", 1, json!(false)),
        ("readback_lost", "off_request_accepted", 1, json!(false)),
        ("cutoff_timeout", "outcome_unknown", 1, Value::Null),
        ("cutoff_unavailable", "no_command_sent", 0, json!(true)),
        ("accepted_still_on", "off_request_accepted", 1, json!(true)),
        ("host_freeze", "no_command_sent", 0, Value::Null),
    ] {
        let fixture = Fixture::new(json!({}));
        let mut client = Mcp::bench_scenario(&fixture, scenario);
        let key = bench_key(&mut client);
        client.tool("radio_ptt_request", key.clone(), "ok");
        let release = client.tool(
            "radio_ptt_request",
            json!({"action":"key_down"}),
            "ptt_release_unconfirmed",
        );
        assert_eq!(release["release_confirmed"], false);
        let session = client.tool("link_get_ptt_session", json!({}), "ok");
        let bench = &session["simulated_bench"];
        assert_eq!(bench["phase"], "faulted");
        assert_eq!(bench["scenario"], scenario);
        assert_eq!(bench["stop"]["cause"], "key_down");
        let cut = &bench["stop"]["cutoff"];
        assert_eq!(cut["outcome"], outcome);
        assert_eq!(cut["simulated_bank_on"], bank);
        assert_eq!(cut["off_requests"], requests);
        assert_eq!(cut["power_verified"], false);
        let repeated = client.tool(
            "link_simulate_apc_cutoff",
            json!({"session_id":key["session_id"]}),
            "ptt_release_unconfirmed",
        );
        assert_eq!(&repeated, bench);
        client.tool("radio_ptt_request", key.clone(), "denied");
        client.close();
        let audit = fs::read_to_string(fixture.path("bench.jsonl")).unwrap();
        assert!(audit.contains("simulated_apc_cutoff"));
        assert!(audit.contains(outcome));
        assert!(!audit.contains(key["transmit_permit_id"].as_str().unwrap()));
    }
}

#[test]
fn stdio_bench_watchdog_latches_stuck_ptt_after_client_silence() {
    let fixture = Fixture::new(json!({}));
    let mut client = Mcp::bench_scenario(&fixture, "stuck_ptt");
    let key = bench_key(&mut client);
    client.tool("radio_ptt_request", key.clone(), "ok");
    thread::sleep(Duration::from_millis(1100));
    let state = client.tool("link_get_ptt_session", json!({}), "ok");
    let stop = &state["simulated_bench"]["stop"];
    assert_eq!(stop["cause"], "watchdog");
    assert_eq!(stop["ptt_after_release"], true);
    assert_eq!(stop["cutoff"]["off_requests"], 1);
    assert_eq!(state["simulated_bench"]["phase"], "faulted");
    let radio = client.tool("radio_get_state", json!({}), "ok");
    assert!(radio["ptt_asserted"].is_null());
    client.tool("radio_get_ptt_state", json!({}), "unavailable");
    let audit = fixture.path("bench.jsonl");
    fs::remove_file(&audit).unwrap();
    fs::create_dir(&audit).unwrap();
    let down = client.tool(
        "radio_ptt_request",
        json!({"action":"key_down"}),
        "ptt_release_unconfirmed",
    );
    assert_eq!(down["release_confirmed"], false);
    client.close();
    fs::remove_dir(&audit).unwrap();
    let mut restarted = Mcp::bench(&fixture);
    restarted.tool("radio_ptt_request", key, "denied");
    restarted.close();
}

#[test]
fn stdio_bench_operator_cutoff_is_scoped_and_invalidates_unspent_permit() {
    let fixture = Fixture::new(json!({}));
    let mut client = Mcp::bench(&fixture);
    let key = bench_key(&mut client);
    client.tool(
        "link_simulate_apc_cutoff",
        json!({"session_id":"wrong"}),
        "denied",
    );
    let args = json!({"session_id":key["session_id"]});
    let stopped = client.tool("link_simulate_apc_cutoff", args.clone(), "ok");
    assert_eq!(stopped["stop"]["cause"], "operator_cutoff");
    assert_eq!(stopped["stop"]["cutoff"]["off_requests"], 1);
    assert_eq!(stopped["phase"], "faulted");
    assert_eq!(
        client.tool("link_simulate_apc_cutoff", args.clone(), "ok"),
        stopped
    );
    client.tool("radio_ptt_request", key, "denied");
    client.close();
    let mut other = Mcp::start(&fixture);
    other.initialize();
    other.tool("link_simulate_apc_cutoff", args, "denied");
    other.close();
}

#[test]
fn stdio_bench_rejects_invalid_or_misrouted_scenarios() {
    for (backend, scenario) in [
        ("simulated-bench", "typo"),
        ("rigctld", "stuck_ptt"),
        ("simulated", "host_freeze"),
    ] {
        let output = Command::new(env!("CARGO_BIN_EXE_linkwise"))
            .env_remove("LINKWISE_OLM_CONFIG")
            .env("LINKWISE_RADIO_BACKEND", backend)
            .env("LINKWISE_BENCH_SCENARIO", scenario)
            .output()
            .unwrap();
        assert_eq!(output.status.code(), Some(2));
        assert!(String::from_utf8_lossy(&output.stderr).contains("LINKWISE_BENCH_SCENARIO"));
    }
}

#[test]
fn stdio_bench_operator_cutoff_distinguishes_power_failure_and_audit_failure() {
    for (scenario, expected) in [
        ("normal", "audit_failure"),
        ("cutoff_unavailable", "simulated_cutoff_unconfirmed"),
    ] {
        let fixture = Fixture::new(json!({}));
        let mut client = Mcp::bench_scenario(&fixture, scenario);
        let key = bench_key(&mut client);
        if scenario == "normal" {
            client.tool("radio_ptt_request", key.clone(), "ok");
        }
        let path = fixture.path("bench.jsonl");
        fs::remove_file(&path).unwrap();
        fs::create_dir(path).unwrap();
        let stopped = client.tool(
            "link_simulate_apc_cutoff",
            json!({"session_id":key["session_id"]}),
            expected,
        );
        assert_eq!(stopped["phase"], "faulted");
        assert_eq!(stopped["stop"]["ptt_after_release"], false);
        assert_eq!(
            stopped["stop"]["cutoff"]["simulated_bank_on"],
            scenario != "normal"
        );
    }
}

fn recovery_command(fixture: &Fixture, apc: &str) -> Command {
    let mut command = Command::new(env!("CARGO_BIN_EXE_linkwise"));
    command
        .env_remove("LINKWISE_OLM_CONFIG")
        .env("LINKWISE_RADIO_BACKEND", "simulated-bench")
        .env("LINKWISE_BENCH_SCENARIO", "host_freeze")
        .env("LINKWISE_BENCH_RECOVERY_DIR", fixture.path("recovery"))
        .env("LINKWISE_BENCH_RECOVERY_APC", apc)
        .env("LINKWISE_AUDIT_PATH", fixture.path("freeze.jsonl"));
    command
}

fn recovery_client(fixture: &Fixture, apc: &str) -> Mcp {
    let mut client = Mcp::spawn(recovery_command(fixture, apc));
    client.initialize();
    client
}

#[cfg(target_os = "linux")]
#[test]
fn stdio_bench_complete_freeze_recovers_before_mcp_and_never_replays() {
    freeze_and_recover(Duration::from_millis(1200));
}

// These are process suspension intervals. No kernel watchdog is opened.
#[cfg(target_os = "linux")]
#[test]
#[ignore = "wall-clock simulation of the current 120-second timeout"]
fn stdio_bench_watchdog_sweep_baseline() {
    freeze_and_recover(Duration::from_secs(120));
}

#[cfg(target_os = "linux")]
#[test]
#[ignore = "wall-clock simulation of shorter watchdog candidates"]
fn stdio_bench_watchdog_sweep_candidates() {
    for _ in 0..5 {
        for seconds in [1, 2, 5, 10] {
            freeze_and_recover(Duration::from_secs(seconds));
        }
    }
}

#[cfg(target_os = "linux")]
fn freeze_and_recover(interval: Duration) {
    let fixture = Fixture::new(json!({}));
    let dir = fixture.path("recovery");
    fs::create_dir(&dir).unwrap();
    let entry = |number: u32| dir.join(format!("{number:020}.json"));
    let mut client = recovery_client(&fixture, "normal");
    let key = bench_key(&mut client);
    assert!(!entry(1).exists());
    let assertion = client.tool("radio_ptt_request", key.clone(), "ok");
    assert_eq!(assertion["observed_ptt_asserted"], true);
    // Suspend only this test's child, including its Tokio release task.
    let pid = client.child.id().to_string();
    assert!(
        Command::new("kill")
            .args(["-STOP", &pid])
            .status()
            .unwrap()
            .success()
    );
    let stopped = || {
        fs::read_to_string(format!("/proc/{pid}/status"))
            .unwrap()
            .lines()
            .any(|line| line.starts_with("State:") && line.contains("T (stopped)"))
    };
    let limit = Instant::now() + Duration::from_secs(3);
    while !stopped() {
        assert!(Instant::now() < limit);
        thread::sleep(Duration::from_millis(5));
    }
    let frozen = Instant::now();
    let first = fs::read_to_string(entry(1)).unwrap();
    assert!(first.contains("before_key_up"));
    assert!(!first.contains(key["transmit_permit_id"].as_str().unwrap()));
    // A competing process cannot take over while the stopped owner exists.
    let competing = recovery_command(&fixture, "normal").output().unwrap();
    assert_eq!(competing.status.code(), Some(2));
    thread::sleep(interval.saturating_sub(frozen.elapsed()));
    assert!(stopped());
    assert!(!entry(2).exists());
    let reset = Instant::now();
    assert!(reset.duration_since(frozen) >= interval);
    client.child.kill().unwrap();
    client.child.wait().unwrap();
    drop(client);

    // Model the watchdog reboot. No initialize, tool call or credentials.
    let mut recovered = Mcp::spawn(recovery_command(&fixture, "normal"));
    let limit = Instant::now() + Duration::from_secs(5);
    while !entry(3).exists() {
        assert!(Instant::now() < limit, "no automatic power-off decision");
        thread::sleep(Duration::from_millis(1));
    }
    let observed = Instant::now();
    let receipt = fs::read_to_string(entry(3)).unwrap();
    assert!(receipt.contains("off_request_accepted"));
    recovered.initialize();
    let state = recovered.tool("link_get_ptt_session", json!({}), "ok");
    let bench = &state["simulated_bench"];
    assert_eq!(state["physical_key_up_enabled"], false);
    assert_eq!(state["independent_watchdog_active"], false);
    assert_ne!(bench["session_id"], key["session_id"]);
    assert_eq!(
        bench["recovery"]["cutoff_recorded"]["interrupted_session"],
        key["session_id"]
    );
    assert_eq!(bench["phase"], "faulted");
    assert_eq!(bench["stop"]["cause"], "watchdog_recovery");
    assert!(bench["stop"]["ptt_after_release"].is_null());
    assert_eq!(bench["stop"]["cutoff"]["off_requests"], 1);
    assert_eq!(bench["stop"]["cutoff"]["simulated_bank_on"], false);
    assert_eq!(bench["stop"]["cutoff"]["power_verified"], false);
    recovered.tool("radio_ptt_request", key, "denied");
    recovered.tool(
        "link_request_ptt_permit",
        json!({"session_id":bench["session_id"],
        "expected_state_revision":bench["state_revision"]}),
        "denied",
    );
    recovered.tool(
        "radio_ptt_request",
        json!({"action":"key_down"}),
        "ptt_release_unconfirmed",
    );
    recovered.close();

    let mut again = recovery_client(&fixture, "accepted_still_on");
    let status = again.tool("link_get_ptt_session", json!({}), "ok");
    assert_eq!(status["simulated_bench"]["stop"], bench["stop"]);
    assert_eq!(fs::read_to_string(entry(3)).unwrap(), receipt);
    assert!(!entry(4).exists());
    again.close();
    // Include child teardown, relaunch, journal writes and receipt polling.
    println!(
        "freeze_result {}",
        json!({
            "requested_ms": interval.as_millis(),
            "suspended_us": reset.duration_since(frozen).as_micros(),
            "restart_to_receipt_us": observed.duration_since(reset).as_micros(),
            "freeze_to_receipt_us": observed.duration_since(frozen).as_micros(),
            "off_requests": bench["stop"]["cutoff"]["off_requests"],
            "simulated_bank_on": bench["stop"]["cutoff"]["simulated_bank_on"],
            "power_verified": bench["stop"]["cutoff"]["power_verified"],
            "phase": bench["phase"],
        })
    );
}

#[test]
fn stdio_bench_recovery_outcomes_lock_out_without_retry() {
    for (apc, outcome, requests, bank) in [
        ("cutoff_timeout", "outcome_unknown", 1, Value::Null),
        ("accepted_still_on", "off_request_accepted", 1, json!(true)),
        ("cutoff_unavailable", "no_command_sent", 0, json!(true)),
    ] {
        let fixture = Fixture::new(json!({}));
        fs::create_dir(fixture.path("recovery")).unwrap();
        let mut client = recovery_client(&fixture, apc);
        let key = bench_key(&mut client);
        client.tool("radio_ptt_request", key, "ok");
        client.child.kill().unwrap();
        client.child.wait().unwrap();
        drop(client);
        for mode in [apc, "normal"] {
            let mut recovered = recovery_client(&fixture, mode);
            let state = recovered.tool("link_get_ptt_session", json!({}), "ok");
            let bench = &state["simulated_bench"];
            let cut = &bench["stop"]["cutoff"];
            assert_eq!(bench["phase"], "faulted");
            assert_eq!(cut["outcome"], outcome);
            assert_eq!(cut["off_requests"], requests);
            assert_eq!(cut["simulated_bank_on"], bank);
            assert_eq!(cut["power_verified"], false);
            recovered.tool(
                "link_simulate_apc_cutoff",
                json!({"session_id":bench["session_id"]}),
                "ptt_release_unconfirmed",
            );
            recovered.close();
        }
    }
}

#[test]
fn stdio_bench_no_cutoff_before_assertion_and_invalid_setup_fails_closed() {
    let fixture = Fixture::new(json!({}));
    assert_eq!(
        recovery_command(&fixture, "normal")
            .output()
            .unwrap()
            .status
            .code(),
        Some(2)
    );
    fs::create_dir(fixture.path("recovery")).unwrap();
    let mut client = recovery_client(&fixture, "normal");
    let unused = bench_key(&mut client);
    client.close();
    let mut again = recovery_client(&fixture, "normal");
    let state = again.tool("link_get_ptt_session", json!({}), "ok");
    assert_eq!(state["simulated_bench"]["phase"], "ready");
    assert!(state["simulated_bench"]["stop"].is_null());
    again.tool("radio_ptt_request", unused, "denied");
    again.close();
    for (name, value) in [
        ("LINKWISE_RADIO_BACKEND", "rigctld"),
        ("LINKWISE_BENCH_SCENARIO", "normal"),
        ("LINKWISE_BENCH_RECOVERY_APC", "host_freeze"),
    ] {
        let output = recovery_command(&fixture, "normal")
            .env(name, value)
            .output()
            .unwrap();
        assert_eq!(output.status.code(), Some(2));
    }
    fs::write(fixture.path("recovery/00000000000000000001.json"), b"{").unwrap();
    assert_eq!(
        recovery_command(&fixture, "normal")
            .output()
            .unwrap()
            .status
            .code(),
        Some(2)
    );
}

#[test]
fn stdio_bench_blocked_recovery_record_prevents_key_up() {
    let fixture = Fixture::new(json!({}));
    let dir = fixture.path("recovery");
    fs::create_dir(&dir).unwrap();
    let mut client = recovery_client(&fixture, "normal");
    let key = bench_key(&mut client);
    // Occupy the publication path after admission. The journal must not clobber it.
    let path = dir.join("00000000000000000001.json");
    fs::write(&path, b"occupied").unwrap();
    client.tool("radio_ptt_request", key, "denied");
    let state = client.tool("radio_get_state", json!({}), "ok");
    assert_eq!(state["ptt_asserted"], false);
    assert_eq!(fs::read(path).unwrap(), b"occupied");
    let session = client.tool("link_get_ptt_session", json!({}), "ok");
    assert_eq!(session["simulated_bench"]["phase"], "faulted");
    client.close();
}
