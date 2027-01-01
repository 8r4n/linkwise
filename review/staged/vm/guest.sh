#!/bin/bash
# Only in a fresh no-network guest, started by vm/boot.sh.
set -euo pipefail
cd /mnt/kit
trap 'rc=$?; echo "QA exit $rc at line $LINENO"; if ((rc));then journalctl -b -u linkwise-modem.service -n 15 --no-pager; journalctl -b _SYSTEMD_USER_UNIT=linkwise-modem.service -n 15 --no-pager; tail -25 /var/log/audit/audit.log|grep AVC || :;fi; systemctl --no-block poweroff' EXIT
set -x
test "$(hostname -s)" = linkwise-test
systemd-detect-virt --vm
test "$(getenforce)" = Enforcing
systemctl is-active auditd
sha256sum -c checksums
rpmkeys --import fedora45.asc fedora46.asc
rpmkeys --checksig deps/*.rpm
rpm -Uvh deps/*.rpm
rpm -q glibc alsa-lib selinux-policy-targeted
test ! -e /etc/linkwise
if compgen -G '/dev/snd/pcm*'; then exit 1;fi
test "$(uname -r)" = "7.2.11-300.fc45.$(uname -m)"
# The guest never reboots. Only the ALSA modules are needed from this
# signature-verified kernel package. Avoid rebuilding a disposable initramfs.
mkdir /tmp/modules
tar xf alsa.tar -C /tmp/modules
sound=lib/modules/$(uname -r)/kernel/sound
cp -a "/tmp/modules/$sound/." "/usr/$sound/"
restorecon -RF "/usr/$sound"
depmod -a
modprobe snd-dummy pcm_devs=1 pcm_substreams=2
udevadm settle
cat /proc/asound/cards
grep -q Dummy /proc/asound/cards
test "$(grep -cE "^[[:space:]]*[0-9]+ \[" /proc/asound/cards)" = 1
cat >>/etc/asound.conf <<'ALSA'
pcm.linkwisetest {
 type plug
 slave.pcm "hw:Dummy,0"
 hint {
  show on
  description "Isolated guest test PCM"
 }
}
ALSA
restorecon /etc/asound.conf
useradd -m -G audio tester
uid=$(id -u tester)
loginctl enable-linger tester
systemctl start user@"$uid".service
us(){ runuser -u tester -- env XDG_RUNTIME_DIR="/run/user/$uid" systemctl --user "$@"; }
svc=linkwise-modem.service
us show-environment >/dev/null
install -d -o tester -g tester /home/tester/.config/linkwise
install -m 0644 -o tester -g tester station.json /home/tester/.config/linkwise/station.json
restorecon -RF /home/tester
start=$(wc -l </var/log/audit/audit.log)
install_pair(){
    rpm --define '_pkgverify_level digest' -Uvh "$1"/*.rpm
    test "$(getenforce)" = Enforcing
    rpm -q linkwise-modem linkwise-modem-selinux
    rpm -V linkwise-modem linkwise-modem-selinux
    semodule -lfull |grep linkwise_modem
    test "$(systemctl show "$svc" -p FragmentPath --value)" = /usr/lib/systemd/system/$svc
    test "$(us show "$svc" -p FragmentPath --value)" = /usr/lib/systemd/user/$svc
    test ! -f /var/lib/rpm-state/file_contexts.pre
}
run_system(){
    matchpathcon -V /usr/bin/linkwise-modemd /etc/linkwise /etc/linkwise/station.json
    systemctl start "$svc"
    systemctl is-active "$svc"
    p=$(systemctl show "$svc" -p MainPID --value)
    grep -q :linkwise_modem_t: /proc/"$p"/attr/current
    ss -Hltpn |grep "127.0.0.1:8300.*pid=$p,"
    systemctl stop "$svc"
}
run_user(){
    us start "$svc"
    us is-active "$svc"
    p=$(us show "$svc" -p MainPID --value)
    test "$(stat -c %u /proc/"$p")" = "$uid"
    ss -Hltpn |grep "127.0.0.1:8300.*pid=$p,"
}
erase(){
    rpm -e linkwise-modem linkwise-modem-selinux
    if systemctl is-active "$svc" || us is-active "$svc";then exit 1;fi
    test ! -e /usr/lib/systemd/system/$svc
    test ! -e /usr/lib/systemd/user/$svc
    semodule -lfull >/tmp/mods
    if grep linkwise_modem /tmp/mods;then exit 1;fi
    cmp station.json /etc/linkwise/station.json
    cmp station.json /home/tester/.config/linkwise/station.json
    matchpathcon -V /etc/linkwise /etc/linkwise/station.json
}
if [[ -d staged ]]; then
    install_pair staged
    rpm -q --qf '%{RELEASE}\n' linkwise-modem | grep -Fx '4~stage1.fc46'
    linkwise-modemd --simulate | grep -F 'SIMULATION ONLY:'
else
    install_pair r3
    install -m0644 station.json /etc/linkwise/station.json
    restorecon /etc/linkwise/station.json
    run_system
    run_user
    install_pair r4
    us is-active "$svc"
    us stop "$svc"
    run_system
    run_user
    erase
    rm /etc/linkwise/station.json
    rmdir /etc/linkwise
    install_pair r4
fi
install -m0644 station.json /etc/linkwise/station.json
run_system
test ! -e /run/linkwise-modem
run_user
erase
sleep 2
test "$(getenforce)" = Enforcing
auditctl -s | grep -x 'lost 0'
tail -n +$((start+1)) /var/log/audit/audit.log >/tmp/events
if grep -E '^type=(AVC|USER_AVC|SELINUX_ERR|MAC_STATUS) ' /tmp/events;then exit 1;fi
echo "LW_LIFECYCLE_VERIFIED $(uname -m)"
