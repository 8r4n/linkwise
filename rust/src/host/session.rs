//! Owner-scoped accounting and playback correlation for an attached modem.
//!
//! Receipts contain counts and identities, never application payloads. A
//! recovered active receipt keeps its accepted but unacknowledged bytes
//! unresolved. Recovery never submits those bytes to a new session.
use fs2::FileExt;
use serde::{Deserialize, Serialize};
use std::{
    fs::{self, File, OpenOptions},
    io::{self, Read},
    path::{Path, PathBuf},
};
use tempfile::NamedTempFile;
use uuid::Uuid;

#[derive(Clone, Copy, Debug, Deserialize, Eq, PartialEq, Serialize)]
#[serde(deny_unknown_fields)]
pub struct Identity {
    pub owner: Uuid,
    pub epoch: Uuid,
}

#[derive(Clone, Copy, Debug, Deserialize, Eq, PartialEq, Serialize)]
#[serde(deny_unknown_fields)]
pub struct PlaybackToken {
    pub identity: Identity,
    pub sequence: u64,
}

#[derive(Clone, Copy, Debug, Default, Deserialize, Eq, PartialEq, Serialize)]
#[serde(deny_unknown_fields)]
pub struct Accounting {
    pub accepted: usize,
    pub queued: usize,
    pub acknowledged: usize,
    pub discarded: usize,
    pub unresolved: usize,
}

impl Accounting {
    pub fn balanced(&self) -> bool {
        [
            self.queued,
            self.acknowledged,
            self.discarded,
            self.unresolved,
        ]
        .into_iter()
        .try_fold(0usize, usize::checked_add)
            == Some(self.accepted)
    }
}

#[derive(Clone, Debug, Deserialize, Eq, PartialEq, Serialize)]
#[serde(deny_unknown_fields)]
pub struct Snapshot {
    version: u8,
    pub identity: Option<Identity>,
    pub active: bool,
    pub bytes: Accounting,
    pub limit: usize,
    pub playback: Option<PlaybackToken>,
    pub presented: bool,
    pub cancellation_requested: bool,
    /// A process or attachment ended before local playback release was observed.
    /// This is independent of physical PTT or RF release qualification.
    pub playback_interrupted: bool,
    next_sequence: u64,
}

impl Default for Snapshot {
    fn default() -> Self {
        Self {
            version: 1,
            identity: None,
            active: false,
            bytes: Accounting::default(),
            limit: 0,
            playback: None,
            presented: false,
            cancellation_requested: false,
            playback_interrupted: false,
            next_sequence: 0,
        }
    }
}

struct Store {
    path: PathBuf,
    _lock: File,
}

pub struct SessionLedger {
    current: Snapshot,
    store: Option<Store>,
    faulted: bool,
}

impl SessionLedger {
    pub fn memory() -> Self {
        Self {
            current: Snapshot::default(),
            store: None,
            faulted: false,
        }
    }

    /// Exclusively own one receipt until the ledger is dropped. Interrupted
    /// writes leave the last durable snapshot intact. A persistence failure
    /// faults this handle and blocks further mutations.
    pub fn open(path: &Path) -> io::Result<Self> {
        let parent = path
            .parent()
            .filter(|p| !p.as_os_str().is_empty())
            .unwrap_or(Path::new("."));
        fs::create_dir_all(parent)?;
        let mut lock_path = path.as_os_str().to_owned();
        lock_path.push(".lock");
        let lock = OpenOptions::new()
            .create(true)
            .truncate(false)
            .read(true)
            .write(true)
            .open(lock_path)?;
        lock.try_lock_exclusive()?;
        let mut current = match File::open(path) {
            Ok(file) => {
                let mut bytes = Vec::new();
                file.take(16 * 1024 + 1).read_to_end(&mut bytes)?;
                if bytes.len() > 16 * 1024 {
                    return Err(invalid("session receipt exceeds limit"));
                }
                serde_json::from_slice::<Snapshot>(&bytes).map_err(invalid)?
            }
            Err(error) if error.kind() == io::ErrorKind::NotFound => Snapshot::default(),
            Err(error) => return Err(error),
        };
        validate(&current)?;
        let interrupted = current.active || current.playback.is_some();
        if interrupted {
            current.bytes.unresolved = current
                .bytes
                .unresolved
                .checked_add(current.bytes.queued)
                .ok_or_else(|| invalid("byte counter overflow"))?;
            current.bytes.queued = 0;
            current.active = false;
            current.playback_interrupted |= current.playback.is_some();
            current.playback = None;
            current.presented = false;
            current.cancellation_requested = false;
        }
        let mut ledger = Self {
            current,
            store: Some(Store {
                path: path.to_owned(),
                _lock: lock,
            }),
            faulted: false,
        };
        if interrupted {
            ledger.save(ledger.current.clone())?;
        }
        Ok(ledger)
    }

    pub fn snapshot(&self) -> Snapshot {
        self.current.clone()
    }

    pub fn begin(&mut self, identity: Identity, limit: usize) -> io::Result<()> {
        if self.current.active
            || self.current.bytes.unresolved != 0
            || self.current.playback.is_some()
        {
            return Err(io::Error::new(
                io::ErrorKind::WouldBlock,
                "session needs release or byte reconciliation",
            ));
        }
        if limit == 0
            || identity.owner.is_nil()
            || identity.epoch.is_nil()
            || self.current.identity == Some(identity)
        {
            return Err(invalid("session requires a fresh nonempty owner and epoch"));
        }
        self.save(Snapshot {
            identity: Some(identity),
            active: true,
            limit,
            next_sequence: self.current.next_sequence,
            ..Snapshot::default()
        })
    }

    pub fn accept(&mut self, identity: Identity, count: usize) -> io::Result<()> {
        self.check_active(identity)?;
        let mut next = self.current.clone();
        next.bytes.queued = next
            .bytes
            .queued
            .checked_add(count)
            .ok_or_else(|| invalid("byte counter overflow"))?;
        if next
            .bytes
            .queued
            .checked_add(next.bytes.unresolved)
            .is_none_or(|count| count > next.limit)
        {
            return Err(io::Error::new(
                io::ErrorKind::WouldBlock,
                "session queue is full",
            ));
        }
        next.bytes.accepted = next
            .bytes
            .accepted
            .checked_add(count)
            .ok_or_else(|| invalid("byte counter overflow"))?;
        self.save(next)
    }

    pub fn acknowledge(&mut self, identity: Identity, count: usize) -> io::Result<()> {
        self.move_queued(identity, count, true)
    }

    /// Discard only bytes the application explicitly reconciles as discarded.
    /// EOF, cancellation and process faults use interrupt instead.
    pub fn discard(&mut self, identity: Identity, count: usize) -> io::Result<()> {
        self.move_queued(identity, count, false)
    }

    fn move_queued(
        &mut self,
        identity: Identity,
        count: usize,
        acknowledge: bool,
    ) -> io::Result<()> {
        self.check_active(identity)?;
        let mut next = self.current.clone();
        next.bytes.queued = next
            .bytes
            .queued
            .checked_sub(count)
            .ok_or_else(|| invalid("more bytes than queued"))?;
        let destination = if acknowledge {
            &mut next.bytes.acknowledged
        } else {
            &mut next.bytes.discarded
        };
        *destination = destination
            .checked_add(count)
            .ok_or_else(|| invalid("byte counter overflow"))?;
        self.save(next)
    }

    pub fn interrupt(&mut self, identity: Identity) -> io::Result<()> {
        self.end(identity, false)
    }

    fn end(&mut self, identity: Identity, finish: bool) -> io::Result<()> {
        self.check_identity(identity)?;
        let mut next = self.current.clone();
        next.active &= !finish;
        next.bytes.unresolved = next
            .bytes
            .unresolved
            .checked_add(next.bytes.queued)
            .ok_or_else(|| invalid("byte counter overflow"))?;
        next.bytes.queued = 0;
        next.cancellation_requested |= next.playback.is_some();
        next.playback_interrupted |= next.playback.is_some();
        self.save(next)
    }

    /// Ending a connection alone cannot establish the fate of its queued DATA.
    pub fn finish(&mut self, identity: Identity) -> io::Result<()> {
        self.end(identity, true)
    }

    /// Record an application's explicit resolution of previously uncertain
    /// bytes. This never requeues or retransmits a byte.
    pub fn reconcile(
        &mut self,
        identity: Identity,
        acknowledged: usize,
        discarded: usize,
    ) -> io::Result<()> {
        self.check_identity(identity)?;
        if self.current.active {
            return Err(invalid("cannot reconcile a live session"));
        }
        let mut next = self.current.clone();
        let count = acknowledged
            .checked_add(discarded)
            .ok_or_else(|| invalid("byte counter overflow"))?;
        next.bytes.unresolved = next
            .bytes
            .unresolved
            .checked_sub(count)
            .ok_or_else(|| invalid("more bytes than unresolved"))?;
        next.bytes.acknowledged = next
            .bytes
            .acknowledged
            .checked_add(acknowledged)
            .ok_or_else(|| invalid("byte counter overflow"))?;
        next.bytes.discarded = next
            .bytes
            .discarded
            .checked_add(discarded)
            .ok_or_else(|| invalid("byte counter overflow"))?;
        self.save(next)
    }

    pub fn begin_playback(&mut self, identity: Identity) -> io::Result<PlaybackToken> {
        self.check_active(identity)?;
        if self.current.playback.is_some() {
            return Err(io::Error::new(
                io::ErrorKind::WouldBlock,
                "playback awaits release",
            ));
        }
        let mut next = self.current.clone();
        next.next_sequence = next
            .next_sequence
            .checked_add(1)
            .ok_or_else(|| invalid("playback sequence exhausted"))?;
        let token = PlaybackToken {
            identity,
            sequence: next.next_sequence,
        };
        next.playback = Some(token);
        next.presented = false;
        next.cancellation_requested = false;
        self.save(next)?;
        Ok(token)
    }

    pub fn presented(&mut self, token: PlaybackToken) -> io::Result<bool> {
        if self.current.playback != Some(token)
            || self.current.cancellation_requested
            || !self.current.active
        {
            return Ok(false);
        }
        let mut next = self.current.clone();
        next.presented = true;
        self.save(next)?;
        Ok(true)
    }

    pub fn cancel(&mut self, token: PlaybackToken) -> io::Result<bool> {
        if self.current.playback != Some(token) {
            return Ok(false);
        }
        let mut next = self.current.clone();
        next.cancellation_requested = true;
        self.save(next)?;
        Ok(true)
    }

    /// Observe local playback resources stopped for this token. The caller
    /// remains responsible for separately measuring physical PTT/RF release.
    pub fn released(&mut self, token: PlaybackToken) -> io::Result<bool> {
        if self.current.playback != Some(token) {
            return Ok(false);
        }
        let mut next = self.current.clone();
        next.playback = None;
        next.presented = false;
        next.cancellation_requested = false;
        next.playback_interrupted = false;
        self.save(next)?;
        Ok(true)
    }

    fn check_identity(&self, identity: Identity) -> io::Result<()> {
        if self.current.identity != Some(identity) {
            return Err(io::Error::new(
                io::ErrorKind::PermissionDenied,
                "wrong session owner or epoch",
            ));
        }
        Ok(())
    }

    fn check_active(&self, identity: Identity) -> io::Result<()> {
        self.check_identity(identity)?;
        if !self.current.active {
            return Err(io::Error::new(
                io::ErrorKind::NotConnected,
                "session is closed",
            ));
        }
        Ok(())
    }

    fn save(&mut self, next: Snapshot) -> io::Result<()> {
        if self.faulted {
            return Err(io::Error::other("session receipt requires recovery"));
        }
        validate(&next)?;
        if let Some(store) = &self.store {
            let parent = store
                .path
                .parent()
                .filter(|p| !p.as_os_str().is_empty())
                .unwrap_or(Path::new("."));
            let result = (|| {
                let file = NamedTempFile::new_in(parent)?;
                serde_json::to_writer(file.as_file(), &next).map_err(invalid)?;
                file.as_file().sync_all()?;
                file.persist(&store.path).map_err(|error| error.error)?;
                #[cfg(unix)]
                File::open(parent)?.sync_all()?;
                Ok::<_, io::Error>(())
            })();
            if result.is_err() {
                self.faulted = true;
            }
            result?;
        }
        self.current = next;
        Ok(())
    }
}

fn validate(record: &Snapshot) -> io::Result<()> {
    if record.version != 1
        || !record.bytes.balanced()
        || record
            .bytes
            .queued
            .checked_add(record.bytes.unresolved)
            .is_none_or(|count| count > record.limit)
        || !record.active && record.bytes.queued != 0
        || record.active && (record.identity.is_none() || record.limit == 0)
        || record.playback.is_some_and(|token| {
            Some(token.identity) != record.identity
                || token.sequence == 0
                || token.sequence > record.next_sequence
        })
    {
        return Err(invalid("invalid session receipt"));
    }
    Ok(())
}

fn invalid(error: impl ToString) -> io::Error {
    io::Error::new(io::ErrorKind::InvalidData, error.to_string())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn identity() -> Identity {
        Identity {
            owner: Uuid::new_v4(),
            epoch: Uuid::new_v4(),
        }
    }

    #[test]
    fn uncertain_bytes_remain_bounded_and_require_explicit_owner_reconciliation() {
        let id = identity();
        let mut ledger = SessionLedger::memory();
        ledger.begin(id, 4).unwrap();
        ledger.accept(id, 4).unwrap();
        ledger.acknowledge(id, 1).unwrap();
        ledger.accept(id, 1).unwrap();
        let before = ledger.snapshot();
        assert!(ledger.accept(id, 1).is_err());
        assert!(ledger.acknowledge(identity(), 1).is_err());
        assert_eq!(ledger.snapshot(), before);
        ledger.discard(id, 1).unwrap();
        ledger.interrupt(id).unwrap();
        assert_eq!(ledger.snapshot().bytes.unresolved, 3);
        // Even after a protocol reset, the uncertain bytes consume capacity.
        assert!(ledger.accept(id, 2).is_err());
        ledger.accept(id, 1).unwrap();
        ledger.finish(id).unwrap();
        assert!(ledger.begin(identity(), 4).is_err());
        let before = ledger.snapshot();
        assert!(ledger.reconcile(identity(), 1, 3).is_err());
        assert!(ledger.reconcile(id, 0, 5).is_err());
        assert_eq!(ledger.snapshot(), before);
        ledger.reconcile(id, 1, 3).unwrap();
        let bytes = ledger.snapshot().bytes;
        assert_eq!(
            bytes,
            Accounting {
                accepted: 6,
                acknowledged: 2,
                discarded: 4,
                queued: 0,
                unresolved: 0
            }
        );
        assert!(bytes.balanced());
        ledger.begin(identity(), 4).unwrap();
        assert_eq!(ledger.snapshot().bytes, Accounting::default());
    }

    #[test]
    fn playback_events_cannot_cross_cancellation_owner_or_epoch() {
        let id = identity();
        let mut ledger = SessionLedger::memory();
        ledger.begin(id, 4).unwrap();
        let token = ledger.begin_playback(id).unwrap();
        let wrong = PlaybackToken {
            identity: identity(),
            ..token
        };
        assert!(!ledger.presented(wrong).unwrap());
        assert!(!ledger.cancel(wrong).unwrap());
        assert!(!ledger.released(wrong).unwrap());
        assert!(ledger.presented(token).unwrap());
        assert!(ledger.cancel(token).unwrap());
        assert!(!ledger.presented(token).unwrap());
        assert!(ledger.begin_playback(id).is_err());
        assert!(ledger.released(token).unwrap());
        let next = ledger.begin_playback(id).unwrap();
        assert_ne!(next, token);
        assert!(!ledger.released(token).unwrap());
        ledger.finish(id).unwrap();
        assert!(!ledger.presented(next).unwrap());
        assert!(ledger.begin(identity(), 4).is_err());
        assert!(ledger.released(next).unwrap());
        ledger
            .begin(
                Identity {
                    epoch: Uuid::new_v4(),
                    ..id
                },
                4,
            )
            .unwrap();
        assert!(!ledger.presented(next).unwrap());
    }

    #[test]
    fn retrying_an_older_identity_never_reuses_its_playback_token() {
        let directory = tempfile::tempdir().unwrap();
        let path = directory.path().join("session.json");
        let a = identity();
        let b = Identity {
            epoch: Uuid::new_v4(),
            ..a
        };
        let mut ledger = SessionLedger::open(&path).unwrap();
        ledger.begin(a, 4).unwrap();
        let old = ledger.begin_playback(a).unwrap();
        ledger.released(old).unwrap();
        ledger.finish(a).unwrap();
        ledger.begin(b, 4).unwrap();
        ledger.finish(b).unwrap();
        drop(ledger);

        let mut ledger = SessionLedger::open(&path).unwrap();
        ledger.begin(a, 4).unwrap();
        let current = ledger.begin_playback(a).unwrap();
        assert_ne!(old, current);
        assert!(!ledger.presented(old).unwrap());
        assert!(!ledger.cancel(old).unwrap());
        assert!(!ledger.released(old).unwrap());
        assert_eq!(ledger.snapshot().playback, Some(current));
        assert!(ledger.presented(current).unwrap());
        assert!(ledger.released(current).unwrap());
    }

    #[test]
    fn restart_recovers_durable_uncertainty_and_rejects_the_old_token() {
        let directory = tempfile::tempdir().unwrap();
        let path = directory.path().join("receipt.json");
        let id = identity();
        let token;
        {
            let mut ledger = SessionLedger::open(&path).unwrap();
            ledger.begin(id, 4).unwrap();
            ledger.accept(id, 4).unwrap();
            ledger.acknowledge(id, 1).unwrap();
            token = ledger.begin_playback(id).unwrap();
            assert!(ledger.presented(token).unwrap());
            assert!(SessionLedger::open(&path).is_err());
            // Dropping without finish models termination before cleanup.
        }
        {
            let mut ledger = SessionLedger::open(&path).unwrap();
            let recovered = ledger.snapshot();
            assert_eq!(
                recovered.bytes,
                Accounting {
                    accepted: 4,
                    queued: 0,
                    acknowledged: 1,
                    discarded: 0,
                    unresolved: 3
                }
            );
            assert!(!recovered.active);
            assert!(recovered.playback_interrupted);
            assert!(recovered.playback.is_none());
            assert!(!ledger.presented(token).unwrap());
            assert!(!ledger.released(token).unwrap());
            assert!(ledger.begin(identity(), 4).is_err());
            ledger.reconcile(id, 1, 2).unwrap();
        }
        let mut ledger = SessionLedger::open(&path).unwrap();
        assert_eq!(ledger.snapshot().bytes.acknowledged, 2);
        assert_eq!(ledger.snapshot().bytes.discarded, 2);
        ledger.begin(identity(), 4).unwrap();
        assert_eq!(ledger.snapshot().bytes.queued, 0);
        assert!(!ledger.presented(token).unwrap());
    }

    #[test]
    fn failed_durable_acceptance_faults_the_handle_before_the_queue_changes() {
        let directory = tempfile::tempdir().unwrap();
        let path = directory.path().join("receipt.json");
        let id = identity();
        let mut ledger = SessionLedger::open(&path).unwrap();
        ledger.begin(id, 4).unwrap();
        fs::remove_file(&path).unwrap();
        fs::create_dir(&path).unwrap();
        assert!(ledger.accept(id, 4).is_err());
        assert_eq!(ledger.snapshot().bytes.accepted, 0);
        fs::remove_dir(&path).unwrap();
        assert!(ledger.accept(id, 1).is_err());
        assert!(ledger.finish(id).is_err());
    }
}
