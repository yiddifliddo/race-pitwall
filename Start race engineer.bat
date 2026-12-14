@echo off
rem Double-click to open the race engineer's start window (settings, Start, Stop, Restart).
rem Finds this PC's Python by itself and opens "Race Engineer.pyw" without a console window.
cd /d "%~dp0"
set "PYW="
where pyw >nul 2>nul && set "PYW=pyw -3"
if not defined PYW if exist "%LocalAppData%\Programs\Python\Python313\pythonw.exe" set PYW="%LocalAppData%\Programs\Python\Python313\pythonw.exe"
if not defined PYW (
  echo Python was not found on this PC. Install Python 3.13, then double-click this file again.
  echo.
  pause
  exit /b 1
)
start "" %PYW% "%~dp0Race Engineer.pyw"
