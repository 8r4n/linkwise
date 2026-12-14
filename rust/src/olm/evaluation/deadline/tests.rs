use super::super::StationObservation;
use super::*;
use chrono::TimeDelta;

fn observation(epoch: DateTime<Utc>) -> StationObservation {
    let entries: Vec<Value> = CHANNELS.iter().enumerate().map(|(i, id)| json!({
        "channel_id": id, "rank":i+1, "exclusions":[], "switching_penalty_bp":0,
        "channel":{"gateway":id.split('/').next().unwrap(),"protocol":"VARA-HF","service_code":"PUBLIC"}
    })).collect();
    serde_json::from_value(json!({
        "ranking_id":"00000000-0000-0000-0000-000000000000",
        "evaluated_at":epoch, "method":"test",
        "decision":{"action":"select","channel_id":CHANNELS[0]}, "entries":entries
    }))
    .unwrap()
}

#[test]
fn reserve_charges_both_ticks_and_respects_attempts_and_expiration() {
    let plan: Value = serde_json::from_str(PLAN).unwrap();
    let estimates = serde_json::from_value(plan["estimates"].clone()).unwrap();
    let epoch = serde_json::from_value(plan["evaluation_time"].clone()).unwrap();
    let mut obs = observation(epoch);
    let queue = Queue::new(&estimates, epoch, 1800, 25000, 20000, 1);
    let choice = |obs, n| queue.select(obs, n);
    assert_eq!(choice(&obs, 3).as_deref(), Some(CHANNELS[1]));
    assert_eq!(choice(&obs, 1).as_deref(), Some(CHANNELS[0]));
    assert_eq!(choice(&obs, 0), None);
    // At 19,501 ms left the top rank still fits alone. At 18,002 ms
    // the second and third estimates still fit together.
    obs.evaluated_at = epoch + TimeDelta::milliseconds(5499);
    assert_eq!(choice(&obs, 1).as_deref(), Some(CHANNELS[0]));
    obs.evaluated_at += TimeDelta::milliseconds(1);
    assert_eq!(choice(&obs, 1).as_deref(), Some(CHANNELS[1]));
    obs.evaluated_at = epoch + TimeDelta::milliseconds(6998);
    assert_eq!(choice(&obs, 2).as_deref(), Some(CHANNELS[1]));
    obs.evaluated_at = epoch + TimeDelta::milliseconds(24999);
    assert_eq!(choice(&obs, 2).as_deref(), Some(CHANNELS[2]));
    obs.evaluated_at += TimeDelta::milliseconds(1);
    assert_eq!(choice(&obs, 2), None);
}

#[test]
fn reserve_cannot_revive_excluded_channels_or_override_station_wait() {
    let plan: Value = serde_json::from_str(PLAN).unwrap();
    let estimates = serde_json::from_value(plan["estimates"].clone()).unwrap();
    let epoch = serde_json::from_value(plan["evaluation_time"].clone()).unwrap();
    let queue = Queue::new(&estimates, epoch, 900, 25000, 20000, 1);
    let mut obs = observation(epoch);
    assert_eq!(queue.select(&obs, 3).as_deref(), Some(CHANNELS[0]));
    obs.entries[0].rank = None;
    obs.entries[0]
        .exclusions
        .push("previous_attempt_in_cooldown".into());
    assert_eq!(queue.select(&obs, 3).as_deref(), Some(CHANNELS[1]));
    for decision in [
        json!({"action":"wait","reason":"inventory_stale_or_partial"}),
        json!({"action":"no_route"}),
    ] {
        obs.decision = serde_json::from_value(decision).unwrap();
        assert_eq!(queue.select(&obs, 3), None);
    }
}

#[tokio::test(start_paused = true)]
async fn altered_estimates_are_refused_before_output_creation() {
    let mut plan: Value = serde_json::from_str(PLAN).unwrap();
    let dir = tempfile::tempdir().unwrap();
    let out = dir.path().join("trial");
    plan["estimates"]["setup_ms"] = json!(999);
    assert!(
        super::super::run(&plan, Split::Development, &out)
            .await
            .is_err()
    );
    assert!(!out.exists());
}
