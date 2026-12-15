# Verify the public modem preview

Run this read-only network check after publication. It downloads eight
installers and their eight checksum files from the public Linkwise GitHub
release. It never executes an installer or opens a station profile.

## Prerequisites

Use Python 3.8 or newer, HTTPS access to the GitHub API and GitHub release
downloads, a trusted system certificate store and a private writable
directory with room for all assets. Allow up to 2 GiB at the configured
size limit. No token or third-party Python packages are needed. The tag
and full merge SHA must come from the independently reviewed release
record. Do not obtain the expected SHA from the tag being checked.

## Run

With the correct release values in the shell environment, use a new
output path under a protected directory.

~~~sh
python3 -B tools/verify_modem_preview.py "$TAG" "$RELEASE_MERGE_SHA" "$DEST"
(cd "$DEST" && sha256sum -c SHA256SUMS)
~~~

On a system with Perl Digest::SHA, use `shasum -a 256 -c SHA256SUMS`
instead. Run `python3 -B tools/test_verify_modem_preview.py` to check
the validator with local fixtures, without downloading anything.

## Results and limits

The verifier checks that the public tag points to the expected commit
both before and after downloading. It reads the release twice and requires
a stable release ID, publication date and set of required asset IDs and
metadata. Download counts can change. It checks release status, GitHub
asset origins, reported sizes, SHA-256 digests and the filename and hash
inside each sidecar. This covers the two architectures of each Windows,
macOS, Ubuntu and Fedora installer. Supplemental assets are outside the
check. Each installer must be at most 256 MiB.

Success leaves the 16 files, `preview.json` with source and digest data
and `SHA256SUMS` in a new directory. A mismatch, missing field, network
error or redirect to an unrecognized host aborts before the directory
is published. Inspect the cause and retry using a fresh destination.
Do not weaken a digest check to accommodate a stale mirror. Network
access uses unauthenticated GitHub API requests and is subject to rate
limits. Prevent competing writers in the parent directory.

These snapshots cannot detect every transient change or protect against
withdrawal after the final read. The checks detect delivery mismatches within GitHub’s trust boundary.
They cannot prove who built a binary, verify a developer signature,
determine regulatory status or establish safe installation. Use the
[package guide](../packaging/README.md) for isolated installation checks.
