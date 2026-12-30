# Offline bench for experimental Linkwise chat

Run `tools/test-pq-chat.py` from a source checkout on a trusted POSIX host.
It creates disposable station identities and runs the Linkwise command-line
client in two real pseudo-terminals. The local host simulator relays the DATA
stream between them and supplies modem status over temporary IPv4 loopback
ports. It never starts a modem, opens an audio device or contacts a station.

## Requirements and usage

Use Python 3.8 or newer with the standard library and assertions enabled,
a current system clock and a writable private temporary area. The OpenSSL
command must support ML-DSA-65, seed-only PKCS#8 output and certificate
revocation list generation. The date tests also need `openssl x509` with
`-not_before` and `-not_after`. The [OpenSSL ML-DSA
documentation](https://docs.openssl.org/3.5/man7/EVP_PKEY-ML-DSA/) describes
the key formats. The generator was tested with OpenSSL 3.5.10. It uses the
default provider with an empty OpenSSL configuration for its subprocesses.
Pass `--openssl /path/to/openssl` to select a separate test binary.

Build with Rust 1.88 or newer and the native AWS-LC build dependencies in
the [secure transfer guide](../rust/docs/secure-transfer.md). The optional
feature below includes `secure-transfer`. The OpenSSL command runs separately
to issue test credentials and independently verify signatures.

~~~sh
cargo build --locked --manifest-path rust/Cargo.toml \
    --bin linkwise --features experimental-pq-chat
python3 -B tools/test-pq-chat.py --cli rust/target/debug/linkwise
~~~

Use `--plain-only` with `--cli` to exercise default chat between two
fresh clients with no profile and no encryption. This mode requires
neither OpenSSL nor a trust directory. The full run starts with the
same control before provisioning.

Use `--pki-only` with `--cli` to skip the terminal tests. Add
`--live-revocation` to a full run to establish another encrypted session
and atomically replace only the responder’s CRL. The caller must then be
rejected and the session closed at the next refresh, about 30 seconds later.

Add `--live-expiry` to exercise a short-lived station certificate. The two
live tests can run together in a full terminal run.

~~~sh
python3 -B tools/test-pq-chat.py --cli rust/target/debug/linkwise \
  --openssl /path/to/openssl --live-expiry --live-revocation
~~~

The expiry trial uses separate, temporary enrollment records and a new
leaf with a 20-second lifetime. Both clients must finish enrollment and
mutual verification before it expires. The next 30-second credential
refresh must close the session. Both terminals must return to idle and
at least one must report `CertExpired`. The test starts a fresh `pki check`
for each unchanged profile and requires the same error. Expect a PASS
line for live expiry. A host too slow to establish the call within the
validity window fails the trial. Do not change the system clock.

A successful run prints a series of `PASS` lines and exits with status zero. A tool error,
assertion failure or timeout exits nonzero. Both modes use a temporary
directory and remove it on normal exit or a handled error.

During a CLI run the bench sets `LINKWISE_PQ_STATE` to a private temporary
directory. It trusts the test manifests it creates solely to exercise
the enrollment mechanism. It cannot test a real operator's approval
channel. [The recovery guide](../docs/architecture/pq-enrollment.md)
explains how to supply an independent digest.

## What the bench checks

* OpenSSL generates an ML-DSA-65 self-signed root, two directly issued
  signing leaves, a numbered CRL and version 2 station profiles. It checks
  both chains, station names and revocation status. The profiles pin the CA
  public key and both leaf certificates by SHA-256.
* The CLI accepts both profiles and rejects altered policy settings, key,
  identity and pin mismatches, trailing DER bytes, duplicate PKCS#8
  keys, a classical station key signed by the
  ML-DSA CA, key reuse across stations or roles, email-only extended key
  usage and a damaged root signature. A missing, duplicated, expired,
  future-dated or damaged CRL must fail. Revocation must block both local
  and peer use of the affected credential.
* Both the full run and `--pki-only` test two reissued station certificates,
  one expired and one valid only in the future. Each retains the original
  station key, name and issuer. The local and peer profiles carry the new
  certificate hash. An OpenSSL fixture check ignores time only to confirm
  the chain, hostname and revocation status. Linkwise must reject the
  candidate in both roles with the specific certificate date error.
  The active profile check separately rejects changed enrollment pins.
  Both original profiles must still pass.
* An unenrolled, damaged, nonprivate or linked state file fails closed.
  The bench checks mismatched approval digests, skipped generations,
  same-key reissue, retired keys, planned renewal, key loss and a separately provisioned
  replacement issuer. Restoring an older CRL after revocation fails in
  a fresh process. An explicitly pinned public archive verifies a message
  and receipt after key rotation without conferring current trust.
* Both call directions complete verification without passing `--encrypt`.
  Each side sends one message. The bench checks fresh session identifiers,
  the receipt carried in the reply, a separate `/ack`, and clean exit with
  restored terminal settings. It checks the DATA record tags, fragment
  length bounds and absence of both literal test strings. Reported byte
  counts include the handshake and all DATA framing.
* `/proof` and `/receipt-proof` produce files for `pki verify-chat`.
  Python reconstructs the signed bytes and receipt commitments. OpenSSL
  checks each ML-DSA signature independently. Altering the role, recipient,
  session, payload or signature must fail verification. The bench pads a
  valid proof with JSON whitespace to test acceptance at 8,192 bytes and
  rejection at 8,193 bytes. It also checks that revoking the sender makes
  a previously verified message fail verification.
* In a separate call the simulator delivers the first TLS fragment of a
  signed message and disconnects before delivering the second and final
  fragment. The receiver must discard the partial record and refuse proof
  export. The sender must report unconfirmed delivery. The same processes
  reconnect and the bench verifies a fresh message as sequence 1, checking
  that the interrupted text never appears at the receiver.
* Incompatible enrollment, file credentials and VarAC options must fail
  before the client attaches to a host.
* The clients must disconnect if the caller's handshake is replaced by
  unsigned text or if the two clients trust different CAs for the same calls.
  In the unsigned case the responder tries to send a line before verification.
  Its draft must remain visible after rejection and the responder must have
  sent zero DATA bytes.

These tests cover the experimental native profile only. They do not measure
waveform reliability, RF performance, human reading of a message, formal
cryptographic assurance or compliance with a certification program.

## Retain disposable profiles for a separate offline test

This mode only requires Python and OpenSSL. Choose a new directory outside
the checkout. The example keeps it until the shell exits.

~~~sh
scratch=$(mktemp -d) || exit 1
trap 'rm -rf -- "$scratch"' EXIT
python3 -B tools/test-pq-chat.py --generate-only "$scratch/bench"
ls "$scratch/bench/AA1AA.json" "$scratch/bench/BB2BB.json"
~~~

Generation alone never enrolls a profile. Before using either profile
with the experimental CLI follow the enrollment guide above. The
directory has mode 0700. It contains unencrypted test keys for both
stations **and the CA**, the issuance database, public certificates and a
CRL. The certificates last two days and the CRL lasts one day. Generate
fresh credentials for a later run. Never deploy, publish or commit this
directory. Remove it after testing, including any partial output after an
interruption. Deleting files does not guarantee secure erasure.
