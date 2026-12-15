# Optional encrypted chat in the modem preview

**Encryption is off by default.** The standard Ubuntu, Fedora, macOS and Windows
preview installers include the client. Installing or updating the modem
leaves ordinary chat unchanged. No separate chat package is needed.

Use this experimental feature only with two Linkwise clients on an
isolated virtual bench. Keep radio hardware disconnected and use
disposable identities and sample text. The strict profile combines
P-256 and ML-KEM-768 for key agreement with ML-DSA-65 authentication.
It has no production approval or FIPS validation claim. VarAC, Winlink,
mail and files have separate protocols.

## Check the installed client

Choose the matching ARM64 or x64 installer for
[Ubuntu 24.04](ubuntu.md), [Fedora 45](fedora.md), [macOS](macos.md) or [Windows](windows.md).
Obtain the installer and
checksum from a trusted build. In the download directory, replace
`FILE` with the installer’s complete filename. Use `sha256sum -c FILE.sha256`
on Linux or `shasum -a 256 -c FILE.sha256` on macOS. In PowerShell compare
`(Get-FileHash -Algorithm SHA256 FILE).Hash` with the published digest.
Stop on a mismatch.
A checksum alone cannot authenticate the publisher.

Follow your platform guide through installation. Leave station services
off for this test. In a regular user terminal, check the installed copy.
For Windows, open PowerShell and run the following commands.

~~~powershell
$cli = "$env:ProgramFiles\Linkwise Modem\linkwise.exe"
& $cli --version
& $cli pki capabilities
~~~

For Linux or macOS, use a shell.

~~~sh
cli=/usr/bin/linkwise
if [ "$(uname -s)" = Darwin ]; then cli=/usr/local/bin/linkwise; fi
"$cli" --version
"$cli" pki capabilities
~~~

Expect `experimental_pq_chat` and `strict_profile_requires_encryption`
to be `true` and `encryption_default` to be `false`. A missing command
or different result means you should stop the strict test and check
the package. This check reports build capabilities. It cannot establish
that a particular call was encrypted.

On Unix, `man linkwise-pki` covers each local command, its arguments
and errors. The [station identity guide](../../rust/docs/pki.md) compares
the profile versions and describes signing, protected mail and QSL cards.

## Guided setup

The tagged **0.1.1 preview predates this command**. On a newer build,
run `linkwise pki setup --help` to check availability. On Windows use
`& $cli pki setup --help` with the executable path above. If the command
is missing, use [the earlier enrollment procedure](../architecture/pq-enrollment.md)
with externally provisioned identities. Installation never creates a key.

Run **`linkwise pki setup`** in a regular terminal. On Windows enter
**`& $cli pki setup`**. Leave the radio disconnected. Choose one action.

| Choice | Result |
| --- | --- |
| 1. Try a local demo | Two temporary keys authenticate a TLS session in memory. Both sides check encrypted text and signed receipts. No files, certificates or modems are required. |
| 2. Create or resume a station request | Confirm your callsign and credential directory. Type `REQUEST` after reading the key warning. Send only the public `.csr` file to the issuer. |
| 3. Import the issuer response | Use the original callsign and directory. Select the public files and peer callsigns. Type `IMPORT` to validate and save the profile. |
| 4. Inspect or enroll an existing profile | Select the local profile and a separate private trust directory. Leave the approval blank to stop. Resume here after the issuer approves the manifest. |

**Keep the private `.key` file on the station.** The PKCS#8 key is
unencrypted on disk. Use encrypted storage and protect backups. Use
private local directories with trusted parents, no symbolic links,
junctions or `..` components. Setup creates the final directory only.
Use mode 0700 for directories and 0600 for private files on Unix. On
Windows use a local fixed NTFS volume with a protected owner-only ACL.
Keep trust state and credentials in separate sibling directories.

Without an issuer you can finish the demo and prepare a request.
For a complete two-station trial, have the issuer follow the
[offline walkthrough](pki-issuer.md). Independently authenticate the
callsign and the SHA-256 of the exact request PEM. Each station receives
`ca.pem`, `ca.crl`, its own certificate and the selected peer certificates.
Only the public request leaves the station during issuance.

Import prints the public enrollment manifest. The issuer must verify
the full current roster, certificates, generation and revocation list
and authenticate the manifest’s exact SHA-256 through an independent
channel. The hashed bytes include a final newline. Never approve the
digest from the imported files or your own inspection. On first use,
enter the independently confirmed digest and type `ENROLL`. If an
existing store is missing or damaged, stop and follow
[recovery](../architecture/pq-enrollment.md#renewal-and-incident-handling).

After a successful check the menu can print a session-scoped command
using your virtual modem ports. Setup leaves the radio and shell
configuration unchanged. Follow the [virtual session steps](#run-an-attended-virtual-session)
below, skipping first enrollment if already enrolled.

### Noninteractive commands

These examples use the disposable station AA1AA and peer BB2BB. Swap
them at the second station. Use a fresh ordinary shell without a different
`LINKWISE_PQ_STATE` selected. Set `public` to the issuer response directory.
Run one phase at a time. Stop on any error.

~~~sh
dir="$HOME/Linkwise-AA1AA-credentials"
state="$HOME/Linkwise-AA1AA-state"
"$cli" pki setup request AA1AA "$dir"
~~~

After receiving the public files, validate the response and inspect the
local profile. Inspection alone never advances revocation state.

~~~sh
"$cli" pki setup import AA1AA "$dir" "${public:?set the public directory}" BB2BB
"$cli" pki setup inspect "$dir/AA1AA.json" "$state"
~~~

Set `approved` to the digest authenticated by the issuer for AA1AA.

~~~sh
"$cli" pki setup enroll "$dir/AA1AA.json" "$state" "${approved:?obtain independent approval}"
~~~

The matching PowerShell steps use separate paths under local app data.
Pause for the issuer after the request and before enrollment.

~~~powershell
$dir = Join-Path $env:LOCALAPPDATA 'Linkwise-AA1AA-credentials'
$state = Join-Path $env:LOCALAPPDATA 'Linkwise-AA1AA-state'
& $cli pki setup request AA1AA $dir
if ($LASTEXITCODE) { throw 'Request failed' }
$public = Read-Host 'Public response directory'
& $cli pki setup import AA1AA $dir $public BB2BB
if ($LASTEXITCODE) { throw 'Import failed' }
$profile = Join-Path $dir 'AA1AA.json'
& $cli pki setup inspect $profile $state
if ($LASTEXITCODE) { throw 'Inspection failed' }
$approved = Read-Host 'Independently authenticated manifest SHA-256'
& $cli pki setup enroll $profile $state $approved
if ($LASTEXITCODE) { throw 'Stop and inspect enrollment before retrying' }
~~~

`waiting_for_issuer` means the key and public request are ready. Repeat
the request in the same directory to resume. `profile_valid` inspects
credentials alone. With a state directory, expect `approval_required`
for a new station or `already_enrolled` for a match. Enrollment returns
`enrolled` or `already_enrolled` and `profile_check` set to `passed`.
These results describe local state. Verify the live session separately.
Use `pki pq-rotate` for planned changes. Setup never overwrites the key
or resets trust. A local marker guards against accidentally choosing a
new store after setup. It cannot detect a rollback of the whole disk.

## Choose the mode

For [signed chat without encryption](../../rust/docs/chat.md#exchange-a-signed-line)
and [signed or encrypted email](../../rust/docs/pki.md#radio-email), use
separately provisioned version 1 profiles. Check the peer signature at
the receiving end. Version 2 setup covers strict native chat only.

| Command | Behavior |
| --- | --- |
| `linkwise chat LOCAL` | Ordinary unencrypted native chat in a normal shell. |
| `linkwise chat --pki FILE --encrypt LOCAL` | Explicitly request encryption using the identity and algorithms in `FILE`. |
| `linkwise chat --pki FILE LOCAL` | Follow the selected profile. A strict profile always requires encryption. |

Replace `LOCAL` with the local callsign. The flag alone does not select
a post-quantum identity. Choose the [strict version 2 profile](../architecture/experimental-pq-chat.md)
with `chat_key_exchange` set to `p256_mlkem768_mldsa65` at **both**
ends. This opt-in selects native chat protocol v3. Neither endpoint can
fall back to a plain connection. Keep `LINKWISE_PQ_STATE` scoped to
the strict bench terminals. A configured strict shell rejects both plain
and version 1 native chat.

## Try both roles without a modem

On Windows, use the [installed client checks](../../tools/test-pq-windows.md)
on a disposable runner with native Python 3.14. Two hidden consoles
exchange ordinary text and then encrypted messages and signed receipts
over loopback. The checks reverse the calling roles and test enrollment,
restart and revocation after disconnect.

On Linux and macOS the [terminal bench](../../tools/test-pq-chat.md)
runs two installed clients on local loopback with temporary identities
and trust state. From a source checkout matching your installer, use Python 3.8
or newer and set `FIXTURE_OPENSSL` to the absolute path of an OpenSSL
3.5 tool with ML-DSA support. This tool only generates and checks test
material. No system OpenSSL replacement is needed.

~~~sh
python3 -B tools/test-pq-chat.py --cli "$cli" \
  --openssl "${FIXTURE_OPENSSL:?set the fixture tool path}" --live-revocation
~~~

Require a zero exit status. Look for both call directions, verified
receipts, refusal of unsigned traffic and revocation surviving a restart.
The bench simulates approval of its own temporary fixtures.

## Run an attended virtual session

For this Unix shell example, prepare two virtual modems linked by a waveform cable with distinct
loopback port pairs. In each terminal set `cli` as above, `local_call` to
`AA1AA` or `BB2BB`, and `profile` to that station’s absolute profile
path. Use a different private signing key and separate trust directory
for each. Follow the [enrollment guide](../architecture/pq-enrollment.md)
to validate the root, both certificates and current revocation list.
If you already enrolled with setup, use the same profile and set
`LINKWISE_PQ_STATE` to the same trust directory in the bench terminal.
Skip to the profile check and chat launch. Otherwise run the following
once for each new station.

~~~sh
umask 077
export LINKWISE_PQ_STATE="$HOME/.local/state/linkwise-bench/${local_call:?set local_call}"
mkdir -p -m 700 "$LINKWISE_PQ_STATE"
"$cli" pki pq-manifest "${profile:?set profile}"
~~~

Have the provisioning authority authenticate the exact manifest and
supply its full SHA-256 through an independent channel. Set `EXPECTED_SHA256`
to that station’s approved digest. Never approve a profile using a digest
delivered alongside the same untrusted files.

~~~sh
"$cli" pki pq-enroll "$profile" "${EXPECTED_SHA256:?obtain independent approval}"
~~~

Stop on any error. For subsequent sessions keep the same state directory.
Set `COMMAND_PORT` and `DATA_PORT` to the ports of that terminal’s
**virtual** modem. Run the check and launch in each terminal.

~~~sh
"$cli" pki check "$profile" &&
  "$cli" chat --pki "$profile" --encrypt "$local_call" \
    "${COMMAND_PORT:?set virtual command port}" "${DATA_PORT:?set virtual data port}"
~~~

On BB2BB enter `/listen on`. On AA1AA enter `/connect BB2BB`. Wait
until **both** terminals show the expected verified peer and encrypted
TLS 1.3 session with P-256 + ML-KEM-768 and ML-DSA-65. Send a test
line and use `/ack` at the receiver. A signed receipt confirms application
acceptance. It cannot show that a person read the line.

## Stop, update or recover

Save the latest verified incoming message with `/proof PATH` and the
latest peer acknowledgment with `/receipt-proof PATH`. Use separate new
files in a private directory. A receipt may include a reply. Both proofs
and verification output can reveal readable text. Use `/disconnect`, wait
for idle, then `/quit` at both ends. Preserve any unsent draft privately
before quitting. Check with the peer before retrying an unconfirmed message.

At the receiving station, use `linkwise pki verify-chat FILE PROOF` with
the current profile. Before a planned key change, save the output of
`linkwise pki archive-chat FILE PEER` for each sender and direction.
Keep the exact archive digest in a separate authenticated log. Later,
`linkwise pki verify-chat-history ARCHIVE SHA256 PROOF` can check the
signature against those pinned certificates without old private keys.
It cannot establish the signing time or historical revocation status.
See [proof retention](../architecture/pq-proof-history.md) for the limits.

For an update, protect the current trust state, credentials and approvals
separately from the installer. Verify the new package and repeat the
capability and profile checks at both ends. If you restore an earlier
binary, keep the current trust state and protection policy. Leave the
session stopped if either client cannot enforce them. Never clear the
state, revert a revocation list or switch to plain chat to recover a
failed strict session.

For a credential change, stage the next generation, authenticate its new
manifest independently, then run `linkwise pki pq-rotate NEW_FILE NEW_SHA256`
and `linkwise pki check NEW_FILE`. Coordinate both endpoints before resuming.
Follow the [recovery procedure](../architecture/pq-enrollment.md) for lost
keys, a compromised issuer or damaged state.
