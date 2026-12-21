$ErrorActionPreference = 'Stop'
$dir = Split-Path -Parent $MyInvocation.MyCommand.Path
$source = Join-Path $dir 'source\WOP-PatchGUI.cs'
$manifest = Join-Path $dir 'source\WOP-PatchLoader.manifest'
$csc = 'C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe'
if (-not (Test-Path -LiteralPath $csc)) {
    $csc = 'C:\Windows\Microsoft.NET\Framework\v4.0.30319\csc.exe'
}
if (-not (Test-Path -LiteralPath $csc)) {
    throw 'csc.exe (.NET Framework 4.x) was not found.'
}

$build = Join-Path $env:TEMP ('wop-patch-gui-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Force -Path $build | Out-Null
try {
    Copy-Item -LiteralPath $source -Destination (Join-Path $build 'WOP-PatchGUI.cs')
    Copy-Item -LiteralPath $manifest -Destination (Join-Path $build 'WOP-PatchLoader.manifest')
    $output = Join-Path $build 'WOP-PatchLoader.exe'
    & $csc /nologo /target:winexe /platform:anycpu /optimize+ /codepage:65001 `
        "/out:$output" `
        "/win32manifest:$(Join-Path $build 'WOP-PatchLoader.manifest')" `
        /reference:System.Windows.Forms.dll /reference:System.Drawing.dll `
        /reference:System.Web.Extensions.dll /reference:System.Core.dll `
        (Join-Path $build 'WOP-PatchGUI.cs')
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $output)) {
        throw "csc failed with exit code $LASTEXITCODE"
    }

    $target = Join-Path $dir 'WOP-PatchLoader.exe'
    $cli = Join-Path $dir 'WOP-CLI.exe'
    & $csc /nologo /target:exe /platform:anycpu /optimize+ /codepage:65001 "/out:$cli" (Join-Path $dir 'source\WOP-CLI.cs')
    if ($LASTEXITCODE -ne 0) { throw 'CLI build failed' }
    Copy-Item -LiteralPath $output -Destination $target -Force
    $info = [ordered]@{
        project = 'WOP-PatchLoader'
        version = '3.0.0-26309'
        builtUTC = (Get-Date).ToUniversalTime().ToString('o')
        exe = 'WOP-PatchLoader.exe'
        exeBytes = (Get-Item -LiteralPath $target).Length
        exeSHA256 = (Get-FileHash -LiteralPath $target -Algorithm SHA256).Hash.ToLowerInvariant()
        cliSHA256 = (Get-FileHash -LiteralPath $cli -Algorithm SHA256).Hash.ToLowerInvariant()
        notes = 'Portable WinForms front-end for WOP 2.63.0.9. No elevation on startup.'
    }
    $info | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $dir 'gui-build-info.json') -Encoding UTF8
    $info | ConvertTo-Json
}
finally {
    $resolved = (Resolve-Path -LiteralPath $build).Path
    if ((Split-Path $resolved) -eq (Resolve-Path $env:TEMP).Path.TrimEnd('\') -and (Split-Path $resolved -Leaf) -match '^wop-patch-gui-[0-9a-f]{32}$') {
        Remove-Item -Recurse -Force -LiteralPath $resolved -ErrorAction SilentlyContinue
    }
}
