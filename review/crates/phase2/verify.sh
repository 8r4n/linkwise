#!/usr/bin/env bash
# Run as the unprivileged builder after the network-disconnected Mock rebuild.
set -euo pipefail
crate=$1
case "$crate" in
    cpal) expected="2/0" ;;
    mail-parser) expected="25/9 1/0" ;;
    rmcp) expected="283/0 7/0 25/0 12/0 2/0 1/0" ;;
    *) exit 1 ;;
esac
grep '^test result:' /results/build.log > /results/tests.txt
cat /results/tests.txt
if grep -Ev '^test result: ok\. [0-9]+ passed; 0 failed; 0 ignored; 0 measured; [0-9]+ filtered out;' /results/tests.txt; then
    exit 1
fi
actual=$(awk '{print $4 "/" $12}' /results/tests.txt | paste -sd' ')
test "$actual" = "$expected"
binaries=(/results/*.noarch.rpm)
(( ${#binaries[@]} == $(wc -l < /source/expected-provides.txt) ))
rpm --define "_pkgverify_level digest" -K "${binaries[@]}"
rpm -qp --provides "${binaries[@]}" | grep '^crate(' | LC_ALL=C sort > /results/provides.txt
cat /results/provides.txt
diff -u /source/expected-provides.txt /results/provides.txt
rpm -qp --qf '[%{FILENAMES} %{FILEFLAGS:fflags}\n]' /results/rust-"$crate"-devel-*.rpm > /results/files.txt
grep -E '/(LICENSE|README|CHANGELOG)' /results/files.txt
grep -q '/CHANGELOG.md d$' /results/files.txt
case "$crate" in
    cpal) grep -q '/LICENSE l$' /results/files.txt ;;
    mail-parser)
        grep -q '/LICENSES/Nick-Galbreath-BSD-3-Clause.txt l$' /results/files.txt
        if grep -E '/resources(/| )' /results/files.txt; then exit 1; fi ;;
    rmcp)
        grep -q '/LICENSE l$' /results/files.txt
        if grep -q '/build.rs ' /results/files.txt; then exit 1; fi ;;
esac
rpmlint /srpms/*.src.rpm "${binaries[@]}"
