# Distributing Linkwise through WinGet

**Recommendation.** List the existing **Linkwise Modem Preview** as a native Windows 11 package in the WinGet community repository. Use one preview identifier, provisionally `Linkwise.Modem.Preview`, with x64 and ARM64 installers. Linkwise would host the installers on GitHub Releases. Microsoft would review and index three small YAML files that tell WinGet which installer to download, how to verify it and how to recognize an existing installation.

## Where we stand on December 11, 2026

| Already in place | Still needed |
| --- | --- |
| The [Inno Setup installer](../linkwise-modem.iss) installs the CLI, modem daemon, Windows service, configuration wizard, guides and notices. [Windows installation guide](../../docs/install/windows.md) | A numbered public release. The [project download index](https://8r4n.github.io/linkwise/releases.json) reports `pending` and the [GitHub releases page](https://github.com/8r4n/linkwise/releases) has no published installers. |
| The [packaging workflow](../../.github/workflows/modem-packages.yml) builds x64 and ARM64. Both Windows jobs passed on the [dependency security fix](https://github.com/8r4n/linkwise/actions/runs/48772412666). The publish job was skipped on that PR. | A manifest validated against the published bytes and a Windows 11 client test on each architecture. The x64 CI runner uses Windows Server 2025. |
| The [packager](../../tools/package-modem.py) can sign the two installed executables and Setup. The [smoke test](../../tools/smoke-test-package.py) already exercises direct silent installation, CLI commands, simulation, service recovery and removal. | A signing decision for the public preview, plus WinGet tests for discovery, unattended setup, upgrade and preservation of a real station configuration. |

This track can proceed independently of Fedora, Debian and Ubuntu archive acceptance. The upstream preview release workflow does have its own cross-platform build requirements.

## 1. Prepare a release candidate

- Start from a revision containing the [serde_json security update](https://github.com/8r4n/linkwise/pull/41) or its successor and rerun the dependency audit. Compare the two Windows builds’ installed third-party notices with the [file-level attributions found during Fedora review](https://github.com/8r4n/linkwise/pull/39), including applicable Unicode data and base64 table notices.
- Use the next unused three-part Cargo version above `0.1.0`. For example, Cargo, the modem’s `--version`, Windows Installed apps and WinGet would all report `0.1.1`, while the Git tag would be `v0.1.1-preview`. Keep the existing Inno AppId `io.github.8r4n.linkwise.modem` so people who ran Setup directly can upgrade in place. Reserve a stable-channel identity decision for a future stable release.
- Set Inno’s `VersionInfoVersion={#AppVersion}` before building. The script sets the version shown in Installed apps, but omits the [Setup executable’s file version](https://jrsoftware.org/inno-setup/documentation/topic_setup_versioninfoversion.htm), which otherwise defaults to `0.0.0.0`. Verify the downloaded EXE reports the chosen version with a zero fourth component.
- Recheck `winget search Linkwise --source winget`, the [community manifests](https://github.com/microsoft/winget-pkgs/tree/master/manifests) and open PRs for an existing ID or submission. Use the installed name `Linkwise Modem Preview` and publisher `Linkwise project`. The preview includes native audio and radio-free simulation. It bundles the [optional encrypted chat client](chat-provider.md). Encryption is off by default. Winlink Express, VARA, WSL and virtual-audio drivers are separate from this install.
- Prefer timestamped Authenticode signing for public distribution. The release maintainer can enable the existing `--windows-signing-thumbprint` path on a trusted release runner. Also configure Inno’s [signed uninstaller](https://jrsoftware.org/inno-setup/documentation/topic_setup_signeduninstaller.htm) and verify its signature after installation. The existing signing helper does not cover that file. Keep signing credentials away from pull-request jobs. If distributing unsigned, disclose that in the release notes and record the clients’ actual behavior. Microsoft [recommends signing for WinGet distribution](https://learn.microsoft.com/en-us/windows/apps/package-and-deploy/choose-distribution-path). Hash the final files after any signing.

## 2. Publish the exact installers

Run the existing tag workflow. It publishes a preview after checking all eight platform installers and their checksum files. Confirm the Windows pair appears on the download page. Download both EXEs without signing in and compare their SHA-256 digests with the release checksum files. Inspect each installed binary’s native architecture. Keep the tag, Git commit, URLs, hashes and signing status together in the release record.

Use version-specific URLs of the form `https://github.com/8r4n/linkwise/releases/download/v<V>-preview/linkwise-modem-<V>-windows-<arch>.exe`, where `<arch>` is `x86_64` or `arm64`. Keep these assets unchanged once published. Ship corrections under a new version. [Microsoft’s installer URL policy](https://learn.microsoft.com/en-us/windows/package-manager/package/windows-package-manager-policies#114)

## 3. Author the community manifest

Run `wingetcreate new` with both release URLs. Save the files locally without submitting. For the proposed ID, the destination is `manifests/l/Linkwise/Modem/Preview/<V>/`. Use the schema accepted by the repository at submission time. [Community authoring guide](https://github.com/microsoft/winget-pkgs/blob/master/doc/Authoring.md)

| File | What to verify |
| --- | --- |
| `Linkwise.Modem.Preview.yaml` | Package ID, numeric version and default locale `en-US`. |
| `Linkwise.Modem.Preview.installer.yaml` | `InstallerType: inno`, `Scope: machine`, administrator elevation and `MinimumOSVersion: 10.0.22000.0`. Map WinGet `x64` to the `x86_64` asset and `arm64` to the ARM64 asset. Give each entry its own URL and SHA-256. |
| `Linkwise.Modem.Preview.locale.en-US.yaml` | Installed name and publisher, Apache-2.0 license link, project and support links, release notes, and a short description of the native preview. |

Inspect the 64-bit uninstall registry entry on both machines. The existing test expects `io.github.8r4n.linkwise.modem_is1`. Use the observed registration for WinGet’s installed-app matching and verify an in-place upgrade. Start with WinGet’s built-in Inno switches. Test both default unattended setup and fully silent setup. The installer skips the optional wizard during silent setup. Its Start menu shortcuts remain available and the installer does not add a global CLI command to `PATH`. [Installer schema](https://github.com/microsoft/winget-pkgs/blob/master/doc/manifest/schema/1.28.0/installer.md)

## 4. Qualify both Windows 11 architectures

Use a clean x64 Windows 11 client and a disposable ARM64 client or clone of the [UTM bench](../../docs/testing/utm-test-environments.md). Keep the operator’s existing station intact. Enable local manifests on the test machines, run `winget validate --manifest <directory>`, then exercise the following cases. [Microsoft’s validation guide](https://learn.microsoft.com/en-us/windows/package-manager/package/repository)

| Case | Pass condition on each architecture |
| --- | --- |
| Fresh install | `winget install --manifest <directory> --silent` picks the native EXE. A normal desktop user can initiate setup with administrator elevation. No wizard input or reboot is needed. One Installed apps entry appears. The service is stopped with manual startup under Local Service. Both commands and the installed guides work, and `linkwise-modemd.exe --simulate` succeeds from the installed directory without a radio. |
| Upgrade from direct Setup | Install an older, distinct numeric preview on the disposable client. Create a station file under `%ProgramData%\Linkwise` and record its hash and permissions. Run `winget upgrade --manifest <directory>`. Repeat for a previously stopped and a previously running service. Each retains its state, account and configuration, with one updated Installed apps entry. |
| Remove | Use WinGet to uninstall. Verify the service, event source, installed files, shortcuts and uninstall entry are gone. Verify station and profile files still have their original bytes and access controls. Keep these fixtures through removal. The [existing service test](../../tools/test-windows-station.ps1) deletes its own temporary station file. |

Keep the OS build, WinGet version, installer hash, registry values and command logs for each run. If claiming service audio reception for this release, also exercise the [documented virtual-cable fixture](../../docs/install/windows.md#verify-receive-through-vb-audio) and record the exact decoded payload separately from installation results.

## 5. Submit, verify and maintain

Open **one manifest-only PR for one version** in [microsoft/winget-pkgs](https://github.com/microsoft/winget-pkgs). Include the official release URL, architecture test results and radio-free simulation steps. Follow the [first-contributor checklist](https://github.com/microsoft/winget-pkgs/blob/master/doc/FirstContribution.md), respond to validation or reviewer findings and complete the contributor agreement if prompted.

After merge and public indexing, use a fresh client with the standard `winget` source on each architecture. Run `winget show --id Linkwise.Modem.Preview --exact --source winget` and `winget install --id Linkwise.Modem.Preview --exact --source winget`. Confirm `winget list` reports the intended ID and version. On a client with an older direct install, confirm `winget upgrade --id Linkwise.Modem.Preview --exact --source winget` finds it. Publish the verified commands in the Windows guide and on the download page.

For the next release, generate an updated manifest from the new public files, repeat the upgrade and removal tests, then submit the new version in its own PR. If a released installer is defective, publish a higher fixed version and request removal of the affected catalog entry when warranted.
