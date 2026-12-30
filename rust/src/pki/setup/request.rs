//! Generate a station key and its signed, public PKCS#10 request.
//! The offline issuer assigns extensions from the independently checked roster.
use super::*;
use aws_lc_rs::{
    encoding::AsDer,
    signature::{KeyPair, ML_DSA_65, ML_DSA_65_SIGNING, PqdsaKeyPair, UnparsedPublicKey},
};
use der::{Encode, asn1::BitString};
use rustls::pki_types::CertificateSigningRequestDer;
use x509_cert::{
    request::{CertReq, CertReqInfo},
    spki::SubjectPublicKeyInfoOwned,
};

const KEY: &str = "PRIVATE KEY";
const CSR: &str = "CERTIFICATE REQUEST";

fn pem(label: &str, der: &[u8]) -> Vec<u8> {
    // Encode directly into the result, without a second Base64 copy of the seed.
    let mut out = String::with_capacity(64 + 2 * label.len() + 65 * der.len().div_ceil(48));
    out.push_str(&format!("-----BEGIN {label}-----\n"));
    for line in der.chunks(48) {
        STANDARD.encode_string(line, &mut out);
        out.push('\n');
    }
    out.push_str(&format!("-----END {label}-----\n"));
    out.into_bytes()
}

fn load(key_pem: &[u8]) -> io::Result<PqdsaKeyPair> {
    aws_lc_rs::try_fips_mode().map_err(other)?;
    // A PEM error may include an entire malformed line from the private file.
    let key = identity::private_key(true, key_pem)
        .map_err(|_| other("invalid station PKCS#8 key file"))?;
    PqdsaKeyPair::from_pkcs8(&ML_DSA_65_SIGNING, key.secret_pkcs8_der()).map_err(other)
}

fn info(call: &str, key: &PqdsaKeyPair) -> io::Result<CertReqInfo> {
    station(call)?;
    let spki = key.public_key().as_der().map_err(other)?;
    Ok(CertReqInfo {
        version: Default::default(),
        subject: format!("CN={call}").parse().map_err(other)?,
        public_key: SubjectPublicKeyInfoOwned::from_der(spki.as_ref()).map_err(other)?,
        attributes: Default::default(),
    })
}

pub(super) fn generate(call: &str) -> io::Result<(Vec<u8>, Vec<u8>)> {
    aws_lc_rs::try_fips_mode().map_err(other)?;
    let key = PqdsaKeyPair::generate(&ML_DSA_65_SIGNING).map_err(other)?;
    let private = pem(KEY, key.to_pkcs8v1().map_err(other)?.as_ref());
    // Sign using the serialized key, so recovery and generation use the same path.
    let csr = request(call, &private)?;
    Ok((private, csr))
}

pub(super) fn request(call: &str, key_pem: &[u8]) -> io::Result<Vec<u8>> {
    let key = load(key_pem)?;
    let info = info(call, &key)?;
    let signature = StationKey::MlDsa(key).sign(&info.to_der().map_err(other)?)?;
    let csr = CertReq {
        algorithm: info.public_key.algorithm.clone(),
        info,
        signature: BitString::new(0, signature).map_err(other)?,
    };
    Ok(pem(CSR, &csr.to_der().map_err(other)?))
}

pub(super) fn resume(call: &str, key_pem: &[u8], csr_pem: &[u8]) -> io::Result<()> {
    let expected = info(call, &load(key_pem)?)?;
    let der = CertificateSigningRequestDer::from_pem_slice(csr_pem)
        .map_err(|_| other("invalid station request PEM"))?;
    let csr = CertReq::from_der(der.as_ref()).map_err(other)?;
    // This file is handed to a third party. Never endorse a request with other
    // material appended, even when a permissive PEM parser would skip it.
    if csr.info != expected
        || csr.algorithm != expected.public_key.algorithm
        || pem(CSR, &csr.to_der().map_err(other)?) != csr_pem
    {
        return Err(other(
            "certificate request does not match the station or key",
        ));
    }
    let signature = csr
        .signature
        .as_bytes()
        .ok_or_else(|| other("invalid request signature"))?;
    UnparsedPublicKey::new(&ML_DSA_65, expected.public_key.to_der().map_err(other)?)
        .verify(&expected.to_der().map_err(other)?, signature)
        .map_err(|_| other("certificate request signature verification failed"))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn interrupted_request_reuses_only_the_local_key() {
        let (key, first) = generate("AA1AA-2").unwrap();
        let recovered = request("AA1AA-2", &key).unwrap();
        for csr in [&first, &recovered] {
            resume("AA1AA-2", &key, csr).unwrap();
            assert!(resume("AA1AA", &key, csr).is_err());
        }
        let (other_key, _) = generate("AA1AA-2").unwrap();
        assert!(resume("AA1AA-2", &other_key, &first).is_err());
        assert!(request("AA1AA-2", &first).is_err());
        assert!(request("AA1AA-2", &[&key[..], &key].concat()).is_err());
        assert_eq!(
            request("AA1AA-2", b"-----BEGIN malformed private data\n")
                .unwrap_err()
                .to_string(),
            "invalid station PKCS#8 key file"
        );
        for call in ["", "AA1AA,CN=BB2BB", "AA1AA\n", "-AA1AA", "AA1AA-"] {
            assert!(request(call, &key).is_err());
        }
    }

    #[test]
    fn reject_edits_to_the_request_or_its_envelope() {
        let (key, csr) = generate("AA1AA").unwrap();
        for extra in [&csr[..], &key, b"extra data"] {
            assert!(resume("AA1AA", &key, &[&csr[..], extra].concat()).is_err());
        }
        let der = CertificateSigningRequestDer::from_pem_slice(&csr).unwrap();
        let mut parsed = CertReq::from_der(&der).unwrap();
        let mut signature = parsed.signature.as_bytes().unwrap().to_vec();
        signature[0] ^= 1;
        parsed.signature = BitString::new(0, signature).unwrap();
        assert!(resume("AA1AA", &key, &pem(CSR, &parsed.to_der().unwrap())).is_err());

        // Even a correctly signed CSR cannot declare another signature scheme.
        let mut parsed = CertReq::from_der(&der).unwrap();
        parsed.algorithm.oid = "2.16.840.1.101.3.4.3.17".parse().unwrap();
        assert!(resume("AA1AA", &key, &pem(CSR, &parsed.to_der().unwrap())).is_err());
    }
}
