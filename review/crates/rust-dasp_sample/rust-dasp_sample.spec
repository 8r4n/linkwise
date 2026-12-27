%global debug_package %{nil}
%bcond check 1
%global crate dasp_sample

Name:           rust-%{crate}
Version:        0.11.0
Release:        2%{?dist}
Summary:        PCM sample types and conversions

License:        MIT OR Apache-2.0
URL:            https://github.com/RustAudio/dasp
Source0:        %{crates_source}
# License files from RustAudio/dasp at the crate VCS commit.
Source1:        https://raw.githubusercontent.com/RustAudio/dasp/97c3bb9b2363c0b46ac1633858bf1054fd02a980/LICENSE-APACHE
Source2:        https://raw.githubusercontent.com/RustAudio/dasp/97c3bb9b2363c0b46ac1633858bf1054fd02a980/LICENSE-MIT
# Upstream supplies an Apache header. Preserve it alongside the complete terms.
Source3:        https://www.apache.org/licenses/LICENSE-2.0.txt#/LICENSE-APACHE-2.0.txt
Source4:        https://raw.githubusercontent.com/RustAudio/dasp/97c3bb9b2363c0b46ac1633858bf1054fd02a980/README.md#/README-dasp.md

BuildRequires:  cargo-rpm-macros
ExclusiveArch:  %{rust_arches}

%global _description %{expand:
PCM sample types and conversions for Rust.}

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
%license %{crate_instdir}/LICENSE-*
%doc %{crate_instdir}/README-dasp.md
%{crate_instdir}/tests/

%prep
%autosetup -N -n %{crate}-%{version}
# The published crate references a README outside the archive.
sed -i '/^readme =/d' Cargo.toml
install -pm0644 %{SOURCE1} LICENSE-APACHE
install -pm0644 %{SOURCE2} LICENSE-MIT
install -pm0644 %{SOURCE3} LICENSE-APACHE-2.0.txt
install -pm0644 %{SOURCE4} README-dasp.md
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
* Sat Dec 26 2026 Linkwise Developers <linkwise.dev@gmail.com> - 0.11.0-2
- Ship full Apache terms, the project notice and upstream documentation.

* Sat Dec 26 2026 Linkwise Developers <linkwise.dev@gmail.com> - 0.11.0-1
- Prepare a local Fedora audio dependency build.
