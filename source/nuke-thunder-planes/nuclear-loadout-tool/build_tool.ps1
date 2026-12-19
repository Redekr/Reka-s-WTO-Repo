#requires -Version 5.1
<#
  Build the standalone Nuclear Loadout Tool exe with system Python 3.13 + PyInstaller.
  Run from this directory:  powershell -NoProfile -ExecutionPolicy Bypass -File .\build_tool.ps1
  Output names are ASCII to avoid Windows PowerShell 5.1 encoding issues.
#>
$ErrorActionPreference = "Stop"
$tool = $PSScriptRoot
$distRoot = Join-Path $tool "dist"
$buildRoot = Join-Path $tool "build"
$outDir = Join-Path $distRoot "NuclearLoadoutTool"

if (Test-Path -LiteralPath $outDir) { Remove-Item -LiteralPath $outDir -Recurse -Force }
New-Item -ItemType Directory -Path $buildRoot -Force | Out-Null
New-Item -ItemType Directory -Path $distRoot -Force | Out-Null

py -3.13 -m PyInstaller --noconfirm --clean --onedir --windowed `
  --name "NuclearLoadoutTool" `
  --distpath $distRoot --workpath (Join-Path $buildRoot "work") --specpath $buildRoot `
  (Join-Path $tool "nuclear_loadout_gui.py")
if ($LASTEXITCODE -ne 0) { throw "PyInstaller build failed" }

# --onedir writes the exe and _internal directly into $outDir. Avoids the
# onefile bootloader's temporary-directory extraction issues on some systems.
Copy-Item -LiteralPath (Join-Path $tool "nuclear_loadout_core.py") -Destination $outDir -Force
Copy-Item -LiteralPath (Join-Path $tool "README.md") -Destination $outDir -Force
if (Test-Path -LiteralPath (Join-Path $tool "field-catalog.json")) {
  Copy-Item -LiteralPath (Join-Path $tool "field-catalog.json") -Destination $outDir -Force
}
Copy-Item -LiteralPath (Join-Path $tool "data") -Destination (Join-Path $outDir "data") -Recurse -Force
if (Test-Path -LiteralPath (Join-Path $tool "cache")) {
  Copy-Item -LiteralPath (Join-Path $tool "cache") -Destination (Join-Path $outDir "cache") -Recurse -Force
}
if (Test-Path -LiteralPath (Join-Path $tool "library")) {
  Copy-Item -LiteralPath (Join-Path $tool "library") -Destination (Join-Path $outDir "library") -Recurse -Force
}
if (Test-Path -LiteralPath (Join-Path $tool "payload")) {
  Copy-Item -LiteralPath (Join-Path $tool "payload") -Destination (Join-Path $outDir "payload") -Recurse -Force
}

$zip = Join-Path $distRoot "NuclearLoadoutTool-1.3.18.zip"
if (Test-Path -LiteralPath $zip) { Remove-Item -LiteralPath $zip -Force }
Compress-Archive -Path (Join-Path $outDir "*") -DestinationPath $zip -CompressionLevel Optimal
Write-Host "Built:" (Join-Path $outDir "NuclearLoadoutTool.exe")
Write-Host "Zip:  " $zip
