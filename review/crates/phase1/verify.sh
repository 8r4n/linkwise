#!/usr/bin/env bash
# Run in the network-disconnected build container. The reviewed SRPM directory
# is mounted at /source and Mock's result directory at /results.
set -euo pipefail
crate=$1
case "$crate" in
    hashify) expected="1 1" ;;
    dasp_sample) expected="180 16 9" ;;
    rmcp-macros) expected="20 20" ;;
    *) exit 1 ;;
esac
# Extract positive counts in order and reject any skipped or failed tests.
grep '^test result:' /results/build.log > /results/tests.txt
cat /results/tests.txt
if grep -Ev '^test result: ok\. [0-9]+ passed; 0 failed; 0 ignored; 0 measured; 0 filtered out;' /results/tests.txt; then
    exit 1
fi
actual=$(awk '$4 > 0 {print $4}' /results/tests.txt | paste -sd' ')
test "$actual" = "$expected"
binaries=(/results/*.noarch.rpm)
(( ${#binaries[@]} == 3 ))
rpm --define "_pkgverify_level digest" -K "${binaries[@]}"
rpm -qp --provides "${binaries[@]}" | grep '^crate(' | LC_ALL=C sort > /results/provides.txt
cat /results/provides.txt
diff -u /source/expected-provides.txt /results/provides.txt
rpm -qp --qf '[%{FILENAMES} %{FILEFLAGS:fflags}\n]' /results/rust-"$crate"-devel-*.rpm > /results/files.txt
grep -E '/(LICENSE|README|CHANGELOG)' /results/files.txt
case "$crate" in
    dasp_sample)
        for f in LICENSE-APACHE LICENSE-MIT LICENSE-APACHE-2.0.txt; do
            grep -Fq "/$f l" /results/files.txt
        done
        grep -Fq '/README-dasp.md d' /results/files.txt ;;
    hashify|rmcp-macros) grep -q '/README.md $' /results/files.txt ;;
esac
rpmlint /srpms/*.src.rpm "${binaries[@]}"
