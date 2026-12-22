//! A process-local one-shot PTT exercise. There is deliberately no device route.
mod recovery;
use super::{PttAction, PttObservation, PttRequest, RadioError, RadioState, SimulatedRadio};
use chrono::Utc;
use recovery::{Recovery, RecoveryState};
use std::time::Duration;
use tokio::time::Instant;
use uuid::Uuid;

const SESSION: Duration = Duration::from_secs(60);
const PERMIT: Duration = Duration::from_secs(5);
const BURST: Duration = Duration::from_secs(1);
const FREQUENCY: u64 = 7_098_500;

/// Selected once at local startup. No client payload can inject a fault.
#[derive(
    Debug,
    Default,
    Clone,
    Copy,
    PartialEq,
    Eq,
    serde::Serialize,
    serde::Deserialize,
    schemars::JsonSchema,
)]
#[serde(rename_all = "snake_case")]
pub enum BenchScenario {
    #[default]
    Normal,
    StuckPtt,
    ReadbackLost,
    CutoffUnavailable,
    CutoffTimeout,
    AcceptedStillOn,
    HostFreeze,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, serde::Serialize, schemars::JsonSchema)]
#[serde(rename_all = "snake_case")]
pub enum StopCause {
    KeyDown,
    Watchdog,
    OperatorCutoff,
    WatchdogRecovery,
}

#[derive(
    Debug, Clone, Copy, PartialEq, Eq, serde::Serialize, serde::Deserialize, schemars::JsonSchema,
)]
#[serde(rename_all = "snake_case")]
pub enum CutoffOutcome {
    OffRequestAccepted,
    NoCommandSent,
    OutcomeUnknown,
}

#[derive(Debug, Clone, Copy, serde::Serialize, serde::Deserialize, schemars::JsonSchema)]
#[serde(deny_unknown_fields)]
pub struct SimulatedCutoff {
    pub outcome: CutoffOutcome,
    /// Independent simulated load observation. No real hardware is queried.
    pub simulated_bank_on: Option<bool>,
    pub power_verified: bool,
    pub off_requests: u8,
}

#[derive(Debug, Clone, Copy, serde::Serialize, schemars::JsonSchema)]
pub struct BenchStop {
    pub cause: StopCause,
    /// Release readback before the simulated supply can disappear.
    pub ptt_after_release: Option<bool>,
    pub cutoff: Option<SimulatedCutoff>,
}

#[derive(Debug, serde::Serialize, schemars::JsonSchema)]
pub struct BenchStatus {
    pub session_id: String,
    pub phase: String,
    pub scenario: BenchScenario,
    pub stop: Option<BenchStop>,
    pub recovery: Option<RecoveryState>,
    pub state_revision: u64,
    pub remaining_ms: u64,
    pub max_key_up_ms: u64,
}

#[derive(Debug, serde::Serialize, schemars::JsonSchema)]
pub struct BenchPermit {
    pub session_id: String,
    pub transmit_permit_id: String,
    pub valid_for_ms: u64,
    pub max_key_up_ms: u64,
}

pub(super) struct Simulation {
    pub radio: RadioState,
    pub bench: Option<Bench>,
}

pub(super) struct Bench {
    session: String,
    until: Instant,
    phase: Phase,
    scenario: BenchScenario,
    stop: Option<BenchStop>,
    recovery: Option<Recovery>,
    off_requests: u8,
}

enum Phase {
    Ready,
    Issued { id: String, expires: Instant },
    Keyed { release: Instant },
    Closed,
    Faulted,
}

fn denied(reason: &str) -> RadioError {
    RadioError::PolicyDenied(reason.into())
}

impl Bench {
    pub(super) fn new(radio: &mut RadioState, scenario: BenchScenario) -> Self {
        radio.frequency_hz = Some(FREQUENCY);
        radio.passband_hz = Some(2300);
        Self {
            session: Uuid::new_v4().to_string(),
            until: Instant::now() + SESSION,
            phase: Phase::Ready,
            scenario,
            stop: None,
            recovery: None,
            off_requests: 0,
        }
    }

    fn verify(&self, radio: &RadioState, id: &str) -> Result<(), RadioError> {
        if id != self.session
            || radio.state_revision != 0
            || radio.frequency_hz != Some(FREQUENCY)
            || radio.mode.as_deref() != Some("USB")
            || radio.passband_hz != Some(2300)
            || radio.ptt_asserted != Some(false)
            || radio.rf_power_fraction != Some(0.0)
            || !radio.field_errors.is_empty()
            || !radio.field_error_codes.is_empty()
        {
            return Err(denied(
                "wrong session or unverified simulated radio configuration",
            ));
        }
        Ok(())
    }

    fn deadline(&self) -> Option<Instant> {
        match self.phase {
            Phase::Ready => Some(self.until),
            Phase::Issued { expires, .. } => Some(expires),
            Phase::Keyed { release } => Some(release),
            Phase::Closed | Phase::Faulted => None,
        }
    }

    // This models the off-only utility's three outcomes entirely in memory.
    // The fake load can remain energized even when the request is accepted.
    fn cut(&mut self, scenario: BenchScenario) -> SimulatedCutoff {
        use BenchScenario::*;
        use CutoffOutcome::*;
        let (outcome, simulated_bank_on) = match scenario {
            HostFreeze => (NoCommandSent, None),
            CutoffUnavailable => (NoCommandSent, Some(true)),
            CutoffTimeout => (OutcomeUnknown, None),
            AcceptedStillOn => (OffRequestAccepted, Some(true)),
            _ => (OffRequestAccepted, Some(false)),
        };
        if outcome != NoCommandSent {
            self.off_requests += 1;
        }
        SimulatedCutoff {
            outcome,
            simulated_bank_on,
            power_verified: false,
            off_requests: self.off_requests,
        }
    }
}

impl SimulatedCutoff {
    fn valid_recovery_result(&self) -> bool {
        use CutoffOutcome::*;
        !self.power_verified
            && matches!(
                (self.outcome, self.off_requests, self.simulated_bank_on),
                (NoCommandSent, 0, Some(true))
                    | (OffRequestAccepted, 1, Some(_))
                    | (OutcomeUnknown, 1, None)
            )
    }
}

impl Simulation {
    /// The first stop consumes the session. Never replace a failed release
    /// with a later synthetic successful read or retry an ambiguous cutoff.
    fn stop(&mut self, cause: StopCause) {
        let Some(bench) = self.bench.as_mut() else {
            if self.radio.ptt_asserted != Some(false) {
                self.transition(Some(false));
            }
            return;
        };
        if matches!(bench.phase, Phase::Closed | Phase::Faulted) {
            return;
        }
        let keyed = matches!(bench.phase, Phase::Keyed { .. });
        let observed = if keyed {
            match bench.scenario {
                BenchScenario::Normal => Some(false),
                BenchScenario::ReadbackLost | BenchScenario::HostFreeze => None,
                _ => Some(true),
            }
        } else {
            self.radio.ptt_asserted
        };
        let failed = observed != Some(false);
        let cutoff =
            (failed || cause == StopCause::OperatorCutoff).then(|| bench.cut(bench.scenario));
        bench.phase = if failed || cutoff.is_some() {
            Phase::Faulted
        } else {
            Phase::Closed
        };
        bench.stop = Some(BenchStop {
            cause,
            ptt_after_release: observed,
            cutoff,
        });
        // With lost power or an uncertain outcome, current PTT is unreadable.
        let current = match cutoff {
            Some(cut) if cut.simulated_bank_on != Some(true) => None,
            _ => observed,
        };
        if keyed || cutoff.is_some() {
            self.transition(current);
        }
    }

    pub(super) fn operator_cutoff(&mut self, session: &str) -> Result<BenchStatus, RadioError> {
        if self.bench.as_ref().is_none_or(|b| b.session != session) {
            return Err(denied("wrong or absent simulated bench session"));
        }
        self.expire(Instant::now());
        if matches!(self.bench.as_ref().unwrap().phase, Phase::Closed) {
            return Err(denied("simulated bench already closed"));
        }
        self.stop(StopCause::OperatorCutoff);
        Ok(self.status().unwrap())
    }

    fn transition(&mut self, asserted: Option<bool>) {
        self.radio.ptt_asserted = asserted;
        self.radio.state_revision += 1;
        self.radio.observed_at_utc = Utc::now().to_rfc3339();
    }

    pub(super) fn expire(&mut self, now: Instant) {
        let Some(bench) = self.bench.as_mut() else {
            return;
        };
        if bench.deadline().is_some_and(|end| now >= end) {
            if matches!(bench.phase, Phase::Keyed { .. }) {
                self.stop(StopCause::Watchdog);
            } else {
                bench.phase = Phase::Closed;
            }
        }
    }

    pub(super) fn status(&mut self) -> Option<BenchStatus> {
        let now = Instant::now();
        self.expire(now);
        let bench = self.bench.as_ref()?;
        Some(BenchStatus {
            session_id: bench.session.clone(),
            scenario: bench.scenario,
            stop: bench.stop,
            recovery: bench.recovery.as_ref().map(|r| r.state),
            phase: match bench.phase {
                Phase::Ready => "ready",
                Phase::Issued { .. } => "issued",
                Phase::Keyed { .. } => "keyed",
                Phase::Closed => "closed",
                Phase::Faulted => "faulted",
            }
            .into(),
            state_revision: self.radio.state_revision,
            remaining_ms: bench
                .deadline()
                .map_or(0, |end| (end - now).as_millis() as u64),
            max_key_up_ms: BURST.as_millis() as u64,
        })
    }

    pub(super) fn issue(
        &mut self,
        session: &str,
        revision: u64,
    ) -> Result<BenchPermit, RadioError> {
        let now = Instant::now();
        self.expire(now);
        let bench = self
            .bench
            .as_mut()
            .ok_or_else(|| denied("no simulated bench session"))?;
        bench.verify(&self.radio, session)?;
        if revision != self.radio.state_revision
            || !matches!(bench.phase, Phase::Ready)
            || now + PERMIT + BURST > bench.until
        {
            return Err(denied(
                "stale revision or no remaining simulated burst budget",
            ));
        }
        let id = Uuid::new_v4().to_string();
        bench.phase = Phase::Issued {
            id: id.clone(),
            expires: now + PERMIT,
        };
        Ok(BenchPermit {
            session_id: session.into(),
            transmit_permit_id: id,
            valid_for_ms: PERMIT.as_millis() as u64,
            max_key_up_ms: BURST.as_millis() as u64,
        })
    }
}

impl SimulatedRadio {
    /// Start an offline freeze exercise or recover its interrupted assertion
    /// before serving MCP. There is no path from here to a device.
    pub fn freeze_bench(
        path: &std::path::Path,
        apc: BenchScenario,
    ) -> Result<Self, crate::olm::Error> {
        let radio = Self::bench_scenario(BenchScenario::HostFreeze);
        {
            let mut sim = radio
                .state
                .try_lock()
                .expect("new simulator is exclusively owned");
            let bench = sim.bench.as_mut().expect("host-freeze simulator");
            Recovery::attach(bench, path, apc)?;
            if matches!(bench.phase, Phase::Faulted) {
                sim.transition(None);
            }
        }
        Ok(radio)
    }

    pub(super) async fn simulate_ptt(
        &self,
        request: PttRequest,
    ) -> Result<PttObservation, RadioError> {
        let mut sim = self.state.lock().await;
        let now = Instant::now();
        sim.expire(now);
        if request.action == PttAction::KeyDown {
            sim.stop(StopCause::KeyDown);
        } else {
            let bench = sim
                .bench
                .as_ref()
                .ok_or_else(|| denied("no simulated bench session"))?;
            bench.verify(
                &sim.radio,
                request.session_id.as_deref().unwrap_or_default(),
            )?;
            if !matches!(&bench.phase, Phase::Issued { id, .. }
                if Some(id) == request.transmit_permit_id.as_ref())
            {
                return Err(denied("missing, expired or consumed simulated permit"));
            }
            let bench = sim.bench.as_mut().unwrap();
            if let Some(recovery) = &mut bench.recovery {
                if let Err(error) = recovery.arm(&bench.session) {
                    bench.phase = Phase::Faulted;
                    return Err(denied(&format!(
                        "unable to persist bench recovery: {error}"
                    )));
                }
                // A slow journal must not extend the permit or burst.
                if bench.deadline().is_none_or(|end| Instant::now() >= end) {
                    bench.phase = Phase::Faulted;
                    return Err(denied("permit expired during recovery journal write"));
                }
            }
            let release = now + BURST;
            let state = self.state.clone();
            // Arm before asserting. Neither client cancellation nor a lost response
            // can extend this interval. Reads also enforce the monotonic deadline.
            tokio::spawn(async move {
                tokio::time::sleep_until(release).await;
                state.lock().await.expire(Instant::now());
            });
            sim.bench.as_mut().unwrap().phase = Phase::Keyed { release };
            sim.transition(Some(true));
        }
        Ok(PttObservation {
            requested_action: request.action,
            observed_ptt_asserted: sim.radio.ptt_asserted,
            release_confirmed: sim.radio.ptt_asserted == Some(false),
            observed_at_utc: Utc::now().to_rfc3339(),
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::radio::{ControlValue, RadioControlPort, RigctldRadio};

    async fn reserve(radio: &SimulatedRadio) -> PttRequest {
        let status = radio.bench_status().await.unwrap();
        let permit = radio
            .issue_bench_permit(&status.session_id, status.state_revision)
            .await
            .unwrap();
        PttRequest {
            action: PttAction::KeyUp,
            session_id: Some(permit.session_id),
            transmit_permit_id: Some(permit.transmit_permit_id),
        }
    }

    fn cancel() -> PttRequest {
        PttRequest {
            action: PttAction::KeyDown,
            session_id: None,
            transmit_permit_id: None,
        }
    }

    #[tokio::test(start_paused = true)]
    async fn watchdog_trips_without_polling_and_cannot_be_extended() {
        use BenchScenario::*;
        use CutoffOutcome::*;
        for (scenario, observed, outcome, bank, requests) in [
            (StuckPtt, Some(true), OffRequestAccepted, Some(false), 1),
            (ReadbackLost, None, OffRequestAccepted, Some(false), 1),
            (CutoffUnavailable, Some(true), NoCommandSent, Some(true), 0),
            (CutoffTimeout, Some(true), OutcomeUnknown, None, 1),
            (
                AcceptedStillOn,
                Some(true),
                OffRequestAccepted,
                Some(true),
                1,
            ),
            (HostFreeze, None, NoCommandSent, None, 0),
        ] {
            let radio = SimulatedRadio::bench_scenario(scenario);
            let key = reserve(&radio).await;
            let session = key.session_id.as_deref().unwrap();
            radio.request_ptt(key.clone()).await.unwrap();
            tokio::task::yield_now().await;
            tokio::time::advance(BURST - Duration::from_millis(1)).await;
            assert_eq!(radio.bench_status().await.unwrap().phase, "keyed");
            assert!(radio.request_ptt(key.clone()).await.is_err());
            tokio::time::advance(Duration::from_millis(1)).await;
            tokio::task::yield_now().await;
            // Inspect storage directly. A status call could hide a missed timer.
            {
                let sim = radio.state.lock().await;
                let stop = sim.bench.as_ref().unwrap().stop.unwrap();
                assert_eq!(stop.cause, StopCause::Watchdog);
                assert_eq!(stop.ptt_after_release, observed);
                let cutoff = stop.cutoff.unwrap();
                assert_eq!(cutoff.outcome, outcome);
                assert_eq!(cutoff.simulated_bank_on, bank);
                assert!(!cutoff.power_verified);
                assert_eq!(cutoff.off_requests, requests);
                assert_eq!(sim.radio.ptt_asserted, bank.filter(|on| *on));
            }
            let (down, manual) = tokio::join!(
                radio.request_ptt(cancel()),
                radio.simulate_apc_cutoff(session)
            );
            assert!(!down.unwrap().release_confirmed);
            let status = manual.unwrap();
            assert_eq!(status.phase, "faulted");
            assert_eq!(status.remaining_ms, 0);
            assert_eq!(status.state_revision, 2);
            assert_eq!(status.stop.unwrap().cause, StopCause::Watchdog);
            assert_eq!(
                radio
                    .state
                    .lock()
                    .await
                    .bench
                    .as_ref()
                    .unwrap()
                    .off_requests,
                requests
            );
            assert!(radio.issue_bench_permit(session, 2).await.is_err());
            assert!(radio.request_ptt(key).await.is_err());
        }
    }

    #[tokio::test(start_paused = true)]
    async fn overdue_deadline_takes_priority_over_late_operator_stop() {
        let radio = SimulatedRadio::bench_scenario(BenchScenario::StuckPtt);
        let key = reserve(&radio).await;
        let session = key.session_id.clone().unwrap();
        radio.request_ptt(key).await.unwrap();
        // Keep the timer task out of the critical section past the deadline.
        let mut sim = radio.state.lock().await;
        tokio::time::advance(BURST + Duration::from_secs(2)).await;
        assert_eq!(sim.radio.ptt_asserted, Some(true));
        let status = sim.operator_cutoff(&session).unwrap();
        assert_eq!(status.stop.unwrap().cause, StopCause::Watchdog);
        drop(sim);
        tokio::task::yield_now().await;
        let status = radio.bench_status().await.unwrap();
        assert_eq!(status.state_revision, 2);
        assert_eq!(status.stop.unwrap().cutoff.unwrap().off_requests, 1);
    }

    #[tokio::test(start_paused = true)]
    async fn early_stop_and_deadline_share_one_cutoff() {
        let radio = SimulatedRadio::bench_scenario(BenchScenario::CutoffTimeout);
        let key = reserve(&radio).await;
        radio.request_ptt(key).await.unwrap();
        let (first, second) =
            tokio::join!(radio.request_ptt(cancel()), radio.request_ptt(cancel()));
        assert!(!first.unwrap().release_confirmed);
        assert!(!second.unwrap().release_confirmed);
        tokio::time::advance(SESSION).await;
        tokio::task::yield_now().await;
        let status = radio.bench_status().await.unwrap();
        assert_eq!(status.stop.unwrap().cause, StopCause::KeyDown);
        assert_eq!(
            radio
                .state
                .lock()
                .await
                .bench
                .as_ref()
                .unwrap()
                .off_requests,
            1
        );
        assert_eq!(status.state_revision, 2);
    }

    #[tokio::test(start_paused = true)]
    async fn expired_unkeyed_permit_never_triggers_power_off() {
        let radio = SimulatedRadio::bench_scenario(BenchScenario::StuckPtt);
        let key = reserve(&radio).await;
        tokio::time::advance(PERMIT).await;
        assert!(radio.request_ptt(key).await.is_err());
        let status = radio.bench_status().await.unwrap();
        assert_eq!(status.phase, "closed");
        assert!(status.stop.is_none());
        assert!(radio.simulate_apc_cutoff(&status.session_id).await.is_err());
        assert_eq!(
            radio
                .state
                .lock()
                .await
                .bench
                .as_ref()
                .unwrap()
                .off_requests,
            0
        );
    }

    #[tokio::test(start_paused = true)]
    async fn only_one_reservation_and_one_assertion_can_win() {
        let radio = SimulatedRadio::bench();
        let id = radio.bench_status().await.unwrap().session_id;
        assert!(radio.issue_bench_permit(&id, 1).await.is_err());
        assert!(radio.issue_bench_permit("different", 0).await.is_err());
        let (a, b) = tokio::join!(
            radio.issue_bench_permit(&id, 0),
            radio.issue_bench_permit(&id, 0)
        );
        assert_ne!(a.is_ok(), b.is_ok());
        let permit = a.or(b).unwrap();
        let req = PttRequest {
            action: PttAction::KeyUp,
            session_id: Some(id.clone()),
            transmit_permit_id: Some(permit.transmit_permit_id),
        };
        let mut wrong = req.clone();
        wrong.session_id = None;
        assert!(radio.request_ptt(wrong).await.is_err());
        let mut wrong = req.clone();
        wrong.transmit_permit_id = Some(Uuid::new_v4().to_string());
        assert!(radio.request_ptt(wrong).await.is_err());
        let (a, b) = tokio::join!(
            radio.request_ptt(req.clone()),
            radio.request_ptt(req.clone())
        );
        assert_ne!(a.is_ok(), b.is_ok());
        assert_eq!(
            radio.control("ptt").await.unwrap(),
            ControlValue::PttState(true)
        );
        tokio::task::yield_now().await;
        tokio::time::advance(BURST + Duration::from_millis(5)).await;
        tokio::task::yield_now().await;
        // Inspect stored state without triggering expiry through a read.
        assert_eq!(radio.state.lock().await.radio.ptt_asserted, Some(false));
        assert!(radio.request_ptt(req).await.is_err());
        assert!(radio.issue_bench_permit(&id, 2).await.is_err());
    }

    #[tokio::test(start_paused = true)]
    async fn expiry_and_insufficient_budget_deny_keying() {
        let radio = SimulatedRadio::bench();
        let request = reserve(&radio).await;
        tokio::time::advance(PERMIT).await;
        assert!(radio.request_ptt(request).await.is_err());
        assert_eq!(radio.bench_status().await.unwrap().phase, "closed");
        let radio = SimulatedRadio::bench();
        let id = radio.bench_status().await.unwrap().session_id;
        tokio::time::advance(SESSION - PERMIT).await;
        assert!(radio.issue_bench_permit(&id, 0).await.is_err());
        tokio::time::advance(PERMIT).await;
        assert_eq!(radio.bench_status().await.unwrap().phase, "closed");
    }

    #[tokio::test]
    async fn abort_is_unconditional_and_terminal_in_each_phase() {
        for step in 0..=2 {
            let radio = SimulatedRadio::bench();
            let id = radio.bench_status().await.unwrap().session_id;
            let request = if step == 0 {
                None
            } else {
                Some(reserve(&radio).await)
            };
            if step == 2 {
                radio.request_ptt(request.clone().unwrap()).await.unwrap();
            }
            for _ in 0..2 {
                assert!(radio.request_ptt(cancel()).await.unwrap().release_confirmed);
            }
            if let Some(request) = request {
                assert!(radio.request_ptt(request).await.is_err());
            }
            assert!(radio.issue_bench_permit(&id, 0).await.is_err());
        }
    }

    #[tokio::test]
    async fn locked_configuration_is_rechecked_at_use() {
        let radio = SimulatedRadio::bench();
        let req = reserve(&radio).await;
        assert!(
            radio
                .set_control("ptt", ControlValue::PttState(true), Some(0))
                .await
                .is_err()
        );
        assert!(
            radio
                .set_control("mode", ControlValue::Mode("AM".into()), Some(0))
                .await
                .is_err()
        );
        radio.state.lock().await.radio.state_revision += 1;
        assert!(radio.request_ptt(req).await.is_err());
        let radio = SimulatedRadio::bench();
        let req = reserve(&radio).await;
        radio.state.lock().await.radio.ptt_asserted = None;
        assert!(radio.request_ptt(req).await.is_err());
    }

    #[tokio::test]
    async fn permits_cannot_cross_sessions_or_reach_hardware() {
        let req = reserve(&SimulatedRadio::bench()).await;
        for radio in [SimulatedRadio::bench(), SimulatedRadio::from_env()] {
            assert!(radio.request_ptt(req.clone()).await.is_err());
        }
        let radio = RigctldRadio::from_env();
        assert!(radio.bench_status().await.is_none());
        assert!(radio.simulate_apc_cutoff("anything").await.is_err());
        assert!(matches!(
            radio.issue_bench_permit("simulated", 0).await,
            Err(RadioError::PolicyDenied(_))
        ));
        assert!(matches!(
            radio.request_ptt(req).await,
            Err(RadioError::PolicyDenied(_))
        ));
    }
}
