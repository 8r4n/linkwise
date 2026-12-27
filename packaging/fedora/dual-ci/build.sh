#!/usr/bin/env bash
# Entry point inside the ephemeral network-disabled Fedora container.
set -euo pipefail
cd /work
arch=$(uname -m)
test "$arch" = "$1"
name=$2
mkdir /candidates
cp -a /deps/. /candidates/
createrepo_c --quiet /candidates
test "$(ls /sys/class/net)" = lo || test "$(ip -o link | wc -l)" = 1
ip -o link show
test -r /usr/share/distribution-gpg-keys/fedora/RPM-GPG-KEY-fedora-46-primary
run_builder() { runuser -u builder -- "$@"; }
witness() {
    while :; do
        for comm in /proc/[0-9]*/comm; do
            [[ $(cat "$comm" 2>/dev/null || :) == rustc ]] || continue
            pid=${comm%/comm}
            lock=$(find /var/lib/mock -path '*/rust/Cargo.lock' -print -quit 2>/dev/null || :)
            [[ -s "$lock" ]] || continue
            cat "$pid/net/dev" >network.tmp 2>/dev/null || continue
            grep -q 'lo:' network.tmp || continue
            ! grep -vE 'Inter-|face |lo:' network.tmp || return 1
            cp "$lock" Cargo.lock
            mv network.tmp compiler-network.txt
            return
        done
        sleep 2
    done
}
build() { run_builder bash /ci/mock.sh /kit /work/run "$name"; }
finish() {
    (cd rpms; sha256sum *.rpm >../outputs.sha256)
    cat outputs.sha256
    shopt -s nullglob
    rpmlint /ci/srpm/"$name"-[0-9]*.src.rpm rpms/*."$arch".rpm rpms/*.noarch.rpm 2>&1 | tee lint.log
    grep -F '0 errors,' lint.log
    echo "PASS $name $arch Rawhide Mock"
}
if [[ $name != linkwise-modem ]]; then
    build
    cd run
    python3 /ci/crate.py "${name#rust-}" | tee tests.txt
    finish
    exit 0
fi
witness &
watch=$!
trap 'kill "$watch" 2>/dev/null || :' EXIT
build
test -s compiler-network.txt
wait "$watch"
trap - EXIT
cat compiler-network.txt
cmp Cargo.lock /ci/qa/Cargo.lock
cd run
python3 /ci/qa/check-native.py tests /ci/qa/baseline-tests.log rpms/build.log | tee tests.txt
main=(rpms/linkwise-modem-0*.$arch.rpm)
policy=(rpms/linkwise-modem-selinux-*.noarch.rpm)
test "${#main[@]}" = 1 && test "${#policy[@]}" = 1
run_builder bash /ci/qa/check-payload.sh "${main[0]}" "${policy[0]}" extracted | tee payload.txt
cmp /ci/qa/baseline-stdio.json extracted/stdio.json
index=extracted/usr/share/licenses/linkwise-modem/LICENSE.sources.tsv
cmp /ci/qa/LICENSE.sources.tsv "$index"
cp "$index" .
cp extracted/{stdio.json,simulation.txt,*.scriptlets} .
cfg=$PWD/linkwise-$arch.cfg
check_root() { run_builder mock -r "$cfg" --isolation=simple --offline "$@"; }
check_root --copyin /ci/qa/check-native.py "$PWD/LICENSE.sources.tsv" /ci/qa/$arch-linkwise.txt /tmp/
check_root --chroot -- python3 /tmp/check-native.py registry /tmp/LICENSE.sources.tsv /tmp/$arch-linkwise.txt 2>&1 | tee registry.log
grep -F '123 registry manifests, 114 Rawhide and 9 local' registry.log
grep -F '94 linked dependencies' registry.log
grep -F 'Binary modem CLI checks passed' rpms/build.log
grep -F 'SIMULATION ONLY:' rpms/build.log
finish
