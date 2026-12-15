# Windows preview · bundled chat with encryption off

15 December 2026 · [#148](https://github.com/8r4n/linkwise/issues/148) ·
[installer baseline](2026-12-15-pq-bundle.md)

## Packaging decision

Include the same experimental native chat capability in the standard
x64 and ARM64 Windows installers. No second installer, profile, key or
trust decision is provisioned. Ordinary chat starts unencrypted. A
deliberately selected enrolled strict profile demands encryption even
without the redundant flag. A failed handshake cannot opt out.
The service executable stays independent of the CLI’s versioned provider.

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

On the Linux ARM64 bench, ten Windows installer unit tests and four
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

## Native evidence still required

Run the release builds, installation and removal checks, NTFS tests and
the two-console exchanges on both Windows runners. Check the installed
pair again after upgrades. Record the native results separately from
signature validation and independent cryptographic review. The local
tests establish neither Windows runtime behavior nor cryptographic
validation of the packaged client.
