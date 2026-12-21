# Linkwise Fedora review files

This branch holds the unsigned Fedora Rawhide review candidate for the Linkwise HF modem. It is separate from the [upstream code](https://github.com/8r4n/linkwise) and historical 0.1.0 downloads.

## Revision 2 of the 0.1.1 preview

The [packaging merge](https://github.com/8r4n/linkwise/commit/d4c3e253bf8862af8d099d4be5c1f6b4e1d5a583) selects the [December 15 application snapshot](https://github.com/8r4n/linkwise/commit/7397860c25f155d8bd78f3eb72bc49a360f09408). Revision 2 adds immutable URLs for all eight source inputs and updates the release and changelog. The application, vendor archive and supporting inputs are unchanged from revision 1.

- [Spec](review/linkwise-modem.spec) and [source RPM](review/linkwise-modem-0.1.1~preview%5E20261215.7397860-2.fc46.src.rpm) with [SHA-256 checksums](review/SHA256SUMS).
- [Source inputs](sources/) and their [checksums](sources/SHA256SUMS) are pinned at commit `c0ed5b1cec8eaec331e87c10c9951988f84ab12b`.
- [Reproduction instructions](https://github.com/8r4n/linkwise/blob/d4c3e253bf8862af8d099d4be5c1f6b4e1d5a583/packaging/fedora/README.md#reproduce-the-sources) cover source generation using the pinned lockfile and filtered Rust dependencies. The spec in this review directory carries revision 2.

## Check a local copy

Run the following from a checkout of this branch in a disposable Fedora environment with RPM tools, cpio, diffutils, coreutils and Mock. Choose the appropriate native architecture for the Mock root. Use a clean working directory and ensure the account can use Mock.

```bash
set -euo pipefail
(cd sources && sha256sum -c SHA256SUMS)
(cd review && sha256sum -c SHA256SUMS)
root=$PWD
out=$(mktemp -d)
(cd "$out" && rpm2cpio "$root"/review/*.src.rpm | cpio -idm)
cmp review/linkwise-modem.spec "$out/linkwise-modem.spec"
(cd "$out" && sha256sum -c "$root/sources/SHA256SUMS")
mock -r "fedora-rawhide-$(uname -m)" --rebuild review/*.src.rpm
```

The [review workflow](.github/workflows/fedora-review.yml) checks both native architectures. It installs build dependencies, disconnects the build container from external networking, rebuilds the same SRPM in Mock and runs rpmlint on the source and binary RPMs.

## Review downloads

[Spec](https://raw.githubusercontent.com/8r4n/linkwise/e1baf2e745582c399b62622ec9efcbca4e46732f/review/linkwise-modem.spec) · [SRPM](https://raw.githubusercontent.com/8r4n/linkwise/e1baf2e745582c399b62622ec9efcbca4e46732f/review/linkwise-modem-0.1.1~preview%5E20261215.7397860-2.fc46.src.rpm) · [SHA-256](https://raw.githubusercontent.com/8r4n/linkwise/e1baf2e745582c399b62622ec9efcbca4e46732f/review/SHA256SUMS)

All three URLs were downloaded without authentication. The SRPM digest checked successfully and all nine extracted members matched the spec and eight published inputs byte for byte.

## Results for December 21, 2026

| Native Rawhide job | Rust tests | rpmlint across five RPMs | Verification record |
| --- | --- | --- | --- |
| [x86_64](https://github.com/8r4n/linkwise/actions/runs/50867399162/job/157004984538) | 268 passed, 0 failed, 22 ignored | 0 errors, 6 warnings | [x86_64](evidence/x86_64.json) |
| [aarch64](https://github.com/8r4n/linkwise/actions/runs/50867399162/job/157004984753) | 268 passed, 0 failed, 22 ignored | 0 errors, 6 warnings | [aarch64](evidence/aarch64.json) |

Both clean Mock builds used the exact public SRPM. Revision 2 removed the two local filename warnings. Four warnings cover commands emitted by the SELinux package macros. The remaining two cover the spelling of “loopback” and lack of standalone policy documentation.

The [dependency check](evidence/dependency-check.json) found eight missing Rust providers on both architectures. The filtered vendor archive enables offline builds. Fedora Cargo macros record bundled crates. The spec checks the target license set and installs attribution files for linked code. Recheck the provider inventory when revising this package.

Separate main RPM tests ran in isolated Fedora filesystems on native ARM64 and emulated x86_64. Fresh installation, upgrade from the December 11 revision 5 of 0.1.0, CLI streams, simulation and removal passed. All six installed manuals matched the source and a synthetic station configuration survived the upgrade and removal. Both service unit files were present. We inspected the policy RPM separately. Booted service activation, SELinux enforcement and physical radio operation remain untested for this candidate.
