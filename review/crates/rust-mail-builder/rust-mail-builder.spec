%global debug_package %{nil}
%bcond check 1
%global crate mail-builder

Name:           rust-%{crate}
Version:        0.4.4
Release:        2%{?dist}
Summary:        MIME message builder for Rust

License:        (Apache-2.0 OR MIT) AND BSD-3-Clause
URL:            https://github.com/stalwartlabs/%{crate}
Source0:        %{crates_source}
Source1:        Nick-Galbreath-BSD-3-Clause.txt
# Reflect the embedded Nick Galbreath base64 tables in the Cargo SPDX expression.
Patch0:         %{crate}-fedora.patch

BuildRequires:  cargo-rpm-macros
ExclusiveArch:  %{rust_arches}

%global _description %{expand:
MIME message builder for Rust.}

%description %{_description}

%package devel
Summary:        %{summary}
BuildArch:      noarch

%description devel %{_description}

%{__cargo_devel_description}

%files devel
%dir %{crate_instdir}
%{crate_instdir}/.cargo-checksum.json
%{crate_instdir}/Cargo.toml
%{crate_instdir}/src/
# Required by include_str! even on installations that omit documentation.
%{crate_instdir}/README.md
%license %{crate_instdir}/LICENSES/
%{crate_instdir}/examples/
%doc %{crate_instdir}/CHANGELOG.md

%prep
%autosetup -N -n %{crate}-%{version}
# The Linux Message-ID path calls gethostname() -> OsString on both versions.
install -pm0644 %{SOURCE1} LICENSES/Nick-Galbreath-BSD-3-Clause.txt
%patch -P0 -p1
%cargo_prep

%generate_buildrequires
%cargo_generate_buildrequires

%build
%cargo_build

%install
%cargo_install_crate

%if %{with check}
%check
%cargo_test
%endif

%changelog
* Sat Dec 26 2026 Linkwise Developers <linkwise.dev@gmail.com> - 0.4.4-2
- Match Cargo license metadata to the full RPM license expression.

* Sat Dec 26 2026 Linkwise Developers <linkwise.dev@gmail.com> - 0.4.4-1
- Prepare a local Fedora mail dependency build.
