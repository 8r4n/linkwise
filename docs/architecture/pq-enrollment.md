# Offline enrollment and recovery for strict native chat

This is a bench procedure for [experimental chat](experimental-pq-chat.md).
It requires the feature build, a supported Unix or Windows station with a trusted launcher,
a correct clock, a local filesystem with advisory locking and durable
rename, and an offline provisioning authority. The CLI never transfers
a private key or fetches missing trust. Do not use the test CA for a real
station. Each station installs its own policy.

## Check the enrollment before installing

For new identities on builds with `pki setup`, follow
[guided setup](../install/encrypted-chat.md#guided-setup). The steps below
also work with separately provisioned profiles. Enroll a station once.

Stage a new version 2 profile and its material outside the trust directory.
Use a dedicated local signing key, one directly issuing ML-DSA-65 root,
one current numbered CRL and 1–32 distinct pinned peers. Set the positive
integer `trust_generation` to 1 initially. For existing experimental
profiles the omitted field means 1. They still require explicit enrollment.
No version 1 profile, QSL offer, in-call enrollment or unsigned contact
can create or rotate this state.

~~~sh
umask 077
export LINKWISE_PQ_STATE="$HOME/.local/state/linkwise-pq"
mkdir -p -m 700 "$LINKWISE_PQ_STATE"
linkwise pki pq-manifest AA1AA.json > AA1AA.manifest
sha256sum AA1AA.manifest   # On macOS use shasum -a 256 AA1AA.manifest
~~~

For a Windows bench, use a trusted local fixed NTFS volume and an
ordinary user account. Use a private parent under the account’s local
application data. Create a fresh directory once per station. Avoid
network drives, junctions and symlinks through the entire path. Keep
the parent hierarchy under trusted control. The client checks ownership
and requires a protected directory DACL with just one inheritable full
control entry for this user. Run in PowerShell 7.4 or later so redirection
preserves native program output bytes for the manifest digest.

~~~powershell
$env:LINKWISE_PQ_STATE = Join-Path $env:LOCALAPPDATA 'Linkwise-Bench-AA1AA'
$dir = (New-Item -ItemType Directory -Path $env:LINKWISE_PQ_STATE -ErrorAction Stop).FullName
$sid = [System.Security.Principal.WindowsIdentity]::GetCurrent().User.Value
icacls.exe $dir /setowner "*$sid"
if ($LASTEXITCODE) { throw 'Owner setup failed' }
icacls.exe $dir /inheritance:r /grant:r "*$($sid):(OI)(CI)F"
if ($LASTEXITCODE) { throw 'ACL setup failed' }
$cli = "$env:ProgramFiles\Linkwise Modem\linkwise.exe"
& $cli pki pq-manifest AA1AA.json > AA1AA.manifest
if ($LASTEXITCODE) { throw 'Manifest check failed' }
Get-FileHash -Algorithm SHA256 AA1AA.manifest
~~~

Use `& $cli` in place of `linkwise` for subsequent commands. Retain
this directory and its ACL across restarts. A local administrator or
a rollback of the entire volume is outside this protection model.

The manifest is a public commitment to a validated bundle. It includes
the fixed profile and format, generation, local station, root key and
certificate SHA-256, local and sorted peer certificate and key SHA-256 values,
and SHA-256 of the signed CRL body. File paths and secrets are excluded.
The input profile is capped at 64 KiB and each PEM file at 1 MiB.
The command verifies local key possession, every certificate and the
CRL. It does not enroll or grant trust. A retired but unexpired bundle
can still be inspected.

Obtain the expected 64 hex digits through an independently authenticated
channel. The provisioning authority must check the manifest against
its current roster, DER certificates, CRL and generation before
confirming its exact bytes including the final newline. It can use
public inputs alone. Do not send the authority the local private key.
Never use a digest supplied alongside an untrusted profile as approval.
The `sha256sum` above is for comparison. In the following command,
`EXPECTED_SHA256` must be the independent value.

~~~sh
linkwise pki pq-enroll AA1AA.json "${EXPECTED_SHA256:?missing approved digest}"
linkwise pki check AA1AA.json
~~~

A successful installation is silent. Keep the same environment when
running `linkwise chat --pki AA1AA.json --encrypt AA1AA` and verifying
current proofs. A configured launcher refuses plain and version 1 native
chat, even in a build without the experimental provider. VarAC, file
and mail protocols have separate policies. Keep launcher settings, the
profile directory, file paths, clock, binaries and state directory out
of untrusted control. Protect every parent directory. Do not point the
state directory at the credential staging tree or an untrusted share.

## Renewal and incident handling

1. Stop new calls. Save pending drafts locally and [archive the public
   evidence](pq-proof-history.md) for each peer before planned rotation.
   Treat exported messages and receipts as confidential. Do not
   automatically resend an unconfirmed message.
2. After key loss or compromise revoke the affected leaf at the offline
   issuer. Distribute its next numbered CRL by atomic replacement at
   every station. Run `pki check` on the enrolled profile. A revocation
   error is expected while a revoked pin remains. The client saves the
   authenticated CRL floor even on that error. A stale or corrupt list
   blocks use. It cannot advance the floor. A disconnected client cannot
   learn an undistributed revocation.
3. Stage new profiles with a new leaf and key for the affected station
   and generation advanced by exactly one on each affected installation.
   Each changed certificate requires a fresh key. After issuer compromise provision a new independently verified root,
   all-new station keys and a new CRL. Never authorize recovery with the
   compromised issuer. The new root starts its own CRL sequence.
4. Authenticate each new manifest independently as above. Run
   `linkwise pki pq-rotate NEW.json "$EXPECTED_SHA256"` followed by
   `linkwise pki check NEW.json`. The old private key is unnecessary.
   A failed check must be investigated before a new call. A generation
   change invalidates older profiles at subsequent trust checks, so
   coordinate the switch across stations. Do not change the guard
   environment or resume with a weaker binary.
5. Keep protected current backups of the state, offline issuer records,
   profile and keys with separate access controls. Use encrypted offline
   storage and test restoration on an isolated machine. Local signing
   keys are unencrypted PKCS#8 files in this experiment. If the state
   disk is lost, stop operation. Restore only an authenticated current
   snapshot checked against independent generation, retired-key and CRL
   records. If currency cannot be established, rebuild trust from a new
   issuer and all-new keys on a clean host after independent confirmation.
   Never delete a state file to make an old profile work.

## Bounds and residual risk

One owner-private record per callsign contains public policy, current
key identifiers, up to 1,024 retired identifiers, CRL version and an
accidental-corruption checksum. The 256 KiB cap is enforced on read
and write. A sibling lock serializes readers and writers by callsign.
Contention causes an error. Private temporary files are synchronized
before rename and the directory is synchronized afterwards. A failure
during the last sync can leave the new record visible. Check the active
generation before retrying. A changed policy cannot be installed by a
normal read. With an unchanged issuer, only the same signed CRL content
or a higher number with nondecreasing issuance time can be used. A key
removed or replaced during rotation cannot later be reintroduced from
the retirement list.

This protects against replay of replaceable profiles and CRLs with intact
local state. The checksum is unkeyed. An attacker controlling the station
account or able to roll back the whole disk can also replace the record,
launcher or binary. A fresh installation cannot discover prior generations
without independent evidence. No hardware monotonic counter, authenticated
backup service or production key vault is provided. These limitations
remain in [#138](https://github.com/8r4n/linkwise/issues/138).
