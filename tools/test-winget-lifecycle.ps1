#requires -Version 7.0
<#
.SYNOPSIS
Tests the native Linkwise preview on a clean, disposable Windows machine.
.DESCRIPTION
Run elevated. The two PreviousInstaller parameters enable direct-Setup-to-WinGet
upgrade trials for stopped and running stations. Omission is reported as skipped.
Use -Catalog after indexing to exercise the public source with the same manifest
as a reference. Local mode restores the original LocalManifestFiles setting.
-DirectInstaller runs the equivalent native Setup lifecycle without calling WinGet.
-RunMode Silent covers silent install and both upgrades. DefaultProgress covers
only the default-progress fresh installation. Each can have its own evidence.
-ValidateOnly checks the manifest and the downloaded installer without running
Setup. Its evidence explicitly records that installation was not qualified.
An initially absent station directory is removed after its test files survive
uninstall and are verified. -CleanupEmptyTestStationDirectory permits the same
cleanup of a pre-existing empty directory on a disposable test host.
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
    [ValidateSet('All','Silent','DefaultProgress')][string] $RunMode = 'All',
    [string] $DirectInstaller,
    [switch] $Catalog,
    [switch] $RequireSigned,
    [switch] $ValidateOnly,
    [switch] $CleanupEmptyTestStationDirectory
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$script:benchCommandTimedOut = $false

function Write-WinGetTimeoutEvidence([string]$Label, [int]$ProcessId, [DateTime]$StartedUtc) {
    # A headless UAC or reputation prompt may leave the client waiting before
    # Setup writes an Inno log. Record evidence before terminating the trial.
    # Restrict process metadata to this command's tree and security UI in its
    # session. Do not dump command lines or other applications' logs.
    $processes = @(Get-CimInstance Win32_Process | Select-Object Name,ProcessId,ParentProcessId,SessionId)
    $tree = [Collections.Generic.HashSet[uint32]]::new()
    $null = $tree.Add($ProcessId)
    do {
        $changed = $false
        foreach ($item in $processes) {
            if ($tree.Contains($item.ParentProcessId) -and $tree.Add($item.ProcessId)) { $changed = $true }
        }
    } while ($changed)
    $current = $processes | Where-Object ProcessId -eq $ProcessId | Select-Object -First 1
    $interesting = @($processes | Where-Object {
        $tree.Contains($_.ProcessId) -or ($current -and $_.SessionId -eq $current.SessionId -and
            $_.Name -in 'consent.exe','smartscreen.exe')
    })
    # Titles can contain paths or personal data. Record only known generic
    # security-dialog titles; for other titles retain only their presence.
    $knownTitles = @('Windows protected your PC', 'Windows Defender SmartScreen',
        'Microsoft Defender SmartScreen', 'User Account Control', 'Open File - Security Warning')
    $records = @(foreach ($item in $interesting) {
        $title = ''
        try {
            $process = Get-Process -Id $item.ProcessId -ErrorAction Stop
            $title = [string]$process.MainWindowTitle
        } catch { }
        [pscustomobject]@{
            Name = $item.Name; ProcessId = $item.ProcessId
            ParentProcessId = $item.ParentProcessId; SessionId = $item.SessionId
            HasWindowTitle = [bool]$title
            RecognizedWindowTitle = if ($title -in $knownTitles) { $title } else { $null }
        }
    })
    $records | ConvertTo-Json -AsArray | Set-Content -LiteralPath (Join-Path $EvidenceDirectory "$Label-processes.json")
    $diag = Join-Path $env:LOCALAPPDATA 'Packages\Microsoft.DesktopAppInstaller_8wekyb3d8bbwe\LocalState\DiagOutputDir'
    if (Test-Path -LiteralPath $diag) {
        $index = 0
        foreach ($file in Get-ChildItem -LiteralPath $diag -Filter '*.log' -File) {
            if ($file.LastWriteTimeUtc -lt $StartedUtc -or $file.Name -notmatch '^(WinGet-|Linkwise\.Modem\.Preview)') { continue }
            # Log only recognized milestones. Raw diagnostic lines can
            # contain request data, identities, command arguments and URLs.
            $milestones = @(foreach ($line in Get-Content -LiteralPath $file.FullName -Tail 80 -ErrorAction SilentlyContinue) {
                $stage = switch -Regex ($line) {
                    'Installer hash verified|Successfully verified installer hash' { 'verified hash'; break }
                    'Installer args:' { 'prepared Setup'; break }
                    'Starting:.*with arguments' { 'requested Setup launch'; break }
                    'Installer (completed|exit code)' { 'Setup returned'; break }
                    'SmartScreen' { 'SmartScreen diagnostic'; break }
                    'failed|error|exception' { 'error diagnostic'; break }
                    default { $null }
                }
                if ($stage) { $stage }
            })
            $index++
            $milestones | Set-Content -LiteralPath (Join-Path $EvidenceDirectory "$Label-log-$index.stages")
        }
    }
}

function Invoke-BenchCommand([string]$Label, [string]$Executable, [string[]]$Arguments) {
    # Direct Inno invocations can fail after extracting files while suppressing
    # dialogs. Save their own log so a service-registration failure is visible.
    if ($Arguments -contains '/SUPPRESSMSGBOXES') {
        $Arguments += '/LOG=' + (Join-Path $EvidenceDirectory "$Label-inno.log")
    }
    $psi = [Diagnostics.ProcessStartInfo]::new()
    $psi.FileName = $Executable
    $psi.UseShellExecute = $false
    $psi.RedirectStandardOutput = $true
    $psi.RedirectStandardError = $true
    if ($DirectInstaller -and $Executable -eq $DirectInstaller) {
        # Exercise an inherited PowerShell 7 module path when launching Setup.
        # Setup must still resolve the built-in modules of its PowerShell 5 child.
        $psi.Environment['PSModulePath'] = $PSHOME + '\Modules'
    }
    foreach ($argValue in $Arguments) { $psi.ArgumentList.Add($argValue) }
    Write-Host "[$Label] $Executable $($Arguments -join ' ')"
    $started = [DateTime]::UtcNow
    $process = [Diagnostics.Process]::Start($psi)
    try {
        $out = $process.StandardOutput.ReadToEndAsync()
        $err = $process.StandardError.ReadToEndAsync()
        if (-not $process.WaitForExit(300000)) {
            $script:benchCommandTimedOut = $true
            try {
                if ($IsWindows -and $Executable -like '*winget.exe') {
                    Write-WinGetTimeoutEvidence $Label $process.Id $started
                }
            } catch { Write-Warning "Could not capture timeout diagnostics for ${Label}: $_" }
            $process.Kill($true)
            $null = $process.WaitForExit(3000)
            # WinGet may include request URLs in its console output. Export
            # only counts and recognizable progress markers on a timed-out run.
            $stdout = if ($out.Wait(3000)) { [string]$out.Result } else { '' }
            $stderr = if ($err.Wait(3000)) { [string]$err.Result } else { '' }
            $markers = @('Found Linkwise', 'Downloading', 'verified installer hash', 'Starting package install', 'Successfully installed') |
                Where-Object { $stdout -match [regex]::Escape($_) }
            [ordered]@{ timedOut = $true; stdoutChars = $stdout.Length; stderrChars = $stderr.Length; markers = @($markers) } |
                ConvertTo-Json | Set-Content -LiteralPath (Join-Path $EvidenceDirectory "$Label.log") -Encoding utf8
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
    if (-not $service) { throw "LinkwiseModem service is absent; expected $State." }
    if ($service.State -ne $State -or $service.StartMode -ne 'Manual' -or
        $service.StartName -ne 'NT AUTHORITY\LocalService') {
        throw "Expected $State/Manual/NT AUTHORITY\LocalService; observed $($service.State)/$($service.StartMode)/$($service.StartName)."
    }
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
        [ordered]@{ before = $Before; after = $now } | ConvertTo-Json -Depth 9 |
            Set-Content -LiteralPath (Join-Path $EvidenceDirectory "$activeCase-fixture-mismatch.json") -Encoding utf8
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
    $cli = Join-Path $appDirectory 'linkwise.exe'
    $caps = Invoke-BenchCommand "$CaseName-capabilities" $cli @('pki','capabilities') | ConvertFrom-Json
    if ($true -ne $caps.experimental_pq_chat -or $true -ne $caps.strict_profile_requires_encryption -or
        $caps.encryption_default -isnot [bool] -or $caps.encryption_default) {
        throw 'Installed chat must have a provider and leave encryption off by default'
    }
    $manifest = Get-Content -Raw (Join-Path $appDirectory 'docs\chat-provider.json') | ConvertFrom-Json
    $dlls = @(Get-ChildItem -LiteralPath $appDirectory -File | Where-Object {
        $_.Name -eq 'crypto.dll' -or $_.Name -like 'aws_lc_fips_*_crypto.dll'
    })
    if ($arch -eq 'arm64') {
        if ($manifest.provider -cne 'crypto.dll' -or
            $manifest.aws_lc_revision -cne '3368c472b359e47089b28c3d66937eb55bcbe75e') {
            throw 'Expected the pinned ARM64 provider'
        }
    } elseif ($manifest.provider -cnotmatch '^aws_lc_fips_\d+_\d+_\d+_crypto\.dll$') {
        throw 'Expected the versioned x64 provider'
    }
    $installerArchitecture = if ($arch -eq 'arm64') { 'arm64' } else { 'x64os' }
    if ($manifest.architecture -ne $installerArchitecture -or $dlls.Count -ne 1 -or $dlls[0].Name -cne $manifest.provider -or
        (Get-NativeImageMachine $dlls[0].FullName) -ne $arch -or
        (Get-FileHash -Algorithm SHA256 $dlls[0].FullName).Hash -ne $manifest.provider_sha256 -or
        (Get-FileHash -Algorithm SHA256 $cli).Hash -ne $manifest.cli_sha256) {
        throw 'Installed chat provider does not match the client'
    }
    $listArgs = if ($Catalog) { $catalogArgs } else { @('--name',$displayName,'--exact') }
    if (-not $DirectInstaller) {
        $null = Invoke-BenchCommand "$CaseName-list" $winget (@('list') + $listArgs + $common)
    }
    return [ordered]@{ registration = $arp; service = $svc
        signatures = @(foreach ($f in 'linkwise.exe','linkwise-modemd.exe','unins000.exe',$manifest.provider) {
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
if ($DirectInstaller -and ($Catalog -or $ValidateOnly)) { throw 'Direct installer and WinGet validation modes are separate.' }
if ($DirectInstaller) { $DirectInstaller = (Resolve-Path -LiteralPath $DirectInstaller).Path }
else { $winget = @(Get-Command winget.exe -CommandType Application -ErrorAction Stop)[0].Source }
$productCode = 'io.github.8r4n.linkwise.modem_is1'
$displayName = 'Linkwise Modem Preview'
$stationDirectory = Join-Path $env:ProgramData 'Linkwise'
$stationFile = Join-Path $stationDirectory 'station.json'
$profileFile = Join-Path $stationDirectory 'winget-test-profile.json'
$appDirectory = Join-Path $env:ProgramFiles 'Linkwise Modem'
$eventSource = 'HKLM:\SYSTEM\CurrentControlSet\Services\EventLog\Application\LinkwiseModem'
$shortcutDirectory = Join-Path ([Environment]::GetFolderPath('CommonPrograms')) 'Linkwise Modem'
if (Test-Path -LiteralPath $EvidenceDirectory) {
    if (@(Get-ChildItem -Force -LiteralPath $EvidenceDirectory).Count) { throw 'Use an empty evidence directory.' }
} else { $null = New-Item -ItemType Directory -Path $EvidenceDirectory }
$EvidenceDirectory = (Resolve-Path -LiteralPath $EvidenceDirectory).Path
$common = @('--accept-source-agreements','--disable-interactivity')
$catalogArgs = @('--id',$id,'--exact','--source','winget')
$selector = if ($Catalog) { $catalogArgs } else { @('--manifest',$ManifestDirectory) }
$report = [ordered]@{ status = 'started'; package = $id; version = $version; architecture = $arch
    os = $os.Caption; build = $os.BuildNumber; workstation = ($os.ProductType -eq 1); elevated = $true
    mode = if ($DirectInstaller) { 'direct-setup' } elseif ($Catalog) { 'catalog' } else { 'local-manifest' }; runMode = $RunMode
    validationOnly = [bool]$ValidateOnly; installationQualification = if ($ValidateOnly) { 'not-run' } else { 'started' }
    previousInstallerSha256 = $PreviousInstallerSha256; upgrades = 'skipped'; cases = [ordered]@{} }
$cases = @()
if (-not $ValidateOnly) {
    if ($RunMode -ne 'DefaultProgress') { $cases += 'fresh-silent' }
    if ($PreviousInstaller -and $RunMode -ne 'DefaultProgress') {
        $cases += 'upgrade-stopped','upgrade-running'; $report.upgrades = 'started'
    }
    if ($RunMode -ne 'Silent') { $cases += 'fresh-default' }
}
$directSwitches = @('/SP-','/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART')
foreach ($case in $cases) { $report.cases[$case] = [ordered]@{ status = 'not-run' } }
$restoreLocalManifestSetting = $false
$activeCase = $null
$setupSigner = $null
$stationDirectoryInitiallyExisted = Test-Path -LiteralPath $stationDirectory
try {
    Assert-CleanInstallLocations
    if (Test-Path -LiteralPath $stationDirectory) {
        $dir = Get-Item -Force -LiteralPath $stationDirectory
        if (-not $dir.PSIsContainer -or ($dir.Attributes -band [IO.FileAttributes]::ReparsePoint) -or
            @(Get-ChildItem -LiteralPath $stationDirectory -Force).Count) {
            throw 'Refusing to use an existing station directory containing data or a redirection.'
        }
    }
    if ($DirectInstaller) {
        $setup = Get-Item -LiteralPath $DirectInstaller
    } else {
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
    }
    $digest = (Get-FileHash -LiteralPath $setup.FullName -Algorithm SHA256).Hash
    $installerText = Get-Content -Raw -LiteralPath (Join-Path $ManifestDirectory "$id.installer.yaml")
    Assert-ArchitectureDigest $installerText $arch $digest
    $vi = $setup.VersionInfo
    $setupVersion = "$($vi.FileMajorPart).$($vi.FileMinorPart).$($vi.FileBuildPart).$($vi.FilePrivatePart)"
    if ($setupVersion -ne "$version.0") { throw "Unexpected Setup version $setupVersion" }
    $source = if ($DirectInstaller) { 'localInstaller' } else { 'download' }
    $report[$source] = [ordered]@{ sha256 = $digest; setupVersion = $setupVersion; signature = Get-SignatureRecord $setup.FullName }
    $setupSigner = $report[$source].signature.signer
    if ($setupSigner -and -not $report[$source].signature.timestamped) { throw 'Signed Setup lacks a timestamp' }
    if (-not $DirectInstaller) { Remove-Item -LiteralPath $setup.FullName } # Keep downloaded binaries out of log artifacts.

    foreach ($case in $cases) {
        $activeCase = $case
        try {
            Assert-CleanInstallLocations
            if ((Test-Path -LiteralPath $stationDirectory) -and @(Get-ChildItem -LiteralPath $stationDirectory -Force).Count) {
                throw 'A previous trial left station files on this disposable host.'
            }
            $state = 'Stopped'
            $entry = [ordered]@{ status = 'running' }
            $report.cases[$case] = $entry
            if ($case.StartsWith('upgrade-')) {
                $null = Invoke-BenchCommand "$case-direct" $PreviousInstaller @('/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART')
                $entry.previousRegistration = Get-InstalledRegistration
                if ([version]$entry.previousRegistration.Version -ge [version]$version) { throw 'Upgrade fixture must be an older numeric version.' }
                New-StationFixtures
                $entry.fixturesBefore = Get-FixtureRecord
                if ($case -eq 'upgrade-running') { Start-Service -Name LinkwiseModem; $state = 'Running' }
                $entry.previousService = Get-CheckedService $state
                if ($DirectInstaller) { $null = Invoke-BenchCommand "$case-setup" $DirectInstaller $directSwitches }
                else { $null = Invoke-BenchCommand "$case-winget" $winget (@('upgrade','--silent') + $selector + $common) }
                $entry.fixturesAfterUpgrade = Assert-FixturesUnchanged $entry.fixturesBefore
            } else {
                if ($DirectInstaller) {
                    $switches = if ($case -eq 'fresh-silent') { $directSwitches } else { @('/SP-','/SILENT','/SUPPRESSMSGBOXES','/NORESTART') }
                    $null = Invoke-BenchCommand "$case-setup" $DirectInstaller $switches
                } else {
                    $installArgs = @('install')
                    if ($case -eq 'fresh-silent') { $installArgs += '--silent' }
                    $null = Invoke-BenchCommand "$case-winget" $winget ($installArgs + $selector + $common)
                }
                New-StationFixtures
                $entry.fixturesBefore = Get-FixtureRecord
            }
            $entry.installed = Test-InstalledCandidate $case $state
            if ($DirectInstaller) {
                $null = Invoke-BenchCommand "$case-remove" (Join-Path $appDirectory 'unins000.exe') $directSwitches
            } else {
                $null = Invoke-BenchCommand "$case-remove" $winget (@('uninstall','--silent') + $selector + $common)
            }
            # Inno's temporary uninstall process can outlive WinGet briefly.
            $deadline = [DateTime]::UtcNow.AddSeconds(20)
            while ((Test-Path -LiteralPath $appDirectory) -and [DateTime]::UtcNow -lt $deadline) { Start-Sleep -Milliseconds 200 }
            Assert-CleanInstallLocations
            $entry.fixturesAfterUninstall = Assert-FixturesUnchanged $entry.fixturesBefore
            Remove-Item -LiteralPath $stationFile, $profileFile
            if ($CleanupEmptyTestStationDirectory -or -not $stationDirectoryInitiallyExisted) {
                # CI can opt in for its pre-existing smoke-test directory.
                # Otherwise only clean up a directory created by this run.
                # Verify the target remains trusted and empty in either case.
                $dir = Get-Item -Force -LiteralPath $stationDirectory
                if (-not $dir.PSIsContainer -or ($dir.Attributes -band [IO.FileAttributes]::ReparsePoint) -or
                    @(Get-ChildItem -Force -LiteralPath $stationDirectory).Count -or
                    (Get-Acl -LiteralPath $stationDirectory).GetOwner([Security.Principal.SecurityIdentifier]).Value -notin
                        @('S-1-5-18', 'S-1-5-32-544')) {
                    throw 'Refusing to remove an untrusted or nonempty test station directory.'
                }
                # Directory.Delete(path, false) fails atomically if another
                # file appears after the emptiness check; it does not recurse.
                [IO.Directory]::Delete($stationDirectory, $false)
            }
            $entry.status = 'passed'
        } catch {
            $report.cases[$case].status = 'failed'
            $report.cases[$case].error = $_.Exception.Message
            $report.status = 'failed'
            Write-Warning "$case failed: $($_.Exception.Message)"
            if ($script:benchCommandTimedOut) {
                # Terminating WinGet does not prove that a security prompt or
                # its installer process is gone. Do not contaminate later cases.
                foreach ($next in $cases) {
                    if ($report.cases[$next].status -eq 'not-run') {
                        $report.cases[$next].status = 'blocked by timed-out command'
                    }
                }
                break
            }
            # Continue independent cases only if the host is still clean.
            # Never remove a station or reset a policy to force another trial.
            try {
                Assert-CleanInstallLocations
                if ((Test-Path -LiteralPath $stationDirectory) -and @(Get-ChildItem -LiteralPath $stationDirectory -Force).Count) {
                    throw 'Station fixtures remain on the host.'
                }
            } catch {
                foreach ($next in $cases) {
                    if ($report.cases[$next].status -eq 'not-run') {
                        $report.cases[$next].status = 'blocked by earlier host or install failure'
                    }
                }
                break
            }
        }
    }
    if ($report.upgrades -eq 'started') {
        $report.upgrades = if ($report.cases['upgrade-stopped'].status -eq 'passed' -and
            $report.cases['upgrade-running'].status -eq 'passed') { 'passed' } else { 'incomplete' }
    }
    if ($report.status -ne 'failed') { $report.status = 'passed' }
    if (-not $ValidateOnly) { $report.installationQualification = $report.status }
} catch {
    $report.status = 'failed'
    $report.error = $_.Exception.Message
    if ($activeCase) { $report.cases[$activeCase].status = 'failed' }
    foreach ($name in $report.cases.Keys) {
        if ($report.cases[$name].status -eq 'not-run') { $report.cases[$name].status = 'blocked by failed prerequisite' }
    }
    if ($report.upgrades -eq 'started') { $report.upgrades = 'incomplete' }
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
