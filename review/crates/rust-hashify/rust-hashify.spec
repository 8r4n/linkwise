%global debug_package %{nil}
%bcond check 1
%global crate hashify

Name:           rust-%{crate}
Version:        0.2.9
Release:        1%{?dist}
Summary:        Perfect hash lookup macros for Rust

License:        Apache-2.0 OR MIT
URL:            https://github.com/stalwartlabs/%{crate}
Source0:        %{crates_source}
Patch0:         %{crate}-fedora.patch

BuildRequires:  cargo-rpm-macros
ExclusiveArch:  %{rust_arches}

%global _description %{expand:
Perfect hash lookup macros for Rust.}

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
%{crate_instdir}/tests/

%prep
%autosetup -N -n %{crate}-%{version}
# The sole Criterion user is the benchmark. Preserve the PHF comparison tests.
rm -r benches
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
%cargo_test -f force-32bit
%endif

%changelog
* Sat Dec 26 2026 Linkwise Developers <linkwise.dev@gmail.com> - 0.2.9-1
- Prepare a local Fedora mail dependency build.
