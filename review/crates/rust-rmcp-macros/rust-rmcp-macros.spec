%global debug_package %{nil}
%bcond check 1
%global crate rmcp-macros

Name:           rust-%{crate}
Version:        3.9.0
Release:        1%{?dist}
Summary:        Procedural macros for the Rust Model Context Protocol SDK

License:        Apache-2.0
URL:            https://github.com/modelcontextprotocol/rust-sdk
Source0:        %{crates_source}

BuildRequires:  cargo-rpm-macros
ExclusiveArch:  %{rust_arches}

%global _description %{expand:
Procedural macros for the Rust Model Context Protocol SDK.}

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
%license %{crate_instdir}/LICENSE
%doc %{crate_instdir}/CHANGELOG.md

%prep
%autosetup -n %{crate}-%{version}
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
%cargo_test -f local -- --lib
%endif

%changelog
* Sat Dec 26 2026 Linkwise Developers <linkwise.dev@gmail.com> - 3.9.0-1
- Prepare a local Fedora MCP dependency build.
