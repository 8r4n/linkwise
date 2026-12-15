# Experimental native chat with ML-DSA station identities

**Lab use only.** This is one implementation of the [post-quantum chat
plan](post-quantum-chat-plan.md). The only pairing tested here is
Linkwise with Linkwise. The profile combines P-256 with ML-KEM-768.
It retains a classical component. No product certification, module
validation for this build or production approval follows from a passing
provider check. Use disposable keys and the virtual transports below.

## Exercise two clients

Build the optional feature with the checked-in lockfile. Follow the
[terminal bench](../../tools/test-pq-chat.md) for prerequisites, tests
and offline fixture generation. The [modem bench](../../tools/test-pq-bw.md)
runs the same strict profile over three virtual bandwidths.

~~~sh
cargo build --locked --manifest-path rust/Cargo.toml \
  --features experimental-pq-chat --bin linkwise --bin linkwise-modemd
python3 -B tools/test-pq-chat.py --cli rust/target/debug/linkwise --live-revocation
~~~

For an existing isolated virtual bench, first [enroll the station](pq-enrollment.md)
and retain `LINKWISE_PQ_STATE` in the launcher. The client syntax remains
`linkwise chat --pki AA1AA.json --encrypt AA1AA COMMAND_PORT DATA_PORT`.
Replace the port names with the two loopback ports. Use a separate modem
and profile for each terminal. The default is 500 Hz. On this build only,
`--bandwidth 2300` or `--bandwidth 2750` before the callsign selects a
matching wide virtual host. A mismatched connection notice fails.

### Profile selection and provisioning

Version 1 keeps its existing meanings. The earlier `pqc-chat` feature
with `p256_mlkem768` still selects its own OpenSSL path with classical
credentials. A strict station requires all of the following.

* The build includes `experimental-pq-chat`. The JSON profile has
  `version` 2, `chat_key_exchange` set to `p256_mlkem768_mldsa65` and
  `allow_chat_encryption` true. Every peer requires encryption. The
  profile enforces this choice in either role even without `--encrypt`.
* Provision the whole profile independently. The sole self-signed
  ML-DSA-65 root signs certificates and CRLs. Use one current, numbered
  ML-DSA-65 CRL, one directly issued signing certificate per station and
  a distinct, matching local PKCS#8 signing key. Each leaf has only
  digitalSignature usage, no explicit extended key usage and one exact
  DNS SAN of the form `aa1aa.radio.linkwise.invalid`. Use dedicated
  bench keys. Configure `signing.sha256` and every `signing_sha256` with
  the full SHA-256 of DER certificates. Each `peer_authorities` entry
  pins the root's DER SubjectPublicKeyInfo by SHA-256. The trust boundary
  includes the profile, paths, key files, clock and host.
* The [generator](../../tools/test-pq-chat.py) demonstrates the full
  schema. Its test CA and private keys share one temporary directory.
  Do not distribute that directory. For the bench only, the test runner
  simulates approval of the manifest. Real approval requires independently
  authenticated public fingerprints. See [installation, backup and
  recovery](pq-enrollment.md) for trust assumptions and remaining risks.

A strict call has no cleartext phase or in-call upgrade. In-band
enrollment, QR offers, mail, dedicated file credentials and VarAC are
excluded. Other applications retain their own protection policies.
Disabling the feature makes the strict profile unusable. Preserve the
profile, pending drafts and original proof files when stopping a test.
Do not substitute an older policy or automatically resubmit a message.

## Session and record format

1. Each endpoint checks both pinned identities, issuer, validity, key
   possession and current revocation. The credentials use [RFC 9881](https://www.rfc-editor.org/rfc/rfc9881.html).
   The TLS layer exchanges the prevalidated public keys using [RFC
   7250](https://www.rfc-editor.org/rfc/rfc7250.html). Each peer must
   prove possession through ML-DSA-65 CertificateVerify. This saves
   sending issuer signatures over the link. No TLS certificate or
   protected text compression is used.
2. The only allowed handshake is full mutual TLS 1.3 with
   [SecP256r1MLKEM768](https://www.rfc-editor.org/rfc/rfc10024.html),
   TLS_AES_256_GCM_SHA384 and ALPN `linkwise-chat/3`. The trial uses
   signature scheme 0x0905 from the [ML-DSA TLS draft](https://datatracker.ietf.org/doc/draft-ietf-tls-mldsa/06/).
   It disables tickets, resumption and early application data. On the
   half-duplex transport, the caller holds the compatibility change
   cipher spec until the server finishes its flight. The responder
   waits for the caller binding before returning its own.
3. The exact suite prefix is the byte literal
   `linkwise-chat/3\0TLS13-P256MLKEM768-AES256GCM-SHA384-MLDSA65\0`.
   Each `\0` denotes one zero byte. Append the caller then responder,
   each encoded as a one-byte name length, callsign and 32-byte leaf
   fingerprint. Use this context with labels
   `EXPORTER-Linkwise-chat-caller` and `EXPORTER-Linkwise-chat-responder`.
   Each verifies the opposite role's 32-byte exporter in TLS. The
   application session ID is the SHA-256 digest of a separate 32-byte
   exporter labeled `EXPORTER-Linkwise-chat-v3-session-id`.
4. Frame each binary modem record with its ASCII decimal byte length
   and one space. Its body starts with `\0LW3` followed by 1–2,304
   opaque TLS bytes. Cap incoming handshake bytes at 32 KiB per side.
   Verification expires after 120 seconds without progress or 30 minutes
   overall. Partial input belongs only to the current call. Inside TLS,
   use the same decimal framing with at most 4,382 body bytes. Reject
   oversized lengths before allocating. The client queues one signed
   record at a time and retains at most 256 outstanding message hashes
   plus the last confirmed prefix.
5. All following integers are unsigned and big-endian. A statement
   contains ASCII M or R, an eight-byte message sequence, an eight-byte
   cumulative acknowledgment, a 32-byte commitment and the text. M
   starts at sequence one and carries 1–1,024 UTF-8 bytes subject to the
   terminal text rules. R has sequence zero, no text and a positive
   acknowledgment. A zero acknowledgment always uses 32 zero bytes.
   Append one 3,309-byte ML-DSA-65 signature.
6. Sign `LINKWISE-PKI\0` followed by four fields, each prefixed with
   its eight-byte length. The fields are the domain, sender, recipient
   and payload. Domains are `linkwise/chat/message/3` and
   `linkwise/chat/receipt/3`. Concatenate the suite prefix, session ID,
   sender role byte (one for caller, zero for responder), sender and
   recipient leaf fingerprints and unsigned statement to form the
   payload. Independent reconstruction is exercised in the Python bench.
7. Starting from 32 zero bytes per direction, hash
   `linkwise/chat/accepted/3\0`, the previous digest and the complete
   signed M body together with SHA-256. A receipt commits to the prefix
   through the named message. Only the UI advances delivery after
   inserting the verified line. Replies repeat the current cumulative
   value. A standalone receipt must advance it. Receipts produce no
   receipt of their own. On failure the client drops the channel.
   Bytes already handed to the modem cannot be recalled.

The client rechecks revocation before publishing received statements,
before releasing a queued fragment and on the active-call timer. A
replacement list must have a valid signature and issuer and cannot
decrease the CRL number or change the contents at the same number.
The station also enforces its enrolled generation and persists each
authenticated CRL advance separately from the credentials. It rejects
older profiles or lists across restarts with intact local state.

## What an exported proof establishes

Use `/proof PATH` for the peer's last message or `/receipt-proof PATH`
for its last acknowledgment. A reply can carry both. An exported receipt
can therefore include peer text. Treat both files as sensitive plaintext.
Export creates a new file without overwriting an existing one.
Use `linkwise pki verify-chat RECIPIENT.json PROOF` on the recipient's
trusted host. The version 3 JSON envelope contains sender, recipient,
sender role and standard Base64 session ID and signed record. Verification
reconstructs the authenticated context using the currently pinned leaves.

A successful result verifies a signature over that statement. Checking
the acknowledged contents independently also requires the original
ordered signed messages from the opposite direction. A modem buffer
update only reports transport progress. An application receipt says
nothing about human attention. A detached proof cannot attest a TLS
negotiation or prove historical trust after rotation. No raw exporter
value or private key belongs in a proof. See [pinned public archives](pq-proof-history.md)
for detached verification after rotation. Historical trust, independent
review and release qualification remain tracked in [#140](https://github.com/8r4n/linkwise/issues/140)
and [#141](https://github.com/8r4n/linkwise/issues/141).
