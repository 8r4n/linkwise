//! Explicit, offline enrollment. Mutable profile files cannot name the state
//! directory. The station account, launcher, clock and state disk are trusted.
use super::*;
use crate::chat_cli::pki_chat;
use identity::CrlVersion;
use std::{collections::BTreeSet, ffi::OsString, io::Write};

#[cfg(windows)]
pub(super) mod windows;
#[cfg(windows)]
use windows::locked;

pub(super) const STATE_LIMIT: u64 = 256 * 1024;
const RETIREMENT_LIMIT: usize = 1024;

// Only public, normalized, authenticated fields. Paths are local deployment
// choices. Every peer requires encryption under this single, fixed policy.
#[derive(Serialize, Deserialize, PartialEq)]
#[serde(deny_unknown_fields)]
struct Policy {
    format: String,
    generation: u64,
    station: String,
    issuer_spki_sha256: String,
    issuer_cert_sha256: String,
    local_cert_sha256: String,
    peers_cert_sha256: BTreeMap<String, String>,
}

impl Policy {
    fn certificate(&self, name: &str) -> Option<&String> {
        if name.is_empty() {
            Some(&self.issuer_cert_sha256)
        } else if name == self.station {
            Some(&self.local_cert_sha256)
        } else {
            self.peers_cert_sha256.get(name)
        }
    }

    fn new(profile: &Profile, issuer: &Authority) -> io::Result<Self> {
        let root = issuer
            .strict
            .as_ref()
            .ok_or_else(|| other("missing strict issuer"))?;
        let leaf = |call: &str| profile.leaf_pin(call).map(|pin| display_fingerprint(&pin));
        Ok(Self {
            format: "linkwise/chat/3/enrollment/1/p256_mlkem768_mldsa65".into(),
            generation: profile.trust_generation.unwrap_or(1),
            station: profile.callsign.clone(),
            issuer_spki_sha256: display_fingerprint(&issuer.fingerprint),
            issuer_cert_sha256: display_fingerprint(&sha256(&root.der)),
            local_cert_sha256: leaf(&profile.callsign)?,
            peers_cert_sha256: profile
                .peers
                .keys()
                .map(|name| Ok((name.clone(), leaf(name)?)))
                .collect::<io::Result<_>>()?,
        })
    }
}

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct State {
    policy: Policy,
    crl: CrlVersion,
    // Empty callsigns are invalid. Reserve that slot for the issuer.
    keys: BTreeMap<String, String>,
    retired: BTreeSet<String>,
}

fn version(revocation: &Revocation) -> io::Result<CrlVersion> {
    revocation
        .version
        .ok_or_else(|| other("no authenticated strict chat CRL"))
}

impl State {
    fn candidate(path: &Path) -> io::Result<Self> {
        // This private constructor never returns a usable unenrolled Pki.
        let pki = Pki::load_for(path, Use::Candidate)?;
        let policy = Policy::new(&pki.profile, &pki.anchors[0])?;
        let mut keys = BTreeMap::from([(String::new(), policy.issuer_spki_sha256.clone())]);
        let local =
            pki.validated_certificate(&pki.profile.signing.certificate, pki.callsign(), true)?;
        keys.insert(
            pki.callsign().to_owned(),
            display_fingerprint(&spki_fingerprint(&local)?),
        );
        for (name, peer) in &pki.profile.peers {
            let leaf = pki.peer_certificate(&peer.signing_certificate, name, true)?;
            keys.insert(name.clone(), display_fingerprint(&spki_fingerprint(&leaf)?));
        }
        Ok(Self {
            policy,
            crl: version(&pki.revocation)?,
            keys,
            retired: BTreeSet::new(),
        })
    }

    fn manifest(&self) -> io::Result<Vec<u8>> {
        #[derive(Serialize)]
        struct Manifest<'a> {
            policy: &'a Policy,
            station_spki_sha256: BTreeMap<&'a String, &'a String>,
            crl_tbs_sha256: String,
        }
        let mut bytes = serde_json::to_vec(&Manifest {
            policy: &self.policy,
            station_spki_sha256: self
                .keys
                .iter()
                .filter(|(name, _)| !name.is_empty())
                .collect(),
            crl_tbs_sha256: display_fingerprint(&self.crl.digest),
        })?;
        bytes.push(b'\n');
        Ok(bytes)
    }

    fn rotate(&mut self, previous: Self) -> io::Result<()> {
        if previous.policy.generation.checked_add(1) != Some(self.policy.generation)
            || previous.policy.station != self.policy.station
            || previous.policy.format != self.policy.format
        {
            return Err(other(
                "strict chat rotation requires the next generation of this station",
            ));
        }
        let rekey = previous.policy.issuer_spki_sha256 != self.policy.issuer_spki_sha256;
        if !rekey && !previous.crl.accepts(&self.crl) {
            return Err(other("strict chat CRL rollback during rotation"));
        }
        self.retired = previous.retired;
        for (name, key) in previous.keys {
            // Reissuing under the same public key does not recover from
            // compromise, even with a new serial number and fresh CRL.
            if rekey || self.policy.certificate(&name) != previous.policy.certificate(&name) {
                self.retired.insert(key);
            }
        }
        if self.retired.len() > RETIREMENT_LIMIT
            || self.keys.values().any(|key| self.retired.contains(key))
        {
            return Err(other(
                "strict chat retired key reuse or retirement limit reached",
            ));
        }
        Ok(())
    }
}

impl Pki {
    pub(super) fn check_trust_state(&self) -> io::Result<()> {
        if self.strict_chat() {
            observe(&self.profile, &self.anchors[0], &self.revocation)?;
        }
        Ok(())
    }
}

pub(super) fn observe(
    profile: &Profile,
    issuer: &Authority,
    revocation: &Revocation,
) -> io::Result<()> {
    let policy = Policy::new(profile, issuer)?;
    let crl = version(revocation)?;
    transaction(&profile.callsign, |saved| {
        let mut current = saved.ok_or_else(|| other("strict chat requires explicit pq-enroll"))?;
        if current.policy != policy {
            return Err(other(
                "strict chat policy differs from the enrolled generation",
            ));
        }
        if !current.crl.accepts(&crl) {
            return Err(other("strict chat CRL rollback or conflicting version"));
        }
        if current.crl == crl {
            return Ok(None);
        }
        current.crl = crl;
        Ok(Some(current))
    })
}

fn approved(path: &Path, pin: &str) -> io::Result<State> {
    let expected = parse_fingerprint(pin)?;
    let next = State::candidate(path)?;
    if sha256(&next.manifest()?) != expected {
        return Err(other("strict chat enrollment fingerprint mismatch"));
    }
    Ok(next)
}

#[cfg(any(unix, windows))]
impl State {
    fn matches_current(&self, current: &Self) -> io::Result<()> {
        if self.policy != current.policy || self.keys != current.keys {
            return Err(other(
                "different enrolled identity or generation, check the store and use pq-rotate for planned changes",
            ));
        }
        if !current.crl.accepts(&self.crl) {
            return Err(other("strict chat CRL rollback or conflicting version"));
        }
        Ok(())
    }
}

// Inspection must not take the write lock, create a file or advance the CRL floor.
#[cfg(any(unix, windows))]
pub(super) fn preview(path: &Path, record: Option<&[u8]>) -> io::Result<Vec<u8>> {
    let candidate = State::candidate(path)?;
    if let Some(bytes) = record {
        candidate.matches_current(&Record::decode(bytes, &candidate.policy.station)?)?;
    }
    candidate.manifest()
}

// Use the caller-selected directory directly. The process environment is shared
// with the runtime and must never be changed by a setup command.
#[cfg(any(unix, windows))]
pub(super) fn setup_install(path: &Path, dir: &Path, pin: &str) -> io::Result<bool> {
    let next = approved(path, pin)?;
    let call = next.policy.station.clone();
    let mut fresh = false;
    locked(dir, &call, |saved| {
        if let Some(mut current) = saved {
            next.matches_current(&current)?;
            if current.crl == next.crl {
                return Ok(None);
            }
            current.crl = next.crl;
            return Ok(Some(current));
        }
        if next.policy.generation != 1 {
            return Err(other(
                "missing previous trust state, recover the current record before continuing",
            ));
        }
        fresh = true;
        Ok(Some(next))
    })?;
    Ok(fresh)
}

fn install(path: &Path, pin: &str, rotate: bool) -> io::Result<()> {
    let mut next = approved(path, pin)?;
    let station = next.policy.station.clone();
    transaction(&station, |saved| {
        match (rotate, saved) {
            (true, Some(previous)) => next.rotate(previous)?,
            (true, None) => return Err(other("no enrolled generation to rotate")),
            (false, Some(_)) => return Err(other("station already enrolled, use pq-rotate")),
            (false, None) => (),
        }
        Ok(Some(next))
    })
}

fn transaction(
    call: &str,
    change: impl FnOnce(Option<State>) -> io::Result<Option<State>>,
) -> io::Result<()> {
    let dir = std::env::var_os("LINKWISE_PQ_STATE")
        .map(PathBuf::from)
        .filter(|p| p.is_absolute())
        .ok_or_else(|| other("set LINKWISE_PQ_STATE to an absolute private directory"))?;
    locked(&dir, call, change)
}

#[cfg(unix)]
fn locked(
    dir: &Path,
    call: &str,
    change: impl FnOnce(Option<State>) -> io::Result<Option<State>>,
) -> io::Result<()> {
    use rustix::fs::{Mode, OFlags, open, openat};
    use std::os::unix::fs::MetadataExt;
    let flags = OFlags::RDONLY | OFlags::CLOEXEC | OFlags::NOFOLLOW | OFlags::NONBLOCK;
    let directory = File::from(open(dir, flags | OFlags::DIRECTORY, Mode::empty())?);
    let private = |file: &File| -> io::Result<()> {
        let meta = file.metadata()?;
        if meta.uid() != rustix::process::geteuid().as_raw() || meta.mode() & 0o077 != 0 {
            return Err(other("strict chat state must be private to its owner"));
        }
        Ok(())
    };
    private(&directory)?;
    // Lock a stable inode, never the file replaced by the commit. Contention
    // fails closed rather than blocking the modem event loop indefinitely.
    let lock = File::from(openat(
        &directory,
        format!("{call}.lock"),
        OFlags::RDWR | OFlags::CLOEXEC | OFlags::NOFOLLOW | OFlags::NONBLOCK | OFlags::CREATE,
        Mode::RUSR | Mode::WUSR,
    )?);
    private(&lock)?;
    if !lock.metadata()?.is_file() || lock.metadata()?.nlink() != 1 {
        return Err(other("invalid strict chat lock file"));
    }
    fs2::FileExt::try_lock_exclusive(&lock)?;
    let name = format!("{call}.json");
    let saved = match openat(&directory, name.as_str(), flags, Mode::empty()) {
        Ok(fd) => {
            let file = File::from(fd);
            private(&file)?;
            if file.metadata()?.nlink() != 1 {
                return Err(other("invalid strict chat state file"));
            }
            Some(Record::read(file, call)?)
        }
        Err(rustix::io::Errno::NOENT) => None,
        Err(err) => return Err(err.into()),
    };
    if let Some(state) = change(saved)? {
        let bytes = Record::encode(&state)?;
        let mut file = tempfile::NamedTempFile::new_in(dir)?;
        file.write_all(&bytes)?;
        file.as_file().sync_all()?;
        file.persist(dir.join(name)).map_err(|e| e.error)?;
        directory.sync_all()?;
    }
    Ok(())
}

// Detect torn writes and accidental edits. This checksum is not a MAC.
#[cfg(any(unix, windows))]
#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Record {
    state: State,
    checksum: String,
}

#[cfg(any(unix, windows))]
impl Record {
    fn read(file: File, call: &str) -> io::Result<State> {
        let meta = file.metadata()?;
        if !meta.is_file() || meta.len() > STATE_LIMIT {
            return Err(other("invalid strict chat state file"));
        }
        let mut bytes = Vec::new();
        file.take(STATE_LIMIT + 1).read_to_end(&mut bytes)?;
        Self::decode(&bytes, call)
    }

    fn decode(bytes: &[u8], call: &str) -> io::Result<State> {
        let record: Record = serde_json::from_slice(bytes)?;
        if record.state.policy.station != call || Self::encode(&record.state)? != bytes {
            return Err(other("damaged or noncanonical strict chat state"));
        }
        Ok(record.state)
    }

    fn encode(state: &State) -> io::Result<Vec<u8>> {
        #[derive(Serialize)]
        struct Canonical<'a> {
            state: &'a State,
            checksum: String,
        }
        let bytes = serde_json::to_vec(&Canonical {
            state,
            checksum: display_fingerprint(&sha256(&serde_json::to_vec(state)?)),
        })?;
        if bytes.len() as u64 > STATE_LIMIT {
            return Err(other("strict chat state exceeds storage limit"));
        }
        Ok(bytes)
    }
}

#[cfg(not(any(unix, windows)))]
fn locked(
    _: &Path,
    _: &str,
    _: impl FnOnce(Option<State>) -> io::Result<Option<State>>,
) -> io::Result<()> {
    Err(other(
        "persistent strict chat enrollment requires a supported host",
    ))
}

pub(crate) fn pq_command(args: &[OsString]) -> Option<io::Result<()>> {
    let output = |value: io::Result<serde_json::Value>| {
        let mut out = io::stdout().lock();
        serde_json::to_writer_pretty(&mut out, &value?)?;
        out.write_all(b"\n")
    };
    let text = |arg: &OsString| arg.to_str().unwrap_or_default().to_owned();
    match args {
        [command, file] if command == "pq-manifest" => Some(
            State::candidate(Path::new(file))
                .and_then(|state| io::stdout().lock().write_all(&state.manifest()?)),
        ),
        [command, file, pin] if command == "pq-enroll" || command == "pq-rotate" => {
            Some(install(Path::new(file), &text(pin), command == "pq-rotate"))
        }
        [command, file, peer] if command == "archive-chat" => Some(output(
            Pki::load(Path::new(file)).and_then(|pki| pki_chat::archive_chat(&pki, &text(peer))),
        )),
        [command, archive, pin, proof] if command == "verify-chat-history" => Some(output(
            pki_chat::verify_chat_history(Path::new(archive), &text(pin), Path::new(proof)),
        )),
        _ => None,
    }
}
