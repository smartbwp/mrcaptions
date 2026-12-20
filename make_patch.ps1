# Creates a tiny (~5 MB) delta patch zip (MrCaptions-Patch-<version>.zip) from dist\MrCaptions\
# Usage:  powershell -ExecutionPolicy Bypass -File make_patch.ps1 1.2.1
#   -Extra list.txt : also ship these folders/files of dist\MrCaptions (one relative path a line, e.g. _internal\numpy),
#                     for libraries whose version changed (see .github\scripts\patch_check.py)
param([Parameter(Mandatory=$true)][string]$Version, [switch]$IncludeAssets, [string]$Extra = "")
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$src = "dist\MrCaptions"
if (-not (Test-Path "$src\MrCaptions.exe")) { throw "Run build.ps1 first" }
New-Item -ItemType Directory -Force release | Out-Null
$stage = "temp\patch_stage"
Remove-Item $stage -Recurse -Force -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Force $stage | Out-Null
Copy-Item "$src\MrCaptions.exe" "$stage\" -Force
if (Test-Path "$src\README.md") { Copy-Item "$src\README.md" "$stage\" -Force }
if (Test-Path "$src\_internal\base_library.zip") {
    New-Item -ItemType Directory -Force "$stage\_internal" | Out-Null
    Copy-Item "$src\_internal\base_library.zip" "$stage\_internal\" -Force
}
if ($IncludeAssets -and (Test-Path "$src\_internal\assets")) {
    Copy-Item "$src\_internal\assets" "$stage\_internal\assets" -Recurse -Force
}
if ($Extra -and (Test-Path $Extra)) {
    foreach ($rel in Get-Content $Extra) {
        $rel = $rel.Trim()
        if (-not $rel) { continue }
        $from = Join-Path $src $rel
        if (-not (Test-Path $from)) { throw "Extra path not in the build: $rel" }
        $to = Join-Path $stage $rel
        New-Item -ItemType Directory -Force (Split-Path $to) | Out-Null
        Copy-Item $from $to -Recurse -Force
        Write-Host "  + $rel"
    }
}
$zip = "release\MrCaptions-Patch-$Version.zip"
Remove-Item $zip -Force -ErrorAction SilentlyContinue
Compress-Archive -Path "$stage\*" -DestinationPath $zip -CompressionLevel Optimal
Remove-Item $stage -Recurse -Force
$mb = [math]::Round((Get-Item $zip).Length / 1MB, 2)
Write-Host "Patch ready: $zip ($mb MB)"
