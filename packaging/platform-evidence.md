# Native platform evidence

This is the 14 December 2026 inventory for [#86](https://github.com/8r4n/linkwise/issues/86),
OVR-Q-006 and OVR-Q-009. **No native target is qualified for station service.**
The table covers the six [toolchain targets](../rust-toolchain.toml). The backend
column names the intended device path in an `audio-device` build. An environment
describes the scope of the observation. Hosted runner hardware is unspecified.
Each row inherits the open checks below.

| Rust target | Environment | Backend | Evidence and demonstrated scope | Remaining gap | Operator guide | Status |
| --- | --- | --- | --- | --- | --- | --- |
| aarch64-unknown-linux-gnu | Rocky 9.9 ARM64 guest | ALSA | [Rocky bench](../docs/architecture/station-integration-status.md) installed a bench-signed RPM, started the modem with kernel loopback and exchanged attachments over virtual BW500 | Commissioned device and production signing | [Rocky](../docs/install/rocky-server.md) | unqualified |
| x86_64-unknown-linux-gnu | Ubuntu 24.04 hosted runner and Fedora 45 container | ALSA | [Package jobs](../.github/workflows/modem-packages.yml) define DEB and RPM simulation checks only | Collect matching job receipts and test each booted distribution | [Ubuntu](../docs/install/ubuntu.md) and [Fedora](../docs/install/fedora.md) | unqualified |
| aarch64-apple-darwin | Apple M4 macOS 27.2.1 host | CoreAudio | [Calibration build](../docs/testing/data/network-calibration-2026-12-13/build-manifest.json) identifies the modem binary for virtual tests | Select an input endpoint and verify capture and playback | [macOS](../docs/install/macos.md) | unqualified |
| x86_64-apple-darwin | Intel macOS hosted runner | CoreAudio | [PR 25 lab record](../lab-notes/lab-notes.tex) records a passing x64 installer job | Reproduce installation with the signed candidate and an input device | [macOS](../docs/install/macos.md) | unqualified |
| aarch64-pc-windows-msvc | Windows 11 Pro ARM64 UTM guest | WASAPI | [PR 42 lab record](../lab-notes/lab-notes.tex) documents attended WinGet install, upgrades and removal | Unattended install timed out at SmartScreen | [Windows](../docs/install/windows.md) | unqualified |
| x86_64-pc-windows-msvc | Hosted Windows runner and incomplete x64 UTM guest | WASAPI | [PR 42 lab record](../lab-notes/lab-notes.tex) documents direct installer CI only | Windows 11 client and WinGet tests incomplete | [Windows](../docs/install/windows.md) | unqualified |

## Build identity

No shared release candidate, signed package digest, rollback receipt or native
acceptance run has been selected for any row. The following SHA-256 values
identify historical artifacts only. A dash means no digest recorded here.
The Linux ARM64 digest belongs to the **unsigned** RPM before bench signing.
The [Mac calibration](../docs/testing/network-calibration.md) used local
changes in the separate network binary. The two Windows artifacts
come from the [PR 42 bench record](../lab-notes/lab-notes.tex) with
[hosted run 49067280793](https://github.com/8r4n/linkwise/actions/runs/49067280793).
That run tested head `289c0d3`. The x64 hash identifies the staged
installer, without a client test result.

| Rust target | Historical artifact | SHA-256 |
| --- | --- | --- |
| aarch64-unknown-linux-gnu | Rocky 1.rockymail RPM at e60a35c | `d5fa6d483e29528d73aa4daa7dd087d9ccc1de7cea23f7600e9ee763c675242d` |
| x86_64-unknown-linux-gnu | No selected DEB or RPM | — |
| aarch64-apple-darwin | Calibration modem at fac8c75 | `d39edd899fe5023df9cf5077d539eee4efae93221b078ea888e2cd78e7fcafb7` |
| x86_64-apple-darwin | No selected PKG | — |
| aarch64-pc-windows-msvc | Unsigned 0.1.1 EXE from PR 42 | `6c1e070835aa9d0dbf7cccdce9013aa50424d3a1c2f0f6572d9dda689386b46c` |
| x86_64-pc-windows-msvc | Staged x64 EXE from PR 42 | `f7c80915b0e5fa12228d5adb4d7fcc6a95dcca2f5e0de7819665fde3e4293859` |

## Optional encrypted chat in the 15 December preview builds

The [installer checks](../.github/workflows/modem-packages.yml) require
the experimental capability in the standard Windows, macOS, Ubuntu and
Fedora packages, with encryption off by default. The historical hashes
above predate this change. They cannot qualify these builds. Record the
CLI, provider, host and package evidence together for each target. See
the [Linux bench](../lab-notes/2026-12-15-pq-bundle.md) and
[Windows storage scope](../lab-notes/2026-12-15-pq-windows.md).
No row establishes an independently reviewed secure deployment.

## Additional bench evidence

The [11 November lab entries](../lab-notes/lab-notes.tex) record a Pat
peer-to-peer message through native ALSA in an Ubuntu guest. They also record
a missing macOS input device, a passing ARM64 socket regression on four
systems and package checks whose scope differed by OS. These runs lack a
shared signed candidate. Keep them separate from the Rocky installation,
the Mac calibration and the later Windows installer trials.

## Open checks for every target

1. Create a candidate manifest per OS version, architecture and package.
   Bind the source commit, locked dependencies, features, CI run and job,
   signed package SHA-256, signature verification, installed executable hash
   and bundled guide revision to one build. Use the [preview jobs](../.github/workflows/modem-packages.yml)
   or [Rocky workflow](../.github/workflows/rocky-server.yml) as appropriate.
   Record clean install, upgrade, removal and rollback with preserved station
   data and permissions. Keep Rocky, Fedora and Ubuntu results separate.
2. Record host or guest, service account, device, driver, channel layout and
   sample rate. Exercise [selected-device loopback](../docs/testing/utm-test-environments.md#verify-playback-through-a-native-loopback)
   and verify capture, playback, exclusive ownership, buffer pressure, device
   loss, cancellation, restart and durable byte reconciliation. Attach logs
   and expected and observed byte counts and hashes to the same candidate.
3. Replay applicable [reference-client cases](../docs/testing/vara-interoperability.md)
   on that build. Name the peer, version, direction, mode, failures and
   exclusions. Earlier virtual sessions and stock peers on other machines
   cannot qualify a candidate. WSL stays under #57. Preview tags carry no
   station, RF or certification claim.

Invalidate the affected candidate on code, dependency, feature, packaging,
signing, OS, driver or device changes. Keep historical receipts and rerun
affected checks before making any new claim. Review #50, #51, #61 and
#43–45 with #86 before promoting a row.

## Check this inventory

From the repository root with Python 3.8 or newer and its standard library, run

```sh
python3 tools/check-platform-evidence.py
python3 tools/test-platform-evidence.py
```

The offline check expects both tables in the column order above, one line
per row without embedded pipes. It compares targets with the toolchain,
checks backend names, evidence and guide paths, gaps and historical digests
against their cited files. It exits nonzero on drift. It accepts only
unqualified rows. A future promotion needs a reviewed candidate manifest
and a corresponding validation change. A pass verifies the inventory only.
It cannot authenticate artifacts, inspect remote jobs or run a device test.
