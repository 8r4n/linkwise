//! Typed radio-control contracts and the current radio backend adapters.
//!
//! [`RadioControlPort`] separates MCP request handling from a radio backend.
//! [`RigctldRadio`] translates the typed contract to Hamlib's line-oriented
//! `rigctld` protocol; [`SimulatedRadio`] provides limited process-local state
//! for development, including a dedicated simulated PTT bench. On Linux,
//! `attended-ptt` adds an exclusive supervisor connection for one locally
//! approved attempt. See `rust/docs/developer-guide.md` for the implementation
//! flow, invariants, and extension checklist.

use std::{collections::BTreeMap, env, sync::Arc, time::Duration};

use async_trait::async_trait;
use serde::{Deserialize, Serialize};
use tokio::{
    io::{AsyncBufReadExt, AsyncReadExt, AsyncWriteExt, BufReader},
    net::TcpStream,
    sync::Mutex,
    time::timeout,
};
use uuid::Uuid;

#[cfg(all(feature = "attended-ptt", target_os = "linux"))]
pub mod attended;
mod bench;

/// A sample is timestamped when the reply or local event was observed.
/// Age is measured at snapshot generation, before transport to the client.
#[derive(Debug, Serialize, Deserialize, schemars::JsonSchema)]
pub struct TelemetryField {
    pub value: Option<serde_json::Value>,
    pub unit: String,
    pub source: String,
    pub sampled_at_utc: Option<String>,
    pub age_ms: Option<u64>,
    pub validity: String,
    pub phase: String,
}

#[derive(Debug, Serialize, Deserialize, schemars::JsonSchema)]
pub struct Telemetry {
    pub session_id: Option<String>,
    pub observed_at_utc: String,
    pub fields: BTreeMap<String, TelemetryField>,
}

#[derive(Clone, Copy, Serialize)]
#[serde(rename_all = "lowercase")]
pub enum TelemetryKind {
    Tx,
    Rx,
    Audio,
}

/// Raw IC-7200 CI-V meter readings during a single PTT session.
/// Each field is polled independently. A missing sample differs from a zero.
#[derive(Debug, Serialize, Deserialize, schemars::JsonSchema)]
pub struct AttendedMeter {
    pub latest: u8,
    pub peak: u8,
    pub samples: u32,
    /// End of the last query, relative to the confirmed TX reply.
    pub elapsed_ms: u32,
}

#[derive(Debug, Serialize, Deserialize, schemars::JsonSchema)]
pub struct AttendedMeters {
    pub forward: Option<AttendedMeter>,
    pub swr: Option<AttendedMeter>,
    pub alc: Option<AttendedMeter>,
}

/// Observations from one locally armed supervisor. RF is never inferred from CAT.
#[derive(Debug, Serialize, Deserialize, schemars::JsonSchema)]
pub struct AttendedStatus {
    pub session_id: String,
    pub phase: String,
    pub state_revision: u64,
    pub frame_id: String,
    pub sha256: String,
    pub purpose: String,
    pub remaining_ms: u64,
    pub heartbeat_nonce: Option<String>,
    pub ptt_released: Option<bool>,
    pub audio_complete: bool,
    pub meters: Option<AttendedMeters>,
    pub fault: Option<String>,
    pub rf_verified: bool,
}

pub use bench::{BenchPermit, BenchStatus};

const DEFAULT_RIGCTLD_ADDR: &str = "hamlib:4532";
const DEFAULT_TIMEOUT_MS: u64 = 2_000;
const MAX_RIGCTLD_REPLY_BYTES: u64 = 512 * 1024;

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize, schemars::JsonSchema)]
#[serde(rename_all = "snake_case", tag = "type", content = "value")]
/// A typed radio value serialized for MCP as `{ "type": "...", "value": ... }`.
///
/// The selected variant must match the control's descriptor `value_type`.
pub enum ControlValue {
    /// Frequency in whole hertz.
    FrequencyHz(u64),
    /// Hamlib mode identifier, conventionally uppercase (for example `USB`).
    Mode(String),
    /// Observed PTT assertion state; it is not a keying request.
    PttState(bool),
    /// Hamlib's RFPOWER level is normalized from 0.0 (0%) to 1.0 (100%).
    RfPowerFraction(f64),
    /// Typed scalar values for capability-discovered Hamlib levels and parameters.
    Number(f64),
    /// Boolean values for capability-discovered Hamlib functions.
    Boolean(bool),
    /// Enumerated or textual values such as VFO and antenna identifiers.
    Text(String),
    /// Filter/passband width in hertz.
    PassbandHz(u32),
    /// Unsigned integer control value, such as a memory channel index.
    Integer(u64),
    /// Split operation state and transmit VFO selection.
    SplitVfo { enabled: bool, tx_vfo: String },
    /// Hamlib antenna index (backend indexing conventions may vary).
    AntennaIndex(u32),
    /// Signed tuning offset in hertz; sign is meaningful.
    SignedHertz(i64),
    /// Split transmit mode and passband width in hertz.
    ModePassband { mode: String, passband_hz: u32 },
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize, schemars::JsonSchema)]
#[serde(rename_all = "snake_case")]
/// Requested PTT operation. Assertion requires a dedicated one-use route.
pub enum PttAction {
    /// Request transmit/key-up. Denied on raw rigctld.
    KeyUp,
    /// Request receive/key-down. Release is intended to remain available as a safety action.
    KeyDown,
}

#[derive(Debug, Clone, Serialize, Deserialize, schemars::JsonSchema)]
/// PTT request metadata. Bound to one backend session.
pub struct PttRequest {
    /// Requested transition.
    pub action: PttAction,
    /// Required session handle for key-up.
    pub session_id: Option<String>,
    /// One-use permit for the current session.
    pub transmit_permit_id: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize, schemars::JsonSchema)]
/// Result of a PTT request, separating the request from observed hardware state.
pub struct PttObservation {
    /// The operation that was requested.
    pub requested_action: PttAction,
    /// Observed asserted state, if the backend supports readback.
    pub observed_ptt_asserted: Option<bool>,
    /// Whether release was positively observed/confirmed.
    pub release_confirmed: bool,
    /// UTC RFC 3339 observation timestamp.
    pub observed_at_utc: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, schemars::JsonSchema)]
/// Backend capability and current policy for one typed control.
pub struct ControlDescriptor {
    /// Exact ID accepted by `control` and `set_control`.
    pub control_id: String,
    /// Whether the backend reports the control as available.
    pub supported: bool,
    /// Whether a read may be attempted. Conditional reads may still be rejected.
    pub readable: bool,
    /// Stable explanation for an unavailable or conditional read.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub read_reason: Option<String>,
    /// Whether the installed configuration currently allows a write.
    pub writable: bool,
    /// Human-readable policy class; descriptive metadata, not enforcement itself.
    pub access_class: String,
    /// Short backend/control description.
    pub description: String,
    /// Expected `ControlValue` variant name.
    pub value_type: String,
    /// Inclusive minimum when the backend/profile provides one.
    pub minimum: Option<f64>,
    /// Inclusive maximum when the backend/profile provides one.
    pub maximum: Option<f64>,
    /// Valid symbolic values when known.
    pub enum_values: Vec<String>,
    /// Descriptive side-effect classification.
    pub side_effect_class: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, schemars::JsonSchema)]
/// Best-effort radio snapshot. Missing fields are represented by `None` and explained in `field_errors`.
pub struct RadioState {
    /// Optional backend-provided model or rig identification.
    pub radio_info: Option<String>,
    /// VFO frequency in hertz.
    pub frequency_hz: Option<u64>,
    /// Current mode identifier, generally Hamlib's symbolic name.
    pub mode: Option<String>,
    /// Current mode filter width in hertz.
    pub passband_hz: Option<u32>,
    /// Whether PTT is asserted, if the backend can observe it.
    pub ptt_asserted: Option<bool>,
    /// RF power as a normalized fraction, if readable.
    pub rf_power_fraction: Option<f64>,
    /// UTC RFC 3339 timestamp for this snapshot.
    pub observed_at_utc: String,
    /// Linkwise-process-local CAT revision; a write attempt advances it even if the outcome is uncertain.
    pub state_revision: u64,
    /// Stable classifications for unavailable fields.
    #[serde(default, skip_serializing_if = "BTreeMap::is_empty")]
    pub field_error_codes: BTreeMap<String, String>,
    /// Per-field read failures; a partial snapshot may still be useful.
    pub field_errors: BTreeMap<String, String>,
}

#[derive(Debug, Clone, Serialize, Deserialize, schemars::JsonSchema)]
/// Raw backend capability response plus normalized Linkwise descriptors.
pub struct RadioCapabilities {
    /// Unmodified or joined backend capability text, intended for diagnostics.
    pub backend_dump: String,
    /// Normalized control catalog used by MCP clients.
    pub controls: Vec<ControlDescriptor>,
    /// UTC RFC 3339 discovery timestamp.
    pub observed_at_utc: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, schemars::JsonSchema)]
/// MCP-facing result envelope. `status` values include `ok`, `denied`,
/// `unsupported`, `unavailable`, `readback_mismatch`, and `failed`;
/// the MCP adapter may additionally report `audit_failure`.
pub struct ApiResult<T> {
    /// Unique identifier for this returned result.
    pub request_id: String,
    /// Identifier shared by related request/completion audit records when applicable.
    pub correlation_id: String,
    /// UTC RFC 3339 result timestamp.
    pub observed_at_utc: String,
    /// Stable machine-readable outcome category.
    pub status: String,
    /// Present for successful operations; absent for ordinary failures.
    pub data: Option<T>,
    /// Non-fatal conditions or degraded guarantees.
    pub warnings: Vec<String>,
    /// Failure details; may also be populated when a side effect's outcome is uncertain.
    pub errors: Vec<String>,
    /// Stable radio diagnostic independent of the display message.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub error_code: Option<String>,
    /// Original rigctld status when supplied.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub hamlib_status: Option<i32>,
}

impl<T> ApiResult<T> {
    pub fn ok(data: T) -> Self {
        let now = chrono::Utc::now().to_rfc3339();
        Self {
            request_id: Uuid::new_v4().to_string(),
            correlation_id: Uuid::new_v4().to_string(),
            observed_at_utc: now,
            status: "ok".into(),
            data: Some(data),
            warnings: Vec::new(),
            error_code: None,
            hamlib_status: None,
            errors: Vec::new(),
        }
    }

    pub fn failed(message: impl Into<String>) -> Self {
        let now = chrono::Utc::now().to_rfc3339();
        Self {
            request_id: Uuid::new_v4().to_string(),
            correlation_id: Uuid::new_v4().to_string(),
            observed_at_utc: now,
            status: "failed".into(),
            data: None,
            warnings: Vec::new(),
            error_code: None,
            hamlib_status: None,
            errors: vec![message.into()],
        }
    }
}

fn parse_discovered_tokens(query: &str, line: &str) -> Result<Vec<String>, RadioError> {
    let tokens: Vec<String> = line
        .split(|character: char| character.is_whitespace() || character == ',')
        .map(|token| {
            token.trim_matches(|character: char| {
                !character.is_ascii_alphanumeric() && character != '_'
            })
        })
        .filter(|token| !token.is_empty())
        .map(str::to_ascii_uppercase)
        .collect();
    if tokens.is_empty() {
        return Err(RadioError::Protocol(format!(
            "no tokens returned for {query}"
        )));
    }
    Ok(tokens)
}

fn parse_capability_range(dump: &str, line_prefix: &str, name: &str) -> Option<(f64, f64)> {
    let line = dump.lines().find(|line| line.starts_with(line_prefix))?;
    let marker = format!("{name}(");
    let token = line
        .split_whitespace()
        .find(|token| token.starts_with(&marker))?;
    let range = token.strip_prefix(&marker)?.split_once(')')?.0;
    let (bounds, _) = range.split_once('/')?;
    let (minimum, maximum) = bounds.split_once("..")?;
    let (lo, hi) = (minimum.parse::<f64>().ok()?, maximum.parse::<f64>().ok()?);
    // Hamlib uses 0..0 for missing granularity.
    (lo.is_finite() && hi.is_finite() && lo < hi).then_some((lo, hi))
}

fn catalog_tokens(dump: &str, prefix: &str) -> Vec<String> {
    dump.lines()
        .find_map(|line| line.strip_prefix(prefix))
        .map(|line| {
            line.split_whitespace()
                .map(|token| token.split('(').next().unwrap_or(token))
                .map(|token| token.trim_matches(|c: char| !c.is_ascii_alphanumeric() && c != '_'))
                .filter(|token| !token.is_empty())
                .map(str::to_ascii_uppercase)
                .collect()
        })
        .unwrap_or_default()
}

fn capability_flag(dump: &str, capability: &str) -> bool {
    dump.lines().any(|line| {
        line.strip_prefix(capability)
            .and_then(|tail| tail.split_once(':'))
            .is_some_and(|(_, value)| value.trim() == "Y")
    })
}

#[derive(Debug, thiserror::Error)]
/// Radio operation errors. MCP maps each variant to a caller-visible status.
pub enum RadioError {
    /// The backend could not be reached or timed out.
    #[error("RADIO_UNAVAILABLE: {0}")]
    Unavailable(String),
    /// The backend does not advertise or implement the requested operation.
    #[error("CAPABILITY_UNSUPPORTED: {0}")]
    Unsupported(String),
    /// Local station policy or request validation denied the operation.
    #[error("POLICY_DENIED: {0}")]
    PolicyDenied(String),
    /// A write completed but required readback did not match or was unavailable.
    #[error("READBACK_MISMATCH: {0}")]
    ReadbackMismatch(String),
    /// Backend response was malformed or reported a protocol error.
    #[error("invalid radio response: {0}")]
    Protocol(String),
    #[error("invalid radio response: {command}: RPRT {status}")]
    Hamlib { command: String, status: i32 },
    #[error("no usable readback for {0}")]
    MissingValue(String),
}

impl RadioError {
    pub(crate) fn code(&self) -> &'static str {
        match self {
            Self::Hamlib { status: -11, .. } => "readback_unavailable",
            Self::Hamlib { status: -9, .. } => "command_rejected",
            Self::Hamlib { status: -1, .. } => "invalid_argument",
            Self::Hamlib { .. } => "hamlib_error",
            Self::MissingValue(_) => "missing_value",
            Self::Protocol(_) => "invalid_response",
            Self::Unavailable(_) => "backend_unavailable",
            Self::Unsupported(_) => "unsupported",
            Self::PolicyDenied(_) => "denied",
            Self::ReadbackMismatch(_) => "readback_mismatch",
        }
    }
}

#[async_trait]
/// Backend-independent async radio contract used by the MCP adapter.
///
/// Implementations must tolerate calls from concurrent MCP requests and
/// serialize backend operations where the underlying protocol requires it.
pub trait RadioControlPort: Send + Sync {
    /// Discover backend support and the effective local read/write policy.
    async fn capabilities(&self) -> Result<RadioCapabilities, RadioError>;
    /// Read a best-effort common state snapshot with per-field errors.
    async fn state(&self) -> Result<RadioState, RadioError>;
    /// Read one control identified by its exact descriptor ID.
    async fn control(&self, control_id: &str) -> Result<ControlValue, RadioError>;
    /// Request a typed write; implementations validate policy and value, then
    /// return resulting state only after their supported readback checks.
    async fn set_control(
        &self,
        control_id: &str,
        value: ControlValue,
        expected_revision: Option<u64>,
    ) -> Result<RadioState, RadioError>;
    /// Never infer readings from defaults or from a different radio backend.
    async fn telemetry(&self, _kind: TelemetryKind) -> Result<Telemetry, RadioError> {
        Err(RadioError::Unsupported(
            "telemetry unavailable on this route".into(),
        ))
    }
    /// Any device without an explicit bench implementation is inhibited.
    async fn bench_status(&self) -> Option<BenchStatus> {
        None
    }
    fn attended(&self) -> bool {
        false
    }
    async fn attended_status(&self) -> Result<Option<AttendedStatus>, RadioError> {
        Ok(None)
    }
    async fn attended_heartbeat(
        &self,
        _session: &str,
        _nonce: &str,
    ) -> Result<AttendedStatus, RadioError> {
        Err(RadioError::PolicyDenied("no attended session".into()))
    }
    /// Reserve a burst on a dedicated one-shot backend.
    async fn issue_bench_permit(
        &self,
        _session: &str,
        _revision: u64,
    ) -> Result<BenchPermit, RadioError> {
        Err(RadioError::PolicyDenied(
            "no simulated bench session".into(),
        ))
    }
    /// Request a PTT transition. Raw CAT key-up remains denied.
    async fn request_ptt(&self, request: PttRequest) -> Result<PttObservation, RadioError>;
}

#[derive(Clone)]
/// Hamlib `rigctld` TCP backend with bounded requests and serialized CAT access.
///
/// Write limits and enablement are read once from the process environment by
/// [`RigctldRadio::from_env`]. The revision counter is local to this instance.
pub struct RigctldRadio {
    address: String,
    timeout: Duration,
    command_revision: Arc<Mutex<u64>>,
    command_connection: Arc<Mutex<Option<BufReader<TcpStream>>>>,
    writes_enabled: bool,
    min_frequency_hz: Option<u64>,
    max_frequency_hz: Option<u64>,
    max_power_fraction: Option<f64>,
    allowed_modes: Vec<String>,
    enabled_hamlib_controls: Vec<String>,
}

enum ReplyFormat {
    Values(usize),
    Status,
    CapabilityDump,
}

struct RigctldReply {
    lines: Vec<String>,
    status: i32,
}

impl RigctldRadio {
    /// Build a backend from `LINKWISE_RIGCTLD_ADDR`, timeout, write enablement,
    /// frequency/power limits, allowed modes, and enabled-control settings.
    /// Invalid/missing optional values fall back to disabled/empty settings.
    pub fn from_env() -> Self {
        Self {
            address: env::var("LINKWISE_RIGCTLD_ADDR")
                .unwrap_or_else(|_| DEFAULT_RIGCTLD_ADDR.into()),
            timeout: Duration::from_millis(
                env::var("LINKWISE_RIGCTLD_TIMEOUT_MS")
                    .ok()
                    .and_then(|v| v.parse().ok())
                    .unwrap_or(DEFAULT_TIMEOUT_MS),
            ),
            command_revision: Arc::new(Mutex::new(0)),
            command_connection: Arc::new(Mutex::new(None)),
            writes_enabled: env::var("LINKWISE_RADIO_WRITES")
                .is_ok_and(|v| v.eq_ignore_ascii_case("true")),
            min_frequency_hz: env::var("LINKWISE_MIN_FREQ_HZ")
                .ok()
                .and_then(|v| v.parse().ok()),
            max_frequency_hz: env::var("LINKWISE_MAX_FREQ_HZ")
                .ok()
                .and_then(|v| v.parse().ok()),
            max_power_fraction: env::var("LINKWISE_MAX_POWER_FRACTION")
                .ok()
                .and_then(|v| v.parse::<f64>().ok()),
            allowed_modes: env::var("LINKWISE_ALLOWED_MODES")
                .unwrap_or_default()
                .split(',')
                .map(str::trim)
                .filter(|s| !s.is_empty())
                .map(str::to_ascii_uppercase)
                .collect(),
            enabled_hamlib_controls: env::var("LINKWISE_ENABLED_HAMLIB_CONTROLS")
                .unwrap_or_default()
                .split(',')
                .map(str::trim)
                .filter(|value| !value.is_empty())
                .map(str::to_ascii_uppercase)
                .collect(),
        }
    }

    async fn command_unlocked(
        &self,
        command: &str,
        format: ReplyFormat,
    ) -> Result<Vec<String>, RadioError> {
        let mut connection = self.command_connection.lock().await;
        self.command(&mut connection, command, format).await
    }

    async fn command(
        &self,
        slot: &mut Option<BufReader<TcpStream>>,
        command: &str,
        format: ReplyFormat,
    ) -> Result<Vec<String>, RadioError> {
        // A timeout or cancellation leaves the slot empty and drops the stream
        // with any partial response. The next command connects without replaying.
        let previous = slot.take();
        let operation = async {
            let mut stream = match previous {
                Some(stream) => stream,
                None => BufReader::new(
                    TcpStream::connect(&self.address)
                        .await
                        .map_err(|e| RadioError::Unavailable(e.to_string()))?,
                ),
            };
            let reply = Self::exchange(&mut stream, command).await?;
            Ok::<_, RadioError>((stream, reply))
        };
        let (stream, reply) = timeout(self.timeout, operation)
            .await
            .map_err(|_| RadioError::Unavailable(format!("{command} timed out")))??;
        *slot = Some(stream);
        Self::reply_values(command, format, reply)
    }

    async fn exchange(
        stream: &mut BufReader<TcpStream>,
        command: &str,
    ) -> Result<RigctldReply, RadioError> {
        let verb = command.split_ascii_whitespace().next().unwrap_or_default();
        let expected_header = match verb {
            "1" => "dump_caps",
            r"\get_info" => "get_info",
            "e" => "get_mem",
            "E" => "set_mem",
            "f" => "get_freq",
            "F" => "set_freq",
            "i" => "get_split_freq",
            "I" => "set_split_freq",
            "j" => "get_rit",
            "J" => "set_rit",
            "l" => "get_level",
            "L" => "set_level",
            "m" => "get_mode",
            "M" => "set_mode",
            "p" => "get_parm",
            "s" => "get_split_vfo",
            "S" => "set_split_vfo",
            "t" => "get_ptt",
            "T" => "set_ptt",
            "u" => "get_func",
            "U" => "set_func",
            "v" => "get_vfo",
            "V" => "set_vfo",
            "x" => "get_split_mode",
            "X" => "set_split_mode",
            "y" => "get_ant",
            "Y" => "set_ant",
            "z" => "get_xit",
            "Z" => "set_xit",
            _ => return Err(RadioError::Protocol(format!("unknown command {verb}"))),
        };
        // Hamlib's extended response protocol terminates even variable-length
        // replies with RPRT, so the next command starts on a fresh frame.
        stream
            .get_mut()
            .write_all(format!("+{command}\n").as_bytes())
            .await
            .map_err(|e| RadioError::Unavailable(e.to_string()))?;

        let mut has_header = false;
        let mut lines = Vec::new();
        let mut line = String::new();
        let mut reader = stream.take(MAX_RIGCTLD_REPLY_BYTES);
        loop {
            line.clear();
            reader
                .read_line(&mut line)
                .await
                .map_err(|e| RadioError::Unavailable(e.to_string()))?;
            if !line.ends_with('\n') {
                if reader.limit() == 0 {
                    return Err(RadioError::Protocol(format!(
                        "response to {command} exceeded {MAX_RIGCTLD_REPLY_BYTES} bytes"
                    )));
                }
                return Err(RadioError::Protocol(format!(
                    "incomplete response to {command}"
                )));
            }
            let line = line.trim();
            if line.is_empty() {
                continue;
            }
            if let Some(status) = line.strip_prefix("RPRT ") {
                let status = status
                    .parse()
                    .map_err(|_| RadioError::Protocol(format!("{command}: invalid {line}")))?;
                if status == 0 && !has_header {
                    return Err(RadioError::Protocol(format!(
                        "{command}: missing extended response header"
                    )));
                }
                return Ok(RigctldReply { lines, status });
            }
            if !has_header {
                if line.split_once(':').map(|(name, _)| name) != Some(expected_header) {
                    return Err(RadioError::Protocol(format!(
                        "{command}: invalid extended response header {line}"
                    )));
                }
                has_header = true;
                continue;
            }
            lines.push(line.to_owned());
        }
    }

    fn reply_values(
        command: &str,
        format: ReplyFormat,
        reply: RigctldReply,
    ) -> Result<Vec<String>, RadioError> {
        let RigctldReply { lines, status } = reply;
        if status != 0 {
            return Err(RadioError::Hamlib {
                command: command.into(),
                status,
            });
        }
        match format {
            ReplyFormat::Status if lines.is_empty() => Ok(lines),
            ReplyFormat::CapabilityDump if !lines.is_empty() => Ok(lines),
            ReplyFormat::Values(expected) if lines.len() >= expected => Ok(lines
                .into_iter()
                .take(expected)
                .map(|line| match line.split_once(':') {
                    Some((_, value)) => value.trim_start().to_owned(),
                    None => line,
                })
                .collect()),
            _ => Err(RadioError::Protocol(format!(
                "unexpected response to {command}"
            ))),
        }
    }

    async fn scalar_unlocked(&self, command: &str) -> Result<String, RadioError> {
        self.command_unlocked(command, ReplyFormat::Values(1))
            .await?
            .into_iter()
            .next()
            .ok_or_else(|| RadioError::Protocol(format!("empty response to {command}")))
    }

    async fn read_state_unlocked(&self, revision: u64) -> RadioState {
        let mut errors = BTreeMap::new();
        let mut codes = BTreeMap::new();
        let mut record = |field: &str, error: &RadioError| {
            errors.insert(field.into(), error.to_string());
            codes.insert(field.into(), error.code().into());
        };
        let info = match self.scalar_unlocked("\\get_info").await {
            Ok(value) if Self::known(&value) => Some(value),
            Ok(_) => {
                record("radio_info", &RadioError::MissingValue("radio_info".into()));
                None
            }
            Err(e) => {
                record("radio_info", &e);
                None
            }
        };
        let frequency_hz = match self.control_unlocked("frequency_hz").await {
            Ok(ControlValue::FrequencyHz(v)) => Some(v),
            Err(e) => {
                record("frequency_hz", &e);
                None
            }
            _ => unreachable!(),
        };
        let (mode, passband_hz) = match self.command_unlocked("m", ReplyFormat::Values(2)).await {
            Ok(values) => {
                let mode = values.first().filter(|v| Self::known(v)).cloned();
                let width = values[1].parse::<u32>().ok().filter(|n| *n > 0);
                if mode.is_none() {
                    record("mode", &RadioError::MissingValue("mode".into()));
                }
                if width.is_none() {
                    record(
                        "passband_hz",
                        &RadioError::MissingValue("passband_hz".into()),
                    );
                }
                (mode, width)
            }
            Err(e) => {
                record("mode", &e);
                record("passband_hz", &e);
                (None, None)
            }
        };
        let ptt_asserted = self
            .read_ptt_unlocked()
            .await
            .map_err(|e| record("ptt_asserted", &e))
            .ok();
        let rf_power_fraction = match self.control_unlocked("rf_power_fraction").await {
            Ok(ControlValue::RfPowerFraction(v)) => Some(v),
            Err(e) => {
                record("rf_power_fraction", &e);
                None
            }
            _ => unreachable!(),
        };
        RadioState {
            radio_info: info,
            frequency_hz,
            mode,
            passband_hz,
            ptt_asserted,
            rf_power_fraction,
            observed_at_utc: chrono::Utc::now().to_rfc3339(),
            state_revision: revision,
            field_error_codes: codes,
            field_errors: errors,
        }
    }

    fn parse_generic_id(control_id: &str) -> Option<(&'static str, String)> {
        let (kind, name) = control_id.split_once(':')?;
        let name = name.to_ascii_uppercase();
        let safe = !name.is_empty()
            && name
                .bytes()
                .all(|byte| byte.is_ascii_uppercase() || byte.is_ascii_digit() || byte == b'_');
        if !safe {
            return None;
        }
        match kind {
            "level" => Some(("level", name)),
            "function" => Some(("function", name)),
            "parameter" => Some(("parameter", name)),
            _ => None,
        }
    }

    async fn read_ptt_unlocked(&self) -> Result<bool, RadioError> {
        Self::parse_ptt(&self.scalar_unlocked("t").await?)
    }

    fn parse_ptt(value: &str) -> Result<bool, RadioError> {
        value
            .parse::<u8>()
            .map_err(|error| RadioError::Protocol(error.to_string()))
            .and_then(|v| match v {
                0..=3 => Ok(v != 0),
                _ => Err(RadioError::Protocol("invalid PTT".into())),
            })
    }

    async fn discovered_tokens_unlocked(&self, query: &str) -> Result<Vec<String>, RadioError> {
        let line = self.scalar_unlocked(query).await?;
        parse_discovered_tokens(query, &line)
    }

    fn require_writes_enabled(&self) -> Result<(), RadioError> {
        if self.writes_enabled {
            Ok(())
        } else {
            Err(RadioError::PolicyDenied("CAT writes disabled; set LINKWISE_RADIO_WRITES=true only with a qualified station profile".into()))
        }
    }

    fn control_enabled_by_profile(&self, control_id: &str) -> bool {
        self.enabled_hamlib_controls
            .iter()
            .any(|enabled| enabled.eq_ignore_ascii_case(control_id))
    }

    async fn capabilities_unlocked(&self) -> Result<RadioCapabilities, RadioError> {
        let lines = self
            .command_unlocked("1", ReplyFormat::CapabilityDump)
            .await?;
        let dump = lines.join("\n");
        let mut controls = Vec::new();
        for (id, description) in [
            ("frequency_hz", "frequency get/set"),
            ("mode", "mode and passband get/set"),
            ("rf_power_fraction", "normalized RF power level get/set"),
            ("ptt", "PTT state observation; key-up is managed separately"),
        ] {
            let readable = match id {
                "frequency_hz" => capability_flag(&dump, "Can get Frequency"),
                "mode" => capability_flag(&dump, "Can get Mode"),
                "rf_power_fraction" => {
                    catalog_tokens(&dump, "Get level:").contains(&"RFPOWER".into())
                }
                _ => capability_flag(&dump, "Can get PTT"),
            };
            let profile_allows_write = match id {
                "frequency_hz" => {
                    self.min_frequency_hz.is_some() && self.max_frequency_hz.is_some()
                }
                "mode" => !self.allowed_modes.is_empty(),
                "rf_power_fraction" => self.max_power_fraction.is_some(),
                _ => false,
            };
            let enum_values = if id == "mode" {
                // The dump also lists modes per band and filter.
                dump.lines()
                    .filter_map(|line| line.strip_prefix("Mode list:"))
                    .flat_map(str::split_whitespace)
                    .map(str::to_owned)
                    .collect::<std::collections::BTreeSet<_>>()
                    .into_iter()
                    .collect()
            } else {
                Vec::new()
            };
            controls.push(ControlDescriptor {
                control_id: id.into(),
                supported: readable,
                read_reason: None,
                readable,
                writable: readable && id != "ptt" && self.writes_enabled && profile_allows_write,
                access_class: if id == "ptt" {
                    "ptt_arbiter_only".into()
                } else if readable && self.writes_enabled && profile_allows_write {
                    "radio_control".into()
                } else {
                    "read_only".into()
                },
                description: description.into(),
                value_type: match id {
                    "frequency_hz" => "frequency_hz",
                    "mode" => "mode",
                    "rf_power_fraction" => "rf_power_fraction",
                    _ => "ptt_state",
                }
                .into(),
                minimum: if id == "rf_power_fraction" {
                    parse_capability_range(&dump, "Set level:", "RFPOWER").map(|range| range.0)
                } else if id == "frequency_hz" {
                    self.min_frequency_hz.map(|value| value as f64)
                } else {
                    None
                },
                maximum: if id == "frequency_hz" {
                    self.max_frequency_hz.map(|value| value as f64)
                } else if id == "rf_power_fraction" {
                    match (
                        self.max_power_fraction,
                        parse_capability_range(&dump, "Set level:", "RFPOWER"),
                    ) {
                        (Some(profile_max), Some((_, backend_max))) => {
                            Some(profile_max.min(backend_max))
                        }
                        (Some(profile_max), None) => Some(profile_max),
                        (None, Some((_, backend_max))) => Some(backend_max),
                        _ => None,
                    }
                } else {
                    None
                },
                enum_values,
                side_effect_class: if id == "ptt" {
                    "transmit"
                } else {
                    "operational"
                }
                .into(),
            });
        }
        for (id, description) in [
            ("vfo", "Current VFO"),
            ("passband_hz", "Mode filter/passband width"),
            ("split_vfo", "Split enablement and TX VFO"),
            ("antenna_selection", "RX and TX antenna selectors"),
            ("memory_channel", "Current memory channel"),
            ("rit_hz", "Receiver incremental tuning offset"),
            ("xit_hz", "Transmitter incremental tuning offset"),
            ("split_frequency_hz", "Split transmit frequency"),
            ("split_mode", "Split transmit mode and passband"),
        ] {
            let (get_cap, set_cap) = match id {
                "vfo" => ("Can get VFO", "Can set VFO"),
                "passband_hz" => ("Can get Mode", "Can set Mode"),
                "split_vfo" => ("Can get Split VFO", "Can set Split VFO"),
                "antenna_selection" => ("Can get Ant", "Can set Ant"),
                "memory_channel" => ("Can get Mem", "Can set Mem"),
                "rit_hz" => ("Can get RIT", "Can set RIT"),
                "xit_hz" => ("Can get XIT", "Can set XIT"),
                "split_frequency_hz" => ("Can get Split Freq", "Can set Split Freq"),
                _ => ("Can get Split Mode", "Can set Split Mode"),
            };
            let readable = capability_flag(&dump, get_cap);
            let backend_settable = capability_flag(&dump, set_cap);
            let enum_values = if id == "vfo" {
                catalog_tokens(&dump, "VFO list:")
            } else {
                Vec::new()
            };
            controls.push(ControlDescriptor {
                control_id: id.into(),
                supported: readable,
                read_reason: None,
                readable,
                writable: backend_settable
                    && self.writes_enabled
                    && self.control_enabled_by_profile(id),
                access_class: if backend_settable
                    && self.writes_enabled
                    && self.control_enabled_by_profile(id)
                {
                    "radio_control"
                } else {
                    "read_only"
                }
                .into(),
                description: description.into(),
                value_type: match id {
                    "vfo" => "text",
                    "passband_hz" => "passband_hz",
                    "split_vfo" => "split_vfo",
                    "antenna_selection" => "antenna_index",
                    "memory_channel" => "integer",
                    "rit_hz" | "xit_hz" => "signed_hertz",
                    "split_frequency_hz" => "frequency_hz",
                    "split_mode" => "mode_passband",
                    _ => "unknown",
                }
                .into(),
                minimum: None,
                maximum: None,
                enum_values,
                side_effect_class: if id == "memory_channel" {
                    "disruptive"
                } else {
                    "operational"
                }
                .into(),
            });
        }
        for kind in ["level", "function", "parameter"] {
            let (get_prefix, set_prefix) = match kind {
                "level" => ("Get level:", "Set level:"),
                "function" => ("Get functions:", "Set functions:"),
                _ => ("Get parameters:", "Set parameters:"),
            };
            let get_names = catalog_tokens(&dump, get_prefix);
            let set_names = catalog_tokens(&dump, set_prefix);
            let names: std::collections::BTreeSet<String> =
                get_names.iter().chain(set_names.iter()).cloned().collect();
            for name in names {
                let control_id = format!("{kind}:{name}");
                let enabled = self.control_enabled_by_profile(&control_id);
                let readable = get_names.contains(&name);
                let settable = set_names.contains(&name);
                let rf_triggering_function = kind == "function"
                    && matches!(
                        name.as_str(),
                        "SEND_MORSE" | "SEND_VOICE_MEM" | "TBURST" | "TUNER" | "TUNING"
                    );
                let writable = settable
                    && enabled
                    && self.writes_enabled
                    && kind != "parameter"
                    && !rf_triggering_function
                    && !(kind == "level" && name == "RFPOWER" && self.max_power_fraction.is_none());
                let range_line = match kind {
                    "level" if settable => Some("Set level:"),
                    "level" => Some("Get level:"),
                    "parameter" => Some("Get parameters:"),
                    _ => None,
                };
                let numeric_range =
                    range_line.and_then(|prefix| parse_capability_range(&dump, prefix, &name));
                let (minimum, maximum) = if kind == "level" && name == "RFPOWER" {
                    (
                        numeric_range.map(|range| range.0),
                        numeric_range
                            .zip(self.max_power_fraction)
                            .map(|(range, profile_max)| range.1.min(profile_max))
                            .or_else(|| numeric_range.map(|range| range.1)),
                    )
                } else {
                    (
                        numeric_range.map(|range| range.0),
                        numeric_range.map(|range| range.1),
                    )
                };
                controls.push(ControlDescriptor {
                    control_id,
                    supported: readable || settable,
                    read_reason: None,
                    readable,
                    writable,
                    access_class: if writable {
                        "radio_control"
                    } else {
                        "read_only"
                    }
                    .into(),
                    description: format!("Hamlib {kind} {name}"),
                    value_type: match kind {
                        "function" => "boolean",
                        _ => "number",
                    }
                    .into(),
                    minimum,
                    maximum,
                    enum_values: if kind == "function" {
                        vec!["false".into(), "true".into()]
                    } else {
                        Vec::new()
                    },
                    side_effect_class: if rf_triggering_function {
                        "transmit"
                    } else if kind == "level" && name == "RFPOWER" {
                        "transmit_power"
                    } else if kind == "parameter" {
                        "service_level"
                    } else {
                        "operational"
                    }
                    .into(),
                });
            }
        }
        Self::apply_read_limits(&dump, &mut controls);
        Ok(RadioCapabilities {
            backend_dump: dump,
            controls,
            observed_at_utc: chrono::Utc::now().to_rfc3339(),
        })
    }

    fn apply_read_limits(dump: &str, controls: &mut [ControlDescriptor]) {
        let field = |prefix: &str| {
            dump.lines()
                .find_map(|line| line.strip_prefix(prefix))
                .map(str::trim)
        };
        let pinned = field("Caps dump for model:") == Some("3061")
            && field("Hamlib version:")
                .is_some_and(|v| v.split_whitespace().nth(1) == Some("4.7.2"));
        for c in controls {
            let id = c.control_id.as_str();
            let reason = match id {
                "ptt" if field("PTT type:") == Some("None") => "ptt_route_disabled",
                // ic7200.c lists parameter flags but has no get_parm callback.
                "function:ARO" if pinned => "backend_getter_missing",
                _ if pinned && id.starts_with("parameter:") => "backend_getter_missing",
                _ if !c.readable => "not_advertised",
                _ => {
                    match id {
                        "function:MON" | "function:TONE" | "function:TSQL" if pinned => {
                            c.read_reason = Some("conditional_on_radio".into())
                        }
                        "split_frequency_hz" | "split_mode" => {
                            c.read_reason = Some("requires_split_readback".into())
                        }
                        // This backend returns signed dB relative to S9.
                        "level:STRENGTH" if pinned => c.minimum = None,
                        _ => {}
                    }
                    continue;
                }
            };
            c.readable = false;
            c.read_reason = Some(reason.into());
        }
    }

    async fn control_unlocked(&self, control_id: &str) -> Result<ControlValue, RadioError> {
        let value = self.raw_control_unlocked(control_id).await?;
        let valid = match &value {
            ControlValue::FrequencyHz(n) => *n > 0,
            ControlValue::PassbandHz(n) => *n > 0,
            ControlValue::Mode(m) | ControlValue::Text(m) => Self::known(m),
            ControlValue::ModePassband { mode, passband_hz } => {
                Self::known(mode) && *passband_hz > 0
            }
            ControlValue::RfPowerFraction(n) => (0.0..=1.0).contains(n),
            ControlValue::Number(n) if control_id == "level:RFPOWER" => (0.0..=1.0).contains(n),
            ControlValue::Number(n) => n.is_finite(),
            _ => true,
        };
        if !valid {
            return Err(RadioError::MissingValue(control_id.into()));
        }
        Ok(value)
    }

    fn known(s: &str) -> bool {
        !s.trim().is_empty() && !s.trim().eq_ignore_ascii_case("none")
    }

    async fn raw_control_unlocked(&self, control_id: &str) -> Result<ControlValue, RadioError> {
        match control_id {
            "frequency_hz" => self
                .scalar_unlocked("f")
                .await?
                .parse::<u64>()
                .map(ControlValue::FrequencyHz)
                .map_err(|e| RadioError::Protocol(e.to_string())),
            "vfo" => self.scalar_unlocked("v").await.map(ControlValue::Text),
            "mode" => self.scalar_unlocked("m").await.map(ControlValue::Mode),
            "passband_hz" => self
                .command_unlocked("m", ReplyFormat::Values(2))
                .await?
                .get(1)
                .ok_or_else(|| RadioError::Protocol("passband missing".into()))?
                .parse::<u32>()
                .map(ControlValue::PassbandHz)
                .map_err(|error| RadioError::Protocol(error.to_string())),
            "split_vfo" => {
                let values = self.command_unlocked("s", ReplyFormat::Values(2)).await?;
                let enabled = values
                    .first()
                    .ok_or_else(|| RadioError::Protocol("split state missing".into()))?
                    .parse::<u8>()
                    .map_err(|error| RadioError::Protocol(error.to_string()))?
                    != 0;
                let tx_vfo = values
                    .get(1)
                    .ok_or_else(|| RadioError::Protocol("split TX VFO missing".into()))?
                    .clone();
                Ok(ControlValue::SplitVfo { enabled, tx_vfo })
            }
            "antenna_selection" => self
                .scalar_unlocked("y")
                .await?
                .parse::<u32>()
                .map(ControlValue::AntennaIndex)
                .map_err(|error| RadioError::Protocol(error.to_string())),
            "memory_channel" => self
                .scalar_unlocked("e")
                .await?
                .parse::<u64>()
                .map(ControlValue::Integer)
                .map_err(|error| RadioError::Protocol(error.to_string())),
            "rit_hz" => self
                .scalar_unlocked("j")
                .await?
                .parse::<i64>()
                .map(ControlValue::SignedHertz)
                .map_err(|error| RadioError::Protocol(error.to_string())),
            "xit_hz" => self
                .scalar_unlocked("z")
                .await?
                .parse::<i64>()
                .map(ControlValue::SignedHertz)
                .map_err(|error| RadioError::Protocol(error.to_string())),
            "split_frequency_hz" => self
                .scalar_unlocked("i")
                .await?
                .parse::<u64>()
                .map(ControlValue::FrequencyHz)
                .map_err(|error| RadioError::Protocol(error.to_string())),
            "split_mode" => {
                let values = self.command_unlocked("x", ReplyFormat::Values(2)).await?;
                let mode = values
                    .first()
                    .ok_or_else(|| RadioError::Protocol("split mode missing".into()))?
                    .clone();
                let passband_hz = values
                    .get(1)
                    .ok_or_else(|| RadioError::Protocol("split passband missing".into()))?
                    .parse::<u32>()
                    .map_err(|error| RadioError::Protocol(error.to_string()))?;
                Ok(ControlValue::ModePassband { mode, passband_hz })
            }
            "rf_power_fraction" => self
                .scalar_unlocked("l RFPOWER")
                .await?
                .parse::<f64>()
                .map(ControlValue::RfPowerFraction)
                .map_err(|e| RadioError::Protocol(e.to_string())),
            "ptt" => self.read_ptt_unlocked().await.map(ControlValue::PttState),
            other => {
                let (kind, name) = Self::parse_generic_id(other)
                    .ok_or_else(|| RadioError::Unsupported(other.into()))?;
                let query = match kind {
                    "level" => "l ?",
                    "function" => "u ?",
                    "parameter" => "p ?",
                    _ => return Err(RadioError::Unsupported(other.into())),
                };
                if !self
                    .discovered_tokens_unlocked(query)
                    .await?
                    .contains(&name)
                {
                    return Err(RadioError::Unsupported(other.into()));
                }
                if kind == "level" || kind == "parameter" {
                    let command = if kind == "level" { "l" } else { "p" };
                    self.scalar_unlocked(&format!("{command} {name}"))
                        .await?
                        .parse::<f64>()
                        .map(ControlValue::Number)
                        .map_err(|e| RadioError::Protocol(e.to_string()))
                } else {
                    self.scalar_unlocked(&format!("u {name}"))
                        .await?
                        .parse::<u8>()
                        .map_err(|e| RadioError::Protocol(e.to_string()))
                        .and_then(|v| match v {
                            0 | 1 => Ok(ControlValue::Boolean(v == 1)),
                            _ => Err(RadioError::Protocol("invalid boolean".into())),
                        })
                }
            }
        }
    }
}

#[async_trait]
impl RadioControlPort for RigctldRadio {
    async fn telemetry(&self, kind: TelemetryKind) -> Result<Telemetry, RadioError> {
        if !matches!(kind, TelemetryKind::Rx) {
            return Err(RadioError::Unsupported("attended telemetry only".into()));
        }
        // Keep one connection and revision. No PTT, DCD, VFO or split queries.
        let _revision = self.command_revision.lock().await;
        let caps = self.capabilities_unlocked().await?;
        let mut fields = BTreeMap::new();
        let mut stamps = Vec::new();
        for (id, unit) in [
            ("level:RAWSTR", "raw"),
            ("level:STRENGTH", "dB relative to S9"),
            ("level:AGC", "Hamlib code"),
            ("level:RF", "fraction"),
            ("level:PREAMP", "dB"),
            ("level:ATT", "dB"),
            ("level:SQL", "fraction"),
            ("passband_hz", "Hz"),
            ("level:PBT_IN", "fraction"),
            ("level:PBT_OUT", "fraction"),
            ("function:NR", "bool"),
            ("function:NB", "bool"),
            ("function:ANF", "bool"),
            ("function:MN", "bool"),
            ("level:NR", "fraction"),
            ("level:NB", "fraction"),
        ] {
            let mut field = TelemetryField {
                value: None,
                source: format!("rigctld/{id}"),
                unit: unit.into(),
                sampled_at_utc: None,
                age_ms: None,
                validity: "unsupported".into(),
                phase: "rx_snapshot".into(),
            };
            if caps
                .controls
                .iter()
                .any(|c| c.control_id == id && c.readable)
            {
                let result = self.control_unlocked(id).await;
                let stamp = std::time::Instant::now();
                field.value = match result {
                    Ok(ControlValue::Number(n)) => Some(serde_json::json!(n)),
                    Ok(ControlValue::PassbandHz(n)) => Some(serde_json::json!(n)),
                    Ok(ControlValue::Boolean(b)) => Some(serde_json::json!(b)),
                    Err(e @ (RadioError::Unavailable(_) | RadioError::Protocol(_))) => {
                        return Err(e);
                    }
                    Err(e) => {
                        field.validity = e.code().into();
                        None
                    }
                    _ => return Err(RadioError::Protocol("unexpected RX telemetry type".into())),
                };
                if field.value.is_some() {
                    field.sampled_at_utc = Some(chrono::Utc::now().to_rfc3339());
                    field.validity = "valid".into();
                    stamps.push((id, stamp));
                }
            }
            fields.insert(id.to_owned(), field);
        }
        let now = std::time::Instant::now();
        for (id, stamp) in stamps {
            let age = now.duration_since(stamp);
            let field = fields.get_mut(id).unwrap();
            field.age_ms = Some(age.as_millis() as u64);
            if age > Duration::from_secs(5) {
                field.validity = "stale".into();
            }
        }
        Ok(Telemetry {
            session_id: None,
            observed_at_utc: chrono::Utc::now().to_rfc3339(),
            fields,
        })
    }

    async fn capabilities(&self) -> Result<RadioCapabilities, RadioError> {
        let _revision = self.command_revision.lock().await;
        self.capabilities_unlocked().await
    }

    async fn state(&self) -> Result<RadioState, RadioError> {
        let revision = self.command_revision.lock().await;
        let state = self.read_state_unlocked(*revision).await;
        // Do not join measurements across a dropped connection into one fresh snapshot.
        if state
            .field_error_codes
            .values()
            .any(|code| matches!(code.as_str(), "backend_unavailable" | "invalid_response"))
        {
            return Err(RadioError::Unavailable("interrupted radio snapshot".into()));
        }
        if state.frequency_hz.is_none() && state.mode.is_none() {
            return Err(RadioError::Unavailable(
                "no radio state fields could be read".into(),
            ));
        }
        Ok(state)
    }

    async fn control(&self, control_id: &str) -> Result<ControlValue, RadioError> {
        let _revision = self.command_revision.lock().await;
        // A backend may supply a guessed current VFO despite lacking a getter.
        if matches!(
            control_id,
            "vfo" | "split_vfo" | "antenna_selection" | "memory_channel" | "rit_hz" | "xit_hz"
        ) && !self
            .capabilities_unlocked()
            .await?
            .controls
            .iter()
            .any(|c| c.control_id == control_id && c.readable)
        {
            return Err(RadioError::Unsupported(control_id.into()));
        }
        self.control_unlocked(control_id).await
    }

    async fn set_control(
        &self,
        control_id: &str,
        mut value: ControlValue,
        expected_revision: Option<u64>,
    ) -> Result<RadioState, RadioError> {
        self.require_writes_enabled()?;
        if !matches!(
            control_id,
            "frequency_hz" | "mode" | "rf_power_fraction" | "ptt"
        ) && !self.control_enabled_by_profile(control_id)
        {
            return Err(RadioError::PolicyDenied(format!(
                "{control_id} is not enabled in LINKWISE_ENABLED_HAMLIB_CONTROLS"
            )));
        }
        let mut revision = self.command_revision.lock().await;
        if expected_revision.is_some_and(|expected| expected != *revision) {
            return Err(RadioError::PolicyDenied(format!(
                "stale state revision; current revision is {revision}"
            )));
        }
        if self.read_ptt_unlocked().await? {
            return Err(RadioError::PolicyDenied(
                "radio is transmitting; control write denied".into(),
            ));
        }
        match &mut value {
            ControlValue::Text(symbol)
            | ControlValue::Mode(symbol)
            | ControlValue::ModePassband { mode: symbol, .. }
            | ControlValue::SplitVfo { tx_vfo: symbol, .. } => {
                *symbol = symbol.trim().to_ascii_uppercase();
            }
            _ => {}
        }
        let expected_value = value.clone();
        let command = match (control_id, value) {
            ("frequency_hz", ControlValue::FrequencyHz(hz)) => {
                let (Some(min), Some(max)) = (self.min_frequency_hz, self.max_frequency_hz) else {
                    return Err(RadioError::PolicyDenied("frequency writes require configured LINKWISE_MIN_FREQ_HZ and LINKWISE_MAX_FREQ_HZ".into()));
                };
                if hz < min || hz > max {
                    return Err(RadioError::PolicyDenied(
                        "frequency is outside the installed station profile".into(),
                    ));
                }
                format!("F {hz}")
            }
            ("vfo", ControlValue::Text(vfo)) => {
                if !vfo.is_empty()
                    && vfo
                        .bytes()
                        .all(|byte| byte.is_ascii_uppercase() || byte.is_ascii_digit())
                    && self.discovered_tokens_unlocked("V ?").await?.contains(&vfo)
                {
                    format!("V {vfo}")
                } else {
                    return Err(RadioError::Unsupported(format!(
                        "invalid or unsupported VFO {vfo}"
                    )));
                }
            }
            ("mode", ControlValue::Mode(mode)) => {
                if self.allowed_modes.is_empty()
                    || !self.allowed_modes.iter().any(|allowed| allowed == &mode)
                {
                    return Err(RadioError::PolicyDenied(
                        "mode is not in LINKWISE_ALLOWED_MODES".into(),
                    ));
                }
                format!("M {mode} 0")
            }
            ("passband_hz", ControlValue::PassbandHz(passband)) => {
                if passband > 100_000 {
                    return Err(RadioError::PolicyDenied(
                        "passband exceeds safety bound".into(),
                    ));
                }
                let mode = self.scalar_unlocked("m").await?;
                format!("M {mode} {passband}")
            }
            ("split_vfo", ControlValue::SplitVfo { enabled, tx_vfo }) => {
                if tx_vfo.is_empty()
                    || !tx_vfo
                        .bytes()
                        .all(|byte| byte.is_ascii_uppercase() || byte.is_ascii_digit())
                    || !self
                        .discovered_tokens_unlocked("V ?")
                        .await?
                        .contains(&tx_vfo)
                {
                    return Err(RadioError::Unsupported(format!(
                        "invalid or unsupported split TX VFO {tx_vfo}"
                    )));
                }
                if enabled {
                    let (Some(min), Some(max)) = (self.min_frequency_hz, self.max_frequency_hz)
                    else {
                        return Err(RadioError::PolicyDenied(
                            "split mode requires station frequency limits".into(),
                        ));
                    };
                    let tx_frequency = self
                        .scalar_unlocked("i")
                        .await?
                        .parse::<u64>()
                        .map_err(|error| RadioError::Protocol(error.to_string()))?;
                    if tx_frequency < min || tx_frequency > max {
                        return Err(RadioError::PolicyDenied(
                            "current split transmit frequency is outside the station profile"
                                .into(),
                        ));
                    }
                }
                format!("S {} {tx_vfo}", u8::from(enabled))
            }
            ("antenna_selection", ControlValue::AntennaIndex(antenna)) => format!("Y {antenna}"),
            ("memory_channel", ControlValue::Integer(channel)) => {
                if channel > i32::MAX as u64 {
                    return Err(RadioError::PolicyDenied(
                        "memory channel out of range".into(),
                    ));
                }
                format!("E {channel}")
            }
            ("rit_hz", ControlValue::SignedHertz(offset)) => {
                if offset.unsigned_abs() > 100_000 {
                    return Err(RadioError::PolicyDenied(
                        "RIT offset exceeds 100 kHz".into(),
                    ));
                }
                format!("J {offset}")
            }
            ("xit_hz", ControlValue::SignedHertz(offset)) => {
                if offset.unsigned_abs() > 100_000 {
                    return Err(RadioError::PolicyDenied(
                        "XIT offset exceeds 100 kHz".into(),
                    ));
                }
                format!("Z {offset}")
            }
            ("split_frequency_hz", ControlValue::FrequencyHz(hz)) => {
                let (Some(min), Some(max)) = (self.min_frequency_hz, self.max_frequency_hz) else {
                    return Err(RadioError::PolicyDenied(
                        "split frequency writes require station frequency limits".into(),
                    ));
                };
                if hz < min || hz > max {
                    return Err(RadioError::PolicyDenied(
                        "split frequency is outside the installed station profile".into(),
                    ));
                }
                format!("I {hz}")
            }
            ("split_mode", ControlValue::ModePassband { mode, passband_hz }) => {
                if self.allowed_modes.is_empty()
                    || !self.allowed_modes.iter().any(|allowed| allowed == &mode)
                    || passband_hz > 100_000
                {
                    return Err(RadioError::PolicyDenied(
                        "split mode or passband is outside the installed station profile".into(),
                    ));
                }
                format!("X {mode} {passband_hz}")
            }
            ("rf_power_fraction", ControlValue::RfPowerFraction(value)) => {
                let Some(max) = self.max_power_fraction else {
                    return Err(RadioError::PolicyDenied(
                        "power writes require LINKWISE_MAX_POWER_FRACTION".into(),
                    ));
                };
                let dump = self
                    .command_unlocked("1", ReplyFormat::CapabilityDump)
                    .await?
                    .join("\n");
                let (backend_min, backend_max) =
                    parse_capability_range(&dump, "Set level:", "RFPOWER").unwrap_or((0.0, 1.0));
                if !value.is_finite()
                    || !(backend_min..=backend_max.min(max).min(1.0)).contains(&value)
                {
                    return Err(RadioError::PolicyDenied(
                        "power fraction exceeds the installed station profile".into(),
                    ));
                }
                format!("L RFPOWER {value}")
            }
            (other, ControlValue::Number(value)) => {
                let (_, name) = Self::parse_generic_id(other)
                    .filter(|(kind, _)| *kind == "level")
                    .ok_or_else(|| RadioError::Unsupported(other.into()))?;
                let query = "L ?";
                if !self
                    .discovered_tokens_unlocked(query)
                    .await?
                    .contains(&name)
                {
                    return Err(RadioError::Unsupported(other.into()));
                }
                if !value.is_finite() {
                    return Err(RadioError::PolicyDenied("non-finite level value".into()));
                }
                let dump = self
                    .command_unlocked("1", ReplyFormat::CapabilityDump)
                    .await?
                    .join("\n");
                let Some((minimum, maximum)) = parse_capability_range(&dump, "Set level:", &name)
                else {
                    return Err(RadioError::PolicyDenied(format!(
                        "Hamlib did not report a writable numeric range for level {name}"
                    )));
                };
                if value < minimum || value > maximum {
                    return Err(RadioError::PolicyDenied(format!(
                        "{name} must be within Hamlib range {minimum}..={maximum}"
                    )));
                }
                if name == "RFPOWER" {
                    let Some(max) = self.max_power_fraction else {
                        return Err(RadioError::PolicyDenied(
                            "RFPOWER writes require LINKWISE_MAX_POWER_FRACTION".into(),
                        ));
                    };
                    if !(0.0..=max.min(1.0)).contains(&value) {
                        return Err(RadioError::PolicyDenied(
                            "RFPOWER value exceeds the installed station profile".into(),
                        ));
                    }
                }
                format!("L {name} {value}")
            }
            (other, ControlValue::Boolean(value)) => {
                let (_, name) = Self::parse_generic_id(other)
                    .filter(|(kind, _)| *kind == "function")
                    .ok_or_else(|| RadioError::Unsupported(other.into()))?;
                if matches!(
                    name.as_str(),
                    "SEND_MORSE" | "SEND_VOICE_MEM" | "TBURST" | "TUNER" | "TUNING"
                ) {
                    return Err(RadioError::PolicyDenied(
                        "potentially transmit-triggering Hamlib function is not directly callable"
                            .into(),
                    ));
                }
                if !self
                    .discovered_tokens_unlocked("U ?")
                    .await?
                    .contains(&name)
                {
                    return Err(RadioError::Unsupported(other.into()));
                }
                format!("U {name} {}", u8::from(value))
            }
            ("ptt", _) => {
                return Err(RadioError::PolicyDenied(
                    "PTT writes are available only through the PTT arbiter".into(),
                ));
            }
            (other, _) => return Err(RadioError::Unsupported(other.into())),
        };

        // A lost reply can hide an applied write. Invalidate prior revisions before sending it.
        *revision = revision.saturating_add(1);
        self.command_unlocked(&command, ReplyFormat::Status).await?;
        let actual = self.control_unlocked(control_id).await?;
        let matches = match (&expected_value, &actual) {
            (ControlValue::RfPowerFraction(expected), ControlValue::RfPowerFraction(actual)) => {
                (expected - actual).abs() <= 0.01
            }
            (expected, actual) => expected == actual,
        };
        if !matches {
            return Err(RadioError::ReadbackMismatch(format!(
                "requested {expected_value:?}, read back {actual:?}"
            )));
        }
        let state = self.read_state_unlocked(*revision).await;
        if state.field_errors.contains_key(control_id) {
            return Err(RadioError::ReadbackMismatch(format!(
                "could not verify {control_id}"
            )));
        }
        Ok(state)
    }

    async fn request_ptt(&self, request: PttRequest) -> Result<PttObservation, RadioError> {
        if request.action == PttAction::KeyUp {
            return Err(RadioError::PolicyDenied(
                "physical PTT key-up is disabled".into(),
            ));
        }
        // Release owns a separate connection and bypasses ordinary CAT locking.
        let mut connection = None;
        self.command(&mut connection, "T 0", ReplyFormat::Status)
            .await?;
        let observed = self
            .command(&mut connection, "t", ReplyFormat::Values(1))
            .await
            .ok()
            .and_then(|reply| Self::parse_ptt(&reply[0]).ok());
        Ok(PttObservation {
            requested_action: PttAction::KeyDown,
            observed_ptt_asserted: observed,
            release_confirmed: observed == Some(false),
            observed_at_utc: chrono::Utc::now().to_rfc3339(),
        })
    }
}

/// No-device backend used by Compose development and simulation profiles.
/// Only the dedicated bench constructor enables simulated PTT.
/// In-memory radio backend for MCP development; it does not model rigctld or RF.
#[derive(Clone)]
pub struct SimulatedRadio {
    state: Arc<Mutex<bench::Simulation>>,
}

impl SimulatedRadio {
    pub fn from_env() -> Self {
        Self::new(false)
    }

    /// Local process startup grants one simulation session. No CAT or audio.
    pub fn bench() -> Self {
        Self::new(true)
    }

    fn new(commissioning: bool) -> Self {
        let mut radio = RadioState {
            radio_info: Some("Linkwise simulated radio (no hardware connection)".into()),
            frequency_hz: Some(28_120_000),
            mode: Some("USB".into()),
            passband_hz: Some(2_400),
            ptt_asserted: Some(false),
            rf_power_fraction: Some(0.0),
            observed_at_utc: chrono::Utc::now().to_rfc3339(),
            state_revision: 0,
            field_error_codes: BTreeMap::new(),
            field_errors: BTreeMap::new(),
        };
        let bench = commissioning.then(|| bench::Bench::new(&mut radio));
        Self {
            state: Arc::new(Mutex::new(bench::Simulation { radio, bench })),
        }
    }
}

#[async_trait]
impl RadioControlPort for SimulatedRadio {
    async fn capabilities(&self) -> Result<RadioCapabilities, RadioError> {
        let writable = self.state.lock().await.bench.is_none();
        Ok(RadioCapabilities {
            backend_dump: "Linkwise simulated radio (no hardware connection)".into(),
            controls: vec![
                ControlDescriptor {
                    control_id: "frequency_hz".into(),
                    supported: true,
                    read_reason: None,
                    readable: true,
                    writable,
                    access_class: "simulation_only".into(),
                    description: "Simulated VFO frequency".into(),
                    value_type: "frequency_hz".into(),
                    minimum: None,
                    maximum: None,
                    enum_values: Vec::new(),
                    side_effect_class: "simulation_only".into(),
                },
                ControlDescriptor {
                    control_id: "mode".into(),
                    supported: true,
                    read_reason: None,
                    readable: true,
                    writable,
                    access_class: "simulation_only".into(),
                    description: "Simulated operating mode".into(),
                    value_type: "mode".into(),
                    minimum: None,
                    maximum: None,
                    enum_values: Vec::new(),
                    side_effect_class: "simulation_only".into(),
                },
                ControlDescriptor {
                    control_id: "rf_power_fraction".into(),
                    supported: true,
                    read_reason: None,
                    readable: true,
                    writable,
                    access_class: "simulation_only".into(),
                    description: "Simulated normalized RF power".into(),
                    value_type: "rf_power_fraction".into(),
                    minimum: Some(0.0),
                    maximum: Some(1.0),
                    enum_values: Vec::new(),
                    side_effect_class: "simulation_only".into(),
                },
                ControlDescriptor {
                    control_id: "ptt".into(),
                    supported: true,
                    read_reason: None,
                    readable: true,
                    writable: false,
                    access_class: "ptt_arbiter_only".into(),
                    description: "Simulated PTT readback".into(),
                    value_type: "ptt_state".into(),
                    minimum: None,
                    maximum: None,
                    enum_values: vec!["false".into(), "true".into()],
                    side_effect_class: "ptt_arbiter_only".into(),
                },
            ],
            observed_at_utc: chrono::Utc::now().to_rfc3339(),
        })
    }
    async fn state(&self) -> Result<RadioState, RadioError> {
        let mut sim = self.state.lock().await;
        sim.expire(tokio::time::Instant::now());
        Ok(sim.radio.clone())
    }
    async fn control(&self, control_id: &str) -> Result<ControlValue, RadioError> {
        let state = self.state().await?;
        match control_id {
            "frequency_hz" => state
                .frequency_hz
                .map(ControlValue::FrequencyHz)
                .ok_or_else(|| RadioError::Unavailable("simulated frequency unavailable".into())),
            "mode" => state
                .mode
                .clone()
                .map(ControlValue::Mode)
                .ok_or_else(|| RadioError::Unavailable("simulated mode unavailable".into())),
            "rf_power_fraction" => state
                .rf_power_fraction
                .map(ControlValue::RfPowerFraction)
                .ok_or_else(|| RadioError::Unavailable("simulated power unavailable".into())),
            "ptt" => state
                .ptt_asserted
                .map(ControlValue::PttState)
                .ok_or_else(|| RadioError::Unavailable("simulated PTT unavailable".into())),
            other => Err(RadioError::Unsupported(other.into())),
        }
    }
    async fn set_control(
        &self,
        control_id: &str,
        value: ControlValue,
        expected_revision: Option<u64>,
    ) -> Result<RadioState, RadioError> {
        let mut sim = self.state.lock().await;
        if sim.bench.is_some() {
            return Err(RadioError::PolicyDenied(
                "simulated bench configuration is fixed".into(),
            ));
        }
        let state = &mut sim.radio;
        if expected_revision.is_some_and(|revision| revision != state.state_revision) {
            return Err(RadioError::PolicyDenied(
                "stale simulated state revision".into(),
            ));
        }
        match (control_id, value) {
            ("frequency_hz", ControlValue::FrequencyHz(hz))
                if (150_000..=1_500_000_000).contains(&hz) =>
            {
                state.frequency_hz = Some(hz)
            }
            ("frequency_hz", ControlValue::FrequencyHz(_)) => {
                return Err(RadioError::PolicyDenied(
                    "simulated frequency must be between 150 kHz and 1.5 GHz".into(),
                ));
            }
            ("mode", ControlValue::Mode(mode))
                if [
                    "AM", "CW", "USB", "LSB", "RTTY", "FM", "WFM", "CWR", "RTTYR",
                ]
                .contains(&mode.trim().to_ascii_uppercase().as_str()) =>
            {
                state.mode = Some(mode.trim().to_ascii_uppercase())
            }
            ("mode", ControlValue::Mode(_)) => {
                return Err(RadioError::PolicyDenied(
                    "unsupported simulated mode".into(),
                ));
            }
            ("rf_power_fraction", ControlValue::RfPowerFraction(power))
                if power.is_finite() && (0.0..=1.0).contains(&power) =>
            {
                state.rf_power_fraction = Some(power)
            }
            ("rf_power_fraction", ControlValue::RfPowerFraction(_)) => {
                return Err(RadioError::PolicyDenied(
                    "simulated power must be between 0 and 1".into(),
                ));
            }
            ("ptt", _) => {
                return Err(RadioError::PolicyDenied(
                    "PTT key-up is unavailable in simulation".into(),
                ));
            }
            (other, _) => return Err(RadioError::Unsupported(other.into())),
        }
        state.state_revision = state.state_revision.saturating_add(1);
        state.observed_at_utc = chrono::Utc::now().to_rfc3339();
        Ok(state.clone())
    }

    async fn bench_status(&self) -> Option<BenchStatus> {
        self.state.lock().await.status()
    }

    async fn issue_bench_permit(
        &self,
        session: &str,
        revision: u64,
    ) -> Result<BenchPermit, RadioError> {
        self.state.lock().await.issue(session, revision)
    }

    async fn request_ptt(&self, request: PttRequest) -> Result<PttObservation, RadioError> {
        self.simulate_ptt(request).await
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use tokio::{io::AsyncReadExt, net::TcpListener, sync::oneshot};

    async fn test_rig() -> (RigctldRadio, TcpListener) {
        let listener = TcpListener::bind((std::net::Ipv4Addr::LOCALHOST, 0))
            .await
            .unwrap();
        let radio = RigctldRadio {
            address: listener.local_addr().unwrap().to_string(),
            timeout: Duration::from_secs(2),
            command_revision: Arc::new(Mutex::new(0)),
            command_connection: Arc::new(Mutex::new(None)),
            writes_enabled: true,
            min_frequency_hz: Some(7_000_000),
            max_frequency_hz: Some(7_300_000),
            max_power_fraction: None,
            allowed_modes: vec!["USB".into()],
            enabled_hamlib_controls: vec!["PASSBAND_HZ".into()],
        };
        (radio, listener)
    }

    async fn accept(listener: &TcpListener) -> BufReader<TcpStream> {
        BufReader::new(listener.accept().await.unwrap().0)
    }

    async fn expect_command(stream: &mut BufReader<TcpStream>, expected: &str) {
        let mut command = String::new();
        stream.read_line(&mut command).await.unwrap();
        assert_eq!(command.trim_end(), expected);
    }

    async fn expect_disconnect(stream: &mut BufReader<TcpStream>) {
        let result = stream.read(&mut [0; 1]).await;
        assert!(
            matches!(&result, Ok(0))
                || result.is_err_and(|error| error.kind() == std::io::ErrorKind::ConnectionReset)
        );
    }

    async fn answer(stream: &mut BufReader<TcpStream>, expected: &str, response: &str) {
        expect_command(stream, expected).await;
        stream
            .get_mut()
            .write_all(response.as_bytes())
            .await
            .unwrap();
    }

    async fn answer_mode(stream: &mut BufReader<TcpStream>, width: u32) {
        answer(
            stream,
            "+m",
            &format!("get_mode:\nMode: USB\nPassband: {width}\nRPRT 0\n"),
        )
        .await;
    }

    async fn answer_frequency(stream: &mut BufReader<TcpStream>, frequency: u64) {
        answer(
            stream,
            "+f",
            &format!("get_freq:\nFrequency: {frequency}\nRPRT 0\n"),
        )
        .await;
    }

    async fn answer_state(stream: &mut BufReader<TcpStream>, frequency: u64, width: u32) {
        answer(stream, "+\\get_info", "get_info:\nInfo: Dummy\nRPRT 0\n").await;
        answer_frequency(stream, frequency).await;
        answer_mode(stream, width).await;
        answer(stream, "+t", "get_ptt:\nPTT: 0\nRPRT 0\n").await;
        answer(stream, "+l RFPOWER", "get_level: RFPOWER\n0.25\nRPRT 0\n").await;
    }

    #[tokio::test]
    async fn rx_snapshot_preserves_signed_strength_and_disabled_controls() {
        let (radio, listener) = test_rig().await;
        let backend = tokio::spawn(async move {
            let mut stream = accept(&listener).await;
            answer(
                &mut stream,
                "+1",
                "dump_caps:\nPTT type: None\nCan get Mode: Y\nGet level: RAWSTR STRENGTH\nRPRT 0\n",
            )
            .await;
            for (key, value) in [("RAWSTR", "88"), ("STRENGTH", "-11")] {
                answer(
                    &mut stream,
                    "+l ?",
                    "get_level: ?\nRAWSTR STRENGTH\nRPRT 0\n",
                )
                .await;
                answer(
                    &mut stream,
                    &format!("+l {key}"),
                    &format!("get_level: {key}\n{value}\nRPRT 0\n"),
                )
                .await;
            }
            answer_mode(&mut stream, 2400).await;
        });
        let rx = radio.telemetry(TelemetryKind::Rx).await.unwrap();
        assert_eq!(
            rx.fields["level:STRENGTH"].value,
            Some(serde_json::json!(-11.0))
        );
        assert_eq!(
            rx.fields["passband_hz"].value,
            Some(serde_json::json!(2400))
        );
        assert!(rx.fields["level:RAWSTR"].age_ms.is_some());
        assert!(rx.fields["level:RF"].value.is_none());
        assert_eq!(rx.fields["level:RF"].validity, "unsupported");
        assert!(!rx.fields.contains_key("ptt"));
        assert!(radio.telemetry(TelemetryKind::Tx).await.is_err());
        backend.await.unwrap();
    }

    #[tokio::test]
    async fn broken_rx_snapshot_does_not_reconnect_mid_sample() {
        let (radio, listener) = test_rig().await;
        let backend = tokio::spawn(async move {
            let mut stream = accept(&listener).await;
            answer(&mut stream, "+1", "dump_caps:\nCan get Mode: Y\nRPRT 0\n").await;
            answer(&mut stream, "+m", "get_mode:\nMode: USB\n").await;
        });
        assert!(radio.telemetry(TelemetryKind::Rx).await.is_err());
        backend.await.unwrap();
    }

    #[tokio::test]
    async fn rigctld_reuses_one_socket_for_framed_reads_and_writes() {
        let (radio, listener) = test_rig().await;
        let backend = tokio::spawn(async move {
            let mut stream = accept(&listener).await;
            answer_mode(&mut stream, 2400).await;
            answer(
                &mut stream,
                "+1",
                "dump_caps:\nCan get Mode:\tY\nCan set Mode: Y\nRPRT 0\n",
            )
            .await;
            answer(&mut stream, "+t", "get_ptt:\nRPRT -4\n").await;
            answer_mode(&mut stream, 2400).await;
            answer(
                &mut stream,
                "+1",
                "dump_caps:\nCan get Split VFO: Y\nRPRT 0\n",
            )
            .await;
            answer(
                &mut stream,
                "+s",
                "get_split_vfo:\nSplit: 1\nTX VFO: VFOB\nRPRT 0\n",
            )
            .await;
            answer(
                &mut stream,
                "+x",
                "get_split_mode:\nTX Mode: USB\nTX Passband: 1800\nRPRT 0\n",
            )
            .await;
            answer(&mut stream, "+t", "get_ptt:\nPTT: 0\nRPRT 0\n").await;
            answer_mode(&mut stream, 2400).await;
            answer(&mut stream, "+M USB 1800", "set_mode: USB 1800\nRPRT 0\n").await;
            answer_mode(&mut stream, 1800).await;
            answer_state(&mut stream, 7_100_000, 1800).await;
        });

        assert_eq!(
            radio.control("mode").await.unwrap(),
            ControlValue::Mode("USB".into())
        );
        let caps = radio.capabilities().await.unwrap();
        assert!(capability_flag(&caps.backend_dump, "Can get Mode"));
        assert!(matches!(
            radio.control("ptt").await,
            Err(RadioError::Hamlib { status: -4, .. })
        ));
        assert_eq!(
            radio.control("passband_hz").await.unwrap(),
            ControlValue::PassbandHz(2400)
        );
        assert_eq!(
            radio.control("split_vfo").await.unwrap(),
            ControlValue::SplitVfo {
                enabled: true,
                tx_vfo: "VFOB".into(),
            }
        );
        assert_eq!(
            radio.control("split_mode").await.unwrap(),
            ControlValue::ModePassband {
                mode: "USB".into(),
                passband_hz: 1800,
            }
        );
        let state = radio
            .set_control("passband_hz", ControlValue::PassbandHz(1800), Some(0))
            .await
            .unwrap();
        assert_eq!(state.mode.as_deref(), Some("USB"));
        assert_eq!(state.passband_hz, Some(1800));
        assert!(state.field_errors.is_empty());
        backend.await.unwrap();
    }

    #[tokio::test]
    async fn rigctld_release_can_proceed_during_serialized_write_readback() {
        let (radio, listener) = test_rig().await;
        let (reading, readback_started) = oneshot::channel();
        let backend = tokio::spawn(async move {
            let mut ordinary = accept(&listener).await;
            answer(&mut ordinary, "+t", "get_ptt:\nPTT: 0\nRPRT 0\n").await;
            answer(&mut ordinary, "+F 7100000", "set_freq: 7100000\nRPRT 0\n").await;
            expect_command(&mut ordinary, "+f").await;
            reading.send(()).unwrap();

            let mut release = accept(&listener).await;
            answer(&mut release, "+T 0", "set_ptt: 0\nRPRT 0\n").await;
            answer(&mut release, "+t", "get_ptt:\nPTT: 1\nRPRT 0\n").await;
            ordinary
                .get_mut()
                .write_all(b"get_freq:\nFrequency: 7100000\nRPRT 0\n")
                .await
                .unwrap();
            answer_state(&mut ordinary, 7_100_000, 2400).await;

            answer(&mut ordinary, "+t", "get_ptt:\nPTT: 0\nRPRT 0\n").await;
            answer(&mut ordinary, "+F 7200000", "set_freq: 7200000\nRPRT 0\n").await;
            answer_frequency(&mut ordinary, 7_200_000).await;
            answer_state(&mut ordinary, 7_200_000, 2400).await;
        });
        let first = tokio::spawn({
            let radio = radio.clone();
            async move {
                radio
                    .set_control("frequency_hz", ControlValue::FrequencyHz(7_100_000), None)
                    .await
                    .unwrap()
            }
        });
        readback_started.await.unwrap();

        let (second, release) = tokio::join!(
            biased;
            radio.set_control("frequency_hz", ControlValue::FrequencyHz(7_200_000), None),
            radio.request_ptt(PttRequest {
                action: PttAction::KeyDown,
                session_id: None,
                transmit_permit_id: None,
            }),
        );
        let first = first.await.unwrap();
        assert_eq!(first.frequency_hz, Some(7_100_000));
        assert_eq!(first.state_revision, 1);
        let second = second.unwrap();
        assert_eq!(second.frequency_hz, Some(7_200_000));
        assert_eq!(second.state_revision, 2);
        let release = release.unwrap();
        assert_eq!(release.observed_ptt_asserted, Some(true));
        assert!(!release.release_confirmed);
        backend.await.unwrap();
    }

    #[tokio::test]
    async fn rigctld_unacknowledged_write_invalidates_prior_revision() {
        let (radio, listener) = test_rig().await;
        let backend = tokio::spawn(async move {
            let mut stream = accept(&listener).await;
            answer(&mut stream, "+t", "get_ptt:\nPTT: 0\nRPRT 0\n").await;
            answer(&mut stream, "+F 7100000", "set_freq: 7100000\nRPRT 0").await;
            drop(stream);

            let mut next = accept(&listener).await;
            answer_frequency(&mut next, 7_100_000).await;
        });
        let result = radio
            .set_control(
                "frequency_hz",
                ControlValue::FrequencyHz(7_100_000),
                Some(0),
            )
            .await;
        assert!(matches!(result, Err(RadioError::Protocol(_))));
        let result = radio
            .set_control(
                "frequency_hz",
                ControlValue::FrequencyHz(7_200_000),
                Some(0),
            )
            .await;
        assert!(matches!(result, Err(RadioError::PolicyDenied(_))));
        assert_eq!(
            radio.control("frequency_hz").await.unwrap(),
            ControlValue::FrequencyHz(7_100_000)
        );
        backend.await.unwrap();
    }

    #[tokio::test]
    async fn rigctld_discards_a_socket_after_cancellation_mid_reply() {
        let (radio, listener) = test_rig().await;
        let (reply_started, started) = oneshot::channel();
        let backend = tokio::spawn(async move {
            let mut stream = accept(&listener).await;
            answer(&mut stream, "+m", "get_mode:\nMode: USB\n").await;
            reply_started.send(()).unwrap();
            expect_disconnect(&mut stream).await;

            let mut next = accept(&listener).await;
            answer_frequency(&mut next, 7_200_000).await;
        });
        let pending = tokio::spawn({
            let radio = radio.clone();
            async move { radio.control("mode").await }
        });
        started.await.unwrap();
        pending.abort();
        assert!(pending.await.unwrap_err().is_cancelled());
        assert_eq!(
            radio.control("frequency_hz").await.unwrap(),
            ControlValue::FrequencyHz(7_200_000)
        );
        backend.await.unwrap();
    }

    #[tokio::test]
    async fn rigctld_rejects_a_reply_to_the_wrong_command() {
        let (radio, listener) = test_rig().await;
        let backend = tokio::spawn(async move {
            let mut stream = accept(&listener).await;
            answer(&mut stream, "+t", "get_freq:\nFrequency: 0\nRPRT 0\n").await;
            expect_disconnect(&mut stream).await;

            let mut next = accept(&listener).await;
            answer(&mut next, "+t", "get_ptt:\nPTT: 1\nRPRT 0\n").await;
        });
        assert!(matches!(
            radio.control("ptt").await,
            Err(RadioError::Protocol(message)) if message.contains("invalid extended response header")
        ));
        assert_eq!(
            radio.control("ptt").await.unwrap(),
            ControlValue::PttState(true)
        );
        backend.await.unwrap();
    }

    #[tokio::test]
    async fn rigctld_reconnects_after_an_unterminated_reply_times_out() {
        let (mut radio, listener) = test_rig().await;
        radio.timeout = Duration::from_millis(200);
        let backend = tokio::spawn(async move {
            let mut stream = accept(&listener).await;
            answer(&mut stream, "+m", "get_mode:\nMode: USB\nPassband: 2400\n").await;
            expect_disconnect(&mut stream).await;

            let mut next = accept(&listener).await;
            answer_frequency(&mut next, 7_100_000).await;
        });
        assert!(matches!(
            radio.control("mode").await,
            Err(RadioError::Unavailable(message)) if message == "m timed out"
        ));
        assert_eq!(
            radio.control("frequency_hz").await.unwrap(),
            ControlValue::FrequencyHz(7_100_000)
        );
        backend.await.unwrap();
    }

    #[tokio::test]
    async fn no_snapshot_across_disconnect_or_inferred_vfo() {
        let (radio, listener) = test_rig().await;
        let backend = tokio::spawn(async move {
            let mut first = accept(&listener).await;
            answer(&mut first, "+1", "dump_caps:\nCan get VFO: N\nRPRT 0\n").await;
            answer(&mut first, "+\\get_info", "get_info:\nInfo: None\nRPRT 0\n").await;
            answer_frequency(&mut first, 7_100_000).await;
            expect_command(&mut first, "+m").await;
            drop(first);
            let mut next = accept(&listener).await;
            answer(&mut next, "+t", "get_ptt:\nRPRT -11\n").await;
            answer(&mut next, "+l RFPOWER", "get_level:\nValue: 1\nRPRT 0\n").await;
            answer_state(&mut next, 7_200_000, 2400).await;
        });
        assert!(matches!(
            radio.control("vfo").await,
            Err(RadioError::Unsupported(_))
        ));
        assert!(matches!(
            radio.state().await,
            Err(RadioError::Unavailable(_))
        ));
        assert_eq!(radio.state().await.unwrap().frequency_hz, Some(7_200_000));
        backend.await.unwrap();
    }

    #[test]
    fn ptt_status_validation() {
        assert!(!RigctldRadio::parse_ptt("0").unwrap());
        assert!(RigctldRadio::parse_ptt("1").unwrap());
        assert!(RigctldRadio::parse_ptt("255").is_err());
    }

    #[test]
    fn generic_hamlib_control_ids_are_allowlisted() {
        assert_eq!(
            RigctldRadio::parse_generic_id("level:af"),
            Some(("level", "AF".into()))
        );
        assert_eq!(
            RigctldRadio::parse_generic_id("function:nb"),
            Some(("function", "NB".into()))
        );
        assert_eq!(RigctldRadio::parse_generic_id("level:RAW COMMAND"), None);
        assert_eq!(RigctldRadio::parse_generic_id("vfo:VFOA"), None);
    }

    #[test]
    fn discovered_tokens_are_normalized_without_accepting_empty_responses() {
        assert_eq!(
            parse_discovered_tokens("l ?", "AF, RFPOWER  MICGAIN").unwrap(),
            vec!["AF", "RFPOWER", "MICGAIN"]
        );
        assert!(parse_discovered_tokens("l ?", " \n ").is_err());
    }

    #[test]
    fn hamlib_numeric_ranges_are_parsed_from_dump_caps() {
        let dump =
            "Set level: AF(0..1/0.1) RFPOWER(0.05..1/0.01)\nSet parameters: BACKLIGHT(0..1/0.01)";
        assert_eq!(
            parse_capability_range(dump, "Set level:", "RFPOWER"),
            Some((0.05, 1.0))
        );
        assert_eq!(
            parse_capability_range(dump, "Set parameters:", "BACKLIGHT"),
            Some((0.0, 1.0))
        );
        assert_eq!(parse_capability_range(dump, "Set level:", "UNKNOWN"), None);
    }

    #[test]
    fn dump_caps_catalog_parser_handles_tabs_and_numeric_descriptors() {
        let dump = "Can get Frequency:\tY\nMode list: AM USB\nGet level: RFPOWER(0.05..1/0.01) AF(0..1/0.1)";
        assert!(capability_flag(dump, "Can get Frequency"));
        assert!(!capability_flag(dump, "Can set Frequency"));
        assert_eq!(catalog_tokens(dump, "Mode list:"), vec!["AM", "USB"]);
        assert_eq!(catalog_tokens(dump, "Get level:"), vec!["RFPOWER", "AF"]);
    }

    #[tokio::test]
    async fn simulated_state_is_well_formed_and_controls_are_memory_only() {
        let radio = SimulatedRadio::from_env();
        let state = radio.state().await.expect("simulated state");
        assert_eq!(state.frequency_hz, Some(28_120_000));
        assert_eq!(state.mode.as_deref(), Some("USB"));
        assert_eq!(state.ptt_asserted, Some(false));
        assert!(state.field_errors.is_empty());
        let changed = radio
            .set_control(
                "frequency_hz",
                ControlValue::FrequencyHz(7_100_000),
                Some(0),
            )
            .await
            .expect("simulated writes update in-memory state");
        assert_eq!(changed.frequency_hz, Some(7_100_000));
        assert_eq!(changed.state_revision, 1);
        assert_eq!(
            radio.control("frequency_hz").await.unwrap(),
            ControlValue::FrequencyHz(7_100_000)
        );
        assert!(
            radio
                .set_control(
                    "frequency_hz",
                    ControlValue::FrequencyHz(7_100_000),
                    Some(0)
                )
                .await
                .is_err(),
            "stale revisions are rejected"
        );
    }

    #[tokio::test]
    async fn simulated_ptt_only_allows_release() {
        let radio = SimulatedRadio::from_env();
        let released = radio
            .request_ptt(PttRequest {
                action: PttAction::KeyDown,
                session_id: None,
                transmit_permit_id: None,
            })
            .await
            .expect("key-down should be permitted");
        assert!(released.release_confirmed);
        assert_eq!(released.observed_ptt_asserted, Some(false));

        let keyed_up = radio
            .request_ptt(PttRequest {
                action: PttAction::KeyUp,
                session_id: Some("session".into()),
                transmit_permit_id: Some("permit".into()),
            })
            .await;
        assert!(matches!(keyed_up, Err(RadioError::PolicyDenied(_))));
    }

    #[tokio::test]
    async fn simulated_controls_are_writable_except_ptt() {
        let radio = SimulatedRadio::from_env();
        let capabilities = radio.capabilities().await.expect("capabilities");
        assert!(!capabilities.controls.is_empty());
        assert!(capabilities.controls.iter().all(|control| {
            control.supported
                && control.readable
                && (control.writable == (control.control_id != "ptt"))
        }));
    }
}
