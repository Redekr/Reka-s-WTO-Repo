#requires -Version 5.1
<#
  Nuclear Escalation Offline release installer.
  Run only while War Thunder Offline (aces.exe) is fully closed.
  - backs up every touched file
  - copies mission wrappers, backend files, entitlement data and local mods
  - enables WOP patches in order and rebuilds GUI/ACES from the WOP baseline
  - verifies final hashes and WOP patch order
#>
[CmdletBinding()]
param(
    [string]$GameRoot = "",
    [switch]$SkipMods,
    [switch]$VerifyOnly
)

$ErrorActionPreference = "Stop"
$scriptDir = $PSScriptRoot
$payload = Join-Path $scriptDir "payload"
$manifestPath = Join-Path $scriptDir "manifest.json"

function Fail([string]$Message) {
    Write-Host ""
    Write-Host "[ERROR] $Message" -ForegroundColor Red
    exit 1
}
function Sha256([string]$Path) {
    (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLowerInvariant()
}
function Copy-Relative([string]$SourceRoot, [string]$TargetRoot, [string]$RelativePath) {
    $src = Join-Path $SourceRoot $RelativePath
    if (-not (Test-Path -LiteralPath $src)) { return }
    $dst = Join-Path $TargetRoot $RelativePath
    $parent = Split-Path -Parent $dst
    if ($parent -and -not (Test-Path -LiteralPath $parent)) {
        New-Item -ItemType Directory -Path $parent -Force | Out-Null
    }
    Copy-Item -LiteralPath $src -Destination $dst -Force
}

if (-not (Test-Path -LiteralPath $manifestPath)) { Fail "manifest.json not found next to install.ps1" }
if (-not (Test-Path -LiteralPath $payload)) { Fail "payload directory not found next to install.ps1" }
$manifest = Get-Content -LiteralPath $manifestPath -Raw -Encoding UTF8 | ConvertFrom-Json

if (-not $GameRoot) {
    $candidate = [System.IO.Path]::GetFullPath((Join-Path $scriptDir "..\..\.."))
    if (Test-Path -LiteralPath (Join-Path $candidate "client\gui.vromfs.bin")) {
        $GameRoot = $candidate
    } else {
        Fail "Cannot auto-detect the game root. Pass -GameRoot <...\WarThunderOffline>."
    }
}
if (-not (Test-Path -LiteralPath $GameRoot)) { Fail "GameRoot does not exist: $GameRoot" }
$GameRoot = (Resolve-Path -LiteralPath $GameRoot).Path
$wopRoot = Join-Path $GameRoot "redekr's fix\WOP-PatchLoader"
$wop = Join-Path $wopRoot "wop_patch.cmd"
if (-not (Test-Path -LiteralPath $wop)) {
    $versioned = Get-ChildItem -LiteralPath $wopRoot -Directory -ErrorAction SilentlyContinue |
        Where-Object { Test-Path -LiteralPath (Join-Path $_.FullName "wop_patch.cmd") } |
        Sort-Object LastWriteTime -Descending |
        Select-Object -First 1
    if ($versioned) { $wop = Join-Path $versioned.FullName "wop_patch.cmd" }
}
if (-not (Test-Path -LiteralPath $wop)) {
    Fail "WOP-PatchLoader (wop_patch.cmd) not found under: $wopRoot"
}
$wopStatePath = Join-Path (Split-Path -Parent $wop) "patches.json"
$wopStateRel = $wopStatePath.Substring($GameRoot.Length).TrimStart('\')

$backupDir = ""
if (-not $VerifyOnly) {
    if (Get-Process -Name aces -ErrorAction SilentlyContinue) {
        Fail "aces.exe is running. Fully exit the game before installing."
    }

    $stamp = Get-Date -Format "yyyyMMdd-HHmmss"
    $nuclearHome = Join-Path $GameRoot "redekr's fix\Reka's Nuke Thunder"
    if (Test-Path -LiteralPath $nuclearHome) {
        $backupDir = Join-Path $nuclearHome ("nuclear-escalation-mode\backups\release-install-" + $stamp)
    } else {
        $backupDir = Join-Path $GameRoot ("redekr's fix\nuclear-escalation-mode\backups\release-install-" + $stamp)
    }
    New-Item -ItemType Directory -Path $backupDir -Force | Out-Null
    Write-Host "Backup: $backupDir"

    $backupFiles = @(
        "client\gui.vromfs.bin",
        "client\aces.vromfs.bin",
        $wopStateRel,
        "data\weapon-entitlements.json",
        "Mod\config.json",
        "backend\maps.py",
        "backend\modes.py",
        "backend\service.py",
        "backend\bots.py"
    )
    foreach ($rel in $backupFiles) {
        Copy-Relative $GameRoot $backupDir $rel
    }
    $wrBackup = Join-Path $backupDir "data\missions"
    New-Item -ItemType Directory -Path $wrBackup -Force | Out-Null
    Get-ChildItem -LiteralPath (Join-Path $GameRoot "data\missions") -Filter "nuclear_escalation_*.blk" -ErrorAction SilentlyContinue |
        ForEach-Object { Copy-Item -LiteralPath $_.FullName -Destination $wrBackup -Force }

    # 1) Mission wrappers (maxRespawns=-2, Kamchatka mirror, etc.)
    Get-ChildItem -LiteralPath (Join-Path $payload "wrappers") -File | ForEach-Object {
        Copy-Item -LiteralPath $_.FullName -Destination (Join-Path $GameRoot "data\missions") -Force
    }
    # 2) Backend files
    Get-ChildItem -LiteralPath (Join-Path $payload "backend") -File | ForEach-Object {
        Copy-Item -LiteralPath $_.FullName -Destination (Join-Path $GameRoot "backend") -Force
    }
    # 3) Weapon entitlement data (F-16A B61 rows)
    Copy-Relative $payload $GameRoot "data\weapon-entitlements.json"
    # 4) Local mods (required for B-52H/A-6E/Su-24M/J-10A nuclear variants)
    if (-not $SkipMods) {
        $modsPayload = Join-Path $payload "mods"
        if (Test-Path -LiteralPath $modsPayload) {
            Get-ChildItem -LiteralPath $modsPayload -Filter "*.zip" -File | ForEach-Object {
                Copy-Item -LiteralPath $_.FullName -Destination (Join-Path $GameRoot "Mod") -Force
            }
            $cfgPath = Join-Path $GameRoot "Mod\config.json"
            $cfg = $null
            if (Test-Path -LiteralPath $cfgPath) {
                try { $cfg = Get-Content -LiteralPath $cfgPath -Raw -Encoding UTF8 | ConvertFrom-Json } catch { $cfg = $null }
            }
            if ($null -eq $cfg) {
                $cfg = [pscustomobject]@{ apiVersion = 1; enabled = [pscustomobject]@{} }
            }
            if ($null -eq $cfg.apiVersion) { $cfg | Add-Member -NotePropertyName apiVersion -NotePropertyValue 1 }
            if ($null -eq $cfg.enabled) { $cfg | Add-Member -NotePropertyName enabled -NotePropertyValue ([pscustomobject]@{}) }
            foreach ($name in @("a6e_nuclear", "b52h_nuclear", "su24m_nuclear", "j10a_killstreak_nuclear")) {
                if ($cfg.enabled.PSObject.Properties[$name]) {
                    $cfg.enabled.$name = $true
                } else {
                    $cfg.enabled | Add-Member -NotePropertyName $name -NotePropertyValue $true
                }
            }
            $cfg | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath $cfgPath -Encoding UTF8
        }
    }

    # 5) Enable WOP patches in the release order.
    $patches = @($manifest.patches | Sort-Object order)
    foreach ($p in $patches) {
        $patchPath = Join-Path $scriptDir ($p.file -replace "/", "\")
        if (-not (Test-Path -LiteralPath $patchPath)) { Fail "Patch missing: $patchPath" }
        Write-Host ("Enable {0}: {1}@{2}" -f $p.archive, $p.id, $p.version)
        $out = & $wop enable --archive $p.archive --patch $patchPath 2>&1
        if ($LASTEXITCODE -ne 0) {
            Write-Host ($out -join "`n")
            Fail ("WOP enable failed: {0}@{1}" -f $p.id, $p.version)
        }
    }

    # 6) Rebuild archives from the WOP baseline.
    foreach ($archive in @("aces", "gui")) {
        Write-Host "Sync $archive ..."
        $out = & $wop sync --archive $archive --install --game-root $GameRoot 2>&1
        if ($LASTEXITCODE -ne 0) {
            Write-Host ($out -join "`n")
            Fail "WOP sync failed for archive: $archive"
        }
    }
}

# 7) Verify.
$failures = New-Object System.Collections.Generic.List[string]
function Check-File([string]$RelativePath, [string]$Expected, [string]$Label) {
    $path = Join-Path $GameRoot $RelativePath
    if (-not (Test-Path -LiteralPath $path)) {
        $failures.Add("$Label missing: $RelativePath")
        return
    }
    $actual = Sha256 $path
    if ($actual -ne $Expected) {
        $failures.Add("$Label hash mismatch: $RelativePath`n  expected $Expected`n  actual   $actual")
    } else {
        Write-Host ("OK  {0}: {1}" -f $Label, $RelativePath)
    }
}

Check-File "client\gui.vromfs.bin" $manifest.final.guiSHA256 "GUI"
Check-File "client\aces.vromfs.bin" $manifest.final.acesSHA256 "ACES"
foreach ($w in $manifest.wrappers) { Check-File ("data\missions\" + $w.name) $w.sha256 ("wrapper " + $w.name) }
foreach ($b in $manifest.backend) { Check-File ("backend\" + $b.name) $b.sha256 ("backend " + $b.name) }
Check-File "data\weapon-entitlements.json" $manifest.data.weaponEntitlementsSHA256 "weapon-entitlements.json"
if (-not $SkipMods) {
    foreach ($m in $manifest.mods) {
        if ($m.name -ne "config.json") { Check-File ("Mod\" + $m.name) $m.sha256 ("mod " + $m.name) }
    }
}

    $statePath = $wopStatePath
if (-not (Test-Path -LiteralPath $statePath)) {
    $failures.Add("WOP state missing: $statePath")
} else {
    $state = Get-Content -LiteralPath $statePath -Raw -Encoding UTF8 | ConvertFrom-Json
    foreach ($archive in @("gui", "aces")) {
        $expected = @($manifest.patchOrder.$archive)
        $actual = @($state.archives.$archive.enabled | ForEach-Object { "$($_.id)@$($_.version)" })
        $lastIndex = -1
        foreach ($want in $expected) {
            $foundIndex = -1
            for ($i = $lastIndex + 1; $i -lt $actual.Count; $i++) {
                if ($actual[$i] -eq $want) { $foundIndex = $i; break }
            }
            if ($foundIndex -lt 0) {
                $failures.Add("WOP $archive order: missing/out-of-order $want (actual: $($actual -join ' -> '))")
            } else {
                $lastIndex = $foundIndex
            }
        }
        Write-Host ("WOP {0}: {1}" -f $archive, ($actual -join " -> "))
    }
}

if ($failures.Count -gt 0) {
    Write-Host ""
    Write-Host "Verification failed:" -ForegroundColor Red
    foreach ($f in $failures) { Write-Host (" - " + $f) -ForegroundColor Red }
    if ($backupDir) { Write-Host "Backup kept at: $backupDir" }
    exit 1
}

Write-Host ""
Write-Host "Install verified successfully." -ForegroundColor Green
if ($VerifyOnly) {
    Write-Host "VerifyOnly mode: no files were changed."
} else {
    Write-Host "Backup: $backupDir"
    Write-Host "Rollback: .\restore.ps1 -Backup `"$backupDir`""
    Write-Host "Start the game and test nuclear loadouts / AI respawn / same-aircraft respawn."
}
