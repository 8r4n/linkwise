#!/usr/bin/env bash
# Run as the unprivileged builder inside the disconnected verification container.
set -euo pipefail
grep '^test result:' /results/build.log > /results/tests.txt
cat /results/tests.txt
grep -Fq 'test result: ok. 8 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out;' /results/tests.txt
test "$(wc -l < /results/tests.txt)" = 1
binaries=(/results/*.noarch.rpm)
(( ${#binaries[@]} == 3 ))
rpm --define "_pkgverify_level digest" -K "${binaries[@]}"
rpm -qp --provides "${binaries[@]}" | grep '^crate(' | LC_ALL=C sort > /results/provides.txt
cat /results/provides.txt
diff -u /source/expected-provides.txt /results/provides.txt
rpm -qp --qf '%{LICENSE}\n' "${binaries[@]}" | sort -u > /results/licenses.txt
test "$(cat /results/licenses.txt)" = '(Apache-2.0 OR MIT) AND BSD-3-Clause'
rpm -qp --qf '[%{FILENAMES} %{FILEFLAGS:fflags}\n]' /results/rust-mail-builder-devel-*.rpm > /results/files.txt
grep -E '/(LICENSE|README|CHANGELOG)' /results/files.txt
grep -q '/CHANGELOG.md d$' /results/files.txt
grep -q '/README.md $' /results/files.txt
for f in Apache-2.0.txt MIT.txt Nick-Galbreath-BSD-3-Clause.txt; do
    grep -Fq "/LICENSES/$f l" /results/files.txt
done
rpmlint /srpms/*.src.rpm "${binaries[@]}"
