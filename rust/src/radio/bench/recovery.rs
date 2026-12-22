//! Crash recovery for a dedicated, offline host-freeze exercise.
//! The parent journal is locked for the lifetime of the simulator.
use super::{Bench, BenchScenario, BenchStop, Phase, SimulatedCutoff, StopCause};
use crate::olm::{Error, journal::Journal};
use chrono::Utc;
use serde::{Deserialize, Serialize};
use std::path::Path;
use uuid::Uuid;

const PROFILE: &str = "simulated-apc-recovery-v1";

#[derive(Debug, Copy, Clone, Serialize, schemars::JsonSchema)]
#[serde(rename_all = "snake_case")]
pub enum RecoveryState {
    Monitoring,
    Armed {
        #[schemars(with = "String")]
        interrupted_session: Uuid,
    },
    DispatchUncertain {
        #[schemars(with = "String")]
        interrupted_session: Uuid,
    },
    CutoffRecorded {
        #[schemars(with = "String")]
        interrupted_session: Uuid,
    },
}

#[derive(Serialize, Deserialize)]
#[serde(tag = "event", rename_all = "snake_case", deny_unknown_fields)]
enum Event {
    BeforeKeyUp { session: Uuid },
    Dispatching,
    Completed { cutoff: SimulatedCutoff },
}

pub(super) struct Recovery {
    journal: Journal,
    pub(super) state: RecoveryState,
}

impl Recovery {
    pub(super) fn attach(bench: &mut Bench, path: &Path, apc: BenchScenario) -> Result<(), Error> {
        if !path.is_absolute() || !path.is_dir() {
            return Err(Error::Invalid(
                "provide an existing absolute bench recovery directory",
            ));
        }
        if !matches!(
            apc,
            BenchScenario::Normal
                | BenchScenario::CutoffUnavailable
                | BenchScenario::CutoffTimeout
                | BenchScenario::AcceptedStillOn
        ) {
            return Err(Error::Invalid("invalid simulated recovery APC response"));
        }
        let mut state = RecoveryState::Monitoring;
        let mut result = None;
        let mut journal = Journal::open::<Event>(path, |_, record| {
            if record.profile_id != PROFILE {
                return Err(Error::Invalid("unexpected bench recovery profile"));
            }
            state = match (state, record.event) {
                (RecoveryState::Monitoring, Event::BeforeKeyUp { session }) => {
                    RecoveryState::Armed {
                        interrupted_session: session,
                    }
                }
                (
                    RecoveryState::Armed {
                        interrupted_session,
                    },
                    Event::Dispatching,
                ) => RecoveryState::DispatchUncertain {
                    interrupted_session,
                },
                (
                    RecoveryState::DispatchUncertain {
                        interrupted_session,
                    },
                    Event::Completed { cutoff },
                ) if cutoff.valid_recovery_result() => {
                    result = Some(cutoff);
                    RecoveryState::CutoffRecorded {
                        interrupted_session,
                    }
                }
                _ => return Err(Error::Invalid("invalid bench recovery sequence")),
            };
            Ok(())
        })?;
        if let RecoveryState::Armed {
            interrupted_session,
        } = state
        {
            // Commit intent before the side effect. A second crash here leaves
            // dispatch uncertain and must never trigger a blind repeat.
            journal.append(PROFILE, Utc::now(), Event::Dispatching)?;
            let cutoff = bench.cut(apc);
            journal.append(PROFILE, Utc::now(), Event::Completed { cutoff })?;
            result = Some(cutoff);
            state = RecoveryState::CutoffRecorded {
                interrupted_session,
            };
        }
        if !matches!(state, RecoveryState::Monitoring) {
            bench.phase = Phase::Faulted;
            bench.stop = Some(BenchStop {
                cause: StopCause::WatchdogRecovery,
                ptt_after_release: None,
                cutoff: result,
            });
        }
        bench.recovery = Some(Self { journal, state });
        Ok(())
    }

    pub(super) fn arm(&mut self, session: &str) -> Result<(), Error> {
        if !matches!(self.state, RecoveryState::Monitoring) {
            return Err(Error::Denied("bench recovery is already latched"));
        }
        let session = Uuid::parse_str(session).map_err(|_| Error::Invalid("invalid session ID"))?;
        self.journal
            .append(PROFILE, Utc::now(), Event::BeforeKeyUp { session })?;
        self.state = RecoveryState::Armed {
            interrupted_session: session,
        };
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::radio::{RadioControlPort, SimulatedRadio};

    #[tokio::test]
    async fn interruption_during_dispatch_preserves_unknown_and_never_reissues() {
        let dir = tempfile::tempdir().unwrap();
        let session = Uuid::new_v4();
        {
            let mut log = Journal::open::<Event>(dir.path(), |_, _| Ok(())).unwrap();
            log.append(PROFILE, Utc::now(), Event::BeforeKeyUp { session })
                .unwrap();
            log.append(PROFILE, Utc::now(), Event::Dispatching).unwrap();
            // The process disappeared before it could record the UPS response.
        }
        for _ in 0..2 {
            let radio = SimulatedRadio::freeze_bench(dir.path(), BenchScenario::Normal).unwrap();
            let status = radio.bench_status().await.unwrap();
            assert_eq!(status.phase, "faulted");
            assert!(
                matches!(status.recovery, Some(RecoveryState::DispatchUncertain {
                interrupted_session
            }) if interrupted_session == session)
            );
            assert!(status.stop.unwrap().cutoff.is_none());
            assert_eq!(radio.state().await.unwrap().ptt_asserted, None);
            assert!(
                radio
                    .simulate_apc_cutoff(&status.session_id)
                    .await
                    .unwrap()
                    .stop
                    .unwrap()
                    .cutoff
                    .is_none()
            );
            assert!(!dir.path().join("00000000000000000003.json").exists());
        }
    }

    #[test]
    fn out_of_order_or_forged_power_evidence_cannot_enable_a_bench() {
        let dir = tempfile::tempdir().unwrap();
        {
            let mut log = Journal::open::<Event>(dir.path(), |_, _| Ok(())).unwrap();
            log.append(
                PROFILE,
                Utc::now(),
                Event::BeforeKeyUp {
                    session: Uuid::new_v4(),
                },
            )
            .unwrap();
            log.append(PROFILE, Utc::now(), Event::Dispatching).unwrap();
            log.append(
                PROFILE,
                Utc::now(),
                Event::Completed {
                    cutoff: SimulatedCutoff {
                        outcome: super::super::CutoffOutcome::OffRequestAccepted,
                        simulated_bank_on: Some(false),
                        power_verified: true,
                        off_requests: 1,
                    },
                },
            )
            .unwrap();
        }
        assert!(SimulatedRadio::freeze_bench(dir.path(), BenchScenario::Normal).is_err());
        let dir = tempfile::tempdir().unwrap();
        {
            let mut log = Journal::open::<Event>(dir.path(), |_, _| Ok(())).unwrap();
            log.append(PROFILE, Utc::now(), Event::Dispatching).unwrap();
        }
        assert!(SimulatedRadio::freeze_bench(dir.path(), BenchScenario::Normal).is_err());
    }
}
