use aws_lc_rs::signature::{
    KeyPair, ML_DSA_65, ML_DSA_65_SIGNING, PqdsaKeyPair, VerificationAlgorithm,
};
use flate2::{Compression, Decompress, FlushDecompress, Status, write::DeflateEncoder};
use std::io::{self, Read, Write};

fn main() {
    let mut data = vec![];
    io::stdin().take(8193).read_to_end(&mut data).unwrap();
    assert!(!data.is_empty() && data.len() <= 8192);
    if std::env::args().nth(1).as_deref() == Some("sign") {
        let pair = PqdsaKeyPair::generate(&ML_DSA_65_SIGNING).unwrap();
        let mut sig = vec![0u8; ML_DSA_65_SIGNING.signature_len()];
        let n = pair.sign(&data, &mut sig).unwrap();
        sig.truncate(n);
        assert_eq!(sig.len(), 3309);
        ML_DSA_65
            .verify_sig(pair.public_key().as_ref(), &data, &sig)
            .unwrap();
        data[0] ^= 1;
        assert!(
            ML_DSA_65
                .verify_sig(pair.public_key().as_ref(), &data, &sig)
                .is_err()
        );
        io::stdout().write_all(&sig).unwrap();
        return;
    }
    for level in [
        Compression::fast(),
        Compression::new(6),
        Compression::best(),
    ] {
        let mut enc = DeflateEncoder::new(Vec::new(), level);
        enc.write_all(&data).unwrap();
        let packed = enc.finish().unwrap();
        let mut decoder = Decompress::new(false);
        let mut out = vec![0u8; data.len() + 1];
        let result = decoder
            .decompress(&packed, &mut out, FlushDecompress::Finish)
            .unwrap();
        assert_eq!(result, Status::StreamEnd);
        assert_eq!(decoder.total_in() as usize, packed.len());
        assert_eq!(&out[..decoder.total_out() as usize], data);
        println!("{}", packed.len());
    }
}
