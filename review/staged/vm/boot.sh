#!/bin/bash
set -euo pipefail
base=$PWD/review/staged
arch=$(uname -m)
mkdir -p "$RUNNER_TEMP/guest"/{logs,kit/{r3,r4,deps}}
cd "$RUNNER_TEMP/guest"
cp "$base"/vm/{guest.sh,station.json,fedora46.asc,fedora45.asc} kit/
read -r image id3 hash3 < <(awk -v a="$arch" '$1==a {print $2,$3,$4}' "$base/vm/images.txt")
read -r id4 hash4 < <(awk -v a="$arch" '$1==a && $2=="linkwise" {print $4,$5}' "$base/inputs.txt")
getrpms(){
    gh api "repos/8r4n/linkwise/actions/artifacts/$2/zip" > "$1.zip"
    echo "$3  $1.zip"|sha256sum -c -
    unzip -qj "$1.zip" "mock-results/linkwise-modem-0*.$arch.rpm" 'mock-results/linkwise-modem-selinux*.noarch.rpm' -d "kit/$1"
}
case "${PROFILE:-review}" in
    review)
        getrpms r3 "$id3" "$hash3"
        getrpms r4 "$id4" "$hash4"
        ;;
    staged)
        read -r id sha < <(awk -v a="$arch" '$1==a {print $2,$3}' "$base/payload/builds.txt")
        gh api "repos/8r4n/linkwise/actions/artifacts/$id/zip" > staged.zip
        echo "$sha  staged.zip" | sha256sum -c -
        unzip -qj staged.zip "out/linkwise-modem-0*-4~stage1.fc46.$arch.rpm" 'out/linkwise-modem-selinux-*-4~stage1.fc46.noarch.rpm' -d kit/staged
        ;;
    *) exit 2 ;;
esac
unset GH_TOKEN
if [[ $arch == aarch64 ]];then
    packages='qemu-system-arm qemu-efi-aarch64 btrfs-progs'
    qemu=(qemu-system-aarch64 -machine virt -bios /usr/share/qemu-efi-aarch64/QEMU_EFI.fd)
else
    packages=qemu-system-x86
    qemu=(qemu-system-x86_64 -machine q35)
fi
sudo apt-get -qq update
sudo apt-get -qy install --no-install-recommends acl $packages genisoimage qemu-utils
file=Fedora-Cloud-Base-Generic-45-1.4.$arch.qcow2
for url in https://dl.fedoraproject.org/pub/fedora/linux/releases https://mirrors.kernel.org/fedora/releases https://download.fedoraproject.org/pub/fedora/linux/releases; do
    curl -fsSL --retry 2 --max-time 240 "$url/45/Cloud/$arch/images/$file" -o os.qcow2 && echo "$image  os.qcow2"|sha256sum -c - && break
done
echo "$image  os.qcow2"|sha256sum -c -
modules=kernel-modules-7.2.11-300.fc45.$arch.rpm
for url in https://dl.fedoraproject.org/pub/fedora/linux/releases https://mirrors.kernel.org/fedora/releases; do
    curl -fsSL --retry 2 --max-time 180 "$url/45/Everything/$arch/os/Packages/k/$modules" -o "kit/$modules" && break
done
docker run --rm -v "$PWD/kit:/kit" quay.io/fedora/fedora:rawhide bash -euc '
    dnf -y install dnf5-plugins cpio tar
    rpmkeys --import /kit/fedora45.asc
    rpmkeys --checksig /kit/kernel-modules-*.rpm
    cd /tmp
    rpm2cpio /kit/kernel-modules-*.rpm | cpio --quiet -idm "*/kernel/sound/*"
    test -s lib/modules/*/kernel/sound/drivers/snd-dummy.ko.xz
    tar cf /kit/alsa.tar lib
    rm /kit/kernel-modules-*.rpm
    cd /kit/deps
    dnf -y download {glibc,glibc-common,glibc-langpack-en,glibc-gconv-extra,glibc-minimal-langpack,libgcc,alsa-lib}."$(uname -m)" selinux-policy.noarch selinux-policy-targeted.noarch
    rpmkeys --import ../fedora46.asc
    rpmkeys --checksig *.rpm
'
(cd kit; sha256sum */*.rpm alsa.tar > checksums; cat checksums) |tee logs/packages.txt
cat >user-data <<'EOF'
#!/bin/bash
set -ex
trap 'echo LW_BOOTSTRAP_FAILURE; systemctl --no-block poweroff' ERR
mkdir -p /mnt/kit
mount -o ro /dev/disk/by-label/LWTEST /mnt/kit
systemd-run --unit=linkwise-qa --property=StandardOutput=journal+console --property=StandardError=journal+console /bin/bash /mnt/kit/guest.sh
EOF
printf 'instance-id: linkwise-qa\nlocal-hostname: linkwise-test\n' >meta-data
genisoimage -quiet -output seed.iso -volid cidata -joliet -rock user-data meta-data
genisoimage -quiet -output kit.iso -volid LWTEST -joliet -rock kit
disk=os.qcow2
fmt=qcow2
cpus=2
if [[ -c /dev/kvm ]] && sudo test -w /dev/kvm; then
    sudo setfacl -m u:"$(id -un)":rw /dev/kvm
    qemu+=(-accel kvm -cpu host)
else
    qemu+=(-accel tcg,thread=multi)
    if [[ $arch == aarch64 ]]; then
        # Coldplug on the hosted software emulator exceeded the default device
        # deadline. Change only the disposable guest's device discovery limit.
        cpus=4
        qemu+=(-cpu max,sve=off)
        disk=cloud.raw
        fmt=raw
        qemu-img convert -O raw os.qcow2 "$disk"
        loop=$(sudo losetup -Pf --show "$disk")
        sudo udevadm settle
        mkdir system
        sudo mount -t btrfs -o subvol=root "${loop}p2" system
        sudo mkdir -p system/etc/systemd/system.conf.d
        printf '[Manager]\nDefaultDeviceTimeoutSec=600s\n' | sudo tee system/etc/systemd/system.conf.d/90-tcg.conf
        sudo sed -E '/^[^#[:space:]]+[[:space:]]+\/(home|var|boot|boot\/efi)[[:space:]]/s/^(\S+\s+\S+\s+\S+\s+)/\1x-systemd.device-timeout=600s,/' system/etc/fstab > fstab
        sudo tee system/etc/fstab <fstab >/dev/null
        sudo cat system/etc/fstab
        sudo umount system
        sudo losetup -d "$loop"
    else
        qemu+=(-cpu max)
    fi
fi
echo "${qemu[*]}"|tee logs/acceleration.txt
timeout 6900 "${qemu[@]}" -smp "$cpus" -m 4096 -device virtio-rng-pci -display none -monitor none -no-reboot -nic none -serial stdio \
    -drive if=virtio,file="$disk",format="$fmt" -drive if=virtio,file=seed.iso,format=raw,readonly=on \
    -drive if=virtio,file=kit.iso,format=raw,readonly=on 2>&1 |tee logs/serial.log
grep -aF "LW_LIFECYCLE_VERIFIED $arch" logs/serial.log
