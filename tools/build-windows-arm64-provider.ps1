#requires -Version 7.3
# Use a fresh Windows ARM64 worker. See packaging/windows/chat-provider.md.
[CmdletBinding()]
param()
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
if (!$IsWindows -or [System.Runtime.InteropServices.RuntimeInformation]::ProcessArchitecture -ne 'Arm64') {
    throw 'Use native ARM64 PowerShell on Windows'
}
if ($env:VSCMD_ARG_TGT_ARCH -ne 'arm64' -or $env:VSCMD_ARG_HOST_ARCH -ne 'arm64') {
    throw 'Initialize an arm64 host and target Visual Studio developer shell first'
}
foreach ($tool in 'clang-cl.exe','clang.exe','link.exe','dumpbin.exe','cmake.exe','ninja.exe','go.exe','perl.exe','cargo.exe','tar.exe') {
    Get-Command -CommandType Application $tool
}
if (!(rustc -vV | Select-String '^host: aarch64-pc-windows-msvc$')) { throw 'Need native Rust' }
if (!(clang-cl --version | Select-String 'Target: (aarch64|arm64)-pc-windows-msvc')) {
    throw 'Need native ClangCL'
}
if ((go env GOARCH) -ne 'arm64') { throw 'Use native ARM64 Go' }
$env:LIBCLANG_PATH = Split-Path (Get-Command clang-cl.exe).Source
if (!(Test-Path -LiteralPath "$env:LIBCLANG_PATH\libclang.dll" -PathType Leaf)) {
    throw 'Need ARM64 libclang.dll next to clang-cl.exe'
}
$root = Split-Path $PSScriptRoot
$prefix = Join-Path $root 'rust\target\linkwise-aws-lc-arm64'
if (Test-Path -LiteralPath $prefix) { throw "Use a clean checkout. Provider already exists at $prefix" }
$work = Join-Path ([IO.Path]::GetTempPath()) ('lc-' + [guid]::NewGuid().ToString('N').Substring(0,12))
$work = (New-Item -ItemType Directory -Path $Work).FullName
Write-Host "Temporary provider build in $work"
$src = Join-Path $work 'aws-lc-5.17.0'
$build = Join-Path $work 'build'
$tools = Join-Path $work 'tools'
$archive = Join-Path $work 'v5.17.0.tar.gz'
$uri = 'https://codeload.github.com/aws/aws-lc/tar.gz/refs/tags/v5.17.0'
Invoke-WebRequest -Uri $uri -OutFile $archive -MaximumRetryCount 2
if ((Get-Item $archive).Length -ne 156630466 -or
    (Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash -ne
    'c3b70500ed9e693ee9174bf5eb6a0c56210ceed7389dd4b72d0ad1a707836ff5') {
    throw 'Unexpected AWS-LC source bytes'
}
tar.exe -xzf $archive -C $work
cargo install --locked --version '=0.73.2' --root $tools bindgen-cli
$env:PATH = "$tools\bin;$env:PATH"
bindgen --version
$env:CC = 'clang-cl'
$env:CXX = 'clang-cl'
$env:CMAKE_GENERATOR = 'Ninja'
$options = @(
    '-G','Ninja','-S',$src,'-B',$build,"-DCMAKE_INSTALL_PREFIX=$prefix",
    '-DCMAKE_BUILD_TYPE=Release','-DCMAKE_INSTALL_BINDIR=bin','-DCMAKE_INSTALL_LIBDIR=lib',
    '-DFIPS=ON','-DBUILD_SHARED_LIBS=ON','-DBUILD_TESTING=ON',
    '-DBUILD_LIBSSL=OFF','-DBUILD_TOOL=OFF','-DGENERATE_RUST_BINDINGS=ON'
)
cmake @options
Get-Content "$build\CMakeCache.txt" | Select-String '^(CMAKE_(ASM_COMPILER|C_COMPILER|CXX_COMPILER|LINKER|BUILD_TYPE)|BUILD_SHARED_LIBS|FIPS|GENERATE_RUST_BINDINGS):'
cmake --build $build --target crypto test_fips rust_bindings --parallel 3
cmake --install $build --prefix $prefix
foreach ($path in 'include\openssl\base.h','bin\crypto.dll','lib\crypto.lib','share\rust\aws_lc_bindings.rs') {
    $candidate = Get-Item -LiteralPath (Join-Path $prefix $path)
    if ($candidate.Length -eq 0 -or $candidate.Attributes -band [IO.FileAttributes]::ReparsePoint) {
        throw "Invalid provider component $path"
    }
    Get-FileHash -LiteralPath $candidate.FullName -Algorithm SHA256
}
$base = Get-Content -Raw -LiteralPath "$prefix\include\openssl\base.h"
if ($base -notmatch '(?m)^#define AWSLC_VERSION_NUMBER_STRING "5\.17\.0"\s*$' -or
    $base -notmatch '(?m)^#define AWSLC_FIPS_VERSION_NUMBER 5\s*$') {
    throw 'Unexpected library or module version'
}
$env:VSLANG = '1033'
if (!(dumpbin.exe /nologo /headers "$prefix\bin\crypto.dll" | Select-String '^\s*AA64 machine \(ARM64\)')) {
    throw 'Unexpected provider architecture'
}
dumpbin.exe /nologo /dependents "$prefix\bin\crypto.dll"
# Test the exact installed DLL using the upstream KAT executable in a fresh
# folder, where the OS loader resolves crypto.dll beside the executable.
$probe = (New-Item -ItemType Directory -Path (Join-Path $work 'probe')).FullName
Copy-Item -LiteralPath "$build\util\fipstools\test_fips.exe","$prefix\bin\crypto.dll" -Destination $probe
$oldPath = $env:PATH
try {
    $env:PATH = "$env:SystemRoot\System32"
    $result = @(& "$probe\test_fips.exe")
    if ($LASTEXITCODE -ne 0 -or $result[-1] -cne 'PASS') { throw 'AWS-LC self-test failed' }
    Write-Host 'Installed AWS-LC self-test passed'
} finally {
    $env:PATH = $oldPath
}
# Only a successful self-test may mark this private installation ready.
$revision = '3368c472b359e47089b28c3d66937eb55bcbe75e'
Copy-Item -LiteralPath "$src\LICENSE" -Destination "$prefix\aws-lc-LICENSE"
Get-Content -Raw -LiteralPath "$src\NOTICE" | Add-Content -LiteralPath "$prefix\aws-lc-LICENSE" -Encoding utf8NoBOM
Set-Content -LiteralPath "$prefix\aws-lc-revision.txt" -Value $revision -Encoding ascii
Write-Host "Checked private AWS-LC installation under $prefix"
