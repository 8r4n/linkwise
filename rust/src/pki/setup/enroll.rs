//! Inspection is read-only. Only an explicit approval can take the enrollment lock.
use super::*;

fn checked_profile(file: &Path) -> io::Result<Profile> {
    store::check_dir(
        file.parent()
            .ok_or_else(|| syntax("missing profile directory"))?,
    )?;
    let profile: Profile =
        serde_json::from_slice(&store::read_public(file, CONFIG_LIMIT as usize)?)?;
    station(&profile.callsign)?;
    if !profile.strict_chat() {
        return Err(other(
            "setup requires a strict version 2 native chat profile",
        ));
    }
    profile.validate_identity_policy()?;
    let parent = file.parent().unwrap();
    // Reject unsafe inputs before passing the file to the regular strict validator.
    let key = store::read_private(
        &parent.join(&profile.signing.private_key),
        PEM_LIMIT as usize,
    )?;
    identity::private_key(true, &key).map_err(|_| other("invalid station PKCS#8 key file"))?;
    let public = |name: &Path| store::read_public(&parent.join(name), PEM_LIMIT as usize).map(drop);
    public(&profile.signing.certificate)?;
    public(&profile.authorities[0])?;
    public(&profile.revocation_lists[0])?;
    for peer in profile.peers.values() {
        if let CertificateSource::File(name) = &peer.signing_certificate {
            public(name)?;
        }
    }
    Ok(profile)
}

fn compare_path(path: &Path) -> PathBuf {
    // A trailing separator from shell completion must not change the store binding.
    #[cfg(windows)]
    let path = PathBuf::from(path.to_string_lossy().to_lowercase());
    path.components().collect()
}

fn separate(path: &Path, state: &Path) -> io::Result<()> {
    let parent = compare_path(path);
    let state = compare_path(state);
    if state.starts_with(&parent) || parent.starts_with(&state) {
        return Err(other(
            "choose separate private credential and trust directories, neither inside the other",
        ));
    }
    Ok(())
}

struct Inspection {
    station: String,
    manifest: Vec<u8>,
    enrolled: bool,
    marker: PathBuf,
    binding: Vec<u8>,
}

fn inspect(file: &Path, state: Option<&Path>) -> io::Result<Inspection> {
    let profile = checked_profile(file)?;
    let parent = file.parent().unwrap();
    let call = profile.callsign;
    let marker = parent.join(format!(".{call}.enrolled"));
    let mut record = None;
    let mut binding = Vec::new();
    if let Some(dir) = state {
        separate(parent, dir)?;
        separate(
            parent.join(&profile.signing.private_key).parent().unwrap(),
            dir,
        )?;
        if exists(dir)? {
            store::check_dir(dir)?;
            #[cfg(unix)]
            let path = dir.join(format!("{call}.json"));
            #[cfg(windows)]
            let path = dir.join(format!("station-{call}.json"));
            if exists(&path)? {
                record = Some(store::read_private(&path, trust::STATE_LIMIT as usize)?);
            }
        }
        // A marker is only a guard against accidental reset. It can never
        // select a store, authorize a new enrollment or replace the record.
        binding = hex_sha256(compare_path(dir).as_os_str().as_encoded_bytes()).into_bytes();
        if exists(&marker)? && (store::read_private(&marker, 64)? != binding || record.is_none()) {
            return Err(other(
                "wrong or missing enrolled state, stop and recover the verified current store",
            ));
        }
        if record.is_none() && profile.trust_generation.unwrap_or(1) != 1 {
            return Err(other(
                "missing previous generation, restore a verified current store",
            ));
        }
    }
    let manifest = trust::preview(file, record.as_deref())?;
    Ok(Inspection {
        station: call,
        manifest,
        enrolled: record.is_some(),
        marker,
        binding,
    })
}

pub(super) fn show(file: &Path, state: Option<&Path>) -> io::Result<()> {
    let snapshot = inspect(file, state)?;
    let value: serde_json::Value = serde_json::from_slice(&snapshot.manifest)?;
    report(serde_json::json!({
        "status": if state.is_none() { "profile_valid" } else if snapshot.enrolled { "already_enrolled" } else { "approval_required" },
        "station": snapshot.station,
        "profile": file, "state": state, "manifest": value,
        "manifest_sha256": hex_sha256(&snapshot.manifest),
        "next": if snapshot.enrolled { "Run pki check with the same state directory before chat." } else { "Obtain independent approval of the exact pq-manifest bytes. This inspection cannot approve trust." },
    }))
}

pub(super) fn enroll(file: &Path, state: &Path, pin: &str) -> io::Result<serde_json::Value> {
    if pin.len() != 64 || !pin.bytes().all(|ch| ch.is_ascii_hexdigit()) {
        return Err(syntax(
            "supply the independent 64-hex-digit manifest SHA-256",
        ));
    }
    if let Some(configured) = std::env::var_os("LINKWISE_PQ_STATE")
        && compare_path(Path::new(&configured)) != compare_path(state)
    {
        return Err(other(
            "selected directory differs from LINKWISE_PQ_STATE, verify the station and launcher",
        ));
    }
    let snapshot = inspect(file, Some(state))?;
    if parse_fingerprint(pin)? != sha256(&snapshot.manifest) {
        return Err(other("strict chat enrollment fingerprint mismatch"));
    }
    let _guard = store::lock(file.parent().unwrap())?;
    let current = inspect(file, Some(state))?;
    if current.manifest != snapshot.manifest || current.enrolled != snapshot.enrolled {
        return Err(other(
            "enrollment changed during confirmation, inspect it again",
        ));
    }
    store::create_dir(state)?;
    let fresh = trust::setup_install(file, state, pin)?;
    let verify = || -> io::Result<()> {
        if !exists(&current.marker)? {
            store::write_new(&current.marker, &current.binding)?;
        }
        let after = inspect(file, Some(state))?;
        if !after.enrolled || after.manifest != current.manifest {
            return Err(other("profile or trust state changed during enrollment"));
        }
        Pki::load_for(file, Use::Candidate)?.check()
    };
    verify().map_err(|e| {
        other(format!(
            "enrollment recorded but profile check failed, inspect before retrying: {e}"
        ))
    })?;
    Ok(serde_json::json!({
        "status": if fresh { "enrolled" } else { "already_enrolled" },
        "profile_check": "passed", "station": current.station,
        "state": state, "profile": file,
        "next": "For an isolated virtual modem only. Replace COMMAND_PORT and DATA_PORT with that station’s loopback ports.",
        "launch": launch(file, state, &current.station, "COMMAND_PORT DATA_PORT"),
    }))
}

fn launch(file: &Path, state: &Path, call: &str, ports: &str) -> String {
    #[cfg(unix)]
    {
        let quote = |p: &Path| p.to_string_lossy().replace('\'', "'\\''");
        format!(
            "LINKWISE_PQ_STATE='{}' linkwise chat --pki '{}' --encrypt {call} {ports}",
            quote(state),
            quote(file)
        )
    }
    #[cfg(windows)]
    {
        let quote = |p: &Path| p.to_string_lossy().replace('\'', "''");
        format!(
            "& {{ $old = $env:LINKWISE_PQ_STATE; try {{ $env:LINKWISE_PQ_STATE = '{}'; & \"$env:ProgramFiles\\Linkwise Modem\\linkwise.exe\" chat --pki '{}' --encrypt {call} {ports} }} finally {{ $env:LINKWISE_PQ_STATE = $old }} }}",
            quote(state),
            quote(file)
        )
    }
}

pub(super) fn guide(file: &Path) -> io::Result<()> {
    let profile = checked_profile(file)?;
    let call = &profile.callsign;
    let state = directory(
        "Separate private trust directory",
        &format!("Linkwise-{call}-state"),
    )?;
    let snapshot = inspect(file, Some(&state))?;
    let peers = profile.peers.keys().cloned().collect::<Vec<_>>().join(", ");
    println!("Validated strict profile for {call}. Peers: {peers}");
    if snapshot.enrolled {
        println!("This station is already enrolled. Inspection did not modify its state.");
    } else {
        println!(
            "No enrolled record found. For lost state, stop here and recover a verified current backup."
        );
        println!("Public manifest for the issuer to authenticate");
        io::stdout().lock().write_all(&snapshot.manifest)?;
        println!(
            "First installation only. Obtain the SHA-256 from the issuer through an independent authenticated channel."
        );
        println!(
            "Never use a digest supplied with the files. Leave blank to finish later with option 4."
        );
        let approval = ask("Issuer-approved SHA-256")?;
        if approval.is_empty() {
            return Ok(());
        }
        println!(
            "Enrollment will record the approved policy in {}.",
            state.display()
        );
        if ask("Type ENROLL to confirm this is a new station.")? != "ENROLL" {
            return Ok(());
        }
        enroll(file, &state, &approval)?;
        println!("Enrolled. The profile check passed.");
    }
    println!("Enter your virtual modem ports for a launch example. No call will start.");
    let cmd = ask("Command port (leave blank to finish)")?;
    if cmd.is_empty() {
        return Ok(());
    }
    let port = |v: &str| {
        v.parse::<u16>()
            .ok()
            .filter(|&p| p != 0)
            .ok_or_else(|| syntax("use a port from 1 to 65535"))
    };
    let cmd = port(&cmd)?;
    let data = port(&ask("Data port")?)?;
    if data == cmd {
        return Err(syntax("command and data ports must differ"));
    }
    println!("{}", launch(file, &state, call, &format!("{cmd} {data}")));
    println!(
        "Check the expected peer and “verified, encrypted” at both ends before sending test text. Use /ack for a signed receipt."
    );
    Ok(())
}
