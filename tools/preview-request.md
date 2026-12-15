# Request a tested modem preview

Use this path when a reviewed GitHub pull request is the release control.
The existing [tag and manual paths](../packaging/windows/winget-release.md)
remain available. Publication creates a public prerelease and a permanent
tag. Use a fresh three-part version in `rust/Cargo.toml` for each release.

## Prerequisites

Use Git, Python 3.8 or newer and a clean copy of the reviewed `main`
commit. The Actions runner needs the merge commit, its two parents and
the request commit’s parent. The workflows fetch three levels. A release
needs the existing GitHub Actions permission to write repository contents.
The validator and build jobs have read access only.

## Procedure

1. Resolve the code reviews and inspect CI on the intended source before
   requesting publication. Confirm no release or tag uses that version.
2. On a new branch from the exact reviewed commit, add only
   `release-requests/vX.Y.Z-preview.txt`. Use a regular file with a
   single line, one trailing LF and the complete lowercase source SHA.
   For example, with Cargo version 0.1.1, run the following from the root.

   ~~~sh
   mkdir -p release-requests
   printf 'Publish v0.1.1-preview from %s\n' "$(git rev-parse HEAD)" > release-requests/v0.1.1-preview.txt
   ~~~

3. Commit that one file, open a PR to `main`, review the version and
   source, and require a successful **Check preview request** run. Use
   **Create a merge commit**. A squash or rebase cannot authorize this
   path. If the base changes, start a fresh request at the reviewed base.
4. Inspect **Modem preview packages** on the resulting merge. The workflow
   rebuilds the eight installers from the merge and requires the native,
   Fedora and WinGet validation jobs. It checks every SHA-256 sidecar,
   refuses a tag pointing elsewhere and uploads a draft before publishing.
   Confirm the public assets and the two public WinGet download checks.
   Record the actual tag, commit, package hashes, CI results and known
   limits. Verify the [download listing](../website/README.md) after the
   next website deployment.

## Validation and limits

In an isolated merge checkout, run
`python3 -B tools/preview_request.py --require --before "$(git rev-parse HEAD^1)"`.
A valid request prints `tag=vX.Y.Z-preview`. An invalid request exits
nonzero. Without `--require`, unrelated pushes produce no output and
authorize no publication. Run `python3 -B tools/test_preview_request.py`
for temporary Git fixtures. Neither command publishes anything.

This validates commit structure and content. It cannot authenticate a
reviewer or substitute for checking feedback, signatures or CI. The request
is inert on later pushes. Do not edit or delete old requests. A failed
build needs investigation before retry. If publication stops after tag
creation, check the tag target and any existing draft before recovery.
Never move a published tag. Public WinGet checks cover manifests and
downloads only. This process does not submit a package to WinGet or
confer a security certification.
