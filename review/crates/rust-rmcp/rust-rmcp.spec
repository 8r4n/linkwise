%global debug_package %{nil}
%bcond check 1
%global crate rmcp

Name:           rust-%{crate}
Version:        3.9.0
Release:        1%{?dist}
Summary:        Rust Model Context Protocol SDK for stdio servers

License:        Apache-2.0
URL:            https://github.com/modelcontextprotocol/rust-sdk
Source0:        %{crates_source}
# Keep the matched macros and the default server plus stdio feature set.
# Use Fedora rstest for the selected offline tests.
Patch0:         %{crate}-fedora.patch

BuildRequires:  cargo-rpm-macros
ExclusiveArch:  %{rust_arches}

%global _description %{expand:
Rust Model Context Protocol SDK for stdio servers.}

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
%{crate_instdir}/tests/
# Required by include_str! even on installations that omit documentation.
%{crate_instdir}/README.md
%license %{crate_instdir}/LICENSE
%doc %{crate_instdir}/CHANGELOG.md

%prep
%autosetup -n %{crate}-%{version}
# Remove the upstream workspace-only git hook installer.
rm build.rs
# Ship only the test targets declared by the server profile.
mv tests all-tests
mkdir tests
for test in async_rw_max_line_length deserialization result_type_wire stdio_response_concurrency tool_macro_annotations; do
    mv "all-tests/test_$test.rs" tests/
done
mv all-tests/test_deserialization tests/
rm -r all-tests
%cargo_prep

%generate_buildrequires
%cargo_generate_buildrequires -f transport-io

%build
%cargo_build -f transport-io

%install
%cargo_install_crate

%if %{with check}
%check
%cargo_test -f transport-io -- --lib --tests
%endif

%changelog
* Sat Dec 26 2026 Linkwise Developers <linkwise.dev@gmail.com> - 3.9.0-1
- Prepare a local Fedora MCP dependency build.
