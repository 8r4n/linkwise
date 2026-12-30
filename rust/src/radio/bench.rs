//! A process-local one-shot PTT exercise. There is deliberately no device route.
use super::{PttAction, PttObservation, PttRequest, RadioError, RadioState, SimulatedRadio};
use chrono::Utc;
use std::time::Duration;
use tokio::time::Instant;
use uuid::Uuid;

const SESSION: Duration = Duration::from_secs(60);
const PERMIT: Duration = Duration::from_secs(5);
const BURST: Duration = Duration::from_secs(1);
const FREQUENCY: u64 = 7_098_500;

#[derive(Debug, serde::Serialize, serde::Deserialize, schemars::JsonSchema)]
pub struct BenchStatus {
    pub session_id: String,
    pub phase: String,
    pub state_revision: u64,
    pub remaining_ms: u64,
    pub max_key_up_ms: u64,
}

#[derive(Debug, serde::Serialize, serde::Deserialize, schemars::JsonSchema)]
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
}

enum Phase {
    Ready,
    Issued { id: String, expires: Instant },
    Keyed { release: Instant },
    Closed,
}

fn denied(reason: &str) -> RadioError {
    RadioError::PolicyDenied(reason.into())
}

impl Bench {
    pub(super) fn new(radio: &mut RadioState) -> Self {
        radio.frequency_hz = Some(FREQUENCY);
        radio.passband_hz = Some(2300);
        Self {
            session: Uuid::new_v4().to_string(),
            until: Instant::now() + SESSION,
            phase: Phase::Ready,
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
            Phase::Closed => None,
        }
    }
}

impl Simulation {
    fn close(&mut self) {
        if let Some(bench) = self.bench.as_mut() {
            bench.phase = Phase::Closed;
        }
        if self.radio.ptt_asserted != Some(false) {
            self.transition(false);
        }
    }

    fn transition(&mut self, asserted: bool) {
        self.radio.ptt_asserted = Some(asserted);
        self.radio.state_revision += 1;
        self.radio.observed_at_utc = Utc::now().to_rfc3339();
    }

    pub(super) fn expire(&mut self, now: Instant) {
        if self
            .bench
            .as_ref()
            .and_then(Bench::deadline)
            .is_some_and(|end| now >= end)
        {
            self.close();
        }
    }

    pub(super) fn status(&mut self) -> Option<BenchStatus> {
        let now = Instant::now();
        self.expire(now);
        let bench = self.bench.as_ref()?;
        Some(BenchStatus {
            session_id: bench.session.clone(),
            phase: match bench.phase {
                Phase::Ready => "ready",
                Phase::Issued { .. } => "issued",
                Phase::Keyed { .. } => "keyed",
                Phase::Closed => "closed",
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
    pub(super) async fn simulate_ptt(
        &self,
        request: PttRequest,
    ) -> Result<PttObservation, RadioError> {
        let mut sim = self.state.lock().await;
        let now = Instant::now();
        sim.expire(now);
        if request.action == PttAction::KeyDown {
            sim.close();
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
            let release = now + BURST;
            let state = self.state.clone();
            // Arm before asserting. Neither client cancellation nor a lost response
            // can extend this interval. Reads also enforce the monotonic deadline.
            tokio::spawn(async move {
                tokio::time::sleep_until(release).await;
                state.lock().await.expire(Instant::now());
            });
            sim.bench.as_mut().unwrap().phase = Phase::Keyed { release };
            sim.transition(true);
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
