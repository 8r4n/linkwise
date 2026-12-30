# First-time encryption setup for Linkwise chat

**Design tracked in [#171](https://github.com/8r4n/linkwise/issues/171).**
For the implemented command, see [guided setup](../install/encrypted-chat.md#guided-setup)
and [the implementation record](../../lab-notes/2026-12-15-pki-setup.md).
The local demo directly pins ephemeral public keys in memory. Issuance and
approval are tested separately with the offline issuer.
The 0.1.1 preview includes the provider and leaves encryption off. It
does not have a setup command. For that version, follow the
[current instructions](../install/encrypted-chat.md) with credentials
supplied by a provisioning authority.

The goal is for a new operator to try encrypted chat locally, create a
station identity and return later to finish enrollment without editing
JSON. A returning operator should be able to inspect an existing setup
without changing it. Keep this first release experimental and limited
to native Linkwise chat on isolated virtual links.

## What the operator would see

The proposed entry point is `linkwise pki setup`. Run it as the ordinary
station user. Show the installed capabilities, whether a pending request
or existing profile was found and what, if anything, will be written.
Offer the following choices. A station with a pending request should see
**Resume** first.

| Choice | What happens | Where the user stops |
| --- | --- | --- |
| Try a local demo | Run two disposable clients, exchange sample text and verify receipts in both directions. | Show the verified peers and remove the temporary material. |
| Create a station request | Confirm the local callsign and private directories. Generate one signing key and a public certificate signing request (CSR). | Show the CSR path, its fingerprint and instructions for the issuer. |
| Resume | Reuse the original key. Accept the issuer’s public files and show the proposed roster and manifest. | Wait for independent approval before enrollment. |
| Use existing credentials | Inspect a user-selected local profile and the selected trust store. | Report current enrollment, request approval for a confirmed first installation or explain the required recovery. |

A user without an issuer can complete the demo. A station request remains
**waiting for issuer** until the issuer has verified the operator and
returned the public material. The demo uses an isolated test issuer,
simulated approval and temporary stores. It must never provision the
user’s station or contact a configured modem. Keep the demo identities
out of the station import path.

After approval, report **enrolled** and **profile check passed**
separately. Neither proves a connection. Give a copyable, session-scoped
command for each shell using the selected profile, private trust directory,
local call and explicit virtual modem ports. Do not start a call.
The following shell example shows the existing command with placeholders.

~~~sh
LINKWISE_PQ_STATE="$state" linkwise chat --pki "$profile" --encrypt "$local_call" "$command_port" "$data_port"
~~~

The generated example must supply the operator’s actual values and quote
paths safely. For PowerShell scope the setting to the launched process or
restore the previous value on exit. Both operators must see the expected
verified peer and encrypted session before exchanging a test line. Use
`/ack` to confirm application acceptance. A receipt cannot prove a person
read the message.

## Delivery sequence

### 1. Define the interface and read-only inspection · [#172](https://github.com/8r4n/linkwise/issues/172)

Route the new command through [the CLI](../../rust/src/main.rs) and keep
the existing PKI commands available. Specify explicit actions for scripts,
stable exit codes and machine-readable states for pending, ready,
already enrolled, unavailable provider, cancellation and recovery. With
closed input, never hang or consent by default. Make help, inspection
and capability checks safe on a fresh account.

Reuse the candidate and manifest functions in
[the trust module](../../rust/src/pki/trust.rs). Compare against existing
state without creating directories, advancing counters or interpreting a
missing record as proof of a new station. Keep `pki check` out of preview.
An active check can persist an authenticated revocation list number even
when it later rejects a revoked certificate.

### 2. Create a station request and document the issuer’s work · [#173](https://github.com/8r4n/linkwise/issues/173)

First prove the pinned Rust provider can generate a fresh ML-DSA-65 key,
serialize a PKCS#8 form the existing client accepts, and sign a
[PKCS #10 request](https://www.rfc-editor.org/rfc/rfc2986.html). Verify
the request and round-trip the key and issued certificate independently
with OpenSSL 3.5, including [ML-DSA encodings](https://www.rfc-editor.org/rfc/rfc9881.html).
Resolve provider limitations before selecting a dependency. The installed
station should need neither Python nor an external OpenSSL executable.

| Party | Retains privately | Shares |
| --- | --- | --- |
| Station | Signing key, local paths and trust state | Public CSR and independently confirmed fingerprint |
| Offline issuer | CA signing key, issuance and revocation records | Root, issued station and peer certificates, numbered revocation list and authorized roster |
| Approver | Authenticated roster and current generation records | Independent approval of the exact manifest for each station |

Document an offline issuer walkthrough using the
[separated station test](../../tools/test-pq-separated.md) as a reference.
Verify proof of possession, callsign authorization and request fingerprint
before issuance. Choose certificate extensions from issuer policy.
A valid CSR alone cannot establish who controls a callsign. Never ask for
a station private key. Keep the issuer key away from both clients.

On Unix use private directories (0700) and files (0600). On Windows
enforce owner-only protected ACLs on local NTFS using the
[existing path checks](../../rust/src/pki/trust/windows.rs). Reject unsafe
parents, symlinks, reparse points and overwrites. Lock creation per
station, stage writes privately, synchronize and publish atomically.
Test failures between writes. Reuse a valid pending key after a restart.
Stop on inconsistent files. Never include keys in arguments, logs, public
exports or diagnostic output. Explain before key creation that the current
PKCS#8 key is **unencrypted on disk**. Recommend encrypted offline backups
and do not promise a vault or passphrase protection.

### 3. Build the profile and confirm independent approval · [#174](https://github.com/8r4n/linkwise/issues/174)

1. Accept only bounded public inputs from the issuer. Derive file paths
   locally. Keep the credential tree separate from the station’s private
   trust directory. Never take a state path or environment setting from
   the issuer response.
2. Generate the strict version 2 profile with `p256_mlkem768_mldsa65`,
   generation 1 for new stations, one direct issuer, the local leaf,
   1–32 distinct pinned peers and a current signed, numbered certificate
   revocation list (CRL). Require encryption for every peer. Apply the
   existing 64 KiB profile and 1 MiB per PEM limits. Check the key pair,
   callsigns, issuer, certificate validity, pins and revocation status.
3. Display the exact public `pq-manifest` and explain which peers will be
   trusted. The authority must independently verify it against its current
   public records and authenticate the complete SHA-256 digest, including
   the manifest’s final newline in the hashed bytes. Never treat a digest
   bundled with an import or calculated locally as approval.
4. Revalidate the material against that digest at commit using the
   existing `pq-enroll` path. Run `pki check` afterward. On an uncertain
   write or failed check, inspect the saved state before retrying. A
   second successful run must leave keys and generation unchanged.
   A conflicting profile requires an explicit recovery decision.

Keep [the existing enrollment policy](pq-enrollment.md). No change to
Chat v3, VarAC, mail, QSL or file transfer. Version 1 and in-call offers
cannot bootstrap strict trust. Installation generates no identities.
Setup never changes a shell startup file, service, modem or radio.
Ordinary chat stays unencrypted by default. A strict profile always
requires encryption, and the strict launcher must still reject weaker
sessions, including when the provider is missing.

### 4. Verify recovery and installed builds · [#175](https://github.com/8r4n/linkwise/issues/175)

| Test | Required evidence |
| --- | --- |
| Clean account and repeat run | No files from inspection, one private key per station, public-only export, successful resume and no replacement on repeat. |
| Cancellation and failures | No secret output or partial activation on interruption, contention, failed sync, unsafe permissions, malformed CSR or unexpected input. |
| Trust failures | Refuse swapped approvals, substituted inputs, wrong state, stale CRLs, revoked peers, wrong callsigns and downgrade attempts. |
| Recovery | Preserve [proof archives](pq-proof-history.md). Revoke lost keys, rotate by exactly one generation with fresh approval, reject retired keys and test issuer compromise. |
| Lost state | Stop and verify a current authenticated backup against independent records. If unverifiable, require fresh trust and all-new keys on a clean host. Never recommend deleting state. |
| Two clients | Verify both call directions, peer identity, encrypted text, signed receipts, distinct sessions, live revocation and restart. Confirm ordinary defaults outside the strict launcher. |

Extend [package smoke tests](../../tools/smoke-test-package.py), separated
Unix terminals and [Windows consoles](../../tools/test-pq-windows.md).
Exercise all eight installed combinations of Ubuntu, Fedora, macOS and
Windows on x64 and ARM64 as a regular user. Include the provider-disabled
build and the existing virtual 500, 2300 and 2750 Hz regression checks.
Record build identifiers and sanitized results in the lab notes. Never
copy test keys or message contents into release evidence.

### 5. Publish the operator workflow · [#176](https://github.com/8r4n/linkwise/issues/176)

Draft help and examples with each change. Update `linkwise(1)`,
`linkwise-pki(1)`, `linkwise-chat(1)`, the four platform guides, the
encrypted chat quick start, the issuer procedure, website, printable
manual and operator reference with sources. Track translated editions
in [#168](https://github.com/8r4n/linkwise/issues/168). Mark the first
supporting version and retain the earlier instructions for older clients.

Extend [manual checks](../../tools/test_manuals.py). Execute the published
shell examples on their matching installers, render each man page and
verify public links. Have two first-time users follow the guide through
the issuer handoff, encrypted exchange and recovery without editing JSON,
sharing a private key or disabling a guard.

**Completion** requires the installed test matrix, the operator walkthrough
and matching published documentation. This plan grants no production or
RF approval. Independent review remains with
[#136](https://github.com/8r4n/linkwise/issues/136) and
[#141](https://github.com/8r4n/linkwise/issues/141). See the
[baseline lab record](../../lab-notes/2026-12-15-chat-setup-plan.md) for
what has actually run.
