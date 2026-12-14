#!/bin/bash
set -euo pipefail
# Only a fresh assessment guest may receive the sample station and bench key.
installed=$(rpm -qa --queryformat '%{NAME}\n' linkwise-modem)
for path in /etc/linkwise /etc/linkwise-mail /var/lib/linkwise-mail /etc/modules-load.d/linkwise-loopback.conf; do
    if [[ -n $installed || -e $path || -L $path ]]; then
        echo 'Refusing to provision an existing station. Use a clean assessment guest.' >&2
        exit 1
    fi
done
if [[ ${1:-} == --check-clean ]]; then
    exit 0
fi
stage=${1:?stage directory}
shopt -s nullglob
packages=("$stage"/*.rpm)
[[ ${#packages[@]} == 1 && -f ${packages[0]} && ! -L ${packages[0]} ]] || {
    echo 'Expected exactly one regular assessment RPM' >&2
    exit 1
}
package=${packages[0]}
test "$(getenforce)" = Enforcing
test "$(cat /proc/sys/crypto/fips_enabled)" = 1
rpmkeys --import "$stage/bench-public.asc"
rpmkeys --checksig "$package"
dnf -y --setopt=localpkg_gpgcheck=1 install "$package"
mkdir -m 0755 /etc/linkwise
umask 022
set -o noclobber
if ! modprobe snd-aloop; then
    dnf -y install kernel-modules-extra
    modprobe snd-aloop
fi
printf 'snd-aloop\n' > /etc/modules-load.d/linkwise-loopback.conf
cat >/etc/linkwise/station.json <<'JSON'
{"version":1,"callsign":"W1AW","input":{"name":"sysdefault:CARD=Loopback","channel":0},"output":{"name":"hw:CARD=Loopback,DEV=1","channel":0}}
JSON
restorecon -Rv /etc/linkwise
/usr/bin/linkwise-modemd --check-config /etc/linkwise/station.json
systemctl enable --now linkwise-modem.service
