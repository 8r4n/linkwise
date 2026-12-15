//! Exercise v3 statements inside the local setup demo. Each identity is a
//! fresh key pin in place of a leaf certificate. No proofs leave this module.
use super::*;
use crate::pki::signed_bytes;
use aws_lc_rs::{
    digest::digest,
    encoding::AsDer,
    signature::{KeyPair, ML_DSA_65, ML_DSA_65_SIGNING, PqdsaKeyPair, UnparsedPublicKey},
};

pub(crate) struct Station {
    pub(crate) call: &'static str,
    pub(crate) key: PqdsaKeyPair,
    caller: bool,
    pin: Hash,
}

impl Station {
    pub(crate) fn new(call: &'static str, caller: bool) -> io::Result<Self> {
        let key = PqdsaKeyPair::generate(&ML_DSA_65_SIGNING)
            .map_err(|_| invalid("demo key generation failed"))?;
        let spki = key
            .public_key()
            .as_der()
            .map_err(|_| invalid("invalid demo key"))?;
        let pin = digest(&SHA256, spki.as_ref())
            .as_ref()
            .try_into()
            .expect("SHA-256 length");
        Ok(Self {
            call,
            key,
            caller,
            pin,
        })
    }

    pub(crate) fn binding(&self, peer: &Self) -> io::Result<Vec<u8>> {
        binding((self.call, self.pin), (peer.call, peer.pin))
    }

    fn signed(&self, to: &Self, session: Hash, domain: &str, body: &[u8]) -> Vec<u8> {
        let data = payload(session, self.caller, self.pin, to.pin, body);
        signed_bytes(domain, self.call, to.call, &data)
    }

    fn sign(&self, to: &Self, session: Hash, st: &Statement<'_>) -> io::Result<Vec<u8>> {
        let mut record = st.body();
        let signed = self.signed(to, session, st.domain(), &record);
        let mut signature = [0; SIGNATURE];
        if self
            .key
            .sign(&signed, &mut signature)
            .map_err(|_| invalid("demo statement signing failed"))?
            != SIGNATURE
        {
            return Err(invalid("invalid demo signature size"));
        }
        record.extend_from_slice(&signature);
        Ok(record)
    }

    fn verify<'a>(&self, from: &Self, session: Hash, raw: &'a [u8]) -> io::Result<Statement<'a>> {
        let (st, body, signature) = parse(raw)?;
        let signed = from.signed(self, session, st.domain(), body);
        UnparsedPublicKey::new(&ML_DSA_65, from.key.public_key().as_ref())
            .verify(&signed, signature)
            .map_err(|_| invalid("demo statement signature verification failed"))?;
        Ok(st)
    }
}

struct Endpoint<'a> {
    local: &'a Station,
    tls: &'a mut ChatTls,
    stream: Stream,
    receipts: Receipts,
}

impl<'a> Endpoint<'a> {
    fn new(local: &'a Station, tls: &'a mut ChatTls) -> io::Result<Self> {
        let stream = Stream::new(tls.session_id()?);
        Ok(Self {
            local,
            tls,
            stream,
            receipts: Receipts::default(),
        })
    }

    // One text and one separate receipt per endpoint.
    fn send(&mut self, to: &mut Self, text: Option<&str>) -> io::Result<()> {
        let st = Statement {
            sequence: u64::from(text.is_some()),
            through: self.stream.received(),
            commitment: self.stream.head,
            text,
        };
        let record = self.local.sign(to.local, self.stream.session, &st)?;
        self.tls.send(&codec::encode_record(&record)?)?;
        if text.is_some() {
            self.stream.sent = 1;
            self.stream.pending.push_back(commit(EMPTY, &record));
        }

        let mut decoder = codec::Decoder::default();
        let mut records = Vec::new();
        while let Some(wire) = self.tls.next()? {
            let plain = to.tls.receive(&wire)?;
            decoder.push_bounded(&plain, MAX_RECORD, |body| records.push(body.to_vec()))?;
        }
        if decoder.incomplete() || records.len() != 1 {
            return Err(invalid("incomplete demo statement"));
        }
        let received = &records[0];
        let verified = to.local.verify(self.local, to.stream.session, received)?;
        if verified.text != text {
            return Err(invalid("unexpected demo text"));
        }
        to.stream.accept(&mut to.receipts, &verified, received)
    }
}

pub(crate) fn exchange(
    caller: &Station,
    a: &mut ChatTls,
    responder: &Station,
    b: &mut ChatTls,
) -> io::Result<()> {
    let mut a = Endpoint::new(caller, a)?;
    let mut b = Endpoint::new(responder, b)?;
    a.send(&mut b, Some("Hello from the Linkwise demo."))?;
    b.send(&mut a, None)?;
    b.send(&mut a, Some("Hello from the second station."))?;
    a.send(&mut b, None)?;
    if a.receipts.confirmed != 1 || b.receipts.confirmed != 1 {
        return Err(invalid("missing verified demo receipt"));
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn demo_rejects_replayed_and_corrupted_statements() {
        let a = Station::new("AA1AA", true).unwrap();
        let b = Station::new("BB2BB", false).unwrap();
        let st = Statement {
            sequence: 1,
            through: 0,
            commitment: EMPTY,
            text: Some("Sample"),
        };
        let mut raw = a.sign(&b, [1; 32], &st).unwrap();
        assert_eq!(b.verify(&a, [1; 32], &raw).unwrap().text, st.text);
        assert!(b.verify(&a, [2; 32], &raw).is_err());
        assert!(a.verify(&b, [1; 32], &raw).is_err());
        raw[HEADER] ^= 1;
        assert!(b.verify(&a, [1; 32], &raw).is_err());
    }
}
