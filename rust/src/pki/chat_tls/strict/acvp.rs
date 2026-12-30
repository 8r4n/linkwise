//! Public NIST test data only. Rebuild acvp.json with tools/check-pq-vectors.py.
//! See lab-notes/2026-12-15-pq-vectors.md for sources and limits.
use crate::pki::{
    identity::{StationKey, private_key},
    sha256,
};
use aws_lc_rs::{
    encoding::AsRawBytes,
    kem::{Ciphertext, DecapsulationKey, EncapsulationKey, ML_KEM_768},
    signature::{KeyPair, ML_DSA_65_SIGNING, PqdsaKeyPair},
};
use base64::{Engine, engine::general_purpose::STANDARD};
use serde_json::Value;
use sha2::{Digest, Sha256};

fn sample() -> Value {
    let data = include_str!("acvp.json").replace("\r\n", "\n");
    assert_eq!(
        format!("{:x}", Sha256::digest(data.as_bytes())),
        "142de76226407a723852671b923ed6d7ac63068d059f2761da103d2f8a136319",
        "unexpected ACVP sample, check tools/check-pq-vectors.py"
    );
    serde_json::from_str(&data).unwrap()
}

fn bytes(test: &Value, field: &str) -> Vec<u8> {
    STANDARD.decode(test[field].as_str().unwrap()).unwrap()
}

#[test]
fn ml_dsa_65_seeded_keys_and_strict_chat_signing() {
    let data = sample();
    let tests = data["keygen"].as_array().unwrap();
    assert_eq!(tests.len(), 25);
    for (i, test) in tests.iter().enumerate() {
        let tc = i + 26;
        let pair = PqdsaKeyPair::from_seed(&ML_DSA_65_SIGNING, &bytes(test, "seed")).unwrap();
        let public = pair.public_key().as_ref();
        let private = pair.private_key().as_raw_bytes().unwrap();
        assert_eq!(
            sha256(public).as_slice(),
            bytes(test, "pk_sha256"),
            "tcId {tc}"
        );
        assert_eq!(
            sha256(private.as_ref()).as_slice(),
            bytes(test, "sk_sha256"),
            "tcId {tc}"
        );

        // Go through the actual strict PEM reader and station key dispatch.
        let pkcs8 = pair.to_pkcs8v1().unwrap();
        let pem = |der: &[u8]| {
            format!(
                "-----BEGIN PRIVATE KEY-----\n{}\n-----END PRIVATE KEY-----\n",
                STANDARD.encode(der)
            )
        };
        let parsed = private_key(true, pem(pkcs8.as_ref()).as_bytes()).unwrap();
        let key = StationKey::load(true, parsed.secret_pkcs8_der()).unwrap();
        let signature = key.sign(b"public ACVP sample").unwrap();
        assert_eq!(signature.len(), 3309);
        key.verifier()
            .verify_signature(public, b"public ACVP sample", &signature)
            .unwrap();
        let trailing = [pkcs8.as_ref(), &[0]].concat();
        assert!(private_key(true, pem(&trailing).as_bytes()).is_err());
    }
}

#[test]
fn ml_dsa_65_external_pure_empty_context() {
    let data = sample();
    let verifier = webpki::aws_lc_rs::ML_DSA_65;
    for (name, expected) in [("sigver_35", true), ("sigver_40", false)] {
        let test = &data[name];
        let pk = bytes(test, "pk");
        let mut message = bytes(test, "message");
        let mut signature = bytes(test, "signature");
        assert_eq!((pk.len(), signature.len()), (1952, 3309));
        assert_eq!(
            verifier.verify_signature(&pk, &message, &signature).is_ok(),
            expected,
            "{name}"
        );
        if expected {
            message[0] ^= 1;
            assert!(
                verifier
                    .verify_signature(&pk, &message, &signature)
                    .is_err()
            );
            message[0] ^= 1;
            signature[0] ^= 1;
            assert!(
                verifier
                    .verify_signature(&pk, &message, &signature)
                    .is_err()
            );
        }
    }
}

#[test]
fn ml_kem_768_decapsulation_and_implicit_rejection() {
    let data = sample();
    for name in ["kem_86", "kem_87"] {
        let test = &data[name];
        let dk = DecapsulationKey::new(&ML_KEM_768, &bytes(test, "dk")).unwrap();
        let c = bytes(test, "c");
        let k = bytes(test, "k");
        assert_eq!((c.len(), k.len()), (1088, 32));
        // Even the modified, correctly sized ciphertext must return its exact
        // published rejection secret. A length error is a distinct outcome.
        for _ in 0..2 {
            let secret = dk.decapsulate(Ciphertext::from(c.as_slice())).unwrap();
            assert_eq!(secret.as_ref(), k, "{name}");
        }
        assert!(dk.decapsulate(Ciphertext::from(&c[..1087])).is_err());
    }
}

#[test]
fn ml_kem_768_rejects_malformed_keys_before_secret_release() {
    let data = sample();
    // Validation may run at import or on first use.
    let bad_dk = &data["kem_126"];
    let ek = EncapsulationKey::new(&ML_KEM_768, &bytes(bad_dk, "ek")).unwrap();
    let (c, _) = ek.encapsulate().unwrap();
    if let Ok(dk) = DecapsulationKey::new(&ML_KEM_768, &bytes(bad_dk, "dk")) {
        assert!(dk.decapsulate(c).is_err());
    }
    if let Ok(ek) = EncapsulationKey::new(&ML_KEM_768, &bytes(&data["kem_136"], "ek")) {
        assert!(ek.encapsulate().is_err());
    }
}
