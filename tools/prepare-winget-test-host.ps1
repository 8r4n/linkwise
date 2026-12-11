# Run only on disposable Windows test hosts. Install App Installer when missing or too old for the manifest.
#requires -Version 7.0
$ErrorActionPreference = 'Stop'
$minimum = [version]'1.28'
function Get-TestWinGetVersion {
    $command = Get-Command winget.exe -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($command) {
        $raw = & $command.Source --version
        if ($LASTEXITCODE -eq 0 -and "$raw" -match '^v?(\d+\.\d+(?:\.\d+){0,2})') { return [version]$Matches[1] }
    }
    return [version]'0.0'
}
if ((Get-TestWinGetVersion) -lt $minimum) {
    Install-Module Microsoft.WinGet.Client -RequiredVersion 1.29.380 -Scope CurrentUser -Repository PSGallery -Force
    Import-Module Microsoft.WinGet.Client -RequiredVersion 1.29.380
    Repair-WinGetPackageManager -AllUsers
    $env:Path += ";$env:LOCALAPPDATA\Microsoft\WindowsApps"
}
$installed = Get-TestWinGetVersion
if ($installed -lt $minimum) { throw "WinGet $minimum or later is needed. Detected $installed." }
Write-Host "Using WinGet $installed"
