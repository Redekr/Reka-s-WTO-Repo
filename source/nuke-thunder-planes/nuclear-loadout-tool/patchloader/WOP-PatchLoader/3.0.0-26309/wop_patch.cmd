@echo off
setlocal DisableDelayedExpansion
set "WOPPY="
if /i "%~1"=="--project-root" set "WOPPY=%~2\runtime\python\python.exe"
if defined WOPPY goto execute
if exist "%~dp0wop-root.txt" goto saved
for %%D in ("%~dp0" "%~dp0.." "%~dp0..\.." "%~dp0..\..\.." "%~dp0..\..\..\..") do if not defined WOPPY if exist "%%~fD\data\client-build.json" set "WOPPY=%%~fD\runtime\python\python.exe"
goto execute
:saved
"%~dp0WOP-CLI.exe" %*
exit /b %ERRORLEVEL%
:execute
if not defined WOPPY goto missing
if not exist "%WOPPY%" goto missing
"%WOPPY%" -B -X utf8 "%~dp0wop_patch.py" %*
exit /b %ERRORLEVEL%
:missing
echo WOP runtime not found. Use wop_patch.cmd --project-root "WOP directory" profile --remember 1>&2
exit /b 2
