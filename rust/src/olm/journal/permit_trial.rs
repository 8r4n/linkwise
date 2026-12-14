//! Device-free commissioning model for #59. Only the tests compile this module.
//! A private journal models uncertainty before a simulated burst. No CAT or PCM.
//! All durations are synthetic, not installation defaults.
use super::{Error, Journal, Result};
use crate::{
    host::session::{Identity, PlaybackToken},
    modem::runtime::{
        TransmissionId,
        device::{DeviceEvent, ExecutionDevice, SimulatedDevice, Transmission},
    },
};
use chrono::Utc;
use serde::{Deserialize, Serialize};
use std::{collections::HashSet, path::Path, time::Duration};
use uuid::Uuid;

const PROFILE: &str = "simulation-only-59";
const AGE: u64 = 3;
const CONTINUOUS: u64 = 4;
const SESSION_BUDGET: u64 = 7;

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
struct Lease {
    identity: Identity,
    attempt: Uuid,
    grant: Uuid,
    revision: u64,
    route: Uuid,
    until: u64,
}

#[derive(Clone, Copy)]
struct Observation {
    lease: Lease,
    observed: u64,
    verified: bool,
    clear: Option<bool>,
    watchdog: bool,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
struct Permit {
    id: Uuid,
    token: PlaybackToken,
    lease: Lease,
    deadline: u64,
}

impl Permit {
    fn transmission(self) -> TransmissionId {
        TransmissionId {
            session: self.lease.attempt,
            sequence: self.token.sequence,
        }
    }
}

#[derive(Serialize, Deserialize)]
enum Event {
    Admitted(Lease),
    Reserved(Permit),
    ObservedDown(Uuid),
}

// Never resume a pre-restart lease. The fixture observer must positively
// reconcile any outstanding incident before a fresh session can begin.
#[derive(Default)]
struct Recovery {
    pending: Option<Permit>,
    grants: HashSet<Uuid>,
}

struct Trial {
    journal: Journal,
    recovery: Recovery,
    device: SimulatedDevice,
    lease: Option<Lease>,
    issued: Option<Permit>,
    next: u64,
    remaining: u64,
    clock: u64,
}

impl Trial {
    fn open(dir: &Path) -> Result<Self> {
        let mut recovery = Recovery::default();
        let mut last = None;
        let journal = Journal::open(dir, |_, row| {
            if row.profile_id != PROFILE {
                return Err(Error::Invalid("wrong simulation profile"));
            }
            match row.event {
                Event::Admitted(lease)
                    if recovery.pending.is_none() && recovery.grants.insert(lease.grant) =>
                {
                    last = Some(lease);
                }
                Event::Reserved(p) if recovery.pending.is_none() && last == Some(p.lease) => {
                    recovery.pending = Some(p);
                }
                Event::ObservedDown(id) if recovery.pending.is_some_and(|p| p.id == id) => {
                    recovery.pending = None;
                }
                _ => return Err(Error::Invalid("invalid simulation history")),
            }
            Ok(())
        })?;
        Ok(Self {
            journal,
            recovery,
            device: SimulatedDevice::default(),
            lease: None,
            issued: None,
            next: 0,
            remaining: SESSION_BUDGET,
            clock: 0,
        })
    }

    fn admit(&mut self, lease: Lease) -> Result<()> {
        if self.lease.is_some()
            || self.recovery.pending.is_some()
            || self.recovery.grants.contains(&lease.grant)
            || lease.until <= self.clock
        {
            return Err(Error::Denied("busy, expired or spent grant"));
        }
        // The supervisor supplies one already authenticated grant per trial.
        self.journal
            .append(PROFILE, Utc::now(), Event::Admitted(lease))?;
        self.lease = Some(lease);
        self.recovery.grants.insert(lease.grant);
        self.next = 0;
        self.remaining = SESSION_BUDGET;
        Ok(())
    }

    fn validate(&mut self, now: u64, observation: Observation) -> Result<()> {
        if now < self.clock {
            return Err(Error::Denied("clock regression"));
        }
        self.clock = now;
        if self.lease != Some(observation.lease)
            || now >= observation.lease.until
            || !observation.verified
            || observation.clear != Some(true)
            || !observation.watchdog
            || !matches!(now.checked_sub(observation.observed), Some(0..=AGE))
        {
            return Err(Error::Denied("stale or unverified station"));
        }
        Ok(())
    }

    fn issue(&mut self, now: u64, snapshot: Observation, token: PlaybackToken) -> Result<Permit> {
        self.validate(now, snapshot)?;
        if self.issued.is_some()
            || self.recovery.pending.is_some()
            || token.identity != snapshot.lease.identity
            || token.sequence != self.next
            || self.remaining == 0
        {
            return Err(Error::Denied("invalid playback or exhausted budget"));
        }
        let deadline = now
            .saturating_add(self.remaining.min(CONTINUOUS))
            .min(snapshot.lease.until);
        let p = Permit {
            id: Uuid::new_v4(),
            token,
            lease: snapshot.lease,
            deadline,
        };
        self.issued = Some(p);
        Ok(p)
    }

    fn start(&mut self, now: u64, current: Observation, p: Permit) -> Result<()> {
        // Consume before validation. A failed start cannot be retried with the same permit.
        let issued = self.issued.take();
        self.validate(now, current)?;
        if issued != Some(p) || now >= p.deadline {
            return Err(Error::Denied("absent, mismatched or expired permit"));
        }
        self.journal
            .append(PROFILE, Utc::now(), Event::Reserved(p))?;
        self.recovery.pending = Some(p);
        self.next += 1;
        self.remaining -= p.deadline - now;
        self.device
            .start(
                p.transmission(),
                Transmission::StateQuery,
                Duration::from_secs(p.deadline),
            )
            .map_err(|_| Error::Denied("device refused start"))
    }

    // Supervisor check while a burst is active. Cancellation has priority
    // even when the new observation or clock is unusable.
    fn supervise(&mut self, now: u64, obs: Observation) -> Result<()> {
        if let Err(denial) = self.validate(now, obs) {
            self.cancel()?;
            return Err(denial);
        }
        if self.device.poll(Duration::from_secs(now)).is_some() {
            self.cancel()?;
            return Err(Error::Denied("watchdog release"));
        }
        Ok(())
    }

    fn release(&mut self) -> Result<()> {
        self.issued = None;
        if let Some(p) = self.recovery.pending {
            self.device
                .release(p.transmission())
                .map_err(|_| Error::Denied("release failed"))?;
        }
        Ok(())
    }

    fn cancel(&mut self) -> Result<()> {
        self.lease = None;
        self.release()
    }

    fn observe_down(&mut self, incident: Uuid, independent_down: Option<bool>) -> Result<()> {
        if independent_down != Some(true)
            || self.device.is_keyed()
            || self.recovery.pending.is_none_or(|p| p.id != incident)
        {
            return Err(Error::Denied("release unconfirmed"));
        }
        self.journal
            .append(PROFILE, Utc::now(), Event::ObservedDown(incident))?;
        self.recovery.pending = None;
        Ok(())
    }
}

fn fixture() -> (Observation, PlaybackToken) {
    let identity = Identity {
        owner: Uuid::new_v4(),
        epoch: Uuid::new_v4(),
    };
    let lease = Lease {
        identity,
        attempt: Uuid::new_v4(),
        grant: Uuid::new_v4(),
        revision: 1,
        route: Uuid::new_v4(),
        until: 30,
    };
    (
        Observation {
            lease,
            observed: 10,
            verified: true,
            clear: Some(true),
            watchdog: true,
        },
        PlaybackToken {
            identity,
            sequence: 0,
        },
    )
}

#[test]
fn revalidate_at_consumption_and_burn_on_denial() -> Result<()> {
    let dir = tempfile::tempdir()?;
    let mut trial = Trial::open(dir.path())?;
    let (obs, token) = fixture();
    trial.admit(obs.lease)?;
    let (other, wrong_token) = fixture();
    assert!(trial.issue(10, obs, wrong_token).is_err());
    let lease = obs.lease;
    for change in [
        Observation {
            lease: Lease {
                identity: other.lease.identity,
                ..lease
            },
            ..obs
        },
        Observation {
            lease: Lease {
                attempt: Uuid::new_v4(),
                ..lease
            },
            ..obs
        },
        Observation {
            lease: Lease {
                route: Uuid::new_v4(),
                ..lease
            },
            ..obs
        },
        Observation {
            lease: Lease {
                grant: Uuid::new_v4(),
                ..lease
            },
            ..obs
        },
        Observation {
            lease: Lease {
                revision: 2,
                ..lease
            },
            ..obs
        },
        Observation { observed: 6, ..obs },
        Observation {
            observed: 11,
            ..obs
        },
        Observation {
            verified: false,
            ..obs
        },
        Observation { clear: None, ..obs },
        Observation {
            clear: Some(false),
            ..obs
        },
        Observation {
            watchdog: false,
            ..obs
        },
    ] {
        let permit = trial.issue(10, obs, token)?;
        assert!(trial.start(10, change, permit).is_err());
        assert!(trial.start(10, obs, permit).is_err());
        assert!(!trial.device.is_keyed());
    }
    let permit = trial.issue(10, obs, token)?;
    assert!(trial.start(9, obs, permit).is_err());
    let permit = trial.issue(10, obs, token)?;
    assert!(
        trial
            .start(
                14,
                Observation {
                    observed: 14,
                    ..obs
                },
                permit
            )
            .is_err()
    );
    assert!(!trial.device.is_keyed());
    Ok(())
}

#[test]
fn cancellation_and_release_do_not_require_a_permit() -> Result<()> {
    let dir = tempfile::tempdir()?;
    let mut trial = Trial::open(dir.path())?;
    let (obs, token) = fixture();
    trial.release()?;
    trial.admit(obs.lease)?;
    let p = trial.issue(10, obs, token)?;
    trial.cancel()?;
    assert!(trial.start(10, obs, p).is_err());
    assert!(trial.admit(obs.lease).is_err());
    let (other, token) = fixture();
    trial.admit(other.lease)?;
    let p = trial.issue(11, other, token)?;
    trial.start(11, other, p)?;
    assert!(trial.start(11, other, p).is_err());
    trial.cancel()?;
    trial.release()?;
    assert!(trial.device.release_requested());
    assert!(trial.observe_down(p.id, Some(true)).is_err());
    assert_eq!(
        trial.device.confirm_release(),
        Some(DeviceEvent::Released(p.transmission()))
    );
    assert!(trial.observe_down(p.id, None).is_err());
    trial.observe_down(p.id, Some(true))?;
    assert!(trial.observe_down(p.id, Some(true)).is_err());
    Ok(())
}

#[test]
fn session_and_lease_cap_the_budget_and_tokens_cannot_repeat() -> Result<()> {
    let dir = tempfile::tempdir()?;
    let mut trial = Trial::open(dir.path())?;
    let (mut obs, mut token) = fixture();
    trial.admit(obs.lease)?;
    for (now, deadline) in [(10, 14), (15, 18)] {
        obs.observed = now;
        let p = trial.issue(now, obs, token)?;
        assert_eq!(p.deadline, deadline);
        trial.start(now, obs, p)?;
        trial.supervise(now + 1, obs)?;
        trial.release()?;
        assert_eq!(
            trial.device.confirm_release(),
            Some(DeviceEvent::Released(p.transmission()))
        );
        trial.observe_down(p.id, Some(true))?;
        // Charge the entire reservation even if the device finished early.
        assert!(trial.issue(now + 1, obs, token).is_err());
        token.sequence += 1;
    }
    assert!(trial.issue(18, obs, token).is_err());
    trial.cancel()?;
    let (mut short, token) = fixture();
    short.observed = 19;
    short.lease.until = 20;
    trial.admit(short.lease)?;
    let p = trial.issue(19, short, token)?;
    assert_eq!(p.deadline, 20);
    assert!(trial.start(20, short, p).is_err());
    Ok(())
}

#[test]
fn restart_needs_matching_independent_evidence_and_a_new_grant() -> Result<()> {
    let dir = tempfile::tempdir()?;
    let (obs, token) = fixture();
    let mut trial = Trial::open(dir.path())?;
    assert!(Trial::open(dir.path()).is_err());
    trial.admit(obs.lease)?;
    let p = trial.issue(10, obs, token)?;
    trial.start(10, obs, p)?;
    drop(trial);
    let mut restarted = Trial::open(dir.path())?;
    let (fresh, _) = fixture();
    assert!(restarted.admit(fresh.lease).is_err());
    assert!(restarted.observe_down(Uuid::new_v4(), Some(true)).is_err());
    assert!(restarted.observe_down(p.id, Some(false)).is_err());
    restarted.release()?;
    assert!(restarted.admit(fresh.lease).is_err());
    restarted.observe_down(p.id, Some(true))?;
    drop(restarted);
    let mut clean = Trial::open(dir.path())?;
    assert!(clean.admit(obs.lease).is_err());
    clean.admit(fresh.lease)?;
    assert!(clean.start(10, obs, p).is_err());
    Ok(())
}

#[test]
fn failed_write_cannot_start_or_clear_a_burst() -> Result<()> {
    for fail_at in [2, 3] {
        let dir = tempfile::tempdir()?;
        let mut trial = Trial::open(dir.path())?;
        let (obs, token) = fixture();
        trial.admit(obs.lease)?;
        let p = trial.issue(10, obs, token)?;
        // Deterministic publish collision without filling the host disk.
        std::fs::write(dir.path().join(format!("{fail_at:020}.json")), b"invalid")?;
        if fail_at == 2 {
            assert!(trial.start(10, obs, p).is_err());
            assert!(!trial.device.is_keyed());
        } else {
            trial.start(10, obs, p)?;
            trial.cancel()?;
            trial.device.confirm_release().unwrap();
            assert!(trial.observe_down(p.id, Some(true)).is_err());
            assert!(trial.recovery.pending.is_some());
        }
        trial.release()?;
        drop(trial);
        assert!(Trial::open(dir.path()).is_err());
    }
    Ok(())
}

#[test]
fn loss_of_supervision_forces_release_and_revokes_the_session() -> Result<()> {
    for fault in ["clock", "lease", "watchdog", "telemetry", "expired"] {
        let dir = tempfile::tempdir()?;
        let (obs, token) = fixture();
        let mut trial = Trial::open(dir.path())?;
        trial.admit(obs.lease)?;
        let p = trial.issue(10, obs, token)?;
        trial.start(10, obs, p)?;
        trial.supervise(11, obs)?;
        let mut bad = obs;
        let tick = match fault {
            "clock" => 10,
            "lease" => {
                bad.lease.identity.epoch = Uuid::new_v4();
                12
            }
            "watchdog" => {
                bad.watchdog = false;
                12
            }
            "telemetry" => {
                bad.observed = 2;
                12
            }
            "expired" => {
                bad.observed = 14;
                14
            }
            _ => unreachable!(),
        };
        assert!(trial.supervise(tick, bad).is_err());
        if fault == "expired" {
            assert!(!trial.device.is_keyed());
        } else {
            assert!(trial.device.release_requested());
        }
        assert!(trial.lease.is_none());
        assert!(trial.recovery.pending.is_some());
    }
    Ok(())
}

#[test]
fn restart_before_first_burst_consumes_the_old_grant() -> Result<()> {
    let dir = tempfile::tempdir()?;
    let (obs, token) = fixture();
    let mut trial = Trial::open(dir.path())?;
    trial.admit(obs.lease)?;
    let p = trial.issue(10, obs, token)?;
    drop(trial);
    let mut next = Trial::open(dir.path())?;
    assert!(next.admit(obs.lease).is_err());
    assert!(next.start(10, obs, p).is_err());
    assert!(!next.device.is_keyed());
    Ok(())
}

#[test]
fn tampering_and_late_consumption_cannot_rewind_the_clock() -> Result<()> {
    let dir = tempfile::tempdir()?;
    let mut trial = Trial::open(dir.path())?;
    let (mut obs, token) = fixture();
    trial.admit(obs.lease)?;
    let p = trial.issue(10, obs, token)?;
    let modified = Permit { deadline: 20, ..p };
    assert!(trial.start(11, obs, modified).is_err());
    assert!(trial.start(11, obs, p).is_err());
    let next = trial.issue(11, obs, token)?;
    obs.observed = next.deadline;
    assert!(trial.start(next.deadline, obs, next).is_err());
    obs.observed -= 1;
    assert!(trial.issue(next.deadline - 1, obs, token).is_err());
    assert!(!trial.device.is_keyed());
    Ok(())
}
