# Linkwise Fedora review, revision 4

[Spec](review/linkwise-modem.spec) · [Source RPM](review/linkwise-modem-0.1.1~preview%5E20261215.7397860-4.fc46.src.rpm) · [Checksums](review/SHA256SUMS) · [Policy guide](sources/SELinux.md)

Revision 4 keeps the 7397860 application snapshot, the vendor archive and the [license inventory process](LICENSING.md) from revision 3. The [runtime patch](sources/linkwise-runtime.patch) gives the system daemon a private runtime home for audio leases and a dedicated SELinux type. The policy package's final removal script restores active context defaults for retained configuration paths whose type has become invalid. The per-user unit is unchanged.

## Verification

Use a disposable native Fedora system with Mock, coreutils, rpm-build, cpio and diffutils. From this directory run the commands below. Mock needs network access to acquire its build dependencies. The workflow disconnects the builder before rebuilding the application.

```sh
set -euo pipefail
(cd sources && sha256sum -c SHA256SUMS)
(cd review && sha256sum -c SHA256SUMS)
root=$PWD
out=$(mktemp -d)
rpm2cpio review/*.src.rpm >"$out/input.cpio"
(cd "$out" && cpio --quiet -idm < input.cpio)
cmp review/linkwise-modem.spec "$out/linkwise-modem.spec"
(cd "$out" && sha256sum -c "$root/sources/SHA256SUMS")
mock -r "fedora-rawhide-$(uname -m)" --rebuild review/*.src.rpm
```

[Revision 4 results and lifecycle checks](evidence/revision4/README.md) are available alongside the historical revision 3 baseline in evidence/.
