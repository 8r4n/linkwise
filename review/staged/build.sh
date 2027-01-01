#!/usr/bin/env bash
set -euo pipefail
arch=$(uname -m)
cd "$RUNNER_TEMP/stage"
mounts=(-v "$GITHUB_WORKSPACE/review:/src:ro" -v "$PWD:/work")
if [[ $LANE == lint ]];then
    docker run -d --name qa "${mounts[@]}" rawhide sleep infinity
    trap 'docker rm -f qa >/dev/null' EXIT
    docker exec -u 0 qa bash -euc '
        dnf -y --setopt=install_weak_deps=False --setopt=tsflags=nodocs install /work/repo/rust-{hashify,dasp_sample,rmcp-macros,hound}*.noarch.rpm
    ' 2>&1 |tee logs/install.log
    docker network disconnect bridge qa
    docker exec qa bash /src/staged/lint.sh 2>&1 |tee logs/lint.log
    exit
fi
docker run --rm --network none "${mounts[@]}" rawhide bash -euo pipefail -c '
    cd "$(mktemp -d)"
    rpm --define "_pkgverify_level digest" -K /src/staged/*.src.rpm /work/repo/*.noarch.rpm
    rpm2cpio /src/staged/*.src.rpm | cpio --quiet -idm
    cmp linkwise-modem.spec /src/staged/linkwise-modem.spec
    sha256sum -c /src/staged/sources.sha256
    test "$(find . -type f |wc -l)" = 11
    rc=0
    rpmbuild -br --nodeps --define "_topdir $PWD/top" --define "_sourcedir $PWD" linkwise-modem.spec || rc=$?
    test "$rc" = 11
    cp top/SRPMS/*.nosrc.rpm /work/dynamic/
    rpm -qpR /work/dynamic/*.rpm
    mkdir /work/binaries
    cp /work/repo/*.noarch.rpm /work/binaries/
    createrepo_c /work/binaries
' 2>&1 |tee logs/requirements.log
docker run -d --name builder --cap-add SYS_ADMIN --security-opt apparmor=unconfined "${mounts[@]}" rawhide sleep infinity
trap 'docker rm -f builder >/dev/null' EXIT
mockrun(){
    docker exec builder sudo -n /usr/libexec/mock/mock -r "fedora-rawhide-$arch" \
        --no-bootstrap-chroot --isolation=simple --disable-plugin=root_cache \
        --addrepo=file:///work/binaries --resultdir=/work/out --define "_smp_build_ncpus 3" "$@"
}
reqs=(dynamic/*.nosrc.rpm)
mockrun --installdeps "/work/${reqs[0]}" 2>&1|tee logs/deps.log
docker network disconnect bridge builder
srpm=("$GITHUB_WORKSPACE"/review/staged/*.src.rpm)
mockrun --offline --no-clean --no-cleanup-after --rebuild "/src/staged/${srpm[0]##*/}" 2>&1|tee logs/build.log
docker exec -u 0 builder bash -euc '
    roots=(/var/lib/mock/*/root)
    test "${#roots[@]}" = 1
    for n in hashify dasp_sample hound claxon rmcp-macros cpal rmcp mail-parser mail-builder;do
        nevra=$(rpm -qp --qf "%{NAME}-%{VERSION}-%{RELEASE}.%{ARCH}" /work/binaries/rust-"$n"-devel-*.rpm)
        rpm --root "${roots[0]}" -q "$nevra"
    done
' |tee logs/providers.txt
docker exec builder bash /src/staged/verify.sh out 2>&1|tee logs/verify.log
docker exec builder bash -c 'rpmlint /src/staged/*.src.rpm /work/out/*-0*."$(uname -m)".rpm /work/out/*selinux*.noarch.rpm' 2>&1|tee logs/rpmlint.log || echo "Inspect rpmlint.log for policy scriptlet diagnostics"
sha256sum -c logs/packages.sha256
