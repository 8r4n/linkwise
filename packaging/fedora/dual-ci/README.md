# Rawhide 46 native review run

This branch contains the December 26 review SRPMs, with no prebuilt candidate binaries.
The workflow runs on pushes affecting this directory or its workflow on the named branch.
Each of the two native Linux architectures runs the audio, mail and MCP groups in parallel.
Within a group only the Fedora download and builder image are shared.
Each call to one in lane.sh starts a new container and Mock root with networking disabled.
Only explicitly listed predecessor RPMs enter its local repository.

The two Linkwise jobs wait for all six groups, verify the 33 binary names and hashes for
their own architecture, and compare test outcomes with December 21, registry ownership
with the native DNF transactions, and the lockfile and license inventory with the review
probe. Inspect each run directory for Mock logs, RPMs, lint, test results and hashes.
Filtered crate tests are tracked separately. The hound and mail-parser packages exclude
fixture tests. A pass does not establish SELinux runtime behavior or Fedora acceptance.

For local reproduction use a disposable native Linux VM with bash, GNU coreutils, Python 3,
Docker and network access to Fedora mirrors during preparation. From this directory set
RUNNER_TEMP to a fresh directory, RUNNER_ARCH to X64 or ARM64, and GITHUB_STEP_SUMMARY to
a writable file. Run bash lane.sh x86_64 audio (or aarch64 and mail or mcp) with a new
temporary directory per group. Merge the three results directories into incoming under
a fresh RUNNER_TEMP before running the linkwise group. The container needs SYS_ADMIN for
Mock mounts. Do not run untrusted revisions. The Rawhide builder image floats. Chroot
packages are pinned against the archived Rawhide primary metadata and checked using the
Fedora 46 signing key. If RPMs disappear from all mirrors and Koji, fetching fails closed.
