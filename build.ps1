# Builds the portable app: dist\MrCaptions\MrCaptions.exe (+ fonts, bin\ffmpeg, models\, gpu\ optional)
# Usage:  powershell -ExecutionPolicy Bypass -File build.ps1   [-WithGpu]  [-WithModel small]
param([switch]$WithGpu, [string]$WithModel = "")
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$py = ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) {
    py -3.12 -m venv .venv
    & $py -m pip install --upgrade pip
    & $py -m pip install -r requirements.txt pyinstaller
}
if (-not (Test-Path "bin\ffmpeg.exe")) {
    # FFmpeg essentials build (GPL, gyan.dev) - kept out of git because the exes are ~100 MB each
    New-Item -ItemType Directory -Force bin, temp | Out-Null
    Invoke-WebRequest "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip" -OutFile "temp\ffmpeg.zip"
    Expand-Archive "temp\ffmpeg.zip" "temp\ffmpeg_x" -Force
    Get-ChildItem "temp\ffmpeg_x" -Recurse -Include ffmpeg.exe, ffprobe.exe | Copy-Item -Destination bin -Force
    Remove-Item "temp\ffmpeg.zip", "temp\ffmpeg_x" -Recurse -Force
}
& $py -m PyInstaller --noconfirm --clean MrCaptions.spec
$out = "dist\MrCaptions"
# app files go inside _internal: the main folder shows only MrCaptions.exe, models\ and the README
foreach ($d in "fonts", "bin", "licenses", "assets") { Copy-Item $d "$out\_internal\$d" -Recurse -Force }
Copy-Item app.ico "$out\_internal\" -Force
Copy-Item README.md "$out\" -Force
Copy-Item LICENSE "$out\LICENSE.txt" -Force  # GPL-3.0: the license goes with every copy
New-Item -ItemType Directory -Force "$out\models" | Out-Null
if ($WithModel) { Copy-Item "models\$WithModel" "$out\models\$WithModel" -Recurse -Force }
if ($WithGpu -and (Test-Path gpu)) { Copy-Item gpu "$out\gpu" -Recurse -Force }
Write-Host "Portable app ready: $out\MrCaptions.exe"
