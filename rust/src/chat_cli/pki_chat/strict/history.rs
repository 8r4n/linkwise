//! Public evidence for checking detached signatures after key rotation.
//! Historical verification cannot create a Pki or authorize a session.
use super::{Hash, PROFILE, Pki, Proof, decode, invalid, parse, payload};
use crate::pki;
use aws_lc_rs::digest::{SHA256, digest};
use base64::{Engine, engine::general_purpose::STANDARD};
use rustls::pki_types::CertificateDer;
use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::{io, path::Path};

const ARCHIVE_LIMIT: u64 = 64 * 1024;
const PROOF_LIMIT: u64 = 8192;

#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct Archive {
    version: u8,
    profile: String,
    sender: String,
    recipient: String,
    authority_der: String,
    sender_der: String,
    recipient_der: String,
}

fn sha256(bytes: &[u8]) -> Hash {
    digest(&SHA256, bytes)
        .as_ref()
        .try_into()
        .expect("SHA-256 length")
}

fn hex(hash: Hash) -> String {
    use std::fmt::Write;
    let mut result = String::with_capacity(64);
    for byte in hash {
        write!(&mut result, "{byte:02x}").expect("write to String");
    }
    result
}

pub(crate) fn archive_chat(pki: &Pki, peer: &str) -> io::Result<Value> {
    let [issuer, remote, local] = pki.chat_archive_certs(peer)?;
    let archive = serde_json::to_value(Archive {
        version: 1,
        profile: PROFILE.into(),
        sender: peer.to_owned(),
        recipient: pki.callsign().to_owned(),
        authority_der: STANDARD.encode(issuer),
        sender_der: STANDARD.encode(remote),
        recipient_der: STANDARD.encode(local),
    })?;
    // Include the trailing newline printed by the CLI.
    if serde_json::to_vec_pretty(&archive)?.len() as u64 >= ARCHIVE_LIMIT {
        return Err(invalid("chat archive exceeds 64 KiB"));
    }
    Ok(archive)
}

pub(crate) fn verify_chat_history(archive: &Path, pin: &str, proof: &Path) -> io::Result<Value> {
    aws_lc_rs::try_fips_mode().map_err(|_| invalid("required provider unavailable"))?;
    let expected = pki::parse_fingerprint(pin)?;
    let bytes = pki::read_bounded(archive, ARCHIVE_LIMIT)?;
    // Pin the exact public evidence before parsing any part of it. The
    // independent digest never comes from a field in either input file.
    if sha256(&bytes) != expected {
        return Err(invalid("chat archive fingerprint mismatch"));
    }
    let archive: Archive = serde_json::from_slice(&bytes)?;
    let proof: Proof = serde_json::from_slice(&pki::read_bounded(proof, PROOF_LIMIT)?)?;
    if archive.version != 1
        || archive.profile != PROFILE
        || archive.sender != proof.sender
        || archive.recipient != proof.recipient
    {
        return Err(invalid("wrong chat archive version, profile or stations"));
    }

    let (session, record) = proof.contents()?;
    let (statement, body, signature) = parse(&record)?;
    let issuer = decode(&archive.authority_der)?;
    let sender = decode(&archive.sender_der)?;
    let recipient = decode(&archive.recipient_der)?;
    pki::validate_chat_archive(
        &issuer,
        (&proof.sender, &sender),
        (&proof.recipient, &recipient),
    )?;
    let sender_id = sha256(&sender);
    let recipient_id = sha256(&recipient);
    let context = payload(
        session,
        proof.sender_is_caller,
        sender_id,
        recipient_id,
        body,
    );
    let signed = pki::signed_bytes(
        statement.domain(),
        &proof.sender,
        &proof.recipient,
        &context,
    );
    let cert = CertificateDer::from(sender);
    webpki::EndEntityCert::try_from(&cert)
        .map_err(|_| invalid("invalid archived sender certificate"))?
        .verify_signature(webpki::aws_lc_rs::ML_DSA_65, &signed, signature)
        .map_err(|_| invalid("archived chat signature verification failed"))?;

    let mut result = proof.report(&statement, "pinned_archive_only");
    result["historical_trust"] = "unknown".into();
    result["signing_time"] = "unknown".into();
    result["revocation"] = "unknown".into();
    result["archive_sha256"] = hex(expected).into();
    result["sender_sha256"] = hex(sender_id).into();
    result["recipient_sha256"] = hex(recipient_id).into();
    Ok(result)
}

#[cfg(test)]
mod tests {
    use super::super::{EMPTY, SIGNATURE, Statement};
    use super::*;
    use aws_lc_rs::{
        encoding::AsDer,
        signature::{KeyPair, ML_DSA_65_SIGNING, PqdsaKeyPair},
    };
    use der::{
        Decode, Encode,
        asn1::{BitString, Ia5String, UtcTime},
    };
    use std::{fs, time::Duration};
    use x509_cert::{
        Certificate, TbsCertificate, Version,
        ext::{
            AsExtension,
            pkix::{BasicConstraints, KeyUsage, KeyUsages, SubjectAltName, name::GeneralName},
        },
        spki::SubjectPublicKeyInfoOwned,
        time::Validity,
    };

    fn sign(key: &PqdsaKeyPair, bytes: &[u8]) -> Vec<u8> {
        let mut sig = vec![0; SIGNATURE];
        assert_eq!(key.sign(bytes, &mut sig).unwrap(), SIGNATURE);
        sig
    }

    // Deliberately expired. No active profile should admit these as credentials.
    fn certificate(issuer: &PqdsaKeyPair, key: &PqdsaKeyPair, name: &str, serial: u8) -> Vec<u8> {
        let subject = format!("CN={name}").parse().unwrap();
        let ca = name == "Test";
        let usage = if ca {
            KeyUsages::KeyCertSign | KeyUsages::CRLSign
        } else {
            KeyUsages::DigitalSignature.into()
        };
        let mut extensions = vec![
            BasicConstraints {
                ca,
                path_len_constraint: None,
            }
            .to_extension(&subject, &[])
            .unwrap(),
            KeyUsage(usage).to_extension(&subject, &[]).unwrap(),
        ];
        if !ca {
            let dns = Ia5String::new(&format!("{name}.radio.linkwise.invalid")).unwrap();
            extensions.push(
                SubjectAltName(vec![GeneralName::DnsName(dns)])
                    .to_extension(&subject, &[])
                    .unwrap(),
            );
        }
        let time = |t| {
            UtcTime::from_unix_duration(Duration::from_secs(t))
                .unwrap()
                .into()
        };
        let spki = SubjectPublicKeyInfoOwned::from_der(key.public_key().as_der().unwrap().as_ref())
            .unwrap();
        let algorithm = spki.algorithm.clone();
        let tbs = TbsCertificate {
            version: Version::V3,
            serial_number: serial.into(),
            signature: algorithm.clone(),
            issuer: "CN=Test".parse().unwrap(),
            subject,
            subject_public_key_info: spki,
            validity: Validity {
                not_before: time(900_000_000),
                not_after: time(910_000_000),
            },
            issuer_unique_id: None,
            subject_unique_id: None,
            extensions: Some(extensions),
        };
        let sig = sign(issuer, &tbs.to_der().unwrap());
        Certificate {
            tbs_certificate: tbs,
            signature_algorithm: algorithm,
            signature: BitString::from_bytes(&sig).unwrap(),
        }
        .to_der()
        .unwrap()
    }

    #[test]
    fn expired_archive_preserves_signatures_but_never_asserts_trust() {
        let key = || PqdsaKeyPair::generate(&ML_DSA_65_SIGNING).unwrap();
        let (issuer, sender, recipient) = (key(), key(), key());
        let root = certificate(&issuer, &issuer, "Test", 1);
        let a = certificate(&issuer, &sender, "AA1AA", 2);
        let b = certificate(&issuer, &recipient, "BB2BB", 3);
        let dir = tempfile::tempdir().unwrap();
        let archive_path = dir.path().join("archive");
        let proof_path = dir.path().join("proof");
        let archive = Archive {
            version: 1,
            profile: PROFILE.into(),
            sender: "AA1AA".into(),
            recipient: "BB2BB".into(),
            authority_der: STANDARD.encode(&root),
            sender_der: STANDARD.encode(&a),
            recipient_der: STANDARD.encode(&b),
        };
        let bytes = serde_json::to_vec(&archive).unwrap();
        let pin = hex(sha256(&bytes));
        fs::write(&archive_path, &bytes).unwrap();
        let st = Statement {
            sequence: 1,
            through: 0,
            commitment: EMPTY,
            text: Some("sample"),
        };
        let mut record = st.body();
        let data = payload([7; 32], true, sha256(&a), sha256(&b), &record);
        let sig = sign(
            &sender,
            &pki::signed_bytes(st.domain(), "AA1AA", "BB2BB", &data),
        );
        record.extend(sig);
        let mut proof = Proof {
            version: 3,
            sender: "AA1AA".into(),
            recipient: "BB2BB".into(),
            sender_is_caller: true,
            session: STANDARD.encode([7; 32]),
            record: STANDARD.encode(record),
        };
        let check = |pin: &str| verify_chat_history(&archive_path, pin, &proof_path);
        fs::write(&proof_path, serde_json::to_vec(&proof).unwrap()).unwrap();
        let report = check(&pin).unwrap();
        assert_eq!(report["trust"], "pinned_archive_only");
        assert_eq!(report["historical_trust"], "unknown");
        assert_eq!(report["revocation"], "unknown");
        assert_eq!(report["signing_time"], "unknown");
        assert_eq!(report["message"]["text"], "sample");
        assert!(check(&"00".repeat(32)).is_err());
        proof.sender_is_caller = false;
        fs::write(&proof_path, serde_json::to_vec(&proof).unwrap()).unwrap();
        assert!(check(&pin).is_err());
        proof.sender_is_caller = true;
        fs::write(&proof_path, serde_json::to_vec(&proof).unwrap()).unwrap();

        // Reissuing a leaf over exactly the same key still changes the signed identity.
        let mut renewed = archive;
        renewed.recipient_der = STANDARD.encode(certificate(&issuer, &recipient, "BB2BB", 4));
        let new_bytes = serde_json::to_vec(&renewed).unwrap();
        fs::write(&archive_path, &new_bytes).unwrap();
        assert!(check(&hex(sha256(&new_bytes))).is_err());

        let mut bad_root = root.clone();
        *bad_root.last_mut().unwrap() ^= 1;
        assert!(pki::validate_chat_archive(&bad_root, ("AA1AA", &a), ("BB2BB", &b)).is_err());
        let repeated_key = certificate(&issuer, &sender, "BB2BB", 5);
        assert!(
            pki::validate_chat_archive(&root, ("AA1AA", &a), ("BB2BB", &repeated_key)).is_err()
        );
        let forged_leaf = certificate(&recipient, &sender, "AA1AA", 6);
        assert!(pki::validate_chat_archive(&root, ("AA1AA", &forged_leaf), ("BB2BB", &b)).is_err());
    }
}
