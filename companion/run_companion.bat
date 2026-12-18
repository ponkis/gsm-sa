@echo off
rem Starts the gsm-sa companion.
setlocal
pushd "%~dp0" || exit /b 1
if not exist .venv\Scripts\python.exe (
  echo The companion's Python environment is missing. See the setup section in README.md.
  set "RESULT=1"
  goto done
)
title gsm-sa companion
.venv\Scripts\python.exe -m gsm_companion %*
set "RESULT=%ERRORLEVEL%"
:done
popd
exit /b %RESULT%
