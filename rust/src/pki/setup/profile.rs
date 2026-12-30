//! Only copy explicitly requested public objects. The issuer cannot supply JSON,
//! file paths, private identities, a state directory or shell instructions.
use super::*;
use std::collections::BTreeSet;

fn public_pem(path: &Path, label: &str) -> io::Result<Vec<u8>> {
    let input = store::read_public(path, PEM_LIMIT as usize)?;
    let invalid = || other("expected a single public PEM object without other data");
    let text = std::str::from_utf8(&input).map_err(|_| invalid())?;
    let begin = format!("-----BEGIN {label}-----");
    let end = format!("-----END {label}-----");
    let mut lines = text.lines();
    if lines.next() != Some(begin.as_str()) || lines.next_back() != Some(end.as_str()) {
        return Err(invalid());
    }
    let raw = STANDARD
        .decode(lines.collect::<String>())
        .map_err(|_| invalid())?;
    let mut out = format!("{begin}\n");
    for line in STANDARD.encode(raw).as_bytes().chunks(64) {
        out.push_str(std::str::from_utf8(line).map_err(other)?);
        out.push('\n');
    }
    out.push_str(&end);
    out.push('\n');
    if out.len() > PEM_LIMIT as usize {
        return Err(invalid());
    }
    Ok(out.into_bytes())
}

// Resume a partial publication only when every already-published byte agrees.
fn publish(path: &Path, data: &[u8]) -> io::Result<()> {
    if !exists(path)? {
        store::write_new(path, data)
    } else if store::read_private(path, PEM_LIMIT as usize)? == data {
        Ok(())
    } else {
        Err(other(
            "conflicting station material, inspect the existing files before proceeding",
        ))
    }
}

pub(super) fn import(call: &str, dir: &Path, public: &Path, peers: &[&str]) -> io::Result<Vec<u8>> {
    station(call)?;
    if !(1..=32).contains(&peers.len()) {
        return Err(syntax("specify between one and 32 distinct peers"));
    }
    let mut roster = BTreeSet::new();
    for &name in peers {
        station(name)?;
        if name == call || !roster.insert(name) {
            return Err(syntax(
                "the station and every peer must have different callsigns",
            ));
        }
    }
    store::check_dir(dir)?;
    let _guard = store::lock(dir)?;
    validate_request(call, dir)?;

    // Validate a private snapshot of public files. Nothing in the external
    // directory is used after this step, even if it changes during validation.
    let stage = tempfile::Builder::new()
        .prefix(".setup-import-")
        .tempdir_in(dir)?;
    let mut files = Vec::new();
    for name in ["ca.pem".to_owned(), "ca.crl".to_owned()]
        .into_iter()
        .chain(
            std::iter::once(call)
                .chain(roster.iter().copied())
                .map(|name| format!("{name}.pem")),
        )
    {
        let label = if name == "ca.crl" {
            "X509 CRL"
        } else {
            "CERTIFICATE"
        };
        let bytes = public_pem(&public.join(&name), label)?;
        std::fs::File::create_new(stage.path().join(&name))?.write_all(&bytes)?;
        files.push(name);
    }
    let cert = |name: &str| -> io::Result<CertificateDer<'static>> {
        Ok(
            pem_objects::<CertificateDer<'static>>(&stage.path().join(format!("{name}.pem")))?
                .remove(0),
        )
    };
    let pin = |name: &str| -> io::Result<String> { Ok(hex_sha256(cert(name)?.as_ref())) };
    let issuer = display_fingerprint(&spki_fingerprint(&cert("ca")?)?);
    let mut profile = Profile {
        version: 2,
        trust_generation: Some(1),
        callsign: call.to_owned(),
        signing: Credential {
            certificate: format!("{call}.pem").into(),
            private_key: dir.join(format!("{call}.key")),
            sha256: Some(pin(call)?),
        },
        authorities: vec!["ca.pem".into()],
        revocation_lists: vec!["ca.crl".into()],
        peer_authorities: BTreeMap::new(),
        peers: BTreeMap::new(),
        allow_chat_encryption: true,
        chat_key_exchange: ChatKeyExchange::P256Mlkem768Mldsa65,
        encryption: None,
    };
    for name in roster {
        profile
            .peer_authorities
            .insert(name.to_owned(), issuer.clone());
        profile.peers.insert(
            name.to_owned(),
            Peer {
                signing_certificate: CertificateSource::File(format!("{name}.pem").into()),
                signing_sha256: Some(pin(name)?),
                encryption_certificate: None,
                require_encryption: true,
            },
        );
    }
    let candidate = stage.path().join("candidate.json");
    std::fs::File::create_new(&candidate)?.write_all(&serde_json::to_vec(&profile)?)?;
    let manifest = trust::preview(&candidate, None)?;
    profile.signing.private_key = format!("{call}.key").into();
    let encoded = serde_json::to_vec_pretty(&profile)?;
    let path = dir.join(format!("{call}.json"));
    if encoded.len() > CONFIG_LIMIT as usize {
        return Err(other("generated profile exceeds the configuration limit"));
    }
    if exists(&path)? {
        for name in &files {
            if store::read_private(&dir.join(name), PEM_LIMIT as usize)?
                != read_bounded(&stage.path().join(name), PEM_LIMIT)?
            {
                return Err(other(
                    "different public material already present, inspect the profile before continuing",
                ));
            }
        }
        if store::read_private(&path, CONFIG_LIMIT as usize)? != encoded
            || trust::preview(&path, None)? != manifest
        {
            return Err(other(
                "different profile already present, inspect it before continuing",
            ));
        }
        return Ok(manifest);
    }
    for name in files {
        publish(
            &dir.join(&name),
            &read_bounded(&stage.path().join(name), PEM_LIMIT)?,
        )?;
    }
    // This is the last file published. Trust still requires separate approval.
    publish(&path, &encoded)?;
    if trust::preview(&path, None)? != manifest {
        return Err(other("published material changed during import"));
    }
    Ok(manifest)
}
