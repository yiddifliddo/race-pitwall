# Builds the tester package: dist\RaceEngineer-<version>.zip
#   powershell -ExecutionPolicy Bypass -File packaging\build.ps1            (runs the tests first)
#   powershell -ExecutionPolicy Bypass -File packaging\build.ps1 -SkipTests
#   powershell -ExecutionPolicy Bypass -File packaging\build.ps1 -NoVoice   (no Piper voice: Windows voice only)
# Needs Python 3.13 and PyInstaller on the build PC only (python -m pip install --user pyinstaller),
# and, for the Claude link built into RaceEngineer.exe, Anthropic's package at the version the notices
# credit (python -m pip install anthropic==2.20.0; packaging\claude_packages.py has every pin).
# The Piper voice also needs the project's .venv-voice and voices\ (python tools\setup_voice.py, run
# here if they are missing). Testers need nothing installed: they unzip and double-click RaceEngineer.exe.
param([switch]$SkipTests, [switch]$NoVoice)
$ErrorActionPreference = "Stop"

$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $env:LOCALAPPDATA "Programs\Python\Python313\python.exe"
if (-not (Test-Path $python)) { $python = (Get-Command python -ErrorAction Stop).Source }
Set-Location $root

$version = (Select-String -Path "race_engineer\__init__.py" -Pattern '__version__ = "(.+)"').Matches[0].Groups[1].Value
Write-Host "Building Race engineer $version with $python"

& $python -m PyInstaller --version *> $null
if ($LASTEXITCODE -ne 0) { throw "PyInstaller is not installed. Run: & `"$python`" -m pip install --user pyinstaller" }

# The Claude link goes into RaceEngineer.exe: Anthropic's package and what it imports, each at the
# exact version THIRD-PARTY-NOTICES.txt credits, and new enough for the app's request.
& $python (Join-Path $PSScriptRoot "claude_packages.py") check
if ($LASTEXITCODE -ne 0) {
    throw "Claude's package (anthropic) or a package it needs is missing or not the pinned version (above). Install the pins in packaging\claude_packages.py, or update them with the notices and licences."
}

$voiceName = "en_GB-vctk-medium"
$voiceSrc = Join-Path $root "voices\$voiceName"
$voiceSite = Join-Path $root ".venv-voice\Lib\site-packages"
if (-not $NoVoice -and -not ((Test-Path "$voiceSrc\$voiceName.onnx") -and (Test-Path "$voiceSite\sherpa_onnx"))) {
    Write-Host "Setting up the Piper voice first (tools\setup_voice.py)..."
    & $python tools\setup_voice.py
    if ($LASTEXITCODE -ne 0) { throw "The voice set-up failed (or build with -NoVoice)." }
}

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

# The race engineer: standard library only, apart from the optional Claude link (Anthropic's package
# and what it imports). The speech engine is never packed into it. anthropic loads parts of itself
# lazily, so all of it goes in; httpx2 and httpcore2 read their own version from their metadata, and
# every Claude link package's metadata (its dist-info, with its licence files) goes in with it.
# HTTPS uses Windows' own certificate store (truststore), so no certificate bundle is needed.
# anthropic._vendor is its aiohttp transport: aiohttp is not installed, so it is left out. pydantic's
# mypy plugins are for type-checking only, and would pull in setuptools (through tomli).
& $python -m PyInstaller run.py --name RaceEngineer --onedir --console --noconfirm --clean `
    --workpath $work --specpath $work --distpath $dist `
    --add-data "$root\race_engineer\web;race_engineer\web" `
    --collect-submodules race_engineer `
    --collect-submodules anthropic --exclude-module anthropic._vendor `
    --hidden-import truststore._windows `
    --copy-metadata anthropic --copy-metadata annotated-types --copy-metadata anyio `
    --copy-metadata docstring-parser --copy-metadata h11 --copy-metadata httpcore2 --copy-metadata httpx2 `
    --copy-metadata idna --copy-metadata jiter --copy-metadata opentelemetry-api --copy-metadata pydantic `
    --copy-metadata pydantic-core --copy-metadata sniffio --copy-metadata truststore `
    --copy-metadata typing-extensions --copy-metadata typing-inspection `
    --exclude-module tkinter --exclude-module unittest --exclude-module pydoc --exclude-module aiohttp `
    --exclude-module pydantic.mypy --exclude-module pydantic.v1.mypy --exclude-module setuptools `
    --exclude-module sherpa_onnx --exclude-module onnx --exclude-module numpy
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed." }
& $python (Join-Path $PSScriptRoot "claude_packages.py") packed (Join-Path $work "RaceEngineer\Analysis-00.toc")
if ($LASTEXITCODE -ne 0) { throw "The Claude link's packages are not all inside RaceEngineer.exe (above)." }

# The Piper voice: a separate program, RaceEngineerVoice.exe, in voice\ with the voice files.
if (-not $NoVoice) {
    $voiceWork = Join-Path $work "voice"
    $voiceDist = Join-Path $work "voice-dist"
    if (Test-Path $voiceDist) { Remove-Item $voiceDist -Recurse -Force }
    # Built by the voice's own Python (.venv-voice, which has the pinned sherpa-onnx), borrowing the
    # build PC's PyInstaller through packaging\pyi_run.py, which puts PyInstaller's folder AFTER the
    # venv's packages (PYTHONPATH would put it first, so another sherpa-onnx there could be packed).
    $voicePython = Join-Path $root ".venv-voice\Scripts\python.exe"
    $pyiHome = & $python -c "import os, PyInstaller; print(os.path.dirname(os.path.dirname(PyInstaller.__file__)))"
    & $voicePython -I (Join-Path $PSScriptRoot "pyi_run.py") $pyiHome race_engineer\voice_helper.py --name RaceEngineerVoice --onedir --console --noconfirm --clean `
        --workpath $voiceWork --specpath $voiceWork --distpath $voiceDist `
        --paths $root --collect-binaries sherpa_onnx `
        --exclude-module tkinter --exclude-module unittest --exclude-module pydoc --exclude-module anthropic `
        --exclude-module onnx --exclude-module numpy --exclude-module ssl --exclude-module _ssl --exclude-module _hashlib
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed on the voice helper." }
    $voiceApp = Join-Path $app "voice"
    Move-Item (Join-Path $voiceDist "RaceEngineerVoice") $voiceApp
    # Only what the voice needs from sherpa-onnx: the engine and ONNX Runtime, not its C APIs.
    Get-ChildItem $voiceApp -Recurse -Include "sherpa-onnx-c-api.dll", "sherpa-onnx-cxx-api.dll", "*.lib" | Remove-Item -Force
    Copy-Item $voiceSrc (Join-Path $voiceApp $voiceName) -Recurse

    # Check it: one line in dry-run, written to a WAV file, never played.
    $check = Join-Path $work "voice-check"
    if (Test-Path $check) { Remove-Item $check -Recurse -Force }
    New-Item -ItemType Directory $check | Out-Null
    $env:RACE_ENGINEER_VOICE_DRYRUN = $check
    $env:RACE_ENGINEER_VOICE_DRYRUN_TIMESCALE = "0.01"
    $OutputEncoding = New-Object System.Text.UTF8Encoding $false
    try {
        $said = '{"id": 1, "say": "Box this lap. Fuel, sixty-four litres.", "speaker": "p254", "speed": 0.85, "urgent": true}' |
            & (Join-Path $voiceApp "RaceEngineerVoice.exe") --voice-dir (Join-Path $voiceApp $voiceName)
    } finally {
        Remove-Item Env:\RACE_ENGINEER_VOICE_DRYRUN, Env:\RACE_ENGINEER_VOICE_DRYRUN_TIMESCALE
    }
    $said | ForEach-Object { Write-Host "  voice: $_" }
    if (-not (Get-ChildItem $check -Filter *.wav)) { throw "The voice helper did not make its check line." }
    # The engine packed must be the pinned one (the notices name it, and 2.x has no espeak front end).
    if (-not ($said | Select-String -SimpleMatch '"engine": "sherpa-onnx 1.13.8"')) {
        throw "The voice helper does not run sherpa-onnx 1.13.8: the wrong copy was packed."
    }
}

# What the tester sees next to the exe.
Copy-Item (Join-Path $PSScriptRoot "READ ME.txt") $app
Copy-Item (Join-Path $PSScriptRoot "Demo race (no game needed).bat") $app
Copy-Item (Join-Path $PSScriptRoot "Set up Claude link.bat") $app    # runs RaceEngineer.exe --setup-claude
Copy-Item (Join-Path $root "LICENSE") (Join-Path $app "LICENSE.txt")   # MIT: the notice goes with every copy
# Credits and licences, in every build (with -NoVoice too: Python, PyInstaller and the Claude link's
# packages are in RaceEngineer.exe): the Claude link's packages (Apache-2.0, MIT, BSD, PSF), the voice
# and the speech engine (CC BY 4.0, Apache-2.0, GPL-3.0, MIT, BSD), ONNX Runtime's own
# ThirdPartyNotices.txt (all of packaging\licences goes in), and Python's own licence, taken from the
# Python that built it (it lists bzip2, libffi and OpenSSL as well).
Copy-Item (Join-Path $PSScriptRoot "THIRD-PARTY-NOTICES.txt") $app
Copy-Item (Join-Path $PSScriptRoot "licences") (Join-Path $app "licences") -Recurse
Copy-Item (Join-Path (Split-Path -Parent $python) "LICENSE.txt") (Join-Path $app "licences\python-LICENSE.txt")
New-Item -ItemType Directory -Force (Join-Path $app "tracks") | Out-Null
Copy-Item "tracks\*.json" (Join-Path $app "tracks")      # maps already recorded, so the first lap has a map
Set-Content -Path (Join-Path $app "version.txt") -Value "Race engineer $version, built $(Get-Date -Format 'yyyy-MM-dd HH:mm')" -Encoding ascii

$zip = Join-Path $dist "RaceEngineer-$version.zip"
if (Test-Path $zip) { Remove-Item $zip -Force }
Compress-Archive -Path $app -DestinationPath $zip
Write-Host ("Done: {0} ({1:N1} MB)" -f $zip, ((Get-Item $zip).Length / 1MB))
