@echo off
setlocal
set "WOPDIR=%~dp0"
net session >nul 2>&1
if errorlevel 1 (
    powershell.exe -NoProfile -ExecutionPolicy Bypass -Command "$q=[char]34; $p=Join-Path $env:WOPDIR 'Fix-GuiManifest.cmd'; Start-Process -FilePath $env:ComSpec -ArgumentList '/c', ($q+$p+$q) -Verb RunAs"
    exit /b
)
cd /d "%WOPDIR%"
echo Registering current client\gui.vromfs.bin into data\client-build.json...
call "%WOPDIR%wop_patch.cmd" adopt --archive gui --game-root "%WOPDIR%..\.."
if errorlevel 1 (
    echo.
    echo Failed. See the message above.
    pause
    exit /b 1
)
echo.
echo Done. Try launching the game now.
pause
