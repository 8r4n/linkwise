#!/usr/bin/env bash
# Build and check one native SRPM from the pinned offline kit.
set -euo pipefail
if (( $# != 3 )); then
    echo "usage: $0 KIT_DIRECTORY NEW_RESULTS_DIRECTORY PACKAGE" >&2
    exit 2
fi
arch=$(uname -m)
name=$3
case "$arch" in aarch64|x86_64) ;; *) echo "Unsupported host $arch" >&2; exit 2 ;; esac
kit=$(realpath "$1")
[[ "$kit" =~ ^/[A-Za-z0-9_./-]+$ ]] || exit 2
out=$(realpath -m "$2")
# Simple Mock isolation does not reliably isolate the compiler's network.
# Enter an empty namespace before even installing the local dependencies.
(( EUID != 0 )) || { echo 'Start as the ordinary Mock user.' >&2; exit 2; }
test -z "$(ip -o link show | grep -vE '^[0-9]+: lo:' || true)"
ip -o link show up dev lo | grep -q 'LOOPBACK'
mkdir "$out"
{
    readlink /proc/self/ns/net
    ip -o link show
    cat /proc/net/dev
} >"$out/network.txt"
src=("/ci/srpm/$name"-[0-9]*.src.rpm)
(( ${#src[@]} == 1 ))
test -s "$src"
key="/usr/share/distribution-gpg-keys/fedora/RPM-GPG-KEY-fedora-46-primary"
test -r "$key"
cfg="$out/linkwise-$arch.cfg"
cat >"$cfg" <<EOF
config_opts['root'] = 'native-$name-$arch-$$'
config_opts['target_arch'] = '$arch'
config_opts['legal_host_arches'] = ('$arch',)
config_opts['releasever'] = '46'
config_opts['dist'] = 'rawhide'
config_opts['package_manager'] = 'dnf5'
config_opts['chroot_setup_cmd'] = 'install @buildsys-build'
config_opts['extra_chroot_dirs'] = ['/run/lock']
config_opts['use_bootstrap'] = False
config_opts['use_bootstrap_image'] = False
config_opts['rpmbuild_networking'] = False
config_opts['use_host_resolv'] = False
config_opts['plugin_conf']['root_cache_enable'] = False
config_opts['plugin_conf']['yum_cache_enable'] = False
config_opts['dnf.conf'] = """
[main]
reposdir=/dev/null
install_weak_deps=0
best=1
metadata_expire=never
module_platform_id=platform:f46
protected_packages=
assumeyes=1
keepcache=1
[rawhide]
name=Rawhide snapshot
baseurl=file://$kit/repo/$arch
enabled=1
gpgcheck=1
gpgkey=file://$key
skip_if_unavailable=0
[candidates]
name=Local Linkwise candidates
baseurl=file:///candidates
enabled=1
gpgcheck=0
skip_if_unavailable=0
"""
EOF
rpm -q mock mock-core-configs dnf5 >"$out/host.txt"
sha256sum "$src" >"$out/source.sha256"
run_mock() {
    mock -r "$cfg" --isolation=simple --no-bootstrap-chroot --define "_smp_build_ncpus 2" --resultdir="$out/rpms" "$@"
}
run_mock --installdeps "$src" 2>&1 | tee "$out/install.log"
run_mock --offline --no-clean --no-cleanup-after --rebuild "$src" 2>&1 | tee "$out/rebuild.log"
sha256sum -c "$out/source.sha256"
test -s "$out/rpms/build.log"
rpm --define '_pkgverify_level digest' -K "$out"/rpms/*.rpm
rpm -qp --qf '%{NAME} %{ARCH}\n' "$out"/rpms/*.rpm >"$out/packages.txt"
