# Windows preview · bundled chat with encryption off

15 December 2026 · [#148](https://github.com/8r4n/linkwise/issues/148) ·
[installer baseline](2026-12-15-pq-bundle.md)

## Packaging decision

Include the same experimental native chat capability in the standard
x64 and ARM64 Windows installers. No second installer, profile, key or
trust decision is provisioned. Ordinary chat starts unencrypted. A
deliberately selected enrolled strict profile demands encryption even
without the redundant flag. A failed handshake cannot opt out.
The service executable stays independent of the CLI’s provider.

The [provider guide](../packaging/windows/chat-provider.md) documents
the release build, DLL inventory, signing order and checks after
installation. The [Windows bench](../tools/test-pq-windows.md) uses a
disposable CA outside the installer. The storage implementation checks
a private path on a local fixed NTFS volume, retains directory handles,
checks owner and access, serializes updates and replaces flushed state.
The launcher, local user, parent directories and clock must be trusted.
An attacker controlling that account or restoring an entire volume
can defeat local state protection.

## Console qualification

The installed client check now drives two hidden Windows consoles from
a detached controller. Only the modem notices and relay are simulated.
The default case requires literal probe text on the caller’s DATA stream
and v2 traffic without v3 in either direction. The strict case selects
enrolled profiles without the encryption flag and reverses calling roles
in a fresh session. It checks v3 framing, signed messages, receipts and
proof rejection after revocation. The revocation check runs after hangup.

## Verified locally

On the Linux ARM64 bench, thirteen Windows installer unit tests and four
package tests passed. Both Windows architectures produced dependency
notices from the locked graph. These tests cover the staged guide links,
provider selection, signing order and refusal of inconsistent artifacts.
The isolated Windows storage module and its four regression tests passed
cross-target type checking and strict Clippy for both MSVC architectures.
Two ARM64 preview clients running in Linux pseudoterminals passed the
shared `--plain-only` check. The relay saw the clear probe and v2 in both
directions with no v3 records. Mocked Win32 calls checked structure
sizes, Unicode input, screen reads and balanced console attachment.
No station identity, physical modem or radio was involved.

## First native run

The [ARM64 job](https://github.com/8r4n/linkwise/actions/runs/49467685112/job/152281892604)
stopped at the staged capability probe. The provider failed its integrity
test. The [upstream fix](https://github.com/aws/aws-lc/pull/3013) describes
a Windows ARM64 two-link failure that could account for this symptom.
The job did not isolate the precise cause. The next build tests a pinned
AWS-LC 5.17.0 installation with its own DLL self-test, the Rust startup
check and the same staged and installed probes. Local stand-ins verify
the new provenance, binding and architecture gates.

The [x64 job](https://github.com/8r4n/linkwise/actions/runs/49467685112/job/152281892678)
reached the installed enrollment test, where strict storage rejected the
fixture’s access control list. The log did not identify the rejected
object. The retest creates a fresh test directory atomically with the
token user as owner and a protected, user-only access list. A missing
enrollment must now return the precise expected diagnostic. The native
tests run before the installer test. Both builds still require retests.

## ARM64 provider retest

The [second ARM64 build](https://github.com/8r4n/linkwise/actions/runs/49471938829/job/152297490558)
passed the pinned provider’s upstream self-test, linked the CLI, checked
the staged capability report and built Setup. Dumpbin listed
`VCRUNTIME140.dll`. All four Rust tests then stopped while provisioning
their temporary directories. Windows returned access denied (5) from
`SetSecurityInfo`. The installed client check did not run. Subsequent CI
collects both native storage and installed-client results before allowing
an upload. Both must pass.

The next fixture creates a fresh directory with the required permissions
in one step. Negative cases create a separate exposed directory and
recreate a test record with exactly one extra access entry. No existing
object needs an ownership change. Isolated MSVC checks and Clippy passed
for both targets. The production storage policy is unchanged.

## Native test DLL lookup

The [x64 job](https://github.com/8r4n/linkwise/actions/runs/49471938829/job/152297490629)
built Setup and included `aws_lc_fips_0_14_4_crypto.dll`. The subsequent
PowerShell wildcard lookup found no DLL for the Rust test binary.
The revised native test uses an explicit copy of the final staged module
after validating its hash against the package manifest. A regression
changes the original build output and verifies that only the staged
bytes are copied. It also rejects a changed stage and a pre-existing
test directory.

## ARM64 installed-client evidence

The [ARM64 job at ff425d0](https://github.com/8r4n/linkwise/actions/runs/49474128234/job/152302959478)
built and installed the standard preview. Two fresh Windows consoles
passed the unencrypted v2 control. Both strict calling roles completed
the encrypted handshake, signed text, receipts, offline proof checks
and shutdown. Each direction reported 13,977 caller bytes and 10,383
responder bytes. Revocation persisted after restart and attempted list
rollback. The installed package smoke test passed.

Three native storage tests passed, including locked replacement, exposed
records and ownership checks. The fourth failed before it could exercise
the protection. Windows rejected the fixture command `mklink /J alias real`.
CI correctly withheld the package. This result establishes no positive
junction test. The [x64 job on that revision](https://github.com/8r4n/linkwise/actions/runs/49474128234/job/152302959810)
still used the previous DLL search.

The next test uses Windows PowerShell to create a junction with absolute
paths in a fresh temporary directory. Before testing rejection, it checks
the junction type and verifies that both the link and its nested child
resolve to the intended private directories. MSVC cross-checks and
Clippy passed on both architectures. Native evidence is pending.

## x64 junction and console retest

The [native x64 run](https://github.com/8r4n/linkwise/actions/runs/49476292670/job/152310169868)
passed all four NTFS tests including the direct and nested junctions.
The installed plaintext control also passed. During strict chat, the
test controller failed to reattach to its own live console with Windows
error 1 while waiting for the receipt queue. An
[earlier x64 run](https://github.com/8r4n/linkwise/actions/runs/49474468570/job/152304143120)
had the same attachment failure while waiting for a reply acknowledgment.
Neither trial earns a successful exchange.

The driver now retries only attachment errors 1 and 6 within the
original five seconds. It checks liveness before each attempt. Five
mocked tests cover reattachment, denial, process exit, deadline and
a failed input write. None repeats an input operation. All 19 installer,
four package and 14 WinGet unit tests passed on the Linux host.

## Native evidence still required

Run the release builds, installation and removal checks, NTFS tests and
the two-console exchanges on both Windows runners. Check the installed
pair again after upgrades. Record the native results separately from
signature validation and independent cryptographic review. The local
tests establish neither Windows runtime behavior nor cryptographic
validation of the packaged client.
