%global debug_package %{nil}
%bcond check 1
%global crate claxon

Name:           rust-%{crate}
Version:        0.4.3
Release:        2%{?dist}
Summary:        FLAC decoder

License:        Apache-2.0
URL:            https://github.com/ruuda/claxon
# Upstream: https://static.crates.io/crates/claxon/claxon-0.4.3.crate
# Run python3 repack.py /private/cache/claxon-0.4.3.crate .
# Only the cleaned archive may enter the SRPM. The script checks the input hash.
Source0:        %{crate}-%{version}-clean.tar.gz
Source2:        repack.py
Patch0:         %{crate}-linux.patch

BuildRequires:  cargo-rpm-macros
ExclusiveArch:  %{rust_arches}

%global _description %{expand:
FLAC decoder for Rust.}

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
%license %{crate_instdir}/license
%doc %{crate_instdir}/*.md
%doc %{crate_instdir}/docs/

%prep
%autosetup -N -n %{crate}-%{version}
# The external corpus suite, examples and benchmarks use legacy dev crates.
rm -r tests examples benches tools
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
%cargo_test -- --lib
%endif

%changelog
* Sat Dec 26 2026 Linkwise Developers <linkwise.dev@gmail.com> - 0.4.3-2
- Include the checksum-pinned fixture removal script.

* Sat Dec 26 2026 Linkwise Developers <linkwise.dev@gmail.com> - 0.4.3-1
- Prepare a local Fedora audio dependency build.
