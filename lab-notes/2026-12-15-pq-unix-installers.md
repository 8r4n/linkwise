# Installed Unix chat tests

15 December 2026 UTC · [Release evidence #141](https://github.com/8r4n/linkwise/issues/141) · [Native chat #136](https://github.com/8r4n/linkwise/issues/136)

## Change under test

The previous Unix package check read the installed capability flags and ran
a plain chat. The [preview jobs](../.github/workflows/modem-packages.yml)
now require the complete [terminal test](../tools/test-pq-chat.md)
with live revocation before uninstall and upload. The Fedora container
uses an unprivileged account for the chat test. The test uses disposable
identities and virtual links. The [operator instructions](../packaging/README.md#test-encrypted-chat-in-a-unix-package)
explain the separate fixture tool and local test limits.

## Verified on the Linux ARM64 bench

The new test entry point ran the extracted client from
[Ubuntu ARM64 artifact 16845489988](https://github.com/8r4n/linkwise/actions/runs/49468189521/artifacts/16845489988)
with the isolated Ubuntu 24.04 loader and libraries described in the
[previous trial](https://github.com/8r4n/linkwise/blob/6a67aed6720fff1333694815db69a50854817d01/lab-notes/2026-12-15-pq-cohort.md). Its CLI SHA-256 was
`9b47fdc3b05a98c099762748fac804bb8425867fb3ac3af28c80987979950cf9`.
The fixture used the existing OpenSSL 3.5.10 tool.

Plain v2 passed first. Both strict calls passed with 13,977 caller and
10,383 responder DATA bytes apiece. The test accepted signed receipts and
the 8,192-byte proof, rejected the 8,193-byte proof, withheld the final
fragment, rejected unrelated trust and unsigned traffic, and exercised
key retirement and replacement. Revoking the connected peer closed
the session. Restart and rollback preserved the revocation.

Five package tests and nineteen Windows installer tests passed. An
independent archive download matched the script's SHA-256 and contained
the four selected Configure targets. Shell syntax and workflow YAML
checks passed.

## Pending native evidence

The local run used an extracted client. It exercised neither the new source
builder nor an actual install and removal. Record the six native package
jobs, including the Fedora account change and both macOS architectures,
before claiming platform coverage. No production or FIPS approval follows
from a passing loopback test.
