# Post-quantum protection for native Linkwise chat

[Experimental implementation and timed trials](../../lab-notes/2026-12-15-experimental-chat.md)

15 December 2026 · Implementation plan · [Track the release decision in #136](https://github.com/8r4n/linkwise/issues/136)

**First decision.** Can two stations authenticate each other with
post-quantum credentials over a paced 500 Hz link within an acceptable
time? Run that experiment before committing to a wire format. One
ML-DSA-65 signature already exceeds the current signed handshake record
when Base64 encoded. The [bench notes](../../lab-notes/2026-12-15-post-quantum.md)
separate measured results from a capacity estimate.

## What must be protected

The first release target is one named build and platform pair running
native Linkwise chat. Protect recorded traffic against later decryption,
and resist future impersonation and forged message or delivery evidence.
Require both confidentiality and authenticity from the first line.
An application receipt says what the peer accepted. It cannot show that
an operator read the text. A compromised endpoint can still expose the
conversation. Radio metadata and traffic timing remain observable.

| Decision | Proposed requirement | What would disqualify a build |
| --- | --- | --- |
| Key establishment | TLS 1.3 with `SecP256r1MLKEM768` using [ML-KEM-768](https://csrc.nist.gov/pubs/fips/203/final) and [RFC 10024](https://www.rfc-editor.org/rfc/rfc10024.html) | A session can succeed with classical key agreement alone. |
| Record protection | Keep `TLS_AES_256_GCM_SHA384`. Leave key derivation, nonces and record limits to the reviewed TLS library. | A peer can select a different suite or receive data before authentication. |
| Identity and proof | Require [ML-DSA-65](https://csrc.nist.gov/pubs/fips/204/final) for both peers, their trust paths, revocation data, messages and receipts. | Any required signature or trust decision can be satisfied with ECDSA alone. |
| Deployment | Match the exact product, module, build, services and environment to the named requirements. | The only evidence is an algorithm name, a runtime flag or a successful connection. |

This proposal retains P-256 **inside a hybrid exchange**. Before freezing
the profile, identify the authority and applicable policy. If it forbids
any classical component, this hybrid choice fails that requirement.
Qualify a separately specified pure ML-KEM TLS group with the same
authentication and tests, or declare that target unsupported. Never
silently substitute a different group. Record protocol conformance,
module validation and product certification as separate conclusions.

## Delivery order

| Work | Can start when | Exit evidence |
| --- | --- | --- |
| [Provider qualification #135](https://github.com/8r4n/linkwise/issues/135) | Now | Versioned provider capability and support matrix, including negative results |
| [Wire size and timing #137](https://github.com/8r4n/linkwise/issues/137) | Now, with short-lived test credentials | Measured decision on framing, memory and deadlines |
| [Identity and enrollment #138](https://github.com/8r4n/linkwise/issues/138) | Now, in isolation | Independently provisioned trust stores, rotation and revocation fixtures |
| [Strict session #139](https://github.com/8r4n/linkwise/issues/139) | After the first three technical decisions | Two authenticated clients with downgrade refusal in both roles |
| [Signed messages and proofs #140](https://github.com/8r4n/linkwise/issues/140) | Design alongside framing, integrate after the strict session | Independently verified text, receipts and exported proofs |
| [Release qualification #141](https://github.com/8r4n/linkwise/issues/141) | Design CI now, sign off on the installed candidate last | Review findings resolved and a supported configuration published |
| [Wider product audit #142](https://github.com/8r4n/linkwise/issues/142) | In parallel | Separate results or explicit exclusions for every other path |

### 1. Establish an implementation that can be qualified

Start with the locked Rust dependencies on the Xavier. Use rustls
with AWS-LC as the first candidate. Exercise the existing OpenSSL path
as an independent control where available. Test the actual signing,
certificate validation and TLS APIs together. A working ML-DSA primitive
does not establish that a provider can load the keys or negotiate
mutual TLS using them. Test both roles for every advertised pairing.

Use [RFC 9881](https://www.rfc-editor.org/rfc/rfc9881.html) for ML-DSA
certificates and certificate revocation lists (CRLs). On the review
date, [ML-DSA for TLS](https://datatracker.ietf.org/doc/draft-ietf-tls-mldsa/)
revision 06 was in the RFC Editor queue on stream hold. Record the exact
revision and identifier used by each trial. Recheck status, deviations
and interoperability before declaring conformance. Keep trial-only
implementations out of production profiles.

Produce an inventory of the TLS library, provider, validated module,
certificate parser, key store, entropy source and actual operations.
Review security advisories. Require positive and negative test vectors
for key generation, encapsulation, decapsulation and signatures. Include
malformed keys and invalid ciphertext with the KEM's specified implicit
rejection behavior. Keep cryptographic primitives in the supported library.

### 2. Resolve the BW500 cost before writing a new protocol

Measure one unmodified control call, one hybrid call with ECDSA identities
and one candidate with post-quantum identities. Use the same modem profile,
messages and impairment traces. Use genuine test chains and signatures
for the candidate. Measure the first contact, a repeat contact after
provisioning, a maximum line, a signed reply, an explicit receipt and
an interrupted send. Separate waveform seconds from elapsed time.

- Compare binary TLS fragments with the current Base64 JSON envelope.
  Keep the modem byte-transparent. Test whether starting with mutual
  TLS can eliminate the three existing pre-TLS signed records while
  preserving station identity, freshness, role and version binding.
- Measure a minimal valid chain with locally provisioned issuers.
  Where supported, evaluate [TLS certificate compression](https://www.rfc-editor.org/rfc/rfc8879.html)
  separately. Enforce compressed and expanded size limits. Do not
  presume that a cached key proves freshness or revocation status.
- Keep protected text compression off. Never share a compression context
  between secrets and peer-controlled input. Evaluate plain chat codecs
  separately against total framed bytes and modem bursts. See the
  [initial codec comparison](../../lab-notes/evidence/2026-12-15-compression/README.md).
  [TLS guidance](https://www.rfc-editor.org/rfc/rfc9325.html#section-3.3)
  explains why higher-layer compression needs separate review.
- Define limits for each record, fragment count, total reassembly,
  pending writes and elapsed time. Enforce limits before allocating.
  Discard partial state on disconnect. Test every byte split, coalesced
  records, invalid order, duplicates, stale calls and truncation.

**Proposed go/no-go test.** Keep the current 120-second inactivity limit
and 30-minute overall verification cap for the first experiment. Start
with one fully paced clean run per direction. Stop and revisit the
design if either times out. Before release, require ten consecutive
paced clean calls per direction and supported configuration with no
incorrect delivery, silent fallback or deadline failure. Predefine the
loss, delay, burst interruption and recovery cases and their completion
targets before testing. Publish all failures. A timeout must remain
bounded and safe even on a link that cannot sustain the target.
Changing a limit requires a separate resource and usability decision.

### 3. Migrate identity without weakening existing trust

Introduce an explicit algorithm and key role in the profile. Keep
mail credentials separate. Validate key possession, algorithm parameters,
exact station names, purpose, pins, validity, chain signatures and
current CRLs. Refresh revocation during long calls. Reject unknown or
stale revocation state. Recheck trust before releasing any queued data.

Provision a new trust anchor through an independently authenticated
channel. An old ECDSA signature alone cannot authorize its replacement.
Use a bounded offline enrollment bundle and compare its fingerprint
independently. A QR code can identify the bundle. Require verification
before importing it. Persist trust and version state atomically.
Test interrupted installation, renewal, revocation, wrong station,
lost key, compromised issuer, backup restoration and rollback to old
trust data. Retain the evidence needed to identify historical signatures
without granting them authority over new sessions.

### 4. Make the strict profile enforceable at both ends

Keep `linkwise chat --pki FILE --encrypt LOCAL`. Select the new policy
inside a versioned profile. The current `p256_mlkem768` setting selects
a key exchange and cannot by itself assert post-quantum authentication.
Existing profile meanings must stay unambiguous.

A strict profile must require encrypted native chat even when the
command line omits the encryption flag. Reject in-call upgrades from
cleartext, conflicting flags, unknown policy versions, incompatible peers
and missing providers. Prevent early application data, resumption and
tickets in this first profile. Do not silently switch to another dialect.

Verify actual TLS version, group, cipher, application protocol (ALPN),
both CertificateVerify signatures and both trust paths. Bind the fresh
session, identities, roles, profile and application version to the TLS
transcript with role-specific exporters. Use the TLS library's signature
input and exporter APIs. Show the verified group and authentication
scheme only after all checks pass. Preserve drafts on failure without
sending or automatically replaying them.

### 5. Preserve verifiable message and receipt semantics

Specify canonical bytes and independent signature domains for each
record. Bind the sender, recipient, direction, session context, algorithm
and key identifiers, message number and content. Bind a cumulative
receipt to the exact accepted sequence and a commitment to its contents.
Advance delivery only after validating and inserting the line. Keep
modem progress, peer acceptance and human attention distinct.

Start with a signature per message and receipt. Measure the cost of
signed batches as a separate design if necessary. A line cannot be
reported as independently signed until its inclusion is verifiable.
Reject replay, altered payloads, swapped roles, stale confirmations and
receipt loops. Require tests for proof size limits and disconnect while
writing the final fragment.

Version the offline proof. Include the evidence and signed context
required to verify its precise claim after rotation. Keep raw exporter
values, private keys and session secrets out of exported evidence.
Identify historical ECDSA proofs, record unknown historical trust when
evidence is insufficient, and never infer delivery or a negotiated cipher
from an application flag alone.

### 6. Demonstrate release readiness and recovery

Add real-provider jobs alongside the current protected chat tests.
Run vectors, parser fuzzing, downgrade and corruption tests on every
relevant change. Exercise a missing provider, a classical-only peer,
an invalid intermediate, altered CRLs, expired credentials, an interrupted
call and recovery after restart. Inspect both terminals and the modem
DATA traces. Require zero unverified plaintext delivery, duplicate
acceptance or automatic resend. Test installed packages and both caller
roles. Keep fixtures disposable and tests off RF.

Record source revision, dependency lock, build and module hashes,
platform, configuration, fixture digests, timings, peak memory and
observed failures. Require independent protocol and implementation
review with a disposition for each finding. Test disabling the feature
without lowering a required peer policy. Preserve drafts and trust state,
and refuse the connection if the restored binary cannot enforce policy.

For any FIPS 140-3 statement, match the exact module, operating
environment, approved services and build instructions to the
[NIST validation entry and security policy](https://csrc.nist.gov/projects/cryptographic-module-validation-program/validated-modules).
If coverage is uncertain, record it as unverified and withhold that
claim. Keep the [platform matrix](https://github.com/8r4n/linkwise/issues/86)
current and repeat affected checks after changes.

## Boundary of the result

Native chat is the first target. Qualify the dedicated file service
separately, including its own credentials and handshake deadline.
Mail needs a separately interoperable signing and recipient-encryption
format that survives queuing, forwarding and key rotation. Inventory
management access, stored keys, release signing, upgrades and recovery.
Preserve the existing VarAC dialect, Winlink transport and external
peer contracts. Test each after any shared change. Publish exclusions
and keep a product-wide claim blocked while required paths remain
classical or unassessed.
