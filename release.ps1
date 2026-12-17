# Publish a new MrCaptions version as a GitHub Release (the in-app updater picks it up).
# Usage: powershell -ExecutionPolicy Bypass -File release.ps1 -Version 1.0.1 -Notes "What changed"
param([Parameter(Mandatory = $true)][string]$Version, [string]$Notes = "Bug fixes and improvements.")
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
if ($Version -notmatch '^\d+\.\d+\.\d+$') { throw "Version must look like 1.2.3" }
$init = "acs\__init__.py"
(Get-Content $init -Raw -Encoding utf8) -replace '__version__ = "[^"]*"', "__version__ = `"$Version`"" |
    Set-Content $init -Encoding utf8 -NoNewline
& powershell -ExecutionPolicy Bypass -File build.ps1
if ($LASTEXITCODE) { throw "build failed" }
New-Item -ItemType Directory -Force release | Out-Null
# Only the installer is published (no zips): new users install it, and the in-app Update button downloads it
# and runs it silently into the user's own folder (projects, models, settings are kept).
git add -A
git commit -m "MrCaptions v$Version" -m $Notes
git tag "v$Version"
# code -> the PRIVATE repo (smartbwp/mrcaptions-src); downloads -> the PUBLIC repo (smartbwp/mrcaptions, README only)
git push origin HEAD --tags
$setup = "release\MrCaptions-Setup-$Version.exe"
& "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe" /Q "/DAppVer=$Version" installer.iss
if ($LASTEXITCODE) { throw "installer failed" }
gh release create "v$Version" $setup -R smartbwp/mrcaptions --target main --title "MrCaptions v$Version" --notes $Notes
Write-Host "Released v$Version"
