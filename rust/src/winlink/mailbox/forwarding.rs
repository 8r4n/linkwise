//! Write-ahead state for one directly addressed envelope. Each numbered file
//! is published without replacement, so a crash cannot reuse a paid attempt.
use super::{
    DirectoryMailbox, Mailbox, Message, invalid, message_filename, publish, sync_directory,
};
use fs2::FileExt;
use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
use std::{
    fs::{self, File, OpenOptions},
    io::{ErrorKind, Read, Result},
    path::{Path, PathBuf},
    sync::Arc,
};

// A caller can explicitly re-offer immediately after a lost acknowledgement.
// Further offers must wait. No timer in the mailbox opens a new connection.
const DELAYS: [i64; 3] = [0, 60, 300];
const MAX_ATTEMPTS: usize = DELAYS.len() + 1;

pub struct ForwardingLease(File);

impl Drop for ForwardingLease {
    fn drop(&mut self) {
        let _ = FileExt::unlock(&self.0);
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub(super) enum Step {
    Queued,
    Reserved,
    Deferred,
    Sending,
}

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Entry {
    version: u8,
    sequence: usize,
    envelope_sha256: String,
    step: Step,
    utc_seconds: i64,
}

#[derive(Default)]
pub(super) struct History {
    path: PathBuf,
    digest: String,
    sequence: usize,
    attempts: usize,
    last_step: Option<Step>,
    last_time: i64,
    pub(super) uncertain: bool,
}

impl History {
    fn apply(&mut self, entry: Entry) -> Result<()> {
        if entry.version != 1
            || entry.sequence != self.sequence + 1
            || entry.envelope_sha256 != self.digest
            || entry.utc_seconds < self.last_time
        {
            return Err(invalid("inconsistent forwarding history"));
        }
        match entry.step {
            Step::Queued if self.sequence == 0 => {
                self.uncertain = false;
            }
            Step::Reserved => {
                // A pending pre-upgrade envelope may already have been sent.
                if self.sequence == 0 {
                    self.uncertain = true;
                }
                if !self.due(entry.utc_seconds) {
                    return Err(invalid("forwarding retry is not due"));
                }
                self.attempts += 1;
            }
            Step::Deferred | Step::Sending if self.last_step == Some(Step::Reserved) => {
                self.uncertain |= entry.step == Step::Sending;
            }
            _ => return Err(invalid("out-of-order forwarding evidence")),
        }
        self.sequence = entry.sequence;
        self.last_time = entry.utc_seconds;
        self.last_step = Some(entry.step);
        Ok(())
    }

    fn next(&self) -> Option<i64> {
        if self.attempts == 0 {
            Some(self.last_time)
        } else {
            DELAYS
                .get(self.attempts - 1)
                .map(|d| self.last_time.saturating_add(*d))
        }
    }

    pub(super) fn due(&self, now: i64) -> bool {
        self.next().is_some_and(|next| next <= now)
    }

    pub(super) fn record(&mut self, step: Step, now: i64) -> Result<()> {
        let entry = Entry {
            version: 1,
            sequence: self.sequence + 1,
            envelope_sha256: self.digest.clone(),
            step,
            utc_seconds: now,
        };
        let bytes = serde_json::to_vec(&entry)?;
        self.apply(entry)?;
        fs::create_dir_all(&self.path)?;
        sync_directory(self.path.parent().expect("attempts directory"))?;
        publish(&self.path.join(format!("{}.json", self.sequence)), &bytes)
    }

    pub(super) fn read(root: &Path, id: &str, wire: &[u8]) -> Result<Self> {
        let mut history = Self::load(root, id, Some(format!("{:x}", Sha256::digest(wire))))?;
        history.uncertain |= history.sequence == 0;
        Ok(history)
    }

    pub(super) fn submit(mut self, now: i64) -> Result<()> {
        match self.last_step {
            None => self.record(Step::Queued, now),
            // Resume publication only for an identical envelope after a
            // failure between the durable reservation and outbox publication.
            Some(Step::Queued) => Ok(()),
            _ => Err(invalid("message ID already entered forwarding")),
        }
    }

    fn load(root: &Path, id: &str, digest: Option<String>) -> Result<Self> {
        let mut history = Self {
            path: root.join("attempts").join(message_filename(id)?),
            digest: digest.unwrap_or_default(),
            ..Self::default()
        };
        let mut count = 0;
        match fs::symlink_metadata(&history.path) {
            Err(e) if e.kind() == ErrorKind::NotFound => return Ok(history),
            Err(e) => return Err(e),
            Ok(m) if !m.is_dir() => return Err(invalid("invalid forwarding directory")),
            Ok(_) => {}
        }
        for file in fs::read_dir(&history.path)? {
            let file = file?;
            let name = file.file_name();
            let name = name
                .to_str()
                .ok_or_else(|| invalid("invalid attempt file"))?;
            // The atomic publisher may leave an uncommitted temporary name.
            if name.starts_with('.') && name.ends_with(".tmp") {
                continue;
            }
            count += 1;
            if count > 1 + 2 * MAX_ATTEMPTS
                || !file.file_type()?.is_file()
                || !name.ends_with(".json")
            {
                return Err(invalid("invalid forwarding evidence"));
            }
        }
        for index in 1..=count {
            let path = history.path.join(format!("{index}.json"));
            let mut data = Vec::new();
            File::open(path)?.take(513).read_to_end(&mut data)?;
            if data.len() > 512 {
                return Err(invalid("oversized forwarding evidence"));
            }
            let entry: Entry =
                serde_json::from_slice(&data).map_err(|_| invalid("invalid forwarding record"))?;
            if history.digest.is_empty() {
                if entry.envelope_sha256.len() != 64
                    || !entry.envelope_sha256.bytes().all(|b| b.is_ascii_hexdigit())
                {
                    return Err(invalid("invalid forwarding digest"));
                }
                history.digest.clone_from(&entry.envelope_sha256);
            }
            history.apply(entry)?;
        }
        Ok(history)
    }
}

/// A view of eligible direct-peer work. No addresses, IDs or message contents.
#[derive(Default, Debug, Serialize)]
pub struct Schedule {
    pub ready: usize,
    pub waiting: usize,
    pub exhausted: usize,
    pub unresolved_data: usize,
    pub held: usize,
    pub next_retry_utc_seconds: Option<i64>,
}

/// Local evidence only. The B2F acknowledgement does not prove final retrieval.
#[derive(Debug, Serialize)]
pub struct MessageStatus {
    pub submitted: bool,
    pub attempts: Option<usize>,
    pub state: &'static str,
    pub peer_accepted: Option<bool>,
    pub recipient_retrieved: Option<bool>,
}

impl DirectoryMailbox {
    pub(super) fn clock(&self) -> i64 {
        #[cfg(test)]
        if let Some(time) = self.test_time {
            return time;
        }
        chrono::Utc::now().timestamp()
    }

    pub(super) fn claim(&self) -> Result<Arc<ForwardingLease>> {
        if let Some(owner) = &self.owner {
            return Ok(owner.clone());
        }
        self.lock_file("forwarding.lock")
    }

    pub(super) fn lock_file(&self, name: &str) -> Result<Arc<ForwardingLease>> {
        let file = OpenOptions::new()
            .read(true)
            .write(true)
            .create(true)
            .truncate(false)
            .open(self.root.join(name))?;
        FileExt::try_lock_exclusive(&file)?;
        Ok(Arc::new(ForwardingLease(file)))
    }

    /// Hold one lease before opening the modem sockets. A worker and its host
    /// share this lease through cancellation and teardown. The mailbox retains
    /// a reference, so drop both it and the returned guard to release the lease.
    pub fn reserve_forwarding(&mut self) -> Result<Arc<ForwardingLease>> {
        let owner = self.claim()?;
        self.owner = Some(owner.clone());
        Ok(owner)
    }

    pub(super) fn history(&self, id: &str) -> Result<History> {
        let wire = self.read(&self.root.join("outbox").join(message_filename(id)?))?;
        if Message::decode(&wire, self.max_message_bytes)?.id != id {
            return Err(invalid("outbox filename differs from message ID"));
        }
        History::read(&self.root, id, &wire)
    }

    /// Consume the mailbox and charge the first batch before connecting.
    /// Hand the result to exactly one host_session::exchange. Dropping it
    /// before the greeting leaves the reservation charged across restart.
    pub fn reserve_due(mut self, peer: &str) -> Result<Option<Self>> {
        let _owner = self.reserve_forwarding()?;
        if self.reserved.is_some() {
            return Err(invalid("forwarding batch already reserved"));
        }
        let wires = self.outgoing(peer, &[])?;
        if wires.is_empty() {
            return Ok(None);
        }
        self.before_offer(&wires)?;
        self.reserved = Some((peer.to_owned(), wires));
        Ok(Some(self))
    }

    /// Inspect a private mailbox without opening a host connection.
    pub fn schedule(&self, peer: &str) -> Result<Schedule> {
        let _owner = self.claim()?;
        let now = self.clock();
        let mut result = Schedule::default();
        self.scan(peer, &[], |_, history, held| {
            if history.uncertain {
                result.unresolved_data += 1;
            }
            if held {
                result.held += 1;
                return true;
            }
            match history.next() {
                Some(t) if t <= now => result.ready += 1,
                Some(t) => {
                    result.waiting += 1;
                    result.next_retry_utc_seconds =
                        Some(result.next_retry_utc_seconds.map_or(t, |old| old.min(t)));
                }
                None => result.exhausted += 1,
            }
            true
        })?;
        Ok(result)
    }

    pub fn message_status(&self, id: &str) -> Result<MessageStatus> {
        let _owner = self.claim()?;
        let name = message_filename(id)?;
        let marker = self.root.join("finished").join(&name);
        let (attempts, state, peer_accepted) = if marker.try_exists()? {
            // Preserve what the previous mailbox format can prove. A legacy
            // refusal might follow lost DATA, with no record of prior attempts.
            let history = History::load(&self.root, id, None)?;
            let count = (history.attempts > 0).then_some(history.attempts);
            let (state, accepted) = match self.read(&marker)?.as_slice() {
                b"confirmed\n"
                    if history.sequence == 0 || history.last_step == Some(Step::Sending) =>
                {
                    ("confirmed", Some(true))
                }
                b"rejected\n" if history.sequence == 0 => ("legacy_refusal", None),
                b"rejected\n"
                    if history.last_step == Some(Step::Reserved) && !history.uncertain =>
                {
                    ("rejected", Some(false))
                }
                b"ambiguous\n"
                    if history.last_step == Some(Step::Reserved) && history.uncertain =>
                {
                    ("ambiguous", None)
                }
                _ => return Err(invalid("inconsistent terminal marker")),
            };
            (count, state, accepted)
        } else {
            let history = self.history(id)?;
            let state = if history.uncertain {
                "ambiguous"
            } else if history.next().is_none() {
                "exhausted"
            } else if history.last_step == Some(Step::Deferred) {
                "deferred"
            } else if history.attempts > 0 {
                "interrupted"
            } else {
                "queued"
            };
            (Some(history.attempts), state, None)
        };
        Ok(MessageStatus {
            submitted: true,
            attempts,
            state,
            peer_accepted,
            recipient_retrieved: None,
        })
    }
}
