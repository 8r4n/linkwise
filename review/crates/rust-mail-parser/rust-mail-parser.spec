%global debug_package %{nil}
%bcond check 1
%global crate mail-parser

Name:           rust-%{crate}
Version:        0.11.4
Release:        2%{?dist}
Summary:        MIME message parser for Rust

License:        (Apache-2.0 OR MIT) AND BSD-3-Clause
URL:            https://github.com/stalwartlabs/%{crate}
# Upstream: https://static.crates.io/crates/mail-parser/mail-parser-0.11.4.crate
# Run python3 repack.py /private/cache/mail-parser-0.11.4.crate .
# Only the cleaned archive may enter the SRPM. The script checks the input hash.
Source0:        %{crate}-%{version}-clean.tar.gz
Source1:        Nick-Galbreath-BSD-3-Clause.txt
Source2:        repack.py
# Reflect the embedded Nick Galbreath base64 tables in the Cargo SPDX expression.
Patch0:         %{crate}-fedora.patch

BuildRequires:  cargo-rpm-macros
ExclusiveArch:  %{rust_arches}

%global _description %{expand:
MIME message parser for Rust.}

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
%{crate_instdir}/examples/
%doc %{crate_instdir}/CHANGELOG.md

%prep
%autosetup -N -n %{crate}-%{version}
rm -f flamegraph.sh
%patch -P0 -p1
install -pm0644 %{SOURCE1} LICENSES/Nick-Galbreath-BSD-3-Clause.txt
%cargo_prep

%generate_buildrequires
%cargo_generate_buildrequires -a

%build
%cargo_build -a

%install
%cargo_install_crate

%if %{with check}
%check
# The published crate needs serialization enabled for its API tests.
# Only the nine tests reading the removed resources directory are filtered.
%cargo_test -a -- -- --skip parse_addresses --skip parse_content_fields --skip parse_dates --skip parse_message_ids --skip parse_comma_separated_text --skip parse_received --skip parse_unstructured --skip parse_maildir --skip parse_full_messages
%endif

%changelog
* Sat Dec 26 2026 Linkwise Developers <linkwise.dev@gmail.com> - 0.11.4-2
- Include the checksum-pinned fixture removal script.
- Match Cargo license metadata to the full RPM license expression.

* Sat Dec 26 2026 Linkwise Developers <linkwise.dev@gmail.com> - 0.11.4-1
- Prepare a local Fedora mail dependency build.
