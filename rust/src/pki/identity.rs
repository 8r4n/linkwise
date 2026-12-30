//! Station identity selection is explicit. A failed key load never changes suites.
use super::*;
use rustls::pki_types::SignatureVerificationAlgorithm;

/// Use the same strict parser at initial profile load and every TLS reload.
/// AWS-LC accepts a valid PKCS#8 prefix with extra bytes after the DER object.
pub(super) fn private_key(strict: bool, pem: &[u8]) -> io::Result<PrivatePkcs8KeyDer<'static>> {
    if !strict {
        return PrivatePkcs8KeyDer::from_pem_slice(pem).map_err(other);
    }
    let mut keys = PrivatePkcs8KeyDer::pem_slice_iter(pem);
    let key = keys
        .next()
        .ok_or_else(|| other("missing strict chat private key"))?
        .map_err(other)?;
    if keys.next().is_some() {
        return Err(other("expected one strict chat private key"));
    }
    der::asn1::AnyRef::from_der(key.secret_pkcs8_der())
        .map_err(|_| other("invalid or trailing strict chat private key data"))?;
    Ok(key)
}

pub(super) enum StationKey {
    Ecdsa(EcdsaKeyPair),
    #[cfg(feature = "experimental-pq-chat")]
    MlDsa(aws_lc_rs::signature::PqdsaKeyPair),
}

impl StationKey {
    pub(super) fn load(strict: bool, key: &[u8]) -> io::Result<Self> {
        if strict {
            #[cfg(feature = "experimental-pq-chat")]
            {
                use aws_lc_rs::signature::{ML_DSA_65_SIGNING, PqdsaKeyPair};
                return PqdsaKeyPair::from_pkcs8(&ML_DSA_65_SIGNING, key)
                    .map(Self::MlDsa)
                    .map_err(other);
            }
            #[cfg(not(feature = "experimental-pq-chat"))]
            return Err(other("strict chat support is disabled"));
        }
        EcdsaKeyPair::from_pkcs8(&ECDSA_P256_SHA256_ASN1_SIGNING, key)
            .map(Self::Ecdsa)
            .map_err(other)
    }

    pub(super) fn verifier(&self) -> &'static dyn SignatureVerificationAlgorithm {
        match self {
            Self::Ecdsa(_) => webpki::aws_lc_rs::ECDSA_P256_SHA256,
            #[cfg(feature = "experimental-pq-chat")]
            Self::MlDsa(_) => webpki::aws_lc_rs::ML_DSA_65,
        }
    }

    pub(super) fn sign(&self, message: &[u8]) -> io::Result<Vec<u8>> {
        match self {
            Self::Ecdsa(key) => key
                .sign(&SystemRandom::new(), message)
                .map(|sig| sig.as_ref().to_vec())
                .map_err(other),
            #[cfg(feature = "experimental-pq-chat")]
            Self::MlDsa(key) => {
                let mut signature = vec![0; SIGNATURE_SIZE];
                if key.sign(message, &mut signature).map_err(other)? != SIGNATURE_SIZE {
                    return Err(other("unexpected ML-DSA-65 signature size"));
                }
                Ok(signature)
            }
        }
    }
}

impl Profile {
    pub(super) fn strict_chat(&self) -> bool {
        #[cfg(feature = "experimental-pq-chat")]
        return matches!(self.chat_key_exchange, ChatKeyExchange::P256Mlkem768Mldsa65);
        #[cfg(not(feature = "experimental-pq-chat"))]
        false
    }

    pub(super) fn validate_identity_policy(&self) -> io::Result<()> {
        #[cfg(feature = "experimental-pq-chat")]
        if self.strict_chat() {
            if self.version != 2
                || self.trust_generation == Some(0)
                || self.peers.len() > 32
                || self.authorities.len() != 1
                || self.revocation_lists.len() != 1
                || !self.allow_chat_encryption
                || self.encryption.is_some()
                || self.peers.is_empty()
                || self.peer_authorities.len() != self.peers.len()
                || self.peers.iter().any(|(name, peer)| {
                    !self.peer_authorities.contains_key(name)
                        || !peer.require_encryption
                        || peer.encryption_certificate.is_some()
                })
            {
                return Err(other(
                    "strict chat requires a version 2 encrypted chat-only profile with pinned peers",
                ));
            }
            self.leaf_pin(&self.callsign)?;
            for call in self.peers.keys() {
                self.leaf_pin(call)?;
            }
            return Ok(());
        } else if self.trust_generation.is_some()
            || self.signing.sha256.is_some()
            || self
                .encryption
                .as_ref()
                .is_some_and(|e| e.credential.sha256.is_some())
            || self
                .peers
                .values()
                .any(|peer| peer.signing_sha256.is_some())
        {
            return Err(other(
                "strict identity pins require a strict version 2 chat profile",
            ));
        }
        if self.version != 1 {
            return Err(other("unsupported PKI version or identity suite"));
        }
        Ok(())
    }
}

impl Pki {
    pub(super) fn require_legacy_identity(&self) -> io::Result<()> {
        if self.strict_chat() {
            return Err(other(
                "strict chat identities cannot sign or accept legacy records, mail or enrollment",
            ));
        }
        Ok(())
    }
}

#[cfg(feature = "experimental-pq-chat")]
use strict::SIGNATURE_SIZE;
#[cfg(feature = "experimental-pq-chat")]
pub(crate) use strict::validate_chat_archive;
#[cfg(feature = "experimental-pq-chat")]
pub(super) use strict::{CrlVersion, StrictRoot, validate_crl, validate_root};

#[cfg(feature = "experimental-pq-chat")]
mod strict {
    use super::*;
    use aws_lc_rs::signature::{ML_DSA_65, UnparsedPublicKey};
    use der::{Encode, asn1::ObjectIdentifier};
    use x509_cert::{
        crl::CertificateList,
        ext::pkix::{BasicConstraints, CrlNumber, ExtendedKeyUsage},
        spki::AlgorithmIdentifierOwned,
    };

    pub(super) const SIGNATURE_SIZE: usize = 3309;
    const PUBLIC_KEY_SIZE: usize = 1952;

    // RFC 9881 mandates absent algorithm parameters, including on signatures.
    fn ml_dsa_65(algorithm: &AlgorithmIdentifierOwned) -> bool {
        algorithm.oid == ObjectIdentifier::new_unwrap("2.16.840.1.101.3.4.3.18")
            && algorithm.parameters.is_none()
    }

    fn validate_algorithms(cert: &Certificate) -> io::Result<()> {
        let tbs = &cert.tbs_certificate;
        let key = &tbs.subject_public_key_info;
        if !ml_dsa_65(&tbs.signature)
            || !ml_dsa_65(&cert.signature_algorithm)
            || !ml_dsa_65(&key.algorithm)
            || key.subject_public_key.as_bytes().map(<[u8]>::len) != Some(PUBLIC_KEY_SIZE)
            || cert.signature.as_bytes().map(<[u8]>::len) != Some(SIGNATURE_SIZE)
        {
            return Err(other("strict chat requires ML-DSA-65 keys and signatures"));
        }
        Ok(())
    }

    pub(in crate::pki) struct StrictRoot {
        pub(in crate::pki) der: Vec<u8>,
        subject: x509_cert::name::Name,
        spki: Vec<u8>,
        expires: u64,
    }

    // webpki trust anchors omit root validity, self-signature and key usage.
    pub(in crate::pki) fn validate_root(der: &CertificateDer<'_>) -> io::Result<StrictRoot> {
        let cert = Certificate::from_der(der.as_ref()).map_err(other)?;
        let tbs = &cert.tbs_certificate;
        let now = UnixTime::now().as_secs();
        let expires = tbs.validity.not_after.to_unix_duration().as_secs();
        if now < tbs.validity.not_before.to_unix_duration().as_secs() || now >= expires {
            return Err(other("invalid or expired strict chat authority"));
        }
        Ok(StrictRoot {
            der: der.as_ref().to_vec(),
            subject: tbs.subject.clone(),
            spki: authority_signing_key(&cert)?,
            expires,
        })
    }

    // Shared signature and role checks. Only validate_root can construct a
    // live trust anchor and additionally requires current validity.
    fn authority_signing_key(cert: &Certificate) -> io::Result<Vec<u8>> {
        validate_algorithms(cert)?;
        let tbs = &cert.tbs_certificate;
        if tbs.subject != tbs.issuer
            || !tbs
                .get::<BasicConstraints>()
                .map_err(other)?
                .is_some_and(|(_, constraints)| constraints.ca)
            || !tbs
                .get::<CertificateKeyUsage>()
                .map_err(other)?
                .is_some_and(|(_, usage)| usage.key_cert_sign() && usage.crl_sign())
        {
            return Err(other("invalid or expired strict chat authority"));
        }
        let spki = tbs.subject_public_key_info.to_der().map_err(other)?;
        UnparsedPublicKey::new(&ML_DSA_65, &spki)
            .verify(
                &tbs.to_der().map_err(other)?,
                cert.signature
                    .as_bytes()
                    .ok_or_else(|| other("invalid authority signature"))?,
            )
            .map_err(|_| other("invalid strict chat authority self-signature"))?;
        Ok(spki)
    }

    /// Persisted only after validation against the enrolled issuer.
    #[derive(Clone, Copy, Eq, PartialEq, Serialize, Deserialize)]
    #[serde(deny_unknown_fields)]
    pub(in crate::pki) struct CrlVersion {
        number: [u8; 20],
        issued: u64,
        pub(in crate::pki) digest: [u8; 32],
    }

    impl CrlVersion {
        pub(in crate::pki) fn accepts(&self, candidate: &Self) -> bool {
            self == candidate || (candidate.number > self.number && candidate.issued >= self.issued)
        }
    }

    #[cfg(test)]
    #[test]
    fn live_crl_refresh_rejects_rollback_and_reused_numbers() {
        let current = CrlVersion {
            number: [1; 20],
            issued: 10,
            digest: [1; 32],
        };
        assert!(current.accepts(&current));
        assert!(current.accepts(&CrlVersion {
            number: [2; 20],
            ..current
        }));
        assert!(!current.accepts(&CrlVersion {
            number: [0; 20],
            ..current
        }));
        assert!(!current.accepts(&CrlVersion {
            digest: [2; 32],
            ..current
        }));
        assert!(!current.accepts(&CrlVersion {
            issued: 9,
            number: [2; 20],
            ..current
        }));
    }

    #[cfg(test)]
    #[test]
    fn unauthenticated_newer_crl_does_not_lock_out_the_previous_valid_list() {
        use aws_lc_rs::{
            encoding::AsDer,
            signature::{KeyPair, ML_DSA_65_SIGNING, PqdsaKeyPair},
        };
        use der::asn1::{BitString, Uint, UtcTime};
        use std::{fs, time::Duration};
        use x509_cert::{Version, crl::TbsCertList, ext::AsExtension};

        let key = PqdsaKeyPair::generate(&ML_DSA_65_SIGNING).unwrap();
        let now = UnixTime::now().as_secs();
        let root = StrictRoot {
            der: Vec::new(),
            subject: "CN=Test".parse().unwrap(),
            spki: key.public_key().as_der().unwrap().as_ref().to_vec(),
            expires: now + 3600,
        };
        let directory = tempfile::tempdir().unwrap();
        let files = [PathBuf::from("test.crl")];
        let write = |number: u8, corrupt: bool| {
            let algorithm = AlgorithmIdentifierOwned {
                oid: ObjectIdentifier::new_unwrap("2.16.840.1.101.3.4.3.18"),
                parameters: None,
            };
            let number = CrlNumber(Uint::new(&[number]).unwrap());
            let time = |t| {
                UtcTime::from_unix_duration(Duration::from_secs(t))
                    .unwrap()
                    .into()
            };
            let tbs = TbsCertList {
                version: Version::V2,
                issuer: root.subject.clone(),
                signature: algorithm.clone(),
                this_update: time(now - 1),
                next_update: Some(time(now + 3600)),
                revoked_certificates: None,
                crl_extensions: Some(vec![number.to_extension(&root.subject, &[]).unwrap()]),
            };
            let mut signature = vec![0; SIGNATURE_SIZE];
            key.sign(&tbs.to_der().unwrap(), &mut signature).unwrap();
            signature[0] ^= u8::from(corrupt);
            let der = CertificateList {
                tbs_cert_list: tbs,
                signature_algorithm: algorithm,
                signature: BitString::from_bytes(&signature).unwrap(),
            }
            .to_der()
            .unwrap();
            fs::write(
                directory.path().join(&files[0]),
                format!(
                    "-----BEGIN X509 CRL-----\n{}\n-----END X509 CRL-----\n",
                    STANDARD.encode(der)
                ),
            )
            .unwrap();
        };
        let mut state = Revocation::default();
        write(1, false);
        state
            .refresh(directory.path(), &files, Some(&root))
            .unwrap();
        write(2, true);
        assert!(
            state
                .refresh(directory.path(), &files, Some(&root))
                .is_err()
        );
        assert!(state.lists.is_empty());
        write(1, false);
        state
            .refresh(directory.path(), &files, Some(&root))
            .unwrap();
        assert_eq!(state.lists.len(), 1);
    }

    // Authenticate before advancing the version, independently of whether
    // webpki subsequently accepts or revokes a particular leaf.
    pub(in crate::pki) fn validate_crl(
        der: &CertificateRevocationListDer<'_>,
        root: &StrictRoot,
    ) -> io::Result<CrlVersion> {
        let crl = CertificateList::from_der(der.as_ref()).map_err(other)?;
        let tbs = &crl.tbs_cert_list;
        let now = UnixTime::now().as_secs();
        if root.subject != tbs.issuer
            || now >= root.expires
            || !ml_dsa_65(&crl.signature_algorithm)
            || !ml_dsa_65(&tbs.signature)
            || crl.signature.as_bytes().map(<[u8]>::len) != Some(SIGNATURE_SIZE)
            || tbs.this_update.to_unix_duration().as_secs() > now
            || tbs
                .next_update
                .is_none_or(|time| time.to_unix_duration().as_secs() <= now)
        {
            return Err(other("strict chat requires a current ML-DSA-65 CRL"));
        }
        let signed = tbs.to_der().map_err(other)?;
        UnparsedPublicKey::new(&ML_DSA_65, &root.spki)
            .verify(
                &signed,
                crl.signature
                    .as_bytes()
                    .ok_or_else(|| other("invalid CRL signature"))?,
            )
            .map_err(|_| other("invalid strict chat CRL signature"))?;
        let mut numbers = tbs
            .crl_extensions
            .iter()
            .flatten()
            .filter(|ext| ext.extn_id == ObjectIdentifier::new_unwrap("2.5.29.20"));
        let ext = numbers
            .next()
            .ok_or_else(|| other("missing strict chat CRL number"))?;
        let value = CrlNumber::from_der(ext.extn_value.as_bytes()).map_err(other)?;
        let bytes = value.0.as_bytes();
        let mut number = [0; 20];
        if numbers.next().is_some() || bytes.len() > number.len() {
            return Err(other("invalid strict chat CRL number"));
        }
        number[20 - bytes.len()..].copy_from_slice(bytes);
        Ok(CrlVersion {
            number,
            issued: tbs.this_update.to_unix_duration().as_secs(),
            digest: sha256(&signed),
        })
    }

    fn check_context(context: &str) -> io::Result<()> {
        if !matches!(
            context,
            "linkwise/chat/message/3" | "linkwise/chat/receipt/3"
        ) {
            return Err(other("unsupported strict chat signature context"));
        }
        Ok(())
    }

    impl Profile {
        pub(in crate::pki) fn leaf_pin(&self, call: &str) -> io::Result<[u8; 32]> {
            let pin = if call == self.callsign {
                self.signing.sha256.as_deref()
            } else {
                self.peers
                    .get(call)
                    .and_then(|peer| peer.signing_sha256.as_deref())
            };
            parse_fingerprint(
                pin.ok_or_else(|| other(format!("missing certificate pin for {call}")))?,
            )
        }
    }

    fn station_role(cert: &Certificate, call: &str) -> io::Result<()> {
        validate_algorithms(cert)?;
        let tbs = &cert.tbs_certificate;
        let expected_name = format!("{}.radio.linkwise.invalid", call.to_ascii_lowercase());
        let expected_san = tbs.get::<SubjectAltName>().map_err(other)?.is_some_and(|(_, names)| {
            matches!(names.0.as_slice(), [GeneralName::DnsName(dns)] if dns.as_str().eq_ignore_ascii_case(&expected_name))
        });
        if !expected_san
            || tbs.get::<ExtendedKeyUsage>().map_err(other)?.is_some()
            || tbs
                .get::<BasicConstraints>()
                .map_err(other)?
                .is_some_and(|(_, constraints)| constraints.ca)
            || !tbs
                .get::<CertificateKeyUsage>()
                .map_err(other)?
                .is_some_and(|(_, usage)| {
                    usage.digital_signature() && usage.0.bits().count_ones() == 1
                })
        {
            return Err(other(format!(
                "invalid strict chat signing certificate for {call}"
            )));
        }
        Ok(())
    }

    // Detached signatures only. Never construct a live anchor here. A proof
    // has no authenticated signing time for validity or revocation decisions.
    pub(crate) fn validate_chat_archive(
        root: &[u8],
        sender: (&str, &[u8]),
        recipient: (&str, &[u8]),
    ) -> io::Result<()> {
        if !valid_call(sender.0) || !valid_call(recipient.0) || sender.0 == recipient.0 {
            return Err(other("invalid archived stations"));
        }
        let root = Certificate::from_der(root).map_err(other)?;
        let issuer = authority_signing_key(&root)?;
        let mut seen = std::collections::BTreeSet::from([sha256(&issuer)]);
        for (call, der) in [sender, recipient] {
            let leaf = Certificate::from_der(der).map_err(other)?;
            station_role(&leaf, call)?;
            let tbs = &leaf.tbs_certificate;
            if tbs.issuer != root.tbs_certificate.subject
                || !seen.insert(sha256(
                    &tbs.subject_public_key_info.to_der().map_err(other)?,
                ))
            {
                return Err(other("wrong archived issuer or reused key"));
            }
            UnparsedPublicKey::new(&ML_DSA_65, &issuer)
                .verify(
                    &tbs.to_der().map_err(other)?,
                    leaf.signature
                        .as_bytes()
                        .ok_or_else(|| other("invalid archived signature"))?,
                )
                .map_err(|_| other("invalid archived station certificate signature"))?;
        }
        Ok(())
    }

    impl Pki {
        // A second certificate for the same key cannot prove a distinct
        // station identity. Enforce this on offline proof verification too.
        pub(in crate::pki) fn check_unique_station_keys(
            &self,
            local: &CertificateDer<'_>,
        ) -> io::Result<()> {
            let mut seen = std::collections::BTreeSet::from([self.anchors[0].fingerprint]);
            if !seen.insert(spki_fingerprint(local)?) {
                return Err(other("a station key cannot also be the authority key"));
            }
            for (call, peer) in &self.profile.peers {
                let leaf = self.peer_certificate(&peer.signing_certificate, call, true)?;
                if !seen.insert(spki_fingerprint(&leaf)?) {
                    return Err(other(format!(
                        "strict chat requires a distinct signing key for {call}"
                    )));
                }
            }
            Ok(())
        }

        pub(in crate::pki) fn validate_strict_leaf(
            &self,
            cert: &Certificate,
            leaf: &CertificateDer<'_>,
            intermediates: &[CertificateDer<'_>],
            call: &str,
            signing: bool,
        ) -> io::Result<()> {
            station_role(cert, call)?;
            if !signing
                || !intermediates.is_empty()
                || self.anchors[0]
                    .strict
                    .as_ref()
                    .is_none_or(|root| root.expires <= UnixTime::now().as_secs())
                || self.profile.leaf_pin(call)? != sha256(leaf.as_ref())
            {
                return Err(other(format!(
                    "invalid strict chat certificate, issuer or pin for {call}"
                )));
            }
            Ok(())
        }

        pub(crate) fn chat_archive_certs(&self, peer: &str) -> io::Result<[Vec<u8>; 3]> {
            let (local, remote) = self.strict_certificates(peer)?;
            let root = self.anchors[0]
                .strict
                .as_ref()
                .ok_or_else(|| other("missing chat issuer"))?;
            Ok([
                root.der.clone(),
                remote.as_ref().to_vec(),
                local.as_ref().to_vec(),
            ])
        }

        fn strict_certificates(
            &self,
            peer: &str,
        ) -> io::Result<(CertificateDer<'static>, CertificateDer<'static>)> {
            if !self.strict_chat() {
                return Err(other("a strict version 2 chat identity is required"));
            }
            self.check_trust_state()?;
            let local = self.validated_certificate(
                &self.profile.signing.certificate,
                self.callsign(),
                true,
            )?;
            let remote =
                self.peer_certificate(&self.peer(peer)?.signing_certificate, peer, true)?;
            Ok((local, remote))
        }

        pub(crate) fn chat_key_ids(&self, peer: &str) -> io::Result<([u8; 32], [u8; 32])> {
            let (local, remote) = self.strict_certificates(peer)?;
            Ok((sha256(local.as_ref()), sha256(remote.as_ref())))
        }

        pub(crate) fn strict_sign(
            &self,
            context: &str,
            to: &str,
            payload: &[u8],
        ) -> io::Result<Vec<u8>> {
            check_context(context)?;
            self.strict_certificates(to)?;
            self.signing
                .sign(&signed_bytes(context, self.callsign(), to, payload))
        }

        pub(crate) fn strict_verify(
            &self,
            context: &str,
            from: &str,
            payload: &[u8],
            signature: &[u8],
        ) -> io::Result<()> {
            check_context(context)?;
            if signature.len() != SIGNATURE_SIZE {
                return Err(other("wrong ML-DSA-65 signature length"));
            }
            let (_, remote) = self.strict_certificates(from)?;
            EndEntityCert::try_from(&remote)
                .map_err(other)?
                .verify_signature(
                    self.signing.verifier(),
                    &signed_bytes(context, from, self.callsign(), payload),
                    signature,
                )
                .map_err(|_| other("strict chat signature verification failed"))
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::{Value, json};

    fn profile() -> Value {
        json!({
            "version": 2,
            "callsign": "AA1AA",
            "chat_key_exchange": "p256_mlkem768_mldsa65",
            "allow_chat_encryption": true,
            "signing": {"certificate": "a.pem", "private_key": "a.key", "sha256": "11".repeat(32)},
            "authorities": ["root.pem"],
            "peer_authorities": {"BB2BB": "22".repeat(32)},
            "revocation_lists": ["root.crl"],
            "peers": {
                "BB2BB": {"signing_certificate": "b.pem", "signing_sha256": "33".repeat(32), "require_encryption": true}
            }
        })
    }

    fn validate(value: Value) -> io::Result<()> {
        serde_json::from_value::<Profile>(value)?.validate_identity_policy()
    }

    #[test]
    fn strict_profiles_are_opt_in_and_cannot_select_v1_suites() {
        assert_eq!(
            validate(profile()).is_ok(),
            cfg!(feature = "experimental-pq-chat")
        );
        let mut value = profile();
        value["chat_key_exchange"] = json!("p256_mlkem768");
        assert!(validate(value.clone()).is_err());
        value["version"] = json!(1);
        assert!(validate(value.clone()).is_err());
        value["signing"].as_object_mut().unwrap().remove("sha256");
        value["peers"]["BB2BB"]
            .as_object_mut()
            .unwrap()
            .remove("signing_sha256");
        assert!(validate(value).is_ok());
    }

    #[cfg(feature = "experimental-pq-chat")]
    #[test]
    fn strict_profiles_require_encryption_and_all_pins() {
        for (pointer, invalid) in [
            ("/version", json!(1)),
            ("/allow_chat_encryption", json!(false)),
            ("/signing/sha256", json!(null)),
            ("/peer_authorities", json!({})),
            ("/peers/BB2BB/signing_sha256", json!("short")),
            ("/peers/BB2BB/require_encryption", json!(false)),
        ] {
            let mut value = profile();
            *value.pointer_mut(pointer).unwrap() = invalid;
            assert!(validate(value).is_err(), "{pointer}");
        }
        let mut value = profile();
        value["peers"]["BB2BB"]["encryption_certificate"] = json!("mail.pem");
        assert!(validate(value).is_err());
    }
}
