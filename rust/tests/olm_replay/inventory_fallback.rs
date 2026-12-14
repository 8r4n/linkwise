//! File-backed inventory and optional forecast decisions on a paused station clock.
use super::{ALPHA, BETA, Fixture, rank};
use chrono::{DateTime, TimeDelta, Utc};
use linkwise::{olm::Olm, radio::SimulatedRadio};
use serde_json::{Value, json};
use std::{fs, sync::Arc, time::Duration};
use tokio::time::advance;

fn open(f: &Fixture, epoch: DateTime<Utc>) -> Arc<Olm> {
    Olm::open_for_evaluation(
        &f.path("station.json"),
        Arc::new(SimulatedRadio::from_env()),
        epoch,
    )
    .unwrap()
}

fn fixture() -> (Fixture, DateTime<Utc>, Value, Value) {
    let f = Fixture::new("select");
    let read = |name| serde_json::from_slice::<Value>(&fs::read(f.path(name)).unwrap()).unwrap();
    let mut inventory = read("inventory.json");
    let forecast = read("forecast.json")["forecasts"][0].clone();
    // The fixture gives both channels and forecasts the same source timestamp.
    // Make ALPHA's report older so report-only ordering differs from model ordering.
    let epoch: DateTime<Utc> = serde_json::from_value(inventory["as_of"].clone()).unwrap();
    inventory["channels"][0]["reported_at"] = json!(epoch - TimeDelta::seconds(5));
    f.write("inventory.json", &inventory);
    (f, epoch, inventory, forecast)
}

fn expect_report_order(page: &Value) {
    assert_eq!(page["total"], 2);
    assert_eq!(
        page["decision"],
        json!({"action":"select","channel_id":BETA})
    );
    for entry in page["entries"].as_array().unwrap() {
        assert!(entry["forecast"].is_null());
        assert!(entry["utility_bp"].is_null());
        assert_eq!(entry["exclusions"], json!([]));
    }
}

#[tokio::test(start_paused = true)]
async fn overlapping_issues_cannot_hide_an_ambiguous_forecast_by_reordering() {
    let (f, epoch, _, latest) = fixture();
    let olm = open(&f, epoch);
    let mut earlier = latest.clone();
    earlier["issued_at"] = json!(epoch - TimeDelta::seconds(1));
    earlier["reliability_bp"] = json!(2000);
    let mut conflict = earlier.clone();
    conflict["reliability_bp"] = json!(9000);

    let mut future_window = conflict.clone();
    future_window["valid_from"] = json!(epoch + TimeDelta::minutes(1));
    for rows in [
        json!([earlier, latest]),
        json!([latest, earlier]),
        json!([future_window, earlier, latest]),
    ] {
        f.write("forecast.json", &json!({"version":1,"forecasts":rows}));
        let (_, page) = rank(&olm).await;
        assert!(page["forecast_warning"].is_null());
        assert_eq!(page["entries"][0]["forecast"], latest);
    }
    for rows in [
        json!([earlier, conflict, latest]),
        json!([latest, earlier, conflict]),
        json!([conflict, latest, earlier]),
    ] {
        f.write("forecast.json", &json!({"version":1,"forecasts":rows}));
        let (_, page) = rank(&olm).await;
        assert_eq!(page["forecast_warning"], "ambiguous forecast issue time");
        expect_report_order(&page);
    }
}

#[tokio::test(start_paused = true)]
async fn absence_partial_and_failed_refresh_have_distinct_explanations() {
    let (f, epoch, inventory, _) = fixture();
    fs::remove_file(f.path("inventory.json")).unwrap();
    let olm = open(&f, epoch);
    let (_, missing) = rank(&olm).await;
    assert_eq!(
        missing["decision"],
        json!({"action":"wait","reason":"inventory_unavailable"})
    );
    assert_eq!(missing["entries"], json!([]));
    let unknown = olm.inventory().await;
    assert!(unknown.refresh_error.is_some());
    assert_eq!(unknown.known_channels, None);
    assert_eq!(unknown.eligible_channels, None);

    let mut partial = inventory.clone();
    partial["complete"] = json!(false);
    partial["channels"].as_array_mut().unwrap().pop();
    f.write("inventory.json", &partial);
    let (_, initial) = rank(&olm).await;
    let wait = json!({"action":"wait","reason":"inventory_stale_or_partial"});
    assert_eq!(initial["decision"], wait);
    assert_eq!(
        initial["entries"][0]["exclusions"],
        json!(["inventory_partial"])
    );
    let summary = olm.inventory().await;
    assert!(!summary.complete && !summary.stale);
    assert_eq!(summary.known_channels, Some(1));
    assert_eq!(summary.eligible_channels, Some(0));

    f.write("inventory.json", &inventory);
    let (_, fresh) = rank(&olm).await;
    assert_eq!(fresh["decision"]["channel_id"], ALPHA);
    assert_eq!(olm.inventory().await.eligible_channels, Some(2));

    advance(Duration::from_secs(1)).await;
    partial["as_of"] = json!(epoch + TimeDelta::seconds(1));
    f.write("inventory.json", &partial);
    let (id, retained) = rank(&olm).await;
    assert_eq!(retained["snapshot_id"], fresh["snapshot_id"]);
    assert_eq!(retained["decision"], wait);
    assert_eq!(retained["total"], 2);
    for entry in retained["entries"].as_array().unwrap() {
        assert_eq!(entry["exclusions"], json!(["inventory_stale"]));
        assert!(entry["rank"].is_null());
    }
    let failed = olm.inventory().await;
    assert!(failed.stale && failed.complete);
    assert_eq!(failed.source_as_of, Some(epoch));
    assert_eq!(failed.retrieved_at, Some(epoch));
    assert_eq!(failed.eligible_channels, Some(0));
    assert_eq!(
        failed.refresh_error.as_deref(),
        Some("source returned a partial inventory")
    );

    drop(olm);
    fs::remove_file(f.path("inventory.json")).unwrap();
    let olm = open(&f, epoch + TimeDelta::seconds(1));
    let (_, unavailable) = rank(&olm).await;
    assert_eq!(unavailable["entries"], retained["entries"]);
    assert_eq!(unavailable["decision"], wait);
    f.write("inventory.json", &inventory);
    let (_, recovered) = rank(&olm).await;
    assert_eq!(recovered["entries"], fresh["entries"]);
    assert_eq!(olm.replay_ranking(id).await.unwrap().matched, Some(true));
}

#[tokio::test(start_paused = true)]
async fn report_and_snapshot_maximum_ages_are_independently_inclusive() {
    let (f, epoch, mut inventory, _) = fixture();
    inventory["channels"][1]["reported_at"] = json!(epoch - TimeDelta::seconds(1));
    f.write("inventory.json", &inventory);
    let olm = open(&f, epoch);
    // Both age limits are one hour. The reports precede the source by 5 s and 1 s.
    advance(Duration::from_secs(3595)).await;
    let (_, exact) = rank(&olm).await;
    assert_eq!(exact["decision"]["channel_id"], ALPHA);
    advance(Duration::from_millis(1)).await;
    let (_, expired) = rank(&olm).await;
    assert_eq!(expired["decision"]["channel_id"], BETA);
    assert_eq!(expired["entries"][1]["channel_id"], ALPHA);
    assert_eq!(
        expired["entries"][1]["exclusions"],
        json!(["report_unknown_or_stale"])
    );
    assert!(expired["entries"][1]["rank"].is_null());
    assert_eq!(olm.inventory().await.eligible_channels, Some(1));

    advance(Duration::from_millis(4999)).await;
    let (_, exact) = rank(&olm).await;
    assert_eq!(exact["decision"], json!({"action":"no_route"}));
    let summary = olm.inventory().await;
    assert!(!summary.stale);
    assert_eq!(summary.freshly_reported_gateways, Some(0));
    advance(Duration::from_millis(1)).await;
    let (_, expired) = rank(&olm).await;
    assert_eq!(
        expired["decision"],
        json!({"action":"wait","reason":"inventory_stale_or_partial"})
    );
    for entry in expired["entries"].as_array().unwrap() {
        assert_eq!(
            entry["exclusions"],
            json!(["inventory_stale", "report_unknown_or_stale"])
        );
    }
    let summary = olm.inventory().await;
    assert!(summary.stale && summary.refresh_error.is_none());
    assert_eq!(summary.eligible_channels, Some(0));
}

#[tokio::test(start_paused = true)]
async fn forecast_window_is_half_open_and_gaps_preserve_report_order() {
    let (f, epoch, _, mut forecast) = fixture();
    let olm = open(&f, epoch);
    forecast["valid_from"] = json!(epoch + TimeDelta::seconds(1));
    forecast["valid_until"] = json!(epoch + TimeDelta::seconds(2));
    f.write(
        "forecast.json",
        &json!({"version":1,"forecasts":[forecast]}),
    );
    let (_, early) = rank(&olm).await;
    assert!(early["forecast_warning"].is_null());
    expect_report_order(&early);
    advance(Duration::from_secs(1)).await;
    let (id, active) = rank(&olm).await;
    assert_eq!(active["decision"]["channel_id"], ALPHA);
    assert_eq!(active["entries"][0]["forecast"], forecast);
    assert_eq!(
        active["entries"][0]["utility_bp"],
        forecast["reliability_bp"]
    );
    assert!(active["entries"][1]["utility_bp"].is_null());
    advance(Duration::from_secs(1)).await;
    let (_, expired) = rank(&olm).await;
    assert!(expired["forecast_warning"].is_null());
    expect_report_order(&expired);
    fs::remove_file(f.path("forecast.json")).unwrap();
    let (_, missing) = rank(&olm).await;
    assert!(
        missing["forecast_warning"]
            .as_str()
            .is_some_and(|s| !s.is_empty())
    );
    expect_report_order(&missing);
    assert_eq!(olm.replay_ranking(id).await.unwrap().matched, Some(true));
}
