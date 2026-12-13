# Release the Windows modem preview through WinGet

The proposed WinGet package identifier is `Linkwise.Modem.Preview`. Until Microsoft indexes a release, users can install a published preview directly from [Linkwise releases](https://github.com/8r4n/linkwise/releases). Check the release notes for signing status. The hosted build currently produces unsigned installers. Installing them requires administrator elevation.

## Qualify a candidate

The [preview packaging workflow](../../.github/workflows/modem-packages.yml) builds native x64 and ARM64 installers. Its Windows jobs rebuild the previous direct installer from the pinned security-fixed 0.1.0 source and run WinGet against the candidate over loopback. The `direct-evidence-<architecture>` artifacts record direct Setup tests. Separate clean Windows runners test default-progress and fully silent WinGet installation, saving `winget-evidence-<architecture>-<mode>` artifacts even when a direct test fails. Both WinGet modes and the direct lifecycle must pass before publication. A passing direct installation does not certify a WinGet install. Each report includes the client version, OS edition, SHA-256, signature results, service state and station file checks. The x64 hosted runner uses Windows Server 2025. Use a Windows 11 x64 client for the client check.

To repeat this test, use a clean disposable Windows host with a matching architecture, Python 3, PowerShell 7, WinGet, and an elevated shell. Place the candidate EXE and its SHA-256 file in one directory. Put an older direct installer and its matching SHA-256 in a second directory. For example, run the following commands at the repository root on x64.

```powershell
./tools/prepare-winget-test-host.ps1
python tools/test-winget-candidate.py --arch x64 --asset-dir ./candidate --previous-installer ./previous/linkwise-modem-0.1.0-windows-x86_64.exe --evidence-dir ./evidence
```

Use `--arch arm64` and the ARM64 previous installer on Windows on Arm. The default runs all three trials. Use `--suite direct`, `--suite winget`, `--suite winget-default`, or `--suite winget-silent` to select trials. Run independent WinGet trials on separate clean hosts. The harness checks fresh installations and upgrades from running and stopped stations. It checks that removal preserves the station and profile bytes and permissions. Simulation needs no radio, virtual-audio driver or Winlink Express. Run a separate interactive check from a normal desktop account to verify the elevation prompt.

If the station directory was absent at the start, the harness removes its verified, empty test directory between cases after checking that uninstall preserved both fixture files. A pre-existing directory is retained by default, even when empty. On a disposable host where that empty directory is known to be a test remnant, add `--cleanup-empty-test-station-directory` to permit its removal after each case. The pinned 0.1.0 installer may fail to seed an upgrade case if an earlier case leaves that directory in place. The harness refuses to clean up a nonempty, redirected or untrusted directory.

The Windows [packager](../../tools/package-modem.py) supports trusted timestamped signing when a release runner has the signing certificate. Pass `--windows-signing-thumbprint` at build time and `--require-signed` to the candidate test. The latter verifies the downloaded Setup, both installed modem executables and the uninstaller. A signed release must use the same signed files for testing, publication and manifest generation. Keep the signing key on the trusted release system.

### Reading a desktop security warning

On December 11, 2026, a Windows 11 Pro ARM64 desktop verified the unsigned 0.1.1 test download and showed **Windows protected your PC** before elevation. The tester chose **Don’t run** and confirmed that nothing was installed. The [hosted preflight](https://github.com/8r4n/linkwise/actions/runs/48820499896) also verified the installers, then timed out during default WinGet installation. A timeout alone cannot identify which dialog, if any, was present. Preserve these outcomes in the release assessment. Never tell users to disable SmartScreen.

Microsoft distinguishes [packages from the approved community source](https://github.com/microsoft/winget-cli/blob/000f6b55151cb0f1afd2933bb54c62a4724b9ca8/src/AppInstallerRepositoryCore/SourceList.cpp#L344-L355) from local manifests when [verifying a download](https://github.com/microsoft/winget-cli/blob/000f6b55151cb0f1afd2933bb54c62a4724b9ca8/src/AppInstallerCLICore/Workflows/DownloadFlow.cpp#L588-L617). Public-catalog behavior requires a separate post-indexing test. A certificate likewise cannot guarantee [immediate SmartScreen reputation](https://learn.microsoft.com/en-us/windows/apps/package-and-deploy/smartscreen-reputation).

## Publish and prepare the Microsoft pull request

1. Merge the reviewed upstream changes. On the [Modem preview packages workflow](https://github.com/8r4n/linkwise/actions/workflows/modem-packages.yml), run from `main`. Set the optional `release_tag` to the version in Cargo, for example `v0.1.1-preview`. Leaving it blank runs tests only. Pushing that tag is also supported. The release job verifies eight installers and their checksums, publishes the GitHub prerelease and keeps existing tags unchanged.
2. The final jobs download both public Windows installers anonymously, verify their checksums, generate the three YAML manifests, and run validation and lifecycle tests on both architectures using that two-entry manifest. Download the `winget-community-manifests` artifact. To regenerate the same files independently, run the following commands.

   ```powershell
   python tools/winget_manifest.py --version 0.1.1 --output-dir ./review
   winget validate --manifest ./review/manifests/l/Linkwise/Modem/Preview/0.1.1
   ```
3. Confirm the ID is still available and follow the [Microsoft first-contribution checklist](https://github.com/microsoft/winget-pkgs/blob/master/doc/FirstContribution.md). Put only the generated `manifests/l/Linkwise/Modem/Preview/<version>/` tree in a fork of [microsoft/winget-pkgs](https://github.com/microsoft/winget-pkgs) and open one PR for the version. Include the release URL, both Windows test results and a radio-free test command. Keep manifests marked as local fixtures out of the submission.
4. After indexing, use the same manifest directory as a reference on clean clients and rerun `tools/test-winget-lifecycle.ps1 -Catalog` with an older installer and its trusted digest. This exercises the public ID. Once confirmed, publish `winget install --id Linkwise.Modem.Preview --exact --source winget` in the user guide. Repeat the release and upgrade tests for later versions. Publish changed binaries under a new version to preserve existing hashes.
