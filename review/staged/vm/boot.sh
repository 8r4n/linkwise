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
getrpms r3 "$id3" "$hash3"
getrpms r4 "$id4" "$hash4"
unset GH_TOKEN
if [[ $arch == aarch64 ]];then
    packages='qemu-system-arm qemu-efi-aarch64'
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
    dnf -y install dnf5-plugins cpio
    rpmkeys --import /kit/fedora45.asc
    rpmkeys --checksig /kit/kernel-modules-*.rpm
    cd /tmp
    rpm2cpio /kit/kernel-modules-*.rpm | cpio --quiet -id "*/snd-dummy.ko.xz"
    cp $(find . -name snd-dummy.ko.xz) /kit/
    rm /kit/kernel-modules-*.rpm
    cd /kit/deps
    dnf -y download {glibc,glibc-common,glibc-langpack-en,glibc-gconv-extra,glibc-minimal-langpack,libgcc,alsa-lib}."$(uname -m)" selinux-policy.noarch selinux-policy-targeted.noarch
    rpmkeys --import ../fedora46.asc
    rpmkeys --checksig *.rpm
'
(cd kit; sha256sum */*.rpm snd-dummy.ko.xz > checksums; cat checksums) |tee logs/packages.txt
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
if [[ -c /dev/kvm ]] && sudo test -w /dev/kvm; then
    sudo setfacl -m u:"$(id -un)":rw /dev/kvm
    qemu+=(-accel kvm -cpu host)
else
    qemu+=(-accel tcg,thread=multi -cpu max)
fi
echo "${qemu[*]}"|tee logs/acceleration.txt
timeout 2400 "${qemu[@]}" -smp 2 -m 3584 -display none -monitor none -no-reboot -nic none -serial stdio \
    -drive if=virtio,file=os.qcow2,format=qcow2 -drive if=virtio,file=seed.iso,format=raw,readonly=on \
    -drive if=virtio,file=kit.iso,format=raw,readonly=on 2>&1 |tee logs/serial.log
grep -aF "LW_LIFECYCLE_VERIFIED $arch" logs/serial.log
