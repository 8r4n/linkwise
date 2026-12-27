%global upstream_version 0.1.1
%global commit 7397860c25f155d8bd78f3eb72bc49a360f09408

%global review_sources https://raw.githubusercontent.com/8r4n/linkwise/3ab1fbfa0d6758bd5ff0d7bf04811dca18bc73c2/sources

%global modem_license (0BSD OR Apache-2.0 OR MIT) AND Apache-2.0 AND (Apache-2.0 OR Apache-2.0 WITH LLVM-exception OR MIT) AND (Apache-2.0 OR MIT) AND (Apache-2.0 OR MIT OR Zlib) AND BSD-2-Clause-Views AND BSD-3-Clause AND MIT AND (MIT OR Unlicense) AND Unicode-3.0

Name:           linkwise-modem
Version:        %{upstream_version}~preview^20261215.%{sub %{commit} 1 7}
Release:        4%{?dist}
Summary:        Software modem and station tools for HF radio
# Linkwise and the policy are Apache-2.0. The main package also includes
# statically linked crates (LICENSE.dependencies) and file-level grants for
# the concurrent queue (BSD-2-Clause-Views), base64 tables (BSD-3-Clause)
# and Unicode character tables (Unicode-3.0). Source4 checks this expression.
# LICENSE.sources.tsv maps the entire vendor archive, including unlinked
# build dependencies and empty platform stubs, to its Cargo declarations.
# THIRD-PARTY-NOTICES.txt preserves the corresponding target notices.
License:        %{modem_license}
URL:            https://github.com/8r4n/linkwise
# Source0 is a curated upstream snapshot; regenerate from the upstream checkout
# with Source2. Use Source3 to reconstruct Source1 from the included Cargo.lock.
Source0:        %{review_sources}/linkwise-%{upstream_version}.tar.gz
Source1:        %{review_sources}/linkwise-%{upstream_version}-vendor.tar.gz
Source2:        %{review_sources}/distro-source.py
Source3:        %{review_sources}/make-vendor.sh
Source4:        %{review_sources}/vendor-notices.py
Source5:        %{review_sources}/Nick-Galbreath-BSD-3-Clause.txt
Source6:        %{review_sources}/Install.md
# Data tables in unicode-segmentation and unicode-width derive from the UCD.
Source7:        %{review_sources}/Unicode-3.0.txt
Source8:        %{review_sources}/SELinux.md
Source9:        %{review_sources}/license-map.py
Patch0:         %{review_sources}/linkwise-runtime.patch

BuildRequires:  cargo-rpm-macros
BuildRequires:  patch
BuildRequires:  gcc
BuildRequires:  make
BuildRequires:  pkgconfig(alsa)
BuildRequires:  python3
BuildRequires:  selinux-policy-devel
BuildRequires:  systemd-rpm-macros
Requires:       (%{name}-selinux = %{version}-%{release} if selinux-policy-targeted)

%description
Linkwise provides a native Rust HF modem, audio diagnostics, a station
daemon, and a command-line client. An isolated virtual-audio mode supports
testing without a radio. Native audio operation uses ALSA.

%package selinux
Summary:        SELinux policy for the Linkwise station daemon
License:        Apache-2.0
BuildArch:      noarch
Requires:       %{name} = %{version}-%{release}
%{?selinux_requires_min}
Requires(postun): findutils
Requires(postun): libselinux-utils
Requires(postun): policycoreutils

%description selinux
This policy confines the station service and labels its configuration
directory and TCP ports 8300 and 8301.

%prep
%autosetup -n linkwise-%{upstream_version} -p1
install -pm0644 %{SOURCE8} SELinux.md
install -pm0644 %{SOURCE6} Install.md
sed 's|](modem-runtime.md|](https://github.com/8r4n/linkwise/blob/%{commit}/rust/docs/modem-runtime.md|' rust/docs/modem-setup.md > Station-setup.md
cd rust
tar -xzf %{SOURCE1}
%cargo_prep -v vendor

%build
%make_build -C packaging/selinux -f %{_datadir}/selinux/devel/Makefile linkwise_modem.pp
cd rust
%cargo_build -f audio-device
%cargo_license_summary -f audio-device
%cargo_license -f audio-device
%cargo_vendor_manifest
target=$(rustc -vV | sed -n 's/^host: //p')
# Fedora macros report every target, including non-Linux Cargo manifest stubs.
# Verify the License tag against the linked crates on the actual build target.
PYTHONPATH=../tools python3 %{SOURCE4} "$target" "%{modem_license}" %{SOURCE5} %{SOURCE7}
python3 %{SOURCE9}

%install
install -Dpm0755 -t %{buildroot}%{_bindir} rust/target/rpm/linkwise rust/target/rpm/linkwise-modemd
for page in docs/man/*; do
    install -Dpm0644 "$page" "%{buildroot}%{_mandir}/man${page##*.}/${page##*/}"
done
install -Dpm0644 packaging/systemd/linkwise-modem.service %{buildroot}%{_unitdir}/linkwise-modem.service
install -Dpm0644 packaging/systemd/linkwise-modem-user.service %{buildroot}%{_userunitdir}/linkwise-modem.service
install -d %{buildroot}%{_sysconfdir}/linkwise
install -Dpm0644 -t %{buildroot}%{_datadir}/selinux/packages/%{name} packaging/selinux/linkwise_modem.pp packaging/selinux/linkwise_modem_ports.cil

%check
cd rust
%cargo_test -f audio-device
python3 ../tools/test-modem-cli.py "$PWD/target/rpm/linkwise"
target/rpm/linkwise-modemd --simulate

%post
%systemd_post linkwise-modem.service
%systemd_user_post linkwise-modem.service

%preun
%systemd_preun linkwise-modem.service
%systemd_user_preun linkwise-modem.service

%postun
%systemd_postun_with_restart linkwise-modem.service
%systemd_user_postun_with_restart linkwise-modem.service

%pre selinux
%selinux_relabel_pre

%post selinux
%selinux_modules_install -s targeted %{_datadir}/selinux/packages/%{name}/linkwise_modem.pp %{_datadir}/selinux/packages/%{name}/linkwise_modem_ports.cil

%postun selinux
%selinux_modules_uninstall -s targeted linkwise_modem_ports linkwise_modem

# On final erase there is no incoming policy package to run posttrans.
# After the targeted module goes away, its old labels can appear as
# unlabeled_t. Leave valid site labels alone and consult local fcontexts.
if [ "$1" -eq 0 ] && [ "${SELINUXTYPE:-}" = targeted ] && selinuxenabled; then
    config=%{_sysconfdir}/linkwise
    if [ -d "$config" ] && [ ! -L "$config" ]; then
        find -P "$config" -xdev \
            \( -context '*:linkwise_modem_etc_t:*' -o -context '*:unlabeled_t:*' \) \
            -exec restorecon -F -i -- {} + || \
            echo "linkwise-modem: check retained labels under $config" >&2
    fi
fi

%posttrans selinux
%selinux_relabel_post

%files
%license LICENSE rust/LICENSE.dependencies rust/THIRD-PARTY-NOTICES.txt rust/cargo-vendor.txt
%license rust/LICENSE.sources.tsv
%doc Install.md Station-setup.md
%dir %{_sysconfdir}/linkwise
%{_bindir}/linkwise
%{_bindir}/linkwise-modemd
%{_unitdir}/linkwise-modem.service
%{_userunitdir}/linkwise-modem.service
%{_mandir}/man1/linkwise.1*
%{_mandir}/man1/linkwise-chat.1*
%{_mandir}/man1/linkwise-mail.1*
%{_mandir}/man1/linkwise-pki.1*
%{_mandir}/man5/linkwise-station.5*
%{_mandir}/man8/linkwise-modemd.8*

%files selinux
%license LICENSE
%doc SELinux.md
%{_datadir}/selinux/packages/%{name}/

%changelog
* Sat Dec 26 2026 Linkwise Developers <linkwise.dev@gmail.com> - 0.1.1~preview^20261215.7397860-4
- Give the system daemon a private, labeled runtime home for audio locks.
- Restore retained configuration labels after final policy removal.

* Mon Dec 21 2026 Linkwise Developers <linkwise.dev@gmail.com> - 0.1.1~preview^20261215.7397860-3
- Document the SELinux policy and clarify its description.
- Index vendored crate declarations, target dependencies and notice paths.

* Mon Dec 21 2026 Linkwise Developers <linkwise.dev@gmail.com> - 0.1.1~preview^20261215.7397860-2
- Pin all eight review inputs to public, immutable download URLs.

* Mon Dec 21 2026 Linkwise Developers <linkwise.dev@gmail.com> - 0.1.1~preview^20261215.7397860-1
- Refresh the Linux audio snapshot and ship the chat, mail and PKI manuals.

* Fri Dec 11 2026 Linkwise Developers <linkwise.dev@gmail.com> - 0.1.0~preview^20261211.9e46508-5
- Update serde_json to 1.0.157 for three December security advisories.

* Fri Dec 11 2026 Linkwise Developers <linkwise.dev@gmail.com> - 0.1.0~preview^20261204.fdccaf5-4
- Attribute Unicode character data in the bundled text processing libraries.

* Fri Dec 11 2026 Linkwise Developers <linkwise.dev@gmail.com> - 0.1.0~preview^20261204.fdccaf5-3
- Restore the installation and station setup guides.

* Fri Dec 11 2026 Linkwise Developers <linkwise.dev@gmail.com> - 0.1.0~preview^20261204.fdccaf5-2
- Publish the source archives and build helpers at immutable URLs.

* Fri Dec 04 2026 Linkwise Developers <linkwise.dev@gmail.com> - 0.1.0~preview^20261204.fdccaf5-1
- Package the upstream snapshot with targeted SELinux policy.
