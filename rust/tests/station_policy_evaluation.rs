#![cfg(feature = "station-evaluation")]

use linkwise::olm::evaluation::{DEFAULT_MANIFEST, Split, run};
use serde_json::{Value, json};
use std::fs;

#[tokio::test(start_paused = true)]
async fn paired_development_is_reproducible_and_keeps_outcome_boundaries() {
    let manifest: Value = serde_json::from_str(DEFAULT_MANIFEST).unwrap();
    let directory = tempfile::tempdir().unwrap();
    // Exercise fractional timer origins, which exposed a release-only driver
    // failure when the clock advanced to the deadline but not its delivery tick.
    tokio::time::advance(std::time::Duration::from_nanos(123_456)).await;
    let first = run(
        &manifest,
        Split::Development,
        &directory.path().join("first"),
    )
    .await
    .unwrap();
    tokio::time::advance(std::time::Duration::from_nanos(777)).await;
    let second = run(
        &manifest,
        Split::Development,
        &directory.path().join("second"),
    )
    .await
    .unwrap();
    assert_eq!(
        first, second,
        "UUIDs, journal paths and scheduling must not change the canonical evidence"
    );
    assert_eq!(first["scenario_pairs"], 24);
    assert_eq!(first["policy_runs"], 48);
    for policy in ["production-rank-v1", "freshest-eligible-v1"] {
        let counts = &first["policies"][policy];
        assert_eq!(counts["offered"], 24);
        assert_eq!(counts["admitted"], 24);
        assert_eq!(counts["rejected"], 0);
        assert_eq!(
            counts["deadline_local_client_transfers"].as_u64().unwrap()
                + counts["expired"].as_u64().unwrap(),
            24
        );
        assert!(counts["attempts"].as_u64().unwrap() <= 24 * 3);
        assert!(counts["waits"].as_u64().unwrap() > 0);
        assert!(counts["no_route"].as_u64().unwrap() > 0);
        assert!(counts["replayed_rankings"].as_u64().unwrap() > 24);
    }
    let deadline = &first["families"]["deadline_pressure"]["production-rank-v1"];
    assert_eq!(deadline["timed_out"], 4);
    assert_eq!(deadline["late_client_transfers"], 4);
    assert_eq!(deadline["deadline_local_client_transfers"], 0);
    assert_eq!(deadline["connection_known"], 4);
    assert_eq!(deadline["client_transfers"], 4);
    assert_eq!(deadline["attempts"], 8);
    let records = fs::read_to_string(directory.path().join("first/cases.jsonl")).unwrap();
    for line in records.lines() {
        let case: Value = serde_json::from_str(line).unwrap();
        assert!(case["cms_acceptance"].is_null());
        assert!(case["recipient_delivery"].is_null());
        assert_eq!(case["physical_measurement"], false);
        for event in case["trace"].as_array().unwrap() {
            assert!(event.get("seed").is_none());
            assert!(event.get("latent").is_none());
            assert!(event.get("future").is_none());
        }
    }
    let ci = &first["paired_uncertainty"];
    assert_eq!(ci["seed_clusters"], 4);
    assert_eq!(ci["scenario_pairs"], 24);
    assert!(ci["ci95_lower"].as_f64().unwrap() <= ci["mean_difference"].as_f64().unwrap());
    assert!(ci["mean_difference"].as_f64().unwrap() <= ci["ci95_upper"].as_f64().unwrap());
}

#[tokio::test(start_paused = true)]
async fn overlapping_splits_and_existing_evidence_are_rejected() {
    let mut manifest: Value = serde_json::from_str(DEFAULT_MANIFEST).unwrap();
    let directory = tempfile::tempdir().unwrap();
    let output = directory.path().join("evidence");
    manifest["heldout_seeds"] = json!([1, 1001]);
    assert!(run(&manifest, Split::Development, &output).await.is_err());
    assert!(
        !output.exists(),
        "invalid manifests must fail before output mutation"
    );
    manifest = serde_json::from_str(DEFAULT_MANIFEST).unwrap();
    fs::create_dir(&output).unwrap();
    fs::write(output.join("sentinel"), "retained").unwrap();
    assert!(run(&manifest, Split::Development, &output).await.is_err());
    assert_eq!(
        fs::read_to_string(output.join("sentinel")).unwrap(),
        "retained"
    );
    assert!(!output.join("manifest.json").exists());
}
