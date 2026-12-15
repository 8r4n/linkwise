# Public test vectors for experimental native chat

15 December 2026 UTC · [#136](https://github.com/8r4n/linkwise/issues/136) ·
[#138](https://github.com/8r4n/linkwise/issues/138) ·
[#141](https://github.com/8r4n/linkwise/issues/141)

## Evidence

The Xavier ran Linux 5.10.216-tegra on AArch64 with Python 3.8.10,
Rust 1.100.1, aws-lc-rs 1.19.0,
aws-lc-fips-sys 0.14.4, rustls-webpki 0.103.17 and a separate
OpenSSL 3.5.10 executable. All inputs were public NIST test cases.
No station files, modem or radio participated.

Two reconstructions of the [38,635-byte fixture](../rust/src/pki/chat_tls/strict/acvp.json)
agreed byte for byte, one from fresh upstream downloads and one from
a local mirror. Appending a space to one mirrored input caused digest
verification to fail before parsing. A separate altered fixture also
failed the OpenSSL helper's integrity check. The fixture SHA-256 with LF line
endings was `142de76226407a723852671b923ed6d7ac63068d059f2761da103d2f8a136319`.

At 04:38 UTC all four Rust tests passed with the locked experimental
build, covering 31 published cases. All 25 seeds reproduced the
expected public and private key digests. The strict station path
loaded the generated PKCS#8 keys, signed and verified a local message,
and rejected trailing key data. Both NIST signature decisions and both
KEM secrets matched. Neither malformed KEM key yielded a shared secret.

OpenSSL derived all 25 expected public keys, accepted the valid
signature, rejected the invalid one and reproduced both decapsulation
outputs. The negative signature check requires an actual verification
failure. Running the same helper with the host OpenSSL 1.1.1f
failed on the first seed import, as expected.

The lockfile and static AWS-LC library matched the
[earlier bench hashes](2026-12-15-experimental-chat.md). The helper
ran against a dynamically linked OpenSSL fixture on this host.

| Measured file | SHA-256 |
| --- | --- |
| aws-lc-rs rlib | `0bfe6c6bac847f3813795cb5057e5e396c2746823af6b8cee2829d21b5196f63` |
| aws-lc-fips-sys rlib | `99895c36cbfb2c02ba421ddc8f9440357d2eca9e796456a30bb5ef58f84b6813` |
| openssl | `de549676692349bd3fd319eaae4654494523c2c540a45d5b07ed6247781cd08c` |
| libcrypto.so.3 | `2623a91f923b8fb032717ec3660efd026a7db7645bd6a6a96b5f2b2e5c2d0e47` |
| libssl.so.3 | `b3ad028a8207030c727c21e158de5e5207b21223534e5c48ee086cf4a4aaaff8` |

## Sources and scope

NIST publishes these examples in its [ACVP-Server repository](https://github.com/usnistgov/ACVP-Server/tree/c719d09ba78c58c8a2083f0967c23fafb2e088bc/gen-val/json-files).
We selected cases on 15 December 2026, encoded fields as Base64 and
retained SHA-256 digests of each expected ML-DSA key to keep the sample
small. See the [source notice](../rust/src/pki/chat_tls/strict/acvp-NOTICE.txt).
The [reconstruction script](../tools/check-pq-vectors.py) pins seven
source files by full commit and SHA-256. The positive signature is
from an [earlier NIST revision](https://github.com/usnistgov/ACVP-Server/tree/112690e8484dba7077709a05b1f3af58ddefdd5d/gen-val/json-files/ML-DSA-sigVer-FIPS204)
because the other revision has only a negative case for the supported
pure external interface with empty context.

| NIST input | Group | Case IDs | Comparison |
| --- | ---: | --- | --- |
| [ML-DSA-65](https://csrc.nist.gov/pubs/fips/204/final) keyGen | 2 | 26–50 | Seed to raw public and expanded private key digests in Rust. Public key digest in OpenSSL. |
| ML-DSA-65 sigVer | 3 | 35, 40 | Accept and reject respectively in both implementations. |
| [ML-KEM-768](https://csrc.nist.gov/pubs/fips/203/final) decapsulation | 5 | 86, 87 | Exact 32-byte result for both valid and modified ciphertexts in each implementation. |
| ML-KEM-768 key checks | 9, 10 | 126, 136 | Reject a malformed private or public key at import or first use in Rust. |

For case 87 the script independently checks the rejection secret with
SHAKE256 over the last 32 private key bytes followed by the ciphertext.
The Rust tests repeat both decapsulations and separately check a short
ciphertext. Other local negatives alter the signed message, signature
and PKCS#8 suffix. OpenSSL uses fixed DER prefixes for the exact public
test formats. The script accepts no operator key input.

## Repeat the checks

Run from the checkout root. Use the documented secure-transfer build
toolchain and cached locked Cargo dependencies for offline Rust tests.
Python 3.8 or newer with its standard library and a writable temporary
directory suffice for the helper. Set `FIXTURE_OPENSSL` to the path of
a trusted OpenSSL 3.5 executable with ML-DSA and ML-KEM enabled. The
negative check expects the OpenSSL 3.5 command line diagnostic in
English. Each command runs offline.

```sh
cargo test --locked --offline --manifest-path rust/Cargo.toml \
  --features experimental-pq-chat --bin linkwise acvp
python3 tools/check-pq-vectors.py --openssl "$FIXTURE_OPENSSL"
```

Expect four Rust tests and a PASS line reporting 25 public keys,
two signature decisions and two KEM outputs. The experimental feature
is required. Check the count since a filter matching zero Rust tests can
exit successfully. A missing input, failed cryptographic comparison or
unexpected digest stops the corresponding check with a nonzero status.

To audit provenance, choose one of these commands. Only `--download`
needs network access to raw.githubusercontent.com. For `--mirror`, put
the seven source files under `MIRROR/COMMIT/gen-val/json-files/` using
the full revisions and relative paths in `PINS`. Either command should
print PASS and the fixture digest. Append `--emit` to either command
to send reconstructed JSON to stdout for separate comparison. That
mode skips comparison against the checked-in fixture.

```sh
python3 tools/check-pq-vectors.py --download
python3 tools/check-pq-vectors.py --mirror "$MIRROR"
```

## Limits and outstanding review

All test seeds, keys and shared secrets are publicly known. Keep them
out of operational profiles. These samples cover selected primitive
operations, plus the Linkwise strict key reader and signing dispatch.
The independent OpenSSL checks do not run a second chat client.
Randomized signing and encapsulation have no deterministic output
comparison here. Module qualification, independent protocol review
and platform coverage remain open in [#135](https://github.com/8r4n/linkwise/issues/135)
and [#141](https://github.com/8r4n/linkwise/issues/141). No ACVP,
CMVP or application certification follows from the results.
