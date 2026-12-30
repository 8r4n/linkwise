# Preview release controls

15 December 2026 UTC · [Native chat #136](https://github.com/8r4n/linkwise/issues/136) · [Qualification #141](https://github.com/8r4n/linkwise/issues/141)

## Observations

The Unix installer, Windows installer, modem recovery and trace branches
landed on main through [36faf57](https://github.com/8r4n/linkwise/commit/36faf57a010b733b4fab7d18d2075779d0c5428c).
The review check and all workflows passed on each PR head. The Fedora
build included the libclang prerequisite requested in review. No preview
tag existed at the start of this trial.

Seven temporary Git tests exercised the [release request](../tools/preview-request.md).
A merge with a single new regular file, correct Cargo version and exact
base hash returned the requested tag. An unrelated push returned no
tag. Extra changes, a direct commit, a stale digest, a version mismatch,
a stacked history and a symbolic link were rejected.

The [GitHub CLI](https://cli.github.com/manual/gh_release_create) stages a
draft when creating a release with assets, then publishes after upload.
The workflow uses one invocation to avoid selecting a different draft
by tag on retry. A blank manual input cannot publish even when the
workflow is started on an existing tag. The WinGet preview description
now records that the encrypted client is included and disabled by default.

The [Unix test](2026-12-15-pq-unix-installers.md) and the
[separate provisioning test](2026-12-15-pq-separated.md) passed in succession
using the extracted Ubuntu ARM64 executable. Each working directory was
temporary. The [certificate trial](2026-12-15-pq-expiry.md) verified refusal
before validity, after expiry and during an authenticated call. The Linux
secure-transfer job now runs the live expiry test.

## Remaining checks

The new request mechanism is unexercised on GitHub until a separate
release PR passes and merges. Check the release commit, all eight published
installers and their sidecars, download validation, and the website listing.
The preview is limited to isolated evaluation with disposable identities.
The outstanding independent review and platform evidence in #141 prevent
any production or formal compliance claim.
