# Installed Windows chat and trust checks

Use an isolated Windows 11 x64 or ARM64 runner with native Python 3.14,
a local NTFS temporary directory and `whoami.exe`. Use the
matching source checkout and an installed Linkwise preview with
`linkwise pki setup`. The runner must allow hidden console windows,
loopback sockets and the standard Win32 console APIs. Run without Python
optimization. Leave the radio disconnected and never use an existing
station directory.

From PowerShell in the repository root, set `RUNNER_TEMP` to a trusted
disposable directory if your runner does not already provide one.

~~~powershell
$env:LINKWISE_TEST_PQ_FIXTURE = Join-Path $env:RUNNER_TEMP 'pq-fixture'
python -B tools/test-pq-windows.py --prepare
if ($LASTEXITCODE) { throw 'Fixture download failed' }
python -B tools/test-pq-windows.py --cli "$env:ProgramFiles\Linkwise Modem\linkwise.exe"
if ($LASTEXITCODE) { throw 'Chat or trust checks failed' }
~~~

Preparation needs HTTPS access to conda-forge. It requires a fresh
directory directly below `RUNNER_TEMP` and verifies the architecture’s
pinned OpenSSL 3.5.10 archive before unpacking only the tool and its
two libraries. They stay outside the installer. Keep the directory
private between steps.

## What the installed client must demonstrate

The second command runs locally. It starts a detached Python controller
with redirected standard handles. [The console adapter](test-pq-console.py)
opens two hidden consoles for the installed client. The controller attaches
only to its own children, writes key events, reads the active screen and
detaches after each operation. The [shared bench](test-pq-chat.py)
simulates modem control notices and relays DATA between the clients over
loopback. Both clients handle their own protocol and cryptography.

If `AttachConsole` returns Windows error 1 (incorrect function) or 6
(invalid handle), the controller checks that its own child is still
running before retrying. Each attachment has a five-second retry limit.
Access denied and all other errors stop the test immediately. A retry
cannot repeat a key write, submit a command again or restart the chat.
Run `python -B tools/test_windows_installer.py` on any host to check
these cases with simulated console calls.

1. With no profile or trust state selected, send ordinary text. The peer
   must display it. The caller’s DATA must contain the probe in clear
   text. Both directions must carry `LW2` records and neither may carry `LW3`.
2. Run the [native setup trial](test-pq-separated.md)
   in a separate scratch directory before selecting the shared test store.
   The installed client creates the two station directories, keys and
   requests. OpenSSL issues the public roster. Check recovery, independently
   reconstructed approvals, rejected unsafe inputs, separate NTFS trust
   directories and a verified two-way call with signed receipts.
3. Issue two new disposable identities. For each identity, require `pki check`
   to report `strict chat requires explicit pq-enroll` before enrollment.
   Reject a wrong pin, then enroll, restart and reject duplicate enrollment.
   The bench simulates fingerprint approval only for these test identities.
4. Select the strict profiles with `--pki`, omitting `--encrypt`. Exchange
   messages and a receipt, export their proofs, verify signatures and
   reject altered proofs. Require only `LW3` records and no literal message
   probes on either DATA stream. Reverse the caller and listener and
   require a different session identifier.
5. Revoke the first station after disconnecting. Both profiles and a
   previously valid proof must fail verification. Restoring the stale
   revocation list must not allow either profile to restart or rotate.

Expect a zero exit status and `PASS` lines for ordinary chat, native setup
and its call, both call directions and the final revocation check. Any
failure stops qualification. Temporary credentials are removed on normal
exit. Discard the runner after testing, including any artifacts left by
interruption. Never upload the fixture directory.

For the shared test store, the controller reads the current user SID
with `whoami` and passes a security descriptor to `CreateDirectoryW`
when creating the fresh state directory. The user owns the directory
even on elevated runners. Its protected DACL grants full control to that
user alone, with inheritance for files and subdirectories. An existing
directory fails the test.
If Linkwise rejects an ACL, the error identifies the directory, lock,
temporary file or saved record and the failed check. Any such error
stops the test, including during the initial check for missing enrollment.

The driver matches distinct visible notices and checks raw input mode.
It does not exercise scrolling, resize, terminal mode restoration, live
revocation during a call, radio operation, distribution signatures or
cryptographic certification. For the installer lifecycle see
[the provider guide](../packaging/windows/chat-provider.md).
