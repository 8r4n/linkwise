//! Separate stdio server for an operator-selected, locally generated report.
//! Never construct a radio, run a subprocess, or accept a path over MCP.
use crate::radio::ApiResult;
use chrono::Utc;
use rmcp::{ServiceExt, handler::server::wrapper::Json, tool, tool_router, transport::stdio};
use schemars::JsonSchema;
use serde::{Deserialize, Serialize};
use std::{fs, io::Read, path::PathBuf};

#[derive(Clone)]
struct Loopback(PathBuf);

#[derive(Serialize, Deserialize, JsonSchema)]
#[serde(deny_unknown_fields)]
struct Trial {
    gain_percent: u8,
    returned_samples: u32,
    mismatches: u32,
    first_mismatch: Option<u32>,
    peak_counts: u16,
    peak_dbfs: Option<f64>,
    rms_dbfs: Option<f64>,
    clips: u32,
    correlation: Option<f64>,
    decoded: Option<bool>,
}

#[derive(Serialize, Deserialize, JsonSchema, PartialEq)]
#[serde(rename_all = "snake_case")]
enum Owner {
    Closed,
    Pulseaudio,
    Other,
    Unknown,
}

#[derive(Serialize, Deserialize, JsonSchema)]
#[serde(deny_unknown_fields)]
struct Reading {
    elapsed_ms: u64,
    left_db: Option<i16>,
    right_db: Option<i16>,
    muted: Option<bool>,
    playback_owner: Owner,
}

#[derive(Serialize, Deserialize, JsonSchema)]
#[serde(deny_unknown_fields)]
struct Watch {
    polls: u32,
    missing: u32,
    gain_changes: u32,
    mute_changes: u32,
    zero_db_polls: u32,
    dropped_events: u32,
    events: Vec<Reading>,
    latest: Reading,
}

#[derive(Serialize, Deserialize, JsonSchema)]
#[serde(deny_unknown_fields)]
struct Report {
    version: u8,
    observed_utc_ms: i64,
    complete: bool,
    rate_hz: u32,
    expected_samples: u32,
    trials: [Trial; 5],
    mixer: Option<Watch>,
}

#[derive(Serialize, JsonSchema)]
struct Snapshot {
    age_ms: u64,
    digital_pass: bool,
    report: Report,
}

impl Loopback {
    fn read(&self) -> Option<Snapshot> {
        const LIMIT: u64 = 32 * 1024;
        let meta = fs::symlink_metadata(&self.0).ok()?;
        if !meta.is_file() || meta.len() > LIMIT {
            return None;
        }
        let mut bytes = Vec::new();
        fs::File::open(&self.0)
            .ok()?
            .take(LIMIT + 1)
            .read_to_end(&mut bytes)
            .ok()?;
        if bytes.len() as u64 > LIMIT {
            return None;
        }
        let report: Report = serde_json::from_slice(&bytes).ok()?;
        let age_ms = Utc::now()
            .timestamp_millis()
            .checked_sub(report.observed_utc_ms)?
            .try_into()
            .ok()?;
        if report.version != 1
            || report.rate_hz != 48000
            || report.expected_samples != 258048
            || report.trials.each_ref().map(|t| t.gain_percent) != [0, 5, 10, 20, 40]
            || report
                .mixer
                .as_ref()
                .is_some_and(|m| m.events.len() > 32 || m.polls == 0)
        {
            return None;
        }
        let digital_pass = report.trials.iter().all(|t| {
            t.returned_samples == report.expected_samples
                && t.mismatches == 0
                && t.first_mismatch.is_none()
                && t.clips == 0
                && if t.gain_percent == 0 {
                    t.peak_counts == 0
                        && t.decoded.is_none()
                        && t.correlation.is_none()
                        && t.peak_dbfs.is_none()
                        && t.rms_dbfs.is_none()
                } else {
                    t.peak_counts > 0
                        && t.peak_counts < 32767
                        && t.decoded == Some(true)
                        && t.correlation == Some(1.0)
                        && t.peak_dbfs.is_some()
                        && t.rms_dbfs.is_some()
                }
        });
        Some(Snapshot {
            age_ms,
            digital_pass,
            report,
        })
    }
}

#[tool_router(server_handler)]
impl Loopback {
    #[tool(
        annotations(read_only_hint = true),
        description = "Read a saved virtual ALSA loopback and optional passive PCM2901 mixer observations. Check age_ms and complete. Digital pass cannot verify analog audio, ALC, PTT or RF."
    )]
    async fn radio_get_loopback_telemetry(&self) -> Json<ApiResult<Snapshot>> {
        if let Some(snapshot) = self.read() {
            Json(ApiResult::ok(snapshot))
        } else {
            let mut result = ApiResult::failed("Loopback report unavailable or invalid");
            result.status = "unavailable".into();
            Json(result)
        }
    }
}

pub async fn serve(path: PathBuf) -> Result<(), Box<dyn std::error::Error + Send + Sync>> {
    Loopback(path).serve(stdio()).await?.waiting().await?;
    Ok(())
}
