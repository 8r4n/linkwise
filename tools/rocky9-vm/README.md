# Rocky Linux 9 ARM64 assessment VM

Use an Apple silicon Mac with UTM installed in `~/Applications`, Python 3,
Docker with ARM64 support, and at least 16 GiB of available host space. The
guest uses a 32 GiB sparse disk, 4 GiB of RAM, two vCPUs, and loopback TCP
ports 2224 for SSH and 2234 for serial. The VM bundle and evidence directory
must be new for creation. UTM uses its local configuration approval and
registration UI if prompted.

Run from the repository root. The installer shuts down when it finishes, so
run the first-boot phase from a second terminal or after creation returns.

```sh
tools/rocky9-vm/create.sh
tools/rocky9-vm/after-install.sh
evidence="$HOME/Virtual Machines/Linkwise Rocky9 Evidence"
tools/rocky9-vm/fetch-stig.sh "$evidence"
tools/rocky9-vm/build-rpm.sh a2d01b73a88c0968995b767001684ad0f533fddc "$evidence" assessment
tools/rocky9-vm/assess.sh
```

Creation verifies the pinned boot ISO and the PXE kernel and initramfs. The
Kickstart sets up LUKS2 and encrypted data volumes. The guest repositories
are rolling Rocky 9 mirrors, so record the resulting package inventory with
each run. The build container pins the Rocky image and Rust toolchain. RPM
signing uses a disposable bench key whose public portion supplies the test
trust anchor. Use a release signer for distributable packages.

The evidence directory is private and contains the disk passphrase, SSH
material, administrator credential and serial logs. The private Kickstart
and its OEMDRV image also contain credentials. Detach the image after
installation. Keep generated media and credentials outside Git. The serial
scripts use the per-VM passphrase from the evidence directory. For manual
unlock, read the passphrase from that directory on the host.

The FIPS boot UUID is set during installation. On a prior guest missing this
setting, pass its /boot filesystem UUID as the second argument to
`recovery-grub.py` during GRUB startup. After boot use
`grubby --update-kernel=ALL --args="boot=UUID=<boot-filesystem-uuid> audit_backlog_limit=8192"`
to persist the repair. Run `reboot.sh` to verify a cold boot and SSH access.

`assess.sh` captures both benchmarks, deploys Linkwise, applies scoped
hardening, preserves the original and selected OpenSCAP-generated fix scripts,
and verifies service operation on the hardened guest. Use
`assess.sh post-reboot` on an already staged guest to collect a fresh scan,
package inventory, service verification and ALSA receive test. Review the
findings in the [assessment](../../docs/architecture/niap-rocky9-assessment.md).

The assessment uses the full, unmodified Rocky Security Guide STIG profile.
The original DISA RHEL scan is retained as reference evidence. Record
Rocky-specific substitutions and manual checks in the
[disposition register](../../docs/architecture/niap-rocky-stig-findings.md).

For the two-way mail deployment, see the [Rocky server guide](../../docs/install/rocky-server.md).

## Clean guest safeguards

Run the assessment workflow only on a new guest. Before package or service
changes, `assess.sh` runs the deployment helper’s `--check-clean` preflight.
It stops if the RPM query fails, Linkwise is installed, or a station,
mail or loopback configuration path already exists. Deployment repeats the
check before importing the bench key and refuses multiple or symlinked RPMs.
The existing `post-reboot` collection path skips provisioning. See the
[server upgrade instructions](../../docs/install/rocky-server.md#preserve-an-existing-station-during-upgrade-qualification)
for the separate installed-server trial.

## Offline recovery comparison

Use `check-recovery.py` with Python 3.8 or later on Linux. Supply two private,
read-only guest filesystem snapshots taken with station writes quiesced.
The first must precede the attempted upgrade and the second must follow
recovery. Include any separate mounts at their guest paths. Preserve
numeric owners, group IDs and modes. The reader needs access to the files
in both trees. Keep snapshots private because they can contain station
records, credentials and mail. The utility neither mounts nor changes them.

Run from the repository root. Substitute the two mount points and the
absolute *guest* path of the station manager’s `LINKWISE_OLM_CONFIG`.

```sh
python3 tools/rocky9-vm/check-recovery.py /mnt/before /mnt/recovered \
  --profile /srv/station/profile.json
```

The tool compares the local `linkwise-mail` UID, primary GID, home, shell and
named group’s member list in `/etc/passwd` and `/etc/group`. It checks file ownership,
mode and SHA-256 for `/etc/linkwise/station.json`, the manager profile and
each pre-existing journal record. It resolves `journal_dir` beside the profile
or from the guest root, compares journal directory ownership and mode, and
allows additional contiguous version 1 records. A valid fixture has at
least one record and numbered files beginning at `00000000000000000001.json`.
Both snapshots must contain timezone-aware RFC 3339 journal timestamps.
The checker accepts fractional seconds, including Chrono’s nanosecond
precision, and validates the station manager’s event tags and required
payload fields. The `released_on_restart` event carries no payload.
The checker rejects paths containing `..`, symlinks in protected guest
paths, duplicate JSON fields, sequence gaps and a missing or changed prefix.
Only counts and short diagnostics are printed. Exit 0 indicates a matching
comparison, 1 a failure or unreadable input and 2 invalid arguments.

The comparison covers local identities, file preservation and journal
structure. It does not deserialize every nested Rust type. Reopen the
journal with the recovered station manager on the isolated guest to check
full compatibility. The comparison cannot
prove the cause of a restart, production trust, correct event semantics,
retrieval of mail, SELinux confinement or live listener behavior. Check
those separately on the recovered test guest. Do not substitute the
receive-only assessment for installed-server evidence.

Run the sandbox regression tests on Linux with Python 3.8+, Bash and
`/bin/sh`. No RPM tools, network access, root privileges or live guest are
needed. The tests run the spec’s pre-install shell body with stub account
tools and exercise preflight against temporary paths. They compare synthetic
snapshots and verify accepted and rejected cases, including output privacy.
A successful run reports `OK`. This does not exercise RPM macro expansion
or an actual package transaction.

```sh
python3 tools/rocky9-vm/test-recovery.py -v
```
