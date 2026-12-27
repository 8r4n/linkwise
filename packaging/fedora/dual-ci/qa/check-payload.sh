#!/usr/bin/env bash
# Inspect two local Linkwise RPMs in an isolated, offline Fedora userspace.
set -euo pipefail
if (( $# != 3 )); then
    echo "usage: $0 MAIN.rpm SELINUX.rpm NEW_OUTPUT_DIRECTORY" >&2
    exit 2
fi
here=$(cd "$(dirname "$0")" && pwd)
main=$(realpath "$1")
policy=$(realpath "$2")
test "$(rpm -qp --qf '%{NAME}' "$main")" = linkwise-modem
test "$(rpm -qp --qf '%{NAME}' "$policy")" = linkwise-modem-selinux
version=$(rpm -qp --qf '%{VERSION}-%{RELEASE}' "$main")
test "$version" = "$(rpm -qp --qf '%{VERSION}-%{RELEASE}' "$policy")"
rpm -qpR "$policy" | grep -Fx "linkwise-modem = $version"
mkdir "$3"
cd "$3"
for rpm_file in "$main" "$policy"; do
    rpm2cpio "$rpm_file" | cpio --quiet -idm
done
rpm -qp --scripts "$main" >modem.scriptlets
rpm -qp --scripts "$policy" >policy.scriptlets
for op in install remove mark-restart; do
    for kind in system user; do
        grep -F "$op-$kind-units linkwise-modem.service" modem.scriptlets
    done
done
test -s usr/lib/systemd/system/linkwise-modem.service
test -s usr/lib/systemd/user/linkwise-modem.service
test -s usr/share/doc/linkwise-modem-selinux/SELinux.md
test -s usr/share/selinux/packages/linkwise-modem/linkwise_modem.pp
test -s usr/share/selinux/packages/linkwise-modem/linkwise_modem_ports.cil
test "$(find usr/share/man -type f | wc -l)" = 6
licenses=usr/share/licenses/linkwise-modem
cmp "$licenses"/LICENSE "$licenses"-selinux/LICENSE
for file in LICENSE LICENSE.dependencies THIRD-PARTY-NOTICES.txt LICENSE.sources.tsv; do
    test -s "$licenses/$file"
done
test ! -e "$licenses/cargo-vendor.txt"
usr/bin/linkwise --version
timeout 60 python3 "$here/mcp/smoke.py" usr/bin/linkwise >stdio.json
timeout 120 usr/bin/linkwise-modemd --simulate >simulation.txt
grep -F 'SIMULATION ONLY:' simulation.txt
echo 'Verified both payloads, systemd scriptlets, notices, MCP stdio and the modem simulator.'
