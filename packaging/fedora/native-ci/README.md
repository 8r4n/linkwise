# Fedora native x86_64 verification

This branch tests the December 26, 2026 snapshot of the Linkwise 7397860 application SRPM, release 3~native2. The [workflow](../../../.github/workflows/fedora-native-x86.yml) runs only on pushes affecting this experiment on its dedicated branch. The trial RPMs are unsigned. There is no release or deployment step.

The inputs reproduce the offline kit used for ARM with an x86_64 RPM subset. The nine locally built crate candidates supply 33 noarch source and feature RPMs. Audio samples and the mail fixture corpus are excluded. checks.tar.gz contains the original kit manifest, Mock recipe, audit helpers, transaction, baseline test outcomes and signature logs. The two repodata parts contain the local Fedora repository indexes. arm.lock and arm.tsv are the lockfile and source inventory from the ARM build.

To repeat, use a disposable native x86_64 Ubuntu host with Docker, GNU tools, Python 3.11 or newer and internet access for staging. Run the following from this directory with a fresh working area.

```bash
set -euo pipefail
work=$(mktemp -d)
mkdir "$work/results"
bash prepare.sh "$work/kit"
docker build --pull --build-arg "BUILDER_UID=$(id -u)" -t linkwise-native - < Dockerfile
docker run --rm --network none --cap-add SYS_ADMIN --security-opt apparmor=unconfined \
    -v "$PWD:/ci:ro" -v "$work/kit:/kit:ro" -v "$work/results:/work" \
    linkwise-native bash /ci/build.sh
```

Preparation restores packages by SHA-256 from Fedora mirrors or the signed Koji build paths. A missing pinned RPM stops preparation. Mock checks Fedora signatures using the Fedora 46 key. Local packages are verified by hash. All Mock steps run inside the disconnected container. The job compares named Rust tests, CLI and simulated MCP behavior, license inventory and the installed registry. No physical devices, live SELinux enforcement or production services are involved. Save the workflow artifact before it expires.
