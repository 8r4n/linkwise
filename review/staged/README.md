# Fedora staged integration for Linkwise 0.1.1

This branch tests the pinned modem profile at [7397860](https://github.com/8r4n/linkwise/commit/7397860c25f155d8bd78f3eb72bc49a360f09408) against the nine crate review builds. The [submitted revision 4](https://bugzilla.redhat.com/show_bug.cgi?id=2604525#c6) remains available separately. The experimental release `4~stage1` sorts below revision 4 and carries its runtime patch, unit files and policy.

## Reproduce the checks

Use GitHub Actions runners with Ubuntu 24.04, Docker, Bash, GitHub CLI, unzip and read access to Actions artifacts. Match the branch filter in each workflow to your test branch before pushing. The jobs use push events and path filters. Keep temporary download credentials out of logs. The artifact IDs are time-limited. For expired artifacts, use a previously verified archive with the same digest or perform new builds and explicitly review and update the pins.

1. [Installed checks and Mock](../../.github/workflows/fedora-staged.yml) use [input pins](inputs.txt) in architecture, crate, run ID, artifact ID and SHA-256 order. The fetch step verifies every downloaded ZIP and compares all nine source RPMs with [the review copies](../crates). Claxon uses the approved recipe. The temporary RPM repository contains the matching architecture's review artifacts. The Mock job installs generated requirements, disconnects Docker networking and rebuilds the checked-in SRPM with audio-device enabled. The independent lint job installs 11 subpackages with documentation disabled, verifies them with RPM and installed-mode rpmlint, and compiles an offline Hashify consumer.
2. [Payload checks](../../.github/workflows/fedora-staged-payload.yml) take [artifact pins](payload/builds.txt) from the staged build. Update these after rebuilding. In an offline Rawhide container the job extracts the main and policy RPMs, checks the six manuals, license files and units, runs the simulator and compares the MCP handshake, tool inventory and simulated radio state with [the baseline](payload/baseline-stdio.json).
3. [Live lifecycle](../../.github/workflows/fedora-staged-vm.yml) uses two profiles. Set the workflow variable `PROFILE` to `review` for the **submitted** RPMs from [revision 3](https://github.com/8r4n/linkwise/actions/runs/50901115051) and [revision 4](https://github.com/8r4n/linkwise/actions/runs/52058851770). Use the workflow only on disposable runners. It boots fresh Fedora Cloud 45 disks with matching signed kernel modules, Rawhide runtime libraries and targeted SELinux policy. The guest has no network or physical sound device. With no KVM support the ARM runner uses software emulation and allows 600 seconds for guest disk discovery. The service units remain unchanged. Only the guest runs [guest.sh](vm/guest.sh). In review mode it installs revision 3, upgrades to 4, removes it, installs 4 again and removes it. The default workflow setting, `staged`, installs the exact staged binary and policy pair pinned in [builds.txt](payload/builds.txt), runs the simulator and removes both packages. Both profiles check the confined system service, an ordinary user's systemd manager, retained configuration labels and audit events. The virtual sound device exercises service startup. It cannot establish physical audio or RF performance.

## Rebuild the experimental source RPM

Use Fedora with rpm-build, cargo-rpm-macros, rust2rpm-helper, selinux-policy-devel, systemd-rpm-macros, patch and cpio. Start in this directory. The source RPM contains the pinned upstream archive, notices, documentation, helper and patches. The [manifest](sources.sha256) covers those inputs. The Linux profile filters foreign dependencies and drops optional dependencies outside the modem profile. Do not enable unrelated optional features against that reduced manifest.

```bash
set -euo pipefail
sha256sum -c SHA256SUMS
top=$(mktemp -d)
mkdir -p "$top"/{SOURCES,SPECS,SRPMS}
rpm2cpio ./*.src.rpm | (cd "$top/SOURCES" && cpio --quiet -id)
cmp linkwise-modem.spec "$top/SOURCES/linkwise-modem.spec"
mv "$top/SOURCES/linkwise-modem.spec" "$top/SPECS/"
(cd "$top/SOURCES" && sha256sum -c -) < sources.sha256
rpmbuild -bs --define "_topdir $top" "$top/SPECS/linkwise-modem.spec"
```

Header metadata may differ on regeneration. Both native jobs use the same [pinned input](SHA256SUMS). The source RPM that Mock writes into its output directory may have a different checksum. Keep the two separate when reporting provenance.

## Evidence for reviewers

| Check | x86_64 | aarch64 |
|---|---|---|
| Installed crate audit | [Job](https://github.com/8r4n/linkwise/actions/runs/53171574429/job/164654716056) | [Job](https://github.com/8r4n/linkwise/actions/runs/53171574429/job/164654715817) |
| Staged Mock build | [Job](https://github.com/8r4n/linkwise/actions/runs/53171574429/job/164654716015) | [Job](https://github.com/8r4n/linkwise/actions/runs/53171574429/job/164654716147) |
| Offline payload | [Job](https://github.com/8r4n/linkwise/actions/runs/53173403295/job/164660454834) | [Job](https://github.com/8r4n/linkwise/actions/runs/53173403295/job/164660455143) |
| Review lifecycle | [Job](https://github.com/8r4n/linkwise/actions/runs/53174119109/job/164662689413) | [Job](https://github.com/8r4n/linkwise/actions/runs/53174119109/job/164662689698) |
| Staged installation | [Job](https://github.com/8r4n/linkwise/actions/runs/53174894037/job/164665140614) | [Job](https://github.com/8r4n/linkwise/actions/runs/53174894037/job/164665140857) |
| RPM hashes, providers, test totals, MCP and lint | [Summary](evidence/x86_64.json) | [Summary](evidence/aarch64.json) |

The [test outcomes](evidence/out.tests), [registry inventory](evidence/LICENSE.sources.tsv) and [linked license summary](evidence/LICENSE.dependencies) matched on both runners. The registry includes build and test dependencies. A zero in the linked column does not imply that a crate was unused.

## Review findings

- [Installed RPM checks and staged builds](https://github.com/8r4n/linkwise/actions/runs/53171574429) passed on both architectures. The 268 passing and 22 ignored tests match the revision 4 names and outcomes. The generated index contains 124 registry entries. The license declarations and file-level grants were checked during the offline build. Hashify reads README.md via include_str! and its downstream consumer passed with RPM documentation excluded. Retain it as source. This explains the single no-documentation warning. The other three installed crate checks reported no warnings.
- [Packaged binary checks](https://github.com/8r4n/linkwise/actions/runs/53173403295) passed with 20 MCP tools, simulated radio state OK and PTT off. The system and user unit hashes and both policy file hashes matched the submitted revision 4 on each architecture. Systemd helper calls for install, removal and restart marking were present for both scopes. The expanded RPM scriptlets matched revision 4. Four cp/rm warnings from the Fedora SELinux macros remain on each architecture. RPM lint reported zero errors.
- This is a staged dependency test. A clean build using only standard Rawhide repositories is still required once all providers are available. No vendored archive is part of the experimental SRPM.

## Live results on January 1, 2027

Both [review lifecycle jobs](https://github.com/8r4n/linkwise/actions/runs/53174119109) and both [staged installation jobs](https://github.com/8r4n/linkwise/actions/runs/53174894037) passed. The [artifact verification record](evidence/verified.txt) covers all ten jobs across the four successful workflows. The x86_64 guest used KVM and the aarch64 guest used QEMU software emulation on a native ARM runner. The Mock builds ran natively on both. Separate aarch64 KVM runs reproduced both lifecycle results.

The system and ordinary-user services started and listened on loopback. The user service remained active across the reviewed upgrade. Both services were inactive after removal, the modules were gone, retained configuration files matched their original contents and system configuration labels verified. The audit checks reported no AVCs, SELinux errors or lost records during the transactions. These results support retaining the existing user-unit scriptlets in response to the [review service warning](https://bugzilla.redhat.com/show_bug.cgi?id=2604525#c8).

Earlier attempts exposed an invalid DNF architecture argument, overflow with an unpaced ALSA null device, missing sound modules and a disk discovery timeout under emulation. The successful runs used the paced snd-dummy driver and its dependencies from the matching signed Fedora kernel package. The emulated guests allowed more time for boot device discovery. No Linkwise service timeout or SELinux rule was relaxed.
