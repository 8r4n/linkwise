//! Directory-backed P2P mailbox. The application owns a private root directory
//! and can accept submissions while one forwarding session holds the lease.

use std::{
    fs::{self, File, OpenOptions},
    io::{ErrorKind, Read, Result, Write},
    path::{Path, PathBuf},
    sync::Arc,
};

use super::{
    Message, invalid,
    session::{Delivery, Mailbox},
    valid_mid,
};

mod forwarding;
pub use forwarding::{ForwardingLease, MessageStatus, Schedule};
use forwarding::{History, Step};

#[cfg(test)]
mod forwarding_restart;

pub struct DirectoryMailbox {
    root: PathBuf,
    max_message_bytes: usize,
    owner: Option<Arc<ForwardingLease>>,
    reserved: Option<(String, Vec<Vec<u8>>)>,
    #[cfg(test)]
    test_time: Option<i64>,
}

impl DirectoryMailbox {
    /// Fail on a missing mount or misspelled path instead of reporting an empty queue.
    pub fn open_existing(root: impl Into<PathBuf>, max_message_bytes: usize) -> Result<Self> {
        let root = root.into();
        for name in ["inbox", "outbox", "finished"] {
            if !fs::symlink_metadata(root.join(name))?.is_dir() {
                return Err(invalid("uninitialized direct mailbox"));
            }
        }
        Self::open(root, max_message_bytes)
    }

    pub fn open(root: impl Into<PathBuf>, max_message_bytes: usize) -> Result<Self> {
        let root = root.into();
        fs::create_dir_all(&root)?;
        for name in ["inbox", "outbox", "finished", "attempts"] {
            fs::create_dir_all(root.join(name))?;
        }
        sync_directory(&root)?;
        if let Some(parent) = root.parent().filter(|path| !path.as_os_str().is_empty()) {
            sync_directory(parent)?;
        }
        Ok(Self {
            root,
            max_message_bytes,
            owner: None,
            reserved: None,
            #[cfg(test)]
            test_time: None,
        })
    }

    /// Queue an envelope. MIDs are unique for the lifetime of this mailbox.
    pub fn enqueue(&self, envelope: &[u8]) -> Result<()> {
        let message = Message::decode(envelope, self.max_message_bytes)?;
        let name = message_filename(message.id)?;
        // Serialize submitters only. Check outbox first. A concurrent finish
        // publishes its permanent marker BEFORE removing the outbox file, so
        // this order cannot miss both. An ACK never waits on another write.
        let _mutation = self.lock_file("outbox.lock")?;
        if self.root.join("outbox").join(&name).try_exists()?
            || self.root.join("finished").join(&name).try_exists()?
        {
            return Err(invalid("B2F message ID was already used"));
        }
        History::read(&self.root, message.id, envelope)?.submit(self.clock())?;
        publish(&self.root.join("outbox").join(name), envelope)
    }

    pub fn incoming(&self, id: &str) -> Result<Vec<u8>> {
        self.read(&self.root.join("inbox").join(message_filename(id)?))
    }

    fn read(&self, path: &Path) -> Result<Vec<u8>> {
        let mut wire = Vec::new();
        File::open(path)?
            .take((self.max_message_bytes as u64).saturating_add(1))
            .read_to_end(&mut wire)?;
        if wire.len() > self.max_message_bytes {
            return Err(invalid("mailbox envelope exceeds configured limit"));
        }
        Ok(wire)
    }

    fn scan(
        &self,
        peer: &str,
        excluded: &[String],
        mut visit: impl FnMut(Vec<u8>, History, bool) -> bool,
    ) -> Result<()> {
        let outbox = self.root.join("outbox");
        let finished = self.root.join("finished");
        let mut paths = fs::read_dir(outbox)?
            .map(|entry| entry.map(|entry| entry.path()))
            .collect::<Result<Vec<_>>>()?;
        paths.sort_unstable();
        for path in paths {
            if path.extension().is_none_or(|ext| ext != "b2f") {
                continue;
            }
            let marker = finished.join(path.file_name().expect("directory entry name"));
            let held = if marker.try_exists()? {
                match self.read(&marker)?.as_slice() {
                    b"ambiguous\n" => true,
                    b"confirmed\n" | b"rejected\n" => continue,
                    _ => return Err(invalid("invalid terminal marker")),
                }
            } else {
                false
            };
            let wire = self.read(&path)?;
            let message = Message::decode(&wire, self.max_message_bytes)?;
            if message_filename(message.id)?
                != path
                    .file_name()
                    .expect("directory entry name")
                    .to_string_lossy()
            {
                return Err(invalid("outbox filename differs from message ID"));
            }
            if excluded.iter().any(|id| id == message.id) {
                continue;
            }
            if message
                .to
                .iter()
                .chain(&message.cc)
                .all(|call| call.eq_ignore_ascii_case(peer))
            {
                let history = History::read(&self.root, message.id, &wire)?;
                if !visit(wire, history, held) {
                    break;
                }
            }
        }
        Ok(())
    }
}

impl Mailbox for DirectoryMailbox {
    fn forwarding_lease(&self) -> Result<Option<Arc<ForwardingLease>>> {
        self.claim().map(Some)
    }

    fn before_offer(&mut self, outgoing: &[Vec<u8>]) -> Result<()> {
        let prepaid = self.reserved.take();
        if prepaid
            .as_ref()
            .is_some_and(|(_, reserved)| reserved != outgoing)
        {
            return Err(invalid("forwarding batch changed after reservation"));
        }
        for wire in outgoing {
            let message = Message::decode(wire, self.max_message_bytes)?;
            let current =
                self.read(&self.root.join("outbox").join(message_filename(message.id)?))?;
            if *wire != current {
                return Err(invalid("queued message changed before offer"));
            }
            if prepaid.is_none() {
                History::read(&self.root, message.id, wire)?
                    .record(Step::Reserved, self.clock())?;
            }
        }
        Ok(())
    }

    fn before_data(&mut self, id: &str) -> Result<()> {
        self.history(id)?.record(Step::Sending, self.clock())
    }

    fn defer(&mut self, id: &str) -> Result<()> {
        self.history(id)?.record(Step::Deferred, self.clock())
    }

    fn outgoing(&mut self, peer: &str, excluded: &[String]) -> Result<Vec<Vec<u8>>> {
        if let Some((target, batch)) = &self.reserved {
            if target != peer || !excluded.is_empty() {
                return Err(invalid("reserved batch belongs to another session"));
            }
            return Ok(batch.clone());
        }
        let mut messages = Vec::new();
        let now = self.clock();
        self.scan(peer, excluded, |wire, history, held| {
            if !held && history.due(now) {
                messages.push(wire);
            }
            messages.len() < super::session::BATCH
        })?;
        Ok(messages)
    }

    fn contains(&mut self, id: &str) -> Result<bool> {
        let inbox = self.root.join("inbox");
        if !inbox.join(message_filename(id)?).try_exists()? {
            return Ok(false);
        }
        // A peer may have lost the acknowledgment, or the previous directory
        // sync may have failed after the file was published.
        sync_directory(&inbox)?;
        Ok(true)
    }

    fn store(&mut self, id: &str, envelope: &[u8]) -> Result<()> {
        let message = Message::decode(envelope, self.max_message_bytes)?;
        if message.id != id {
            return Err(invalid("mailbox message ID differs from envelope"));
        }
        let path = self.root.join("inbox").join(message_filename(id)?);
        match publish(&path, envelope) {
            Err(error)
                if error.kind() == ErrorKind::AlreadyExists && self.read(&path)? == envelope =>
            {
                sync_directory(path.parent().expect("mailbox directory"))
            }
            result => result,
        }
    }

    fn finish(&mut self, id: &str, delivery: Delivery) -> Result<()> {
        let name = message_filename(id)?;
        let finished = self.root.join("finished").join(&name);
        // The same FS - can mean "already held" or "refused". Never
        // classify it as rejection after DATA could have left the host.
        let ambiguous = delivery == Delivery::Rejected && self.history(id)?.uncertain;
        let marker = match delivery {
            Delivery::Confirmed => b"confirmed\n".as_slice(),
            Delivery::Rejected if ambiguous => b"ambiguous\n".as_slice(),
            Delivery::Rejected => b"rejected\n".as_slice(),
        };
        publish(&finished, marker)?;
        if ambiguous {
            // Keep the original for operator reconciliation. The finished
            // marker prevents both automatic offers and MID reuse.
            return Ok(());
        }
        let outbox = self.root.join("outbox");
        match fs::remove_file(outbox.join(name)) {
            Err(error) if error.kind() == ErrorKind::NotFound => {}
            result => result?,
        }
        sync_directory(&outbox)
    }
}

pub(super) fn message_filename(id: &str) -> Result<String> {
    use std::fmt::Write as _;
    if !valid_mid(id) {
        return Err(invalid("invalid mailbox message ID"));
    }
    let mut name = String::with_capacity(id.len() * 2 + 4);
    for byte in id.bytes() {
        write!(name, "{byte:02x}").expect("writing to String");
    }
    name.push_str(".b2f");
    Ok(name)
}

pub(super) fn publish(path: &Path, data: &[u8]) -> Result<()> {
    let directory = path.parent().expect("mailbox directory");
    let temporary = directory.join(format!(".{}.tmp", uuid::Uuid::new_v4()));
    let mut file = OpenOptions::new()
        .write(true)
        .create_new(true)
        .open(&temporary)?;
    let result = (|| {
        file.write_all(data)?;
        file.sync_all()?;
        drop(file);
        // Publish the complete file without replacing a competing writer.
        #[cfg(not(target_os = "android"))]
        fs::hard_link(&temporary, path)?;
        // Android SELinux can deny hard links even in writable directories.
        #[cfg(target_os = "android")]
        rustix::fs::renameat_with(
            rustix::fs::CWD,
            &temporary,
            rustix::fs::CWD,
            path,
            rustix::fs::RenameFlags::NOREPLACE,
        )
        .map_err(std::io::Error::from)?;
        sync_directory(directory)
    })();
    let _ = fs::remove_file(temporary);
    result
}

#[cfg(unix)]
fn sync_directory(path: &Path) -> Result<()> {
    File::open(path)?.sync_all()
}

#[cfg(not(unix))]
fn sync_directory(_path: &Path) -> Result<()> {
    Ok(())
}
