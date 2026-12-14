# Rocky server upgrade safeguards · 14 December 2026

[Issue 50](https://github.com/8r4n/linkwise/issues/50) remains open.
These checks exercise local scripts and synthetic snapshots. The
[earlier Rocky ARM64 bench results](../docs/architecture/station-integration-status.md#rocky-arm64-package-verification)
refer to a different revision.

## Findings and changes

At `f054bf7`, the assessment deployment selected the first RPM it found,
truncated `/etc/linkwise/station.json`, wrote a sample configuration and
enabled the modem. The provisioning workflow now checks for an existing
installation or station data before its guest-wide upgrade, and the guest
repeats that check before importing the bench key. Both staging and
deployment require a single regular RPM. The sample files use no-clobber
redirection. The post-reboot collection path still skips deployment.

The [RPM pre-install script](../packaging/linkwise-modem.spec) accepted
existing mail accounts by name alone. It now checks the user, group,
home, non-login shell and ownership of an existing mailbox directory. A
missing identity in the simulated upgrade caused the pre-install script
to exit with an error without calling the account creation commands.

## Offline evidence

On Linux ARM64 with Python 3.8.10, the following checks passed.

```sh
python3 tools/rocky9-vm/test-recovery.py -v
bash -n tools/rocky9-vm/assess.sh
bash -n tools/rocky9-vm/deploy-linkwise.sh
git diff --check
```

The suite passed all 13 tests. Seven exercised the package and assessment
guards with isolated shell commands. Six ran the [recovery comparator](../tools/rocky9-vm/README.md#offline-recovery-comparison)
against private temporary trees. A two-record journal passed unchanged
and after a third record was appended. Truncation, a rewritten record,
a gap, a malformed append, identity changes, altered station data, mode
drift and symlink substitution all failed. The output checks found no
fixture payloads or account IDs in diagnostics. The package guide staging
and installed-link check also passed in a temporary directory.

## Journal structure review

The original comparator accepted an arbitrary timestamp string and a
null event in a contiguous append. It now checks the calendar date,
time and zone, the event tag and the required payload fields in both
snapshots. All 16 offline tests passed, including separate negative
cases for invalid timestamps and invalid events. The valid append test
covered all nine event variants, fractional seconds and a numeric offset.

The same timestamp and event checks accepted all 4,458 journal records
read directly from the archived [station policy study](../docs/testing/station-policy-evaluation.md).
They included 3,954 held-out records, 498 development records and six
records from the failed first development run. This check covered
synthetic journal structure only. The recovered station manager must
still reopen its journal and verify the resulting state.

## Clock boundary follow-up

The comparator now checks hours 00–23 and minutes 00–59 explicitly and
validates the calendar date separately. This avoids accepting a journal
time of `24:00` through ISO parser normalization. All 17 sandbox tests
passed on Python 3.8.10, including midnight, the last nanosecond before
midnight, leap years, invalid month lengths and offset limits. A separate
sweep at zero seconds on 14 December 2026 UTC checked every two-digit
hour and minute combination. The checker accepted all 1,440 valid pairs
and rejected all 8,560 invalid pairs.

On an isolated CPython 3.14.4 ARM64 runtime the previous revision
`31a01b0` failed the malformed timestamp case. The complete baseline
run had one failure in 16 tests. An initial partial checkout omitted the
package spec, so that run was discarded and repeated with the spec.
The revised checker passed all 17 tests on the same Python 3.14.4 runtime.

## Remaining qualification

No installed account, package, service or VM was changed. The script tests
use the spec’s shell text and substitutes for account and package queries.
They cannot validate RPM expansion, transaction ordering or systemd
behavior. No production key, repository or real guest snapshot was used.

The [installed-server trial](../docs/install/rocky-server.md#preserve-an-existing-station-during-upgrade-qualification)
still needs frozen signed artifacts, approved repository trust, clean
installation, a supported upgrade, negative signature tests and a recorded
interruption and recovery. Verify SELinux enforcement, service defaults
and listener scope. Repeat the installed managed BW500 and authenticated
mail TLS trials with provider and deployment coverage evidence.
