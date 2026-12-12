# Run only on a disposable Windows test host. Keep the client's existing WinGet if usable.
#requires -Version 7.0
$ErrorActionPreference = 'Stop'
$minimum = [version]'1.28'
function Get-TestWinGetVersion {
    $command = Get-Command winget.exe -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($command) {
        try { $raw = & $command.Source --version } catch { return [version]'0.0' }
        if ($LASTEXITCODE -eq 0 -and "$raw" -match '^v?(\d+\.\d+(?:\.\d+){0,2})') { return [version]$Matches[1] }
    }
    return [version]'0.0'
}

if ((Get-TestWinGetVersion) -lt $minimum) {
    # Use inbox Windows PowerShell for Appx. Images can have App Installer
    # staged for other accounts without an execution alias for the CI user.
    $winPS = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
    $existing = & $winPS -NoProfile -NonInteractive -Command {
        $ErrorActionPreference = 'Stop'
        $app = Get-AppxPackage -Name Microsoft.DesktopAppInstaller
        if (-not $app -and (Get-AppxPackage -AllUsers -Name Microsoft.DesktopAppInstaller -ErrorAction SilentlyContinue)) {
            try {
                Add-AppxPackage -RegisterByFamilyName -MainPackage Microsoft.DesktopAppInstaller_8wekyb3d8bbwe
                $app = Get-AppxPackage -Name Microsoft.DesktopAppInstaller
            } catch { Write-Verbose "A staged package could not be registered: $_" }
        }
        if ($app) { $app.InstallLocation }
    }
    if ($LASTEXITCODE -eq 0 -and $existing -and (Test-Path -LiteralPath (Join-Path $existing 'winget.exe'))) {
        $env:Path = "$existing;$env:Path"
    }
}
if ((Get-TestWinGetVersion) -lt $minimum) {
    # Install Microsoft's versioned release for this runner user, including
    # the native framework packages from the same release. No Store sign-in.
    $base = 'https://github.com/microsoft/winget-cli/releases/download/v1.30.320'
    $dependencies = 'DesktopAppInstaller_Dependencies.zip'
    $package = 'Microsoft.DesktopAppInstaller_8wekyb3d8bbwe.msixbundle'
    $assets = @{
        $dependencies = '30201a7a84d2204ec2f22729794f86f726cde5c6f33437d1e54a2bc113b500a0'
        $package = 'b2e5161a4e767b18965712a709ddb1b9c01e277a315deb0e125637fa2e627a3c'
    }
    $arch = [Runtime.InteropServices.RuntimeInformation]::OSArchitecture.ToString().ToLowerInvariant()
    if ($arch -notin 'x64','arm64') { throw "Unsupported test-host architecture $arch" }
    $work = New-Item -ItemType Directory -Path (Join-Path ([IO.Path]::GetTempPath()) "linkwise-appinstaller-$([guid]::NewGuid())")
    try {
        foreach ($asset in $assets.Keys) {
            $path = Join-Path $work.FullName $asset
            Invoke-WebRequest -Uri "$base/$asset" -OutFile $path -MaximumRetryCount 3 -RetryIntervalSec 3
            if ((Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash -ne $assets[$asset]) {
                throw "Microsoft App Installer dependency digest mismatch for $asset"
            }
        }
        Expand-Archive -LiteralPath (Join-Path $work.FullName $dependencies) -DestinationPath $work.FullName
        $installedLocation = & $winPS -NoProfile -NonInteractive -Command {
            param($Directory, $Architecture, $Bundle)
            $ErrorActionPreference = 'Stop'
            $dep = @(Get-ChildItem -LiteralPath (Join-Path $Directory $Architecture) -Filter '*.appx' -File)
            if (-not $dep.Count) { throw "Missing native App Installer dependencies for $Architecture" }
            $missing = @(foreach ($file in $dep) {
                # Official filenames encode the framework name, version and architecture.
                $name, $version, $null = $file.BaseName.Split('_')
                $ready = Get-AppxPackage -Name $name | Where-Object {
                    $_.Architecture.ToString() -in $Architecture, 'Neutral' -and [version]$_.Version -ge [version]$version
                }
                if (-not $ready) { $file.FullName }
            })
            $options = @{ Path = (Join-Path $Directory $Bundle); ForceApplicationShutdown = $true }
            if ($missing.Count) { $options.DependencyPath = $missing }
            Add-AppxPackage @options
            (Get-AppxPackage -Name Microsoft.DesktopAppInstaller).InstallLocation
        } -Args $work.FullName, $arch, $package
        if ($LASTEXITCODE -ne 0 -or -not $installedLocation) { throw 'App Installer registration did not succeed.' }
        $env:Path = "$installedLocation;$env:Path"
    } finally { Remove-Item -LiteralPath $work.FullName -Recurse -Force }
}
$installed = Get-TestWinGetVersion
if ($installed -lt $minimum) { throw "WinGet $minimum or later is needed. Detected $installed." }
Write-Host "Using WinGet $installed"
