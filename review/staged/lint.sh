#!/usr/bin/env bash
set -euo pipefail
cd /work
bash /src/staged/verify.sh
for n in hashify dasp_sample rmcp-macros hound; do
    files=(repo/rust-"$n"-devel-*.noarch.rpm repo/rust-"$n"+*-devel-*.noarch.rpm)
    mapfile -t names < <(rpm -qp --qf '%{NAME}\n' "${files[@]}")
    count=3
    if [[ $n == hound ]];then count=2;fi
    (( ${#names[@]} == count ))
    rpm -q "${names[@]}"
    rpm -V "${names[@]}"
    rpmlint --installed "${names[@]}" | tee logs/"$n".lint
    grep -F "$count packages and 0 specfiles checked; 0 errors" logs/"$n".lint
done
test -s /usr/share/cargo/registry/hashify-0.2.9/README.md
grep -F 'include_str!("../README.md")' /usr/share/cargo/registry/hashify-0.2.9/src/lib.rs
ln -s /usr/share/cargo/registry /tmp/phase1-registry
bash /src/crates/phase1/consumer.sh hashify
