# Native Windows chat provider

The Windows preview installer builds the CLI with
`audio-device,experimental-pq-chat`. The station service uses its own
`audio-device` build. Installation leaves encryption off and supplies no
keys, trust decisions or station configuration. See the
[encrypted chat guide](../../docs/install/encrypted-chat.md) for scope.
The AWS-LC FIPS crate name alone establishes no validation or approval
for this application.

## Build on a clean Windows 11 host

Use native x64 or ARM64 Python 3.9 or newer, the matching Rust MSVC
toolchain and a Visual Studio developer shell for the target architecture.
Put the C++ build tools, Windows SDK, `dumpbin.exe`, CMake, Ninja, Go and
LLVM on PATH. Set `LIBCLANG_PATH` to the directory containing the native
`libclang.dll` for bindgen. x64 builds also need NASM. ARM64 builds need
`clang-cl`. See the [AWS-LC Windows requirements](https://aws.github.io/aws-lc-rs/requirements/windows.html).
The preview workflow uses Inno Setup 6.7.3.

On ARM64 only, use PowerShell 7.3 or newer, a native ARM64 host and
target shell, native LLVM, Perl, Windows tar and an empty build directory.
Use a trusted, disposable worker with a short TEMP path, network access
to GitHub and crates.io, and no inherited compiler or provider overrides.
Prepare the provider once per clean checkout, before running the packager.

~~~powershell
pwsh -NoProfile -File tools/build-windows-arm64-provider.ps1
if ($LASTEXITCODE -ne 0) { throw 'Provider build failed' }
~~~

The [builder](../../tools/build-windows-arm64-provider.ps1) verifies the size
and SHA-256 of the [AWS-LC v5.17.0](https://github.com/aws/aws-lc/releases/tag/v5.17.0)
source archive and installs locked bindgen-cli 0.73.2 in its own temporary
directory. It builds a shared Release library with FIPS enabled, generates
Rust bindings, checks the ARM64 PE header and runs the upstream test_fips
program with the installed DLL. A successful run writes the revision marker,
license and notices inside `rust/target/linkwise-aws-lc-arm64`. The packager
checks this prefix, the module version, startup check, import and bindings.
The build trusts the worker, its tools and its files. Discard the temporary
directory and worker after the build. After an interrupted build, start in
a fresh checkout. A missing prerequisite, upstream archive change or failed
test stops the build. Do not substitute a DLL from PATH.

From the repository root, adjust the compiler path for your installation.

```powershell
python -B tools/test_windows_installer.py
python -B tools/package-modem.py exe --iscc "C:\Program Files (x86)\Inno Setup 6\ISCC.exe"
```

Use `--windows-signing-thumbprint` with a signing certificate and the SDK's
SignTool for an Authenticode build. Without this flag the command makes
an unsigned development installer. It writes an EXE and a matching
`.sha256` file under `dist`.

## What the checks cover

The packager matches Cargo's release executable, locked provider package,
dynamic link directive and native artifact directory. It inspects both
PE machine types and the imported DLL names with
[Dumpbin](https://learn.microsoft.com/en-us/cpp/build/reference/dependents).
A different module layout or mismatched import stops packaging. Signed
builds sign and verify both programs and the DLL before the staged
capability check. The check uses only System32 on PATH.

Setup installs one provider beside `linkwise.exe` in Program Files.
x64 uses the locked crate’s versioned `aws_lc_fips_*_crypto.dll`. ARM64 uses
`crypto.dll` from the private build and records its source revision.
The installed `docs\chat-provider.json`
records SHA-256 hashes of the final CLI, DLL and build checkout's
`rust\Cargo.lock`. This detects mismatched files during qualification.
The manifest shares the installer's trust boundary. Authenticate the
installer separately and keep the DLL with its corresponding CLI.

Inspect the provider dependencies in the build log and test on a
clean Windows image. A hosted build worker may already have the Visual
C++ runtime. If the provider imports VCRUNTIME140 or MSVCP140, use the
[Microsoft Visual C++ Redistributable](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist)
for the corresponding architecture and record the version tested.

For native storage tests only, pass `--windows-test-provider-dir DIR`
to `tools/package-modem.py exe`. Choose a new directory under a trusted
private parent outside the artifact directory. After Setup builds, the
packager compares the staged module with the final manifest and writes
only that DLL to DIR. Existing directories and hash mismatches fail.
Prepend DIR to PATH only while running the test binary. Restore PATH
before testing the installed client and discard DIR with the worker.
The normal installer build does not export this extra copy.

## Verify and remove the installed copy

Use an elevated shell on a disposable Windows machine with the same
architecture and source checkout, no existing Linkwise installation and
no radio attached. Use native Python 3.14 for the
[installed chat and trust checks](../../tools/test-pq-windows.md).
The preparation command downloads a hash-pinned OpenSSL fixture to a new
directory immediately beneath `RUNNER_TEMP`. This fixture stays outside
the installer. GitHub Actions requires the fixture. A local run without
`LINKWISE_TEST_PQ_FIXTURE` skips those checks and reports the omission.

```powershell
if (-not $env:RUNNER_TEMP) { $env:RUNNER_TEMP = $env:TEMP }
$env:LINKWISE_TEST_PQ_FIXTURE = Join-Path $env:RUNNER_TEMP ([guid]::NewGuid().ToString())
python -B tools/test-pq-windows.py --prepare
if ($LASTEXITCODE -ne 0) { throw 'Fixture preparation failed' }
$package = Get-Item .\dist\linkwise-modem-*-windows-*.exe
python -B tools/smoke-test-package.py $package.FullName
```

The test checks the package checksum, installs it, recomputes the manifest
hashes and verifies the installed CLI reports experimental chat available,
encryption off by default and strict profiles requiring encryption. With a
fixture it launches two installed clients in separate Windows consoles.
The test checks plaintext by default, strict encrypted exchanges with both
calling roles, signed receipts, enrollment and revocation after disconnect.
It also checks the station simulation and removes the installation,
including its provider. The unit tests use stand-ins for the installer
compiler, signer and Dumpbin. They cannot establish that a native build,
signature, installation or encrypted session succeeded. See the
[WinGet release guide](winget-release.md) for upgrade qualification.
