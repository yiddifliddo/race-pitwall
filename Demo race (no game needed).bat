@echo off
rem A simulated 2-hour race at 20x speed, to try the screens without the game: the same as the
rem download's "Demo race (no game needed).bat", run from this folder with this PC's Python.
rem Open http://localhost:8765 in a browser. Close this window to stop it.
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
%PY% run.py --source sim --lan
if errorlevel 1 pause
