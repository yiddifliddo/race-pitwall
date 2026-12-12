# Builds the tester package: dist\RaceEngineer-<version>.zip
#   powershell -ExecutionPolicy Bypass -File packaging\build.ps1            (runs the tests first)
#   powershell -ExecutionPolicy Bypass -File packaging\build.ps1 -SkipTests
# Needs Python 3.13 and PyInstaller on the build PC only (python -m pip install --user pyinstaller).
# Testers need nothing installed: they unzip and double-click RaceEngineer.exe.
param([switch]$SkipTests)
$ErrorActionPreference = "Stop"

$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $env:LOCALAPPDATA "Programs\Python\Python313\python.exe"
if (-not (Test-Path $python)) { $python = (Get-Command python -ErrorAction Stop).Source }
Set-Location $root

$version = (Select-String -Path "race_engineer\__init__.py" -Pattern '__version__ = "(.+)"').Matches[0].Groups[1].Value
Write-Host "Building Race engineer $version with $python"

& $python -m PyInstaller --version *> $null
if ($LASTEXITCODE -ne 0) { throw "PyInstaller is not installed. Run: & `"$python`" -m pip install --user pyinstaller" }

if (-not $SkipTests) {
    Write-Host "Running the tests..."
    # unittest reports on stderr; run it as its own process so PowerShell does not treat that as an error.
    $report = Join-Path $env:TEMP "race-engineer-tests.txt"
    $run = Start-Process -FilePath $python -ArgumentList "-m", "unittest", "discover", "-s", "tests" `
        -NoNewWindow -Wait -PassThru -RedirectStandardError $report -RedirectStandardOutput "$report.out"
    Get-Content $report -Tail 3
    if ($run.ExitCode -ne 0) { throw "Tests failed (full report: $report): not building." }
}

$work = Join-Path $root "build"
$dist = Join-Path $root "dist"
$app = Join-Path $dist "RaceEngineer"
if (Test-Path $app) { Remove-Item $app -Recurse -Force }

& $python -m PyInstaller run.py --name RaceEngineer --onedir --console --noconfirm --clean `
    --workpath $work --specpath $work --distpath $dist `
    --add-data "$root\race_engineer\web;race_engineer\web" `
    --collect-submodules race_engineer `
    --exclude-module tkinter --exclude-module unittest --exclude-module pydoc --exclude-module anthropic
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed." }

# What the tester sees next to the exe.
Copy-Item (Join-Path $PSScriptRoot "READ ME.txt") $app
Copy-Item (Join-Path $PSScriptRoot "Demo race (no game needed).bat") $app
Copy-Item (Join-Path $root "LICENSE") (Join-Path $app "LICENSE.txt")   # MIT: the notice goes with every copy
New-Item -ItemType Directory -Force (Join-Path $app "tracks") | Out-Null
Copy-Item "tracks\*.json" (Join-Path $app "tracks")      # maps already recorded, so the first lap has a map
Set-Content -Path (Join-Path $app "version.txt") -Value "Race engineer $version, built $(Get-Date -Format 'yyyy-MM-dd HH:mm')" -Encoding ascii

$zip = Join-Path $dist "RaceEngineer-$version.zip"
if (Test-Path $zip) { Remove-Item $zip -Force }
Compress-Archive -Path $app -DestinationPath $zip
Write-Host ("Done: {0} ({1:N1} MB)" -f $zip, ((Get-Item $zip).Length / 1MB))
