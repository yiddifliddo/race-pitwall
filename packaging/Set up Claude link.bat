@echo off
rem Double-click to add your API key for the optional Claude link. It asks for the key
rem (hidden while you paste it), checks it with Anthropic and saves it for your Windows user.
rem Claude's package is built into RaceEngineer.exe, so nothing is installed and no Python is needed.
"%~dp0RaceEngineer.exe" --setup-claude %*
echo.
pause
