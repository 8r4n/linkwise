# Fedora review of linkwise-modem

[Bugzilla 2604525](https://bugzilla.redhat.com/show_bug.cgi?id=2604525) tracks this unsigned package candidate for Fedora Rawhide. The [December 15 application snapshot](https://github.com/8r4n/linkwise/commit/7397860c25f155d8bd78f3eb72bc49a360f09408) and vendor archive are unchanged from [revision 2](https://github.com/8r4n/linkwise/tree/2f49f871b3211905d7b443e9088ff3b64e69c559). The application version is still 0.1.1 preview.

## Revision 3 downloads

[Spec](https://raw.githubusercontent.com/8r4n/linkwise/f00cc47e4b2d358e63dc124fa76588e932950ecb/review/linkwise-modem.spec) · [SRPM](https://raw.githubusercontent.com/8r4n/linkwise/f00cc47e4b2d358e63dc124fa76588e932950ecb/review/linkwise-modem-0.1.1~preview%5E20261215.7397860-3.fc46.src.rpm) · [SHA-256 manifest](https://raw.githubusercontent.com/8r4n/linkwise/f00cc47e4b2d358e63dc124fa76588e932950ecb/review/SHA256SUMS) · [All ten sources](https://github.com/8r4n/linkwise/tree/dc486cd9b004323344b5ffe2846de0b8ffe4c102/sources)

The tested file is `linkwise-modem-0.1.1~preview^20261215.7397860-3.fc46.src.rpm`. Its SHA-256 digest is `c743a0556c74781583aa89ea5ff6c7a1fef4f270eb715317d3a5d7002b39cc77`. All downloads used for testing matched the checked-in files. The unpacked SRPM matched the spec and every source digest.

## Changes since the automated Copr review

* The SELinux subpackage installs [its own guide](sources/SELinux.md) and names TCP ports 8300 and 8301 in its description. Its policy rules are unchanged.
* The main package installs a source inventory under /usr/share/licenses/linkwise-modem. The [license evidence](LICENSING.md) explains how to reproduce the inventory and trace the 6,236 paths that the earlier scan did not classify.
* The service scriptlets remain unchanged. The [spec](review/linkwise-modem.spec) contains the system and user macros. The [scriptlets in both builds](evidence/modem-scriptlets.txt) contain the matching installation, removal and upgrade operations.
* A [Rawhide dependency query](evidence/dependency-check.json) found no providers for eight required crates on either architecture. The package uses a filtered vendor archive. See the [source generation instructions](https://github.com/8r4n/linkwise/blob/d4c3e253bf8862af8d099d4be5c1f6b4e1d5a583/packaging/fedora/README.md#reproduce-the-sources).

## Verification

The [workflow](.github/workflows/fedora-review.yml) checked the same SRPM on both native hosts, installed build dependencies and disconnected the build containers from the network for the Mock rebuilds.

| Native Rawhide job | Rust tests | rpmlint across five RPMs | Record |
| --- | --- | --- | --- |
| [x86_64](https://github.com/8r4n/linkwise/actions/runs/50901115051/job/157121536215) | 268 passed, 0 failed, 22 ignored | 0 errors, 4 warnings, 30 filtered | [Checksums and tests](evidence/x86_64.json) |
| [aarch64](https://github.com/8r4n/linkwise/actions/runs/50901115051/job/157121536789) | 268 passed, 0 failed, 22 ignored | 0 errors, 4 warnings, 29 filtered | [Checksums and tests](evidence/aarch64.json) |

The [Fedora 44 compatibility check](evidence/rpmlint-2.8.json) reproduced the earlier spelling error and documentation warning on the revision 2 policy RPM. Running rpmlint 2.8.0 on both new package sets cleared those findings. This independent comparison did not rerun Copr.

The remaining warnings refer to one copy and three removal commands in [Fedora’s SELinux macro expansions](evidence/policy-scriptlets.txt). The spelling and documentation findings are absent. Neither build suppressed these checks.

The main RPM passed a fresh install, an upgrade from revision 2, CLI and simulation checks, six manual comparisons, unit file checks and removal on native ARM64 and emulated x86-64. Operator configuration survived upgrade and removal. The policy packages from both builds carried identical files. Isolated ARM64 Rawhide installations verified registration, upgrade and removal of the modules, the default file contexts and both port labels. These were offline policy stores. Enforcement, booted services, real audio and radio operation were outside this test.

## Reproduce a local check

Use a disposable Fedora host with RPM tools, cpio, diffutils, coreutils and permission to run Mock. Start at the root of this review checkout. The last command can download build dependencies.

```sh
set -euo pipefail
(cd sources && sha256sum -c SHA256SUMS)
(cd review && sha256sum -c SHA256SUMS)
(cd evidence && sha256sum -c SHA256SUMS)
root=$PWD
out=$(mktemp -d)
(cd "$out" && rpm2cpio "$root"/review/*.src.rpm | cpio --quiet -idm)
cmp review/linkwise-modem.spec "$out/linkwise-modem.spec"
(cd "$out" && sha256sum -c "$root/sources/SHA256SUMS")
mock -r "fedora-rawhide-$(uname -m)" --rebuild review/*.src.rpm
```
