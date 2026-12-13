@echo off
rem Double-click to set up the optional Claude link: installs Claude's package,
rem asks for your API key (hidden while you paste it), checks it and saves it.
rem Runs tools\setup_claude.py with this PC's Python, from this folder.
cd /d "%~dp0"
set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY if exist "%LocalAppData%\Programs\Python\Python313\python.exe" set PY="%LocalAppData%\Programs\Python\Python313\python.exe"
if not defined PY (
  echo Python was not found on this PC. Install Python 3.13, then double-click this file again.
  echo.
  pause
  exit /b 1
)
%PY% tools\setup_claude.py %*
echo.
if "%~1"=="" echo If the race engineer is already running, restart it so it uses the key.
pause
