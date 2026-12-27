%global debug_package %{nil}
%bcond check 1
%global crate cpal

Name:           rust-%{crate}
Version:        0.15.3
Release:        1%{?dist}
Summary:        Cross-platform audio I/O library

License:        Apache-2.0
URL:            https://github.com/RustAudio/cpal
Source0:        %{crates_source}
Patch0:         %{crate}-linux.patch

BuildRequires:  cargo-rpm-macros
BuildRequires:  rust2rpm-helper
BuildRequires:  pkgconfig(alsa)
ExclusiveArch:  %{rust_arches}

%global _description %{expand:
Cross-platform audio I/O library for Rust.}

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
%license %{crate_instdir}/LICENSE
%doc %{crate_instdir}/README.md
%doc %{crate_instdir}/CHANGELOG.md
%{crate_instdir}/build.rs

%prep
%autosetup -N -n %{crate}-%{version}
# Build the Linux ALSA backend. JACK 0.11 and example-only ringbuf 0.3
# are unavailable. No examples are needed by the library tests.
rm -r examples Cross.toml Dockerfile
rust2rpm-helper filter-dependencies Cargo.toml -o Cargo.toml.filtered
mv Cargo.toml.filtered Cargo.toml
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
* Sat Dec 26 2026 Linkwise Developers <linkwise.dev@gmail.com> - 0.15.3-1
- Prepare a local Fedora audio dependency build.
