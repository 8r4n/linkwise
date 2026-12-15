# Installed Windows chat storage check

Use an isolated Windows 11 x64 or ARM64 runner with native Python 3.14,
a local NTFS temporary directory, `whoami.exe` and `icacls.exe`. Use the
matching source checkout and installed Linkwise preview. Run without
Python optimization. Do not use an existing station directory.

From PowerShell in the repository root, set `RUNNER_TEMP` to a trusted
disposable directory if your runner does not already provide one.

~~~powershell
$env:LINKWISE_TEST_PQ_FIXTURE = Join-Path $env:RUNNER_TEMP 'pq-fixture'
python -B tools/test-pq-windows.py --prepare
if ($LASTEXITCODE) { throw 'Fixture download failed' }
python -B tools/test-pq-windows.py --cli "$env:ProgramFiles\Linkwise Modem\linkwise.exe"
if ($LASTEXITCODE) { throw 'Storage checks failed' }
~~~

Preparation needs HTTPS access to conda-forge. It requires a fresh
directory directly below `RUNNER_TEMP` and verifies the architecture’s
pinned OpenSSL 3.5.10 archive before unpacking only the tool and its
two libraries. They stay outside the installer. Keep the directory
private between steps. The second command runs locally. It creates a
temporary test CA and two identities, checks refusal before enrollment
and with a wrong pin, enrolls both stations, checks restart and duplicate
enrollment, then tests revocation and refusal after restoring the older
list. It simulates fingerprint approval for these disposable keys only.

Expect a zero exit status and the final revocation check to print `PASS`.
Any failure stops qualification. Temporary credentials are removed on
normal exit. Discard the whole runner after testing, including any
artifacts left by interruption. Do not upload the fixture directory.
These checks do not test the interactive terminal, radio, distribution
signatures or cryptographic certification. For the full installer
lifecycle see [the provider guide](../packaging/windows/chat-provider.md).
