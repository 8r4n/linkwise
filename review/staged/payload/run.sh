#!/bin/bash
set -euo pipefail
arch=$(uname -m)
src="$PWD/review/staged"
read -r id sha < <(awk -v a="$arch" '$1==a {print $2,$3}' "$src/payload/builds.txt")
mkdir -p "$RUNNER_TEMP/check/report"
cd "$RUNNER_TEMP/check"
gh api "repos/8r4n/linkwise/actions/artifacts/$id/zip" > binaries.zip
unset GH_TOKEN
echo "$sha  binaries.zip" | sha256sum -c -
unzip -q binaries.zip 'out/linkwise-modem-0*.rpm' 'out/linkwise-modem-selinux-*.rpm' 'logs/*'
sha256sum out/*.rpm >report/rpms.sha256
docker build -t runtime - <<'DOCKER'
FROM quay.io/fedora/fedora:rawhide
RUN dnf install -y cpio diffutils rpm python3 alsa-lib tar gzip && dnf clean all
DOCKER
docker run --rm --network none -u "$(id -u):$(id -g)" -v "$PWD:/check" -w /check -v "$src:/src:ro" runtime bash -euo pipefail -c '
    arch=$(uname -m)
    rpm --define "_pkgverify_level digest" -K out/*.rpm
    bash /src/payload/check-payload.sh out/linkwise-modem-0*."$arch".rpm out/linkwise-modem-selinux-*.noarch.rpm extracted
    cmp extracted/stdio.json /src/payload/baseline-stdio.json
    cp extracted/{stdio.json,simulation.txt,*.scriptlets} report/
    cmp report/modem.scriptlets logs/r4.scripts
    cmp report/policy.scriptlets logs/r4.policy
    cmp extracted/usr/share/licenses/linkwise-modem/LICENSE.sources.tsv logs/LICENSE.sources.tsv
    rpm -qpR out/linkwise-modem-0*."$arch".rpm > report/requires.txt
    grep -F libasound report/requires.txt
    grep -F linkwise-modem-selinux report/requires.txt
    sha256sum extracted/usr/lib/systemd/{system,user}/linkwise-modem.service extracted/usr/share/selinux/packages/linkwise-modem/* >report/units-policy.sha256
' 2>&1|tee report/check.log
