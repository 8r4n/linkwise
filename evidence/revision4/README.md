# Fedora review revision 4 verification

[Build commit](https://github.com/8r4n/linkwise/commit/b260a65b0e009b5ec67f3c7e2fa7aa5700eaea65) · [Native Actions builds](https://github.com/8r4n/linkwise/actions/runs/52058851770) · [Spec and SRPM digests](../../review/SHA256SUMS)

The pinned SRPM rebuilt in clean native Rawhide Mock roots after the builder network was disconnected. On both x86_64 and aarch64 the test names and outcomes matched both December 21 logs. Each had 268 passes, 22 ignored and no failures. The CLI and simulation checks passed. Both rpmlint runs reported zero errors and the same four warnings for cp and rm in the Fedora SELinux macros. The extracted systemd units, SELinux modules and RPM scriptlets matched across architectures. The license index and dependency declarations matched revision 3. Only the target triple differed in the two notice files.

## Live enforcing tests

The disposable aarch64 KVM guest ran Fedora Cloud 45 with Rawhide glibc 2.44.9000-11.fc46 and selinux-policy-targeted 45.34-1.fc46. The service used the packaged unit and modules at priority 200. No systemd drop-in or test policy was present. The only sound card was the guest kernel's snd-dummy card. No physical radio or sound device was attached.

| Check | Observation |
|---|---|
| Upgrade with revision 3 active | Configuration bytes survived. Systemd restarted the current executable in linkwise_modem_t. The receive-only endpoint returned ready on port 8300. |
| Two-way startup after upgrade and clean install | Both loopback sockets accepted connections. The runtime directory was mode 0700 and the lease was 0600. Both had type linkwise_modem_run_t. |
| Negative control | Port 18300 was denied by SELinux. Restoring 8300 and 8301 allowed startup again. This was the only AVC during the test. Audit reported zero lost records. |
| Final erase after both paths | The service stopped, sockets and runtime directory disappeared, modules matched the pre-install inventory and the port assignments were gone. Both /etc/linkwise and station.json returned to etc_t automatically. |
| Retained files | The nested file with a space in its name and the station configuration retained their checksums. A valid custom type survived, a local fcontext mapping was applied, and a symlink target outside the tree kept its contents and label. |

The virtual audio streams intermittently reported missing samples or device disconnects, including in two-way mode. These checks establish service startup, confinement and package lifecycle behavior. Sustained audio operation and physical radio performance remain unverified. Live SELinux checks ran only on aarch64.

[Selected test output](lifecycle.txt) includes the expected failed start in the negative control. The two RPM checksum lists cover the rebuilt outputs on [aarch64](aarch64.sha256) and [x86_64](x86_64.sha256).
