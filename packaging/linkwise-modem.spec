Name: linkwise-modem
Version: %{linkwise_version}
Release: %{?linkwise_release}%{!?linkwise_release:1}
Summary: Linkwise modem preview
License: Apache-2.0
BuildRequires: systemd-rpm-macros, selinux-policy-devel, make
%global linkwise_full 0
%if "%{?linkwise_release}" == "3.rockyfull"
%global linkwise_full 1
Provides: linkwise-full-runtime = %{version}-%{release}
%endif
%if %{linkwise_full} || "%{?linkwise_release}" == "1.rockymail"
Requires: openssl-fips-provider
Requires(pre): shadow-utils, /usr/bin/getent, /usr/bin/stat
%endif
Requires(post): policycoreutils
Requires(postun): policycoreutils
%{?systemd_requires}
URL: https://github.com/8r4n/linkwise

%description
Station diagnostics and local modem simulations for amateur radio.

%build
make -C "%{_topdir}/selinux" -f /usr/share/selinux/devel/Makefile linkwise_modem.pp

%install
%if %{linkwise_full} || "%{?linkwise_release}" == "1.rockymail"
for service in smtp imap; do
    install -Dm644 "%{_topdir}/payload/usr/lib/systemd/system/linkwise-mail-$service.service" "%{buildroot}%{_unitdir}/linkwise-mail-$service.service"
done
%endif
mkdir -p "%{buildroot}%{_prefix}"
cp -a "%{_topdir}/payload/usr/bin" "%{buildroot}%{_prefix}/"
install -Dm644 "%{_topdir}/payload/usr/lib/systemd/system/linkwise-modem.service" "%{buildroot}%{_unitdir}/linkwise-modem.service"
install -Dm644 "%{_topdir}/payload/usr/lib/systemd/user/linkwise-modem.service" "%{buildroot}%{_userunitdir}/linkwise-modem.service"
mkdir -p "%{buildroot}%{_docdir}"
cp -a "%{_topdir}/payload/usr/share/doc/linkwise-modem" "%{buildroot}%{_docdir}/"
install -Dm644 "%{_topdir}/payload/usr/share/man/man1/linkwise.1" "%{buildroot}%{_mandir}/man1/linkwise.1"
install -Dm644 "%{_topdir}/payload/usr/share/man/man1/linkwise-chat.1" "%{buildroot}%{_mandir}/man1/linkwise-chat.1"
install -Dm644 "%{_topdir}/payload/usr/share/man/man1/linkwise-mail.1" "%{buildroot}%{_mandir}/man1/linkwise-mail.1"
install -Dm644 "%{_topdir}/payload/usr/share/man/man1/linkwise-pki.1" "%{buildroot}%{_mandir}/man1/linkwise-pki.1"
install -Dm644 "%{_topdir}/payload/usr/share/man/man8/linkwise-modemd.8" "%{buildroot}%{_mandir}/man8/linkwise-modemd.8"
install -Dm644 "%{_topdir}/payload/usr/share/man/man5/linkwise-station.5" "%{buildroot}%{_mandir}/man5/linkwise-station.5"

install -Dm644 "%{_topdir}/selinux/linkwise_modem.pp" "%{buildroot}%{_datadir}/selinux/packages/linkwise_modem.pp"
install -Dm644 "%{_topdir}/selinux/linkwise_modem_ports.cil" "%{buildroot}%{_datadir}/selinux/packages/linkwise_modem_ports.cil"
install -Dm644 "%{_topdir}/80-linkwise-modem.preset" "%{buildroot}%{_presetdir}/80-linkwise-modem.preset"
install -Dm644 "%{_topdir}/80-linkwise-modem.preset" "%{buildroot}%{_userpresetdir}/80-linkwise-modem.preset"

%if %{linkwise_full} || "%{?linkwise_release}" == "1.rockymail"
%pre
# Do not replace a lost identity on upgrade or adopt an unrelated login.
bad_identity() {
    echo "Missing or incompatible linkwise-mail identity. Restore the service account and group before retrying." >&2
    exit 1
}
mail_state=/var/lib/linkwise-mail
[ ! -L "$mail_state" ] || bad_identity
create_user=0
account=$(getent passwd linkwise-mail) || {
    [ "$?" -eq 2 ] && [ "$1" -eq 1 ] && [ ! -e "$mail_state" ] || bad_identity
    create_user=1
}
group=$(getent group linkwise-mail) || {
    [ "$?" -eq 2 ] && [ "$create_user" -eq 1 ] || bad_identity
    groupadd -r linkwise-mail || exit 1
    group=$(getent group linkwise-mail) || bad_identity
}
IFS=: read -r group_name unused group_id unused <<EOF
$group
EOF
[ "$group_name" = linkwise-mail ] && [ "$group_id" -gt 0 ] || bad_identity
if [ "$create_user" -eq 1 ]; then
    useradd -r -g linkwise-mail -d /var/lib/linkwise-mail -s /sbin/nologin linkwise-mail || exit 1
    account=$(getent passwd linkwise-mail) || bad_identity
fi
IFS=: read -r name unused user_id primary_group unused home shell <<EOF
$account
EOF
[ "$name" = linkwise-mail ] && [ "$user_id" -gt 0 ] && [ "$primary_group" = "$group_id" ] || bad_identity
[ "$home" = /var/lib/linkwise-mail ] || bad_identity
case "$shell" in /sbin/nologin|/usr/sbin/nologin) ;; *) bad_identity ;; esac
# Refuse to hand an existing mailbox to a different account at service start.
if [ -e "$mail_state" ]; then
    [ -d "$mail_state" ] && [ "$(stat -c '%%u:%%g' "$mail_state")" = "$user_id:$group_id" ] || bad_identity
fi
%endif

%post
if selinuxenabled; then
    semodule -X 200 -i %{_datadir}/selinux/packages/linkwise_modem.pp -i %{_datadir}/selinux/packages/linkwise_modem_ports.cil || exit 1
    restorecon %{_bindir}/linkwise-modemd || exit 1
    if [ -d /etc/linkwise ]; then
        restorecon -R /etc/linkwise || exit 1
    fi
fi
%systemd_post linkwise-modem.service
%systemd_user_post linkwise-modem.service

%preun
%if %{linkwise_full} || "%{?linkwise_release}" == "1.rockymail"
%systemd_preun linkwise-mail-smtp.service linkwise-mail-imap.service
%endif
%systemd_preun linkwise-modem.service
%systemd_user_preun linkwise-modem.service

%postun
%if %{linkwise_full} || "%{?linkwise_release}" == "1.rockymail"
%systemd_postun_with_restart linkwise-mail-smtp.service linkwise-mail-imap.service
%endif
%systemd_postun_with_restart linkwise-modem.service
%systemd_user_postun_with_restart linkwise-modem.service

if [ "$1" -eq 0 ] && selinuxenabled; then
    semodule -X 200 -r linkwise_modem_ports -r linkwise_modem || exit 1
    if [ -d /etc/linkwise ]; then
        restorecon -R /etc/linkwise || exit 1
    fi
fi

%files
%if %{linkwise_full} || "%{?linkwise_release}" == "1.rockymail"
%{_unitdir}/linkwise-mail-smtp.service
%{_unitdir}/linkwise-mail-imap.service
%endif
%{_bindir}/linkwise
%{_bindir}/linkwise-modemd
%if %{linkwise_full}
%{_bindir}/modem-demo
%endif
%license %{_docdir}/linkwise-modem/LICENSE
%license %{_docdir}/linkwise-modem/THIRD-PARTY-NOTICES.txt
%doc %{_docdir}/linkwise-modem/*.md
%{_mandir}/man1/linkwise.1*
%{_mandir}/man1/linkwise-chat.1*
%{_mandir}/man1/linkwise-mail.1*
%{_mandir}/man1/linkwise-pki.1*
%{_mandir}/man8/linkwise-modemd.8*
%{_mandir}/man5/linkwise-station.5*
%{_unitdir}/linkwise-modem.service
%{_userunitdir}/linkwise-modem.service
%{_presetdir}/80-linkwise-modem.preset
%{_userpresetdir}/80-linkwise-modem.preset
%{_datadir}/selinux/packages/linkwise_modem.pp
%{_datadir}/selinux/packages/linkwise_modem_ports.cil
