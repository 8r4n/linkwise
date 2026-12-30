//! One generated ML-DSA-65 key, no station files or network.
//! See ../2026-12-15-post-quantum.md for prerequisites, commands and limits.
use aws_lc_rs::{
    encoding::AsDer,
    signature::{KeyPair, ML_DSA_65, ML_DSA_65_SIGNING, PqdsaKeyPair, UnparsedPublicKey},
};
use base64::{Engine, engine::general_purpose::STANDARD};

fn main() {
    const MSG: &[u8] = b"Linkwise synthetic ML-DSA-65 fixture v1";
    aws_lc_rs::try_fips_mode().expect("FIPS mode unavailable");
    let algorithm = &ML_DSA_65_SIGNING;
    let pair = PqdsaKeyPair::generate(algorithm).expect("generate");
    let mut sig = vec![0u8; algorithm.signature_len()];
    let signed = pair.sign(MSG, &mut sig).expect("sign");
    assert_eq!(signed, sig.len());
    assert_eq!(signed, 3309);
    let encoded = STANDARD.encode(&sig);
    assert_eq!(encoded.len(), 4412);
    let raw: &[u8] = pair.public_key().as_ref();
    assert_eq!(raw.len(), 1952);
    let spki = pair.public_key().as_der().expect("public key DER");
    let der: &[u8] = spki.as_ref();
    let verify = UnparsedPublicKey::new(&ML_DSA_65, der);
    verify.verify(MSG, &sig).expect("verify");
    let mut changed = MSG.to_vec();
    changed[0] ^= 1;
    assert!(verify.verify(&changed, &sig).is_err());
    sig[0] ^= 1;
    assert!(verify.verify(MSG, &sig).is_err());
    println!(
        "AWS-LC {} / ML-DSA-65 / payload {} bytes",
        aws_lc_rs::awslc_version(),
        MSG.len()
    );
    println!(
        "Public key {} raw, {} DER. Signature {} raw, {} Base64.",
        raw.len(),
        der.len(),
        signed,
        encoded.len()
    );
    println!("PASS sign, verify, reject modified payload and reject modified signature");
}
