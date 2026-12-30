# Windows chat installer results

15 December 2026 UTC · [Native support #148](https://github.com/8r4n/linkwise/issues/148) · [Release review #136](https://github.com/8r4n/linkwise/issues/136)

Both Windows jobs in [run 49477965363](https://github.com/8r4n/linkwise/actions/runs/49477965363)
passed at [6a8d986](https://github.com/8r4n/linkwise/commit/6a8d9868a60ca82e1cf335f713345b882d3dfab8).
The 0.1.1 preview included the provider on both architectures. Encryption
was off by default. The tests used disposable identities and virtual
connections. No radio or operational key was involved.

| Native runner | Job | Setup and removal cases | Storage tests |
| --- | --- | --- | --- |
| Windows 11 Enterprise ARM64, build 26200 | [152315667943](https://github.com/8r4n/linkwise/actions/runs/49477965363/job/152315667943) | 4 of 4 | 4 of 4 |
| Windows Server 2025 Datacenter x64, build 26100 | [152315667913](https://github.com/8r4n/linkwise/actions/runs/49477965363/job/152315667913) | 4 of 4 | 4 of 4 |

## Installed clients

Each [two-console test](https://github.com/8r4n/linkwise/blob/6a8d9868a60ca82e1cf335f713345b882d3dfab8/tools/test-pq-windows.md)
first verified ordinary plaintext v2 chat. The strict profiles then
exchanged encrypted text and signed receipts in both directions. Each
call reported 13,977 caller bytes and 10,383 responder bytes. Proof
checks and shutdown passed. Local and peer revocation survived restart
and an attempted rollback of the revocation list. The ARM64 job also
reported a successful installed provider self-test.

The [storage tests](https://github.com/8r4n/linkwise/blob/6a8d9868a60ca82e1cf335f713345b882d3dfab8/rust/src/pki/trust/windows_tests.rs)
covered locked and failed updates, malformed or exposed records, ownership,
permissions, nonlocal paths and directory junctions. The earlier x64
console failures remain in the [development record](https://github.com/8r4n/linkwise/blob/6a8d9868a60ca82e1cf335f713345b882d3dfab8/lab-notes/2026-12-15-pq-windows.md).
A passing rerun after bounding reattachment retries gives no estimate
of how often the underlying console error occurs.

## Direct setup

I checked both lifecycle archives against their GitHub digests and
read each suite result, lifecycle record and installed capability log.
On each architecture, default and silent fresh installs passed. Upgrades
from the earlier direct installer passed with the service running and
stopped. The before and after fixtures matched across all eight removals.
All eight installed clients reported `experimental_pq_chat=true`,
`encryption_default=false` and `strict_profile_requires_encryption=true`.
The upgrade cases verified installed capabilities. The two-console
exchanges ran during the package smoke tests.

| Evidence | SHA-256 |
| --- | --- |
| [ARM64 installer payload](https://github.com/8r4n/linkwise/actions/runs/49477965363/artifacts/16851761457) | `942caea309bb2f19f1bc7de080104d45e4c5dc6a86966daad3e0b1b0e4a261b3` |
| [x64 installer payload](https://github.com/8r4n/linkwise/actions/runs/49477965363/artifacts/16851326944) | `220aa8e48bdbfff7c42571e497e1517c12097d832169c936f6c6e9025ab8d58c` |
| [ARM64 lifecycle ZIP](https://github.com/8r4n/linkwise/actions/runs/49477965363/artifacts/16851462141) | `4b66e98f1bccb15011bce702315eb93d1b0199499a6a85ba8e0f96c6ef083262` |
| [x64 lifecycle ZIP](https://github.com/8r4n/linkwise/actions/runs/49477965363/artifacts/16851596626) | `4bc7b3ca64f2c8fc4566ded1ffa3a47460656f9a2175bb3d8445609b2e348cbe` |

## Scope of the result

The installed executables and provider DLLs were unsigned. ARM64 used
`crypto.dll` and x64 used `aws_lc_fips_0_14_4_crypto.dll`. Both jobs
ran elevated. Desktop x64, interactive WinGet, independent account
isolation and signing remain open under [#148](https://github.com/8r4n/linkwise/issues/148).
The results support an isolated preview. Independent security review
and the applicable compliance decision remain open under
[#141](https://github.com/8r4n/linkwise/issues/141) and [#136](https://github.com/8r4n/linkwise/issues/136).
No FIPS validation or production approval follows from this run.
