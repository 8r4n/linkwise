#!/usr/bin/env bash
set -euo pipefail
arch=$(uname -m)
work=$RUNNER_TEMP/stage
mkdir -p "$work"/{logs,repo,r4,out,dynamic}
(cd review/crates; sha256sum --quiet -c SHA256SUMS)
(cd review/staged; sha256sum -c SHA256SUMS)
while read -r cpu name run id sha; do
    [[ $cpu == "$arch" ]] || continue
    [[ $id =~ ^[0-9]+$ && $sha =~ ^[a-f0-9]{64}$ ]]
    echo "$cpu $name run $run artifact $id"
    gh api "repos/8r4n/linkwise/actions/artifacts/$id/zip" > "$work/input.zip"
    echo "$sha  $work/input.zip" | sha256sum -c -
    if [[ $name == linkwise ]]; then
        unzip -qj "$work/input.zip" "mock-results/linkwise-modem-0*.$arch.rpm" 'mock-results/linkwise-modem-selinux*.noarch.rpm' 'mock-results/build.log' -d "$work/r4"
    else
        unzip -qj "$work/input.zip" 'mock-results/*.noarch.rpm' 'SRPMS/*.src.rpm' -d "$work/repo"
        cmp "$work/repo/rust-$name-"[0-9]*.src.rpm review/crates/rust-"$name"/*.src.rpm
    fi
done < review/staged/inputs.txt
cd "$work"
test "$(find repo -name '*.src.rpm'|wc -l)" = 9
sha256sum repo/*.rpm r4/*.rpm > logs/packages.sha256
rm input.zip
