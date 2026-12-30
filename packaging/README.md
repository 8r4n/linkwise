# Build Linkwise modem preview installers

See the [native platform evidence matrix](platform-evidence.md) for the scope of the preview tests and remaining qualification work.

For inclusion in Fedora and Ubuntu, see the [distribution submission plan](distribution-submission.md) and its source-package recipes.
For Windows, follow the [WinGet release instructions](windows/winget-release.md). The [distribution plan](windows/winget-plan.md) gives the rationale and acceptance tests.

Build on the target OS and architecture with Python 3.9 or newer and the
repository's Rust toolchain. The packager compiles the locked release build
with native audio support and bundles the installation and station guides.
For all four platforms, also provide CMake, Perl, libclang and
Go for the AWS-LC build. Run these commands from the repository root.

| Build host | Prerequisites | Command |
| --- | --- | --- |
| macOS | Xcode Command Line Tools | `python3 tools/package-modem.py pkg` |
| Windows 11 | Rust MSVC toolchain, Visual Studio C++ build tools for the target architecture, Inno Setup 6.3 or newer | `py -3 tools/package-modem.py exe --iscc "C:\Program Files (x86)\Inno Setup 6\ISCC.exe"` |
| Ubuntu | `build-essential libasound2-dev pkg-config dpkg-dev debhelper` | `python3 tools/package-modem.py deb` |
| Fedora | `gcc gcc-c++ alsa-lib-devel pkgconf-pkg-config rpm-build make selinux-policy-devel systemd-rpm-macros` | `python3 tools/package-modem.py rpm` |

## Encrypted chat in the standard installer

The DEB, RPM, PKG and EXE preview builds include `experimental-pq-chat`,
which enables `secure-transfer`. The installed `linkwise` client supports
the [strict native chat bench](../docs/install/encrypted-chat.md) with
hybrid key agreement and ML-DSA-65 identities. The separate OpenSSL
`pqc-chat` profile uses classical authentication and requires a different
build. Distribution source
packages have their own feature selections.

For [Windows provider build and test requirements](windows/chat-provider.md),
use an MSVC developer shell with Ninja and LLVM. The provider DLL stays
beside the installed CLI. The station service is built separately.

The macOS package includes its private AWS-LC dynamic library under
`/usr/local/lib/linkwise`. Keep it with the matching binaries through
installation, signing, upgrades and removal. Verify that the installed
client works without a build-directory loader path.

Installation leaves encryption off and supplies no station credentials
or enrollment approvals. Check `linkwise pki capabilities` on the installed
copy before testing. Both peers need the strict feature and their own
enrolled policy. Keep experimental tests on virtual links. Including this
feature establishes no production approval or FIPS validation.

## Installer files

The default output is `dist/`. Each installer has a matching SHA-256 file.
Links between bundled guides open local files. Links to companion guides
outside the package open the corresponding document on GitHub.
Build the Linux packages on the oldest distro release you intend to support
and test on each supported release. Use native ARM64 or x64 build tools
for the corresponding package.

The macOS packager accepts `--macos-application-identity` and
`--macos-installer-identity` for Developer ID signing. Submit signed packages
by passing `--macos-notary-profile`. The packager waits for notarization and
validates the stapled ticket. On Windows, use `--windows-signing-thumbprint`
with SignTool available to sign and verify the executables, provider DLL and installer.
Regenerate the checksum after any signing or notarization step that changes
the file. Packages include the Apache-2.0 license and dependency notices for the
locked target build.

## Build all targets in GitHub Actions

The [Modem preview packages workflow](../.github/workflows/modem-packages.yml)
builds and tests ARM64 and x64 installers for macOS, Windows 11, Ubuntu 24.04,
and Fedora 45. Fedora builds run in a Fedora container on the matching runner
architecture. Each passing job uploads an installer and its checksum as a
workflow artifact. The workflow runs on pushes to `main` and `package`,
version tags matching `v*`, and relevant pull requests. To build on demand,
open **Actions → Modem preview packages → Run workflow**. Download the
installer and its SHA-256 file from the completed run's **Artifacts** list.

A [reviewed release request](../tools/preview-request.md) can publish a
new preview after all installer checks pass.

## Test a package locally

On a clean matching test VM or disposable host, run the smoke test with the
installer and its checksum in the same directory. Unix tests require
passwordless administrator access. On Windows, run the test as the user who
will install the preview.

```text
python tools/smoke-test-package.py PATH_TO_INSTALLER
```

The test verifies the checksum, installs the package, checks the installed guides
and their local links, checks each Unix man page's title and section, validates
a temporary station configuration, runs the modem
simulation, and removes the package. It checks that the installed files are
removed and the station configuration survives. Test upgrades separately
with two distinct package versions before distributing them.


The package workflow gates builds on `cargo audit --file rust/Cargo.lock`.
This covers known Rust dependency advisories. Check the target OS and build
environment against their vendor advisories separately before release.

On a booted Linux test guest, configure the packaged system unit to use an
isolated ALSA loopback capture device, then run `systemctl start --no-block
linkwise-modem`. Use `tools/test-station-service.py` with a known 48 kHz
PCM BW500 DATA fixture and the matching playback device to verify a decoded
frame through the installed service. Never select a radio output for this test.

## Test encrypted chat in a Unix package

Use a disposable native Ubuntu, Fedora or macOS test host. The installer
workflow runs this check on ARM64 and x64. A local Unix smoke test without
`--pq-openssl` covers the installed capability flags and ordinary plaintext
chat. Adding the option requires the [full terminal test](../tools/test-pq-chat.md)
before uninstall. A missing tool or a failed exchange fails the run.

The [fixture builder](../tools/build-pq-fixture.sh) needs Bash, curl,
Python 3.8 or newer, tar with gzip, Perl with its core modules, a C compiler,
make, network access to GitHub and a trusted parent for a new absolute
build directory. On a clean test host, set `PACKAGE` to the installer
path and run from the checkout matching that package.

~~~sh
work=$(mktemp -d)
bash tools/build-pq-fixture.sh "$work/openssl" &&
  python3 -B tools/smoke-test-package.py "${PACKAGE:?set the installer path}" \
    --pq-openssl "$work/openssl/apps/openssl"
~~~

Run these commands as an ordinary user with passwordless sudo. For the
root-run Fedora container, build under `/opt/pq-openssl` instead. The
chat test runs as `nobody` via sudo there, so the checkout, interpreter
and test executable must be accessible to that account. Use the container
only for this test.

The builder verifies the pinned OpenSSL 3.5.10 archive before extraction,
builds a native executable without shared OpenSSL dependencies and prints
its version. It skips OpenSSL's own test suite. The executable generates
temporary credentials and checks signatures. It stays outside the package
and never replaces system OpenSSL. Keep the pin in sync with the independent
peer in the [secure transfer workflow](../.github/workflows/secure-transfer.yml).

Look for successful plaintext and encrypted calls, signed receipts in
both directions, refusal of invalid trust, live revocation and a second
[separate provisioning test](../tools/test-pq-separated.md) before removal.
Calls use loopback sockets and terminal pairs. This test leaves
hardware, production keys and network peers out of scope. Destroy the test
environment after the run, especially after an interruption.
