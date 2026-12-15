$ErrorActionPreference = 'Stop'
$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$principal = New-Object Security.Principal.WindowsPrincipal($identity)
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    Start-Process -FilePath powershell.exe -Verb RunAs -ArgumentList @(
        '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', ('"' + $PSCommandPath + '"')
    )
    exit
}

$tool = Split-Path -Parent $PSCommandPath
$root = Split-Path -Parent (Split-Path -Parent $tool)
Write-Host 'WarThunderOffline root:' $root
Write-Host 'Current gui hash:' (Get-FileHash (Join-Path $root 'client\gui.vromfs.bin') -Algorithm SHA256).Hash
Write-Host ''
Write-Host 'Registering current client/gui.vromfs.bin into data/client-build.json...'
& (Join-Path $tool 'wop_patch.cmd') adopt --archive gui --game-root $root
if ($LASTEXITCODE -ne 0) {
    Write-Host ''
    Write-Host 'Failed. The manifest was not changed, or the backup path is shown above.'
    Read-Host 'Press Enter to close'
    exit $LASTEXITCODE
}
Write-Host ''
Write-Host 'Done. Try launching the game now.'
Read-Host 'Press Enter to close'
