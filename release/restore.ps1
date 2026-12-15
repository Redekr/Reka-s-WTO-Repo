#requires -Version 5.1
<#
  Restore a backup created by install.ps1.
  Run only while War Thunder Offline (aces.exe) is fully closed.
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string]$Backup,
    [string]$GameRoot = ""
)

$ErrorActionPreference = "Stop"
function Fail([string]$Message) {
    Write-Host ""
    Write-Host "[ERROR] $Message" -ForegroundColor Red
    exit 1
}

if (-not (Test-Path -LiteralPath $Backup)) { Fail "Backup directory not found: $Backup" }
$Backup = (Resolve-Path -LiteralPath $Backup).Path
if (-not $GameRoot) {
    $candidate = [System.IO.Path]::GetFullPath((Join-Path $PSScriptRoot "..\..\.."))
    if (Test-Path -LiteralPath (Join-Path $candidate "client\gui.vromfs.bin")) {
        $GameRoot = $candidate
    } else {
        Fail "Cannot auto-detect game root. Pass -GameRoot <...\WarThunderOffline>."
    }
}
if (-not (Test-Path -LiteralPath $GameRoot)) { Fail "GameRoot does not exist: $GameRoot" }
$GameRoot = (Resolve-Path -LiteralPath $GameRoot).Path
if (Get-Process -Name aces -ErrorAction SilentlyContinue) {
    Fail "aces.exe is running. Fully exit the game before restoring."
}

$count = 0
Get-ChildItem -LiteralPath $Backup -Recurse -File | ForEach-Object {
    $rel = $_.FullName.Substring($Backup.Length).TrimStart('\')
    $dst = Join-Path $GameRoot $rel
    $parent = Split-Path -Parent $dst
    if ($parent -and -not (Test-Path -LiteralPath $parent)) {
        New-Item -ItemType Directory -Path $parent -Force | Out-Null
    }
    Copy-Item -LiteralPath $_.FullName -Destination $dst -Force
    $count++
    Write-Host "Restored $rel"
}

Write-Host ""
Write-Host ("Restore complete: {0} files from {1}" -f $count, $Backup) -ForegroundColor Green
Write-Host "Start the game to use the restored state."
