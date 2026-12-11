#requires -Version 7.0
<#
.SYNOPSIS
Tests the native Linkwise preview on a clean, disposable Windows machine.
.DESCRIPTION
Run elevated. The two PreviousInstaller parameters enable direct-Setup-to-WinGet
upgrade trials for stopped and running stations. Omission is reported as skipped.
Use -Catalog after indexing to exercise the public source with the same manifest
as a reference. Local mode restores the original LocalManifestFiles setting.
The harness verifies its fixtures before deleting them. On failure it leaves the
VM intact for inspection. Restore the VM snapshot before trying again.
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string] $ManifestDirectory,
    [string] $PreviousInstaller,
    [ValidatePattern('^[0-9a-fA-F]{64}$')][string] $PreviousInstallerSha256,
    [ValidateSet('x64', 'arm64')][string] $ExpectedArchitecture,
    [string] $EvidenceDirectory = (Join-Path ([IO.Path]::GetTempPath()) "linkwise-winget-$([guid]::NewGuid())"),
    [switch] $Catalog,
    [switch] $RequireSigned
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

function Invoke-BenchCommand([string]$Label, [string]$Executable, [string[]]$Arguments) {
    $psi = [Diagnostics.ProcessStartInfo]::new()
    $psi.FileName = $Executable
    $psi.UseShellExecute = $false
    $psi.RedirectStandardOutput = $true
    $psi.RedirectStandardError = $true
    foreach ($argValue in $Arguments) { $psi.ArgumentList.Add($argValue) }
    Write-Host "[$Label] $Executable $($Arguments -join ' ')"
    $process = [Diagnostics.Process]::Start($psi)
    try {
        $out = $process.StandardOutput.ReadToEndAsync()
        $err = $process.StandardError.ReadToEndAsync()
        if (-not $process.WaitForExit(300000)) {
            $process.Kill($true)
            throw "$Label timed out after five minutes"
        }
        $log = $out.GetAwaiter().GetResult() + $err.GetAwaiter().GetResult()
        $log | Set-Content -LiteralPath (Join-Path $EvidenceDirectory "$Label.log") -Encoding utf8
        if ($process.ExitCode -ne 0) { throw "$Label returned $($process.ExitCode): $log" }
        return $log.Trim()
    } finally { $process.Dispose() }
}

function Get-Registration {
    # Check every machine registry view for duplicate or misplaced ARP entries.
    foreach ($view in 'Registry64', 'Registry32') {
        $machine = [Microsoft.Win32.RegistryKey]::OpenBaseKey('LocalMachine', $view)
        try {
            $uninstall = $machine.OpenSubKey('SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall')
            if ($null -eq $uninstall) { continue }
            try {
                foreach ($keyName in $uninstall.GetSubKeyNames()) {
                    $key = $uninstall.OpenSubKey($keyName)
                    if ($null -eq $key) { continue }
                    try {
                        $name = $key.GetValue('DisplayName')
                        if ($keyName -eq $productCode -or $name -eq $displayName) {
                            [pscustomobject]@{ View = $view; Key = $keyName; Name = $name
                                Publisher = $key.GetValue('Publisher'); Version = $key.GetValue('DisplayVersion') }
                        }
                    } finally { $key.Dispose() }
                }
            } finally { $uninstall.Dispose() }
        } finally { $machine.Dispose() }
    }
}

function Get-InstalledRegistration([string]$Version) {
    $items = @(Get-Registration)
    if ($items.Count -ne 1) { throw "Expected one Linkwise registration, found $($items.Count)" }
    $item = $items[0]
    if ($item.View -ne 'Registry64' -or $item.Key -ne $productCode -or $item.Name -ne $displayName -or
        $item.Publisher -ne 'Linkwise project' -or ($Version -and $item.Version -ne $Version)) {
        throw "Unexpected Installed apps registration: $($item | ConvertTo-Json -Compress)"
    }
    return $item
}

function Get-CheckedService([string]$State) {
    $deadline = [DateTime]::UtcNow.AddSeconds(30)
    do {
        $service = Get-CimInstance Win32_Service -Filter "Name='LinkwiseModem'"
        if ($service -and $service.State -eq $State) { break }
        Start-Sleep -Milliseconds 300
    } while ([DateTime]::UtcNow -lt $deadline)
    if (-not $service -or $service.State -ne $State -or $service.StartMode -ne 'Manual' -or
        $service.StartName -ne 'NT AUTHORITY\LocalService') { throw "Unexpected service state for $State" }
    if ($State -eq 'Running' -and (Get-Process -Id $service.ProcessId).SessionId -ne 0) {
        throw 'The service is running outside Session 0'
    }
    return $service | Select-Object State, StartMode, StartName, ProcessId, PathName
}

function Assert-ArchitectureDigest([string]$installerText, [string]$arch, [string]$digest) {
    # WinGet validates the YAML. Extract the single architecture block emitted by
    # winget_manifest.py to independently compare the exact downloaded bytes.
    $archPattern = "(?m)^[ ]*-[ ]*Architecture:[ ]*$arch[ ]*\r?\n(?:^[ ]+[^-\s][^\r\n]*\r?\n?)+"
    $blocks = [regex]::Matches($installerText,$archPattern)
    if ($blocks.Count -ne 1) { throw "Expected one generated installer entry for $arch" }
    if ($blocks[0].Value -notmatch "(?im)^\s*InstallerSha256:\s*['`"]?$digest['`"]?\s*$") { throw 'Downloaded SHA-256 differs from the reference manifest.' }
}

function Get-NativeImageMachine([string]$Path) {
    $reader = [IO.BinaryReader]::new([IO.File]::OpenRead($Path))
    try {
        if ($reader.ReadUInt16() -ne 0x5a4d) { throw "Invalid executable: $Path" }
        $reader.BaseStream.Position = 0x3c
        $offset = $reader.ReadInt32()
        $reader.BaseStream.Position = $offset
        if ($reader.ReadUInt32() -ne 0x4550) { throw "Invalid PE header: $Path" }
        switch ($reader.ReadUInt16()) {
            0x8664 { return 'x64' }
            0xaa64 { return 'arm64' }
            default { throw "Unexpected PE machine: $Path" }
        }
    } finally { $reader.Dispose() }
}

function Get-SignatureRecord([string]$Path) {
    $sig = Get-AuthenticodeSignature -FilePath $Path
    if ($sig.Status -notin 'Valid','NotSigned') { throw "Untrusted or invalid signature on $Path ($($sig.Status))" }
    if (($RequireSigned -or $setupSigner) -and ($sig.Status -ne 'Valid' -or -not $sig.TimeStamperCertificate)) {
        throw "Expected a valid timestamped signature on $Path (actual $($sig.Status))"
    }
    if ($setupSigner -and $sig.SignerCertificate.Thumbprint -ne $setupSigner) {
        throw "Installed file and Setup have different signers: $Path"
    }
    return [ordered]@{ file = [IO.Path]::GetFileName($Path); status = $sig.Status.ToString()
        signer = if ($sig.SignerCertificate) { $sig.SignerCertificate.Thumbprint } else { $null }
        timestamped = [bool]$sig.TimeStamperCertificate }
}

function New-StationFixtures {
    # This missing device and unused profile exercise persistence without using a radio.
    $json = @{ version = 1; callsign = 'W1AW'
        input = @{ name = "Missing WinGet fixture $([guid]::NewGuid())"; channel = 0 }
        output = @{ name = 'Unused output'; channel = 0 }
    } | ConvertTo-Json
    foreach ($entry in @(@($stationFile,$json), @($profileFile,'{"note":"operator-owned test profile"}'))) {
        $file = [IO.File]::Open($entry[0], [IO.FileMode]::CreateNew, [IO.FileAccess]::Write)
        try { $bytes = [Text.Encoding]::UTF8.GetBytes($entry[1]); $file.Write($bytes,0,$bytes.Length) }
        finally { $file.Dispose() }
    }
}

function Get-FixtureRecord {
    $result = [ordered]@{ directoryAcl = (Get-Acl -LiteralPath $stationDirectory).Sddl }
    foreach ($path in $stationFile, $profileFile) {
        $result[[IO.Path]::GetFileName($path)] = [ordered]@{
            sha256 = (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash
            acl = (Get-Acl -LiteralPath $path).Sddl
        }
    }
    return $result
}

function Assert-FixturesUnchanged($Before) {
    $now = Get-FixtureRecord
    if (($Before | ConvertTo-Json -Compress) -cne ($now | ConvertTo-Json -Compress)) {
        throw 'Station directory permissions, file contents or file permissions changed'
    }
    return $now
}

function Assert-CleanInstallLocations {
    foreach ($path in $appDirectory, $eventSource, $shortcutDirectory) {
        if (Test-Path -LiteralPath $path) { throw "Expected an absent installation path: $path" }
    }
    if (@(Get-Registration).Count -or (Get-CimInstance Win32_Service -Filter "Name='LinkwiseModem'")) {
        throw 'Expected machine without a Linkwise installation or service'
    }
}

function Test-InstalledCandidate([string]$CaseName,[string]$State) {
    $arp = Get-InstalledRegistration $version
    $svc = Get-CheckedService $State
    foreach ($file in 'linkwise.exe', 'linkwise-modemd.exe') {
        $path = Join-Path $appDirectory $file
        if ((Get-NativeImageMachine $path) -ne $arch) { throw "Unexpected architecture of $file" }
    }
    foreach ($file in 'Configure-Winlink.ps1', 'docs\Station-setup.md', 'docs\Install.md',
             'docs\Winlink-Quick-Start.md', 'docs\LICENSE', 'docs\THIRD-PARTY-NOTICES.txt') {
        if (-not (Test-Path -LiteralPath (Join-Path $appDirectory $file) -PathType Leaf)) { throw "Missing $file" }
    }
    if (-not (Test-Path -LiteralPath $eventSource) -or
        -not (Test-Path -LiteralPath (Join-Path $shortcutDirectory 'Linkwise Modem PowerShell.lnk'))) {
        throw 'Missing Linkwise event source or PowerShell shortcut'
    }
    $modem = Join-Path $appDirectory 'linkwise-modemd.exe'
    if ((Invoke-BenchCommand "$CaseName-version" $modem @('--version')) -ne "linkwise-modemd $version") {
        throw 'Installed daemon version differs from WinGet manifest'
    }
    $null = Invoke-BenchCommand "$CaseName-simulation" $modem @('--simulate')
    $null = Invoke-BenchCommand "$CaseName-cli" (Join-Path $appDirectory 'linkwise.exe') @('--help')
    $listArgs = if ($Catalog) { $catalogArgs } else { @('--name',$displayName,'--exact') }
    $null = Invoke-BenchCommand "$CaseName-list" $winget (@('list') + $listArgs + $common)
    return [ordered]@{ registration = $arp; service = $svc
        signatures = @(foreach ($f in 'linkwise.exe','linkwise-modemd.exe','unins000.exe') {
            Get-SignatureRecord (Join-Path $appDirectory $f)
        }) }
}

if (-not $IsWindows) { throw 'This test requires a disposable Windows host.' }
$admin = [Security.Principal.WindowsPrincipal]::new([Security.Principal.WindowsIdentity]::GetCurrent())
if (-not $admin.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw 'Use an elevated PowerShell session on a clean disposable Windows machine.'
}
if ([bool]$PreviousInstaller -ne [bool]$PreviousInstallerSha256) {
    throw 'Provide both PreviousInstaller and PreviousInstallerSha256 to test upgrades.'
}
$arch = [Runtime.InteropServices.RuntimeInformation]::OSArchitecture.ToString().ToLowerInvariant()
if ($arch -notin 'x64','arm64' -or ($ExpectedArchitecture -and $arch -ne $ExpectedArchitecture) -or
    -not [Environment]::Is64BitProcess) { throw "Expected a 64-bit shell on the requested architecture (OS $arch)" }
$os = Get-CimInstance Win32_OperatingSystem
if ([int]$os.BuildNumber -lt 22000) { throw 'Linkwise requires Windows build 22000 or newer.' }
$ManifestDirectory = (Resolve-Path -LiteralPath $ManifestDirectory).Path
$id = 'Linkwise.Modem.Preview'
$versionText = Get-Content -Raw -LiteralPath (Join-Path $ManifestDirectory "$id.yaml")
if ($versionText -notmatch '(?m)^PackageVersion:\s*[''"]?(\d+\.\d+\.\d+)[''"]?\s*$') {
    throw 'Expected a numeric version in the Linkwise version manifest.'
}
$version = $Matches[1]
if ($PreviousInstaller) {
    $PreviousInstaller = (Resolve-Path -LiteralPath $PreviousInstaller).Path
    if ((Get-FileHash -LiteralPath $PreviousInstaller -Algorithm SHA256).Hash -ne $PreviousInstallerSha256) {
        throw 'Previous installer SHA-256 mismatch.'
    }
}
# A package directory and its execution alias may both occur on PATH. Resolve
# the first executable using the same precedence as command invocation.
$winget = @(Get-Command winget.exe -CommandType Application -ErrorAction Stop)[0].Source
$productCode = 'io.github.8r4n.linkwise.modem_is1'
$displayName = 'Linkwise Modem Preview'
$stationDirectory = Join-Path $env:ProgramData 'Linkwise'
$stationFile = Join-Path $stationDirectory 'station.json'
$profileFile = Join-Path $stationDirectory 'winget-test-profile.json'
$appDirectory = Join-Path $env:ProgramFiles 'Linkwise Modem'
$eventSource = 'HKLM:\SYSTEM\CurrentControlSet\Services\EventLog\Application\LinkwiseModem'
$shortcutDirectory = Join-Path ([Environment]::GetFolderPath('CommonPrograms')) 'Linkwise Modem'
Assert-CleanInstallLocations
if (Test-Path -LiteralPath $stationDirectory) {
    $dir = Get-Item -Force -LiteralPath $stationDirectory
    if (-not $dir.PSIsContainer -or ($dir.Attributes -band [IO.FileAttributes]::ReparsePoint) -or
        @(Get-ChildItem -LiteralPath $stationDirectory -Force).Count) {
        throw 'Refusing to use an existing station directory containing data or a redirection.'
    }
}
if (Test-Path -LiteralPath $EvidenceDirectory) {
    if (@(Get-ChildItem -Force -LiteralPath $EvidenceDirectory).Count) { throw 'Use an empty evidence directory.' }
} else { $null = New-Item -ItemType Directory -Path $EvidenceDirectory }
$EvidenceDirectory = (Resolve-Path -LiteralPath $EvidenceDirectory).Path
$common = @('--accept-source-agreements','--disable-interactivity')
$catalogArgs = @('--id',$id,'--exact','--source','winget')
$selector = if ($Catalog) { $catalogArgs } else { @('--manifest',$ManifestDirectory) }
$report = [ordered]@{ status = 'started'; package = $id; version = $version; architecture = $arch
    os = $os.Caption; build = $os.BuildNumber; workstation = ($os.ProductType -eq 1); elevated = $true
    mode = if ($Catalog) { 'catalog' } else { 'local-manifest' }
    previousInstallerSha256 = $PreviousInstallerSha256; upgrades = 'skipped'; cases = [ordered]@{} }
$restoreLocalManifestSetting = $false
$setupSigner = $null
try {
    $report.winget = Invoke-BenchCommand 'winget-version' $winget @('--version')
    if (-not $Catalog) {
        $settings = (Invoke-BenchCommand 'settings-before' $winget @('settings','export')) | ConvertFrom-Json
        if (-not $settings.adminSettings.LocalManifestFiles) {
            $restoreLocalManifestSetting = $true
            $null = Invoke-BenchCommand 'enable-local-manifests' $winget @('settings','--enable','LocalManifestFiles')
        }
    }
    $null = Invoke-BenchCommand 'validate' $winget @('validate','--manifest',$ManifestDirectory)
    if ($Catalog) { $null = Invoke-BenchCommand 'catalog-show' $winget (@('show') + $selector + $common) }
    $downloadDir = Join-Path $EvidenceDirectory 'download'
    $null = Invoke-BenchCommand 'download' $winget (@('download','--architecture',$arch,'--download-directory',$downloadDir) + $selector + $common)
    $files = @(Get-ChildItem -LiteralPath $downloadDir -Filter '*.exe' -File -Recurse)
    if ($files.Count -ne 1) { throw 'Expected exactly one downloaded installer for this architecture.' }
    $setup = $files[0]
    $digest = (Get-FileHash -LiteralPath $setup.FullName -Algorithm SHA256).Hash
    $installerText = Get-Content -Raw -LiteralPath (Join-Path $ManifestDirectory "$id.installer.yaml")
    Assert-ArchitectureDigest $installerText $arch $digest
    $vi = $setup.VersionInfo
    $setupVersion = "$($vi.FileMajorPart).$($vi.FileMinorPart).$($vi.FileBuildPart).$($vi.FilePrivatePart)"
    if ($setupVersion -ne "$version.0") { throw "Unexpected Setup version $setupVersion" }
    $report.download = [ordered]@{ sha256 = $digest; setupVersion = $setupVersion; signature = Get-SignatureRecord $setup.FullName }
    $setupSigner = $report.download.signature.signer
    if ($setupSigner -and -not $report.download.signature.timestamped) { throw 'Signed Setup lacks a timestamp' }
    Remove-Item -LiteralPath $setup.FullName # Record the digest, keep binaries out of test log artifacts.

    $cases = @('fresh-default','fresh-silent')
    if ($PreviousInstaller) { $cases += 'upgrade-stopped','upgrade-running'; $report.upgrades = 'started' }
    foreach ($case in $cases) {
        Assert-CleanInstallLocations
        $state = 'Stopped'
        $entry = [ordered]@{}
        $report.cases[$case] = $entry
        if ($case.StartsWith('upgrade-')) {
            $null = Invoke-BenchCommand "$case-direct" $PreviousInstaller @('/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART')
            $entry.previousRegistration = Get-InstalledRegistration
            if ([version]$entry.previousRegistration.Version -ge [version]$version) { throw 'Upgrade fixture must be an older numeric version.' }
            New-StationFixtures
            $entry.fixturesBefore = Get-FixtureRecord
            if ($case -eq 'upgrade-running') { Start-Service -Name LinkwiseModem; $state = 'Running' }
            $entry.previousService = Get-CheckedService $state
            $null = Invoke-BenchCommand "$case-winget" $winget (@('upgrade','--silent') + $selector + $common)
            $entry.fixturesAfterUpgrade = Assert-FixturesUnchanged $entry.fixturesBefore
        } else {
            $installArgs = @('install')
            if ($case -eq 'fresh-silent') { $installArgs += '--silent' }
            $null = Invoke-BenchCommand "$case-winget" $winget ($installArgs + $selector + $common)
            New-StationFixtures
            $entry.fixturesBefore = Get-FixtureRecord
        }
        $entry.installed = Test-InstalledCandidate $case $state
        $null = Invoke-BenchCommand "$case-remove" $winget (@('uninstall','--silent') + $selector + $common)
        # Inno's temporary uninstall process can outlive WinGet briefly.
        $deadline = [DateTime]::UtcNow.AddSeconds(20)
        while ((Test-Path -LiteralPath $appDirectory) -and [DateTime]::UtcNow -lt $deadline) { Start-Sleep -Milliseconds 200 }
        Assert-CleanInstallLocations
        $entry.fixturesAfterUninstall = Assert-FixturesUnchanged $entry.fixturesBefore
        Remove-Item -LiteralPath $stationFile, $profileFile
        $entry.status = 'passed'
    }
    if ($PreviousInstaller) { $report.upgrades = 'passed' }
    $report.status = 'passed'
} catch {
    $report.status = 'failed'
    $report.error = $_.Exception.Message
    throw
} finally {
    if ($restoreLocalManifestSetting) {
        try { $null = Invoke-BenchCommand 'restore-local-manifests' $winget @('settings','--disable','LocalManifestFiles') }
        catch { $report.status = 'failed'; $report.settingsRestoreError = $_.Exception.Message; Write-Warning $_ }
    }
    $report | ConvertTo-Json -Depth 9 | Set-Content -LiteralPath (Join-Path $EvidenceDirectory 'lifecycle.json') -Encoding utf8
    Write-Host "WinGet lifecycle evidence saved to $EvidenceDirectory"
}
if ($report.status -ne 'passed') { throw 'WinGet lifecycle failed. See lifecycle.json.' }
