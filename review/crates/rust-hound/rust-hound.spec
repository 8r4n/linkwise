%global debug_package %{nil}
%bcond check 1
%global crate hound

Name:           rust-%{crate}
Version:        3.5.1
Release:        2%{?dist}
Summary:        WAV encoder and decoder

License:        Apache-2.0
URL:            https://github.com/ruuda/hound
# Upstream: https://static.crates.io/crates/hound/hound-3.5.1.crate
# Run python3 repack.py /private/cache/hound-3.5.1.crate .
# Only the cleaned archive may enter the SRPM. The script checks the input hash.
Source0:        %{crate}-%{version}-clean.tar.gz
Source2:        repack.py
Patch0:         %{crate}-linux.patch

BuildRequires:  cargo-rpm-macros
ExclusiveArch:  %{rust_arches}

%global _description %{expand:
WAV encoder and decoder for Rust.}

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

%prep
%autosetup -N -n %{crate}-%{version}
# Only the playback example uses the obsolete cpal 0.2 dependency.
rm -r examples rust-toolchain.toml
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
# All reader tests and these two writer/append cases require testsamples.
%cargo_test -- --lib -- --skip read:: --skip s24_wav_write --skip new_append_does_not_corrupt_files
%endif

%changelog
* Sat Dec 26 2026 Linkwise Developers <linkwise.dev@gmail.com> - 3.5.1-2
- Include the checksum-pinned fixture removal script.

* Sat Dec 26 2026 Linkwise Developers <linkwise.dev@gmail.com> - 3.5.1-1
- Prepare a local Fedora audio dependency build.
