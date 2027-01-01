#!/usr/bin/env bash
set -euo pipefail
cd /work
arch=$(uname -m)
for set in r4 "$@";do
    main=$set/$(basename "$set"/linkwise-modem-0*."$arch".rpm)
    policy=$(echo "$set"/linkwise-modem-selinux-*.noarch.rpm)
    rpm --define "_pkgverify_level digest" -K "$main" "$policy"
    rpm -qp --scripts "$main" > logs/"$set".scripts
    rpm -qp --scripts "$policy" > logs/"$set".policy
    rpm -qpl "$main" > logs/"$set".files
    for scope in user system;do
        grep -Fx "/usr/lib/systemd/$scope/linkwise-modem.service" logs/"$set".files
        for action in install remove mark-restart;do
            grep -F "systemd-update-helper $action-$scope-units linkwise-modem.service" logs/"$set".scripts
        done
    done
    grep -F 'restorecon' logs/"$set".policy
done
if [[ $# == 0 ]];then exit 0;fi
for part in scripts policy;do diff -u logs/{r4,out}."$part";done
grep -F 'Binary modem CLI checks passed' out/build.log
grep -F 'SIMULATION ONLY:' out/build.log
for set in r4 out; do
    grep '^test result:' "$set/build.log" | sed 's/; finished in .*//' >logs/"$set".counts
    grep '^test .* \.\.\. ' "$set/build.log"| LC_ALL=C sort >logs/"$set".tests
done
diff -u logs/{r4,out}.counts
diff -u logs/{r4,out}.tests
awk '{p+=$4;f+=$6;i+=$8} END {print p,"passed",f,"failed",i,"ignored";exit !(p==268 && f==0 && i==22)}' logs/out.counts
cd "$(mktemp -d)"
rpm2cpio /work/out/linkwise-modem-0*."$arch".rpm | cpio -idm --quiet
cp usr/share/licenses/linkwise-modem/{LICENSE.dependencies,LICENSE.sources.tsv,THIRD-PARTY-NOTICES.txt} /work/logs/
test ! -e usr/share/licenses/linkwise-modem/cargo-vendor.txt
for name in hashify dasp_sample hound claxon rmcp-macros cpal rmcp mail-parser mail-builder; do
    grep "^$name[[:space:]]" /work/logs/LICENSE.sources.tsv
done
ldd usr/bin/linkwise-modemd | grep libasound
