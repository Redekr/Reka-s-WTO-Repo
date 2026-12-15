@echo off
setlocal
set "ROOT=%~dp0..\.."
set "PY=%ROOT%\runtime\python\python.exe"
if not exist "%PY%" (
  echo Bundled Python runtime not found: %PY%
  exit /b 1
)
"%PY%" -B -X utf8 "%~dp0wop_patch.py" %*
exit /b %ERRORLEVEL%
