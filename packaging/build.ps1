# Builds the tester package and the release files (docs\PACKAGING.md):
#   dist\RaceEngineer-<version>.zip            everything, for new testers
#   dist\RaceEngineer-<version>-app.zip        everything except voice\ (what the updater fetches)
#   dist\RaceEngineer-voice-<id8>.zip          voice\ only (fetched only when the voice id changed)
#   dist\latest.json, dist\SHA256SUMS.txt      what the updater reads; sums for checking by hand
# and, inside dist\RaceEngineer, files.txt (every program file's SHA-256, size and path) and
# voice\voice-id.txt (a hash of the voice build's inputs). packaging\release.py writes these.
#   powershell -ExecutionPolicy Bypass -File packaging\build.ps1            (runs the tests first)
#   powershell -ExecutionPolicy Bypass -File packaging\build.ps1 -SkipTests
#   powershell -ExecutionPolicy Bypass -File packaging\build.ps1 -NoVoice   (no Piper voice: Windows voice only)
#   ... -Version 0.7.0-test2 -UpdateTestRoot dist\update-test   (a test build, and a fake release folder
#       ready for tools\fake_release.py; -Version defaults to race_engineer\__init__.py's version)
#   ... -Blocked 0.7.1 -ManualOnly                (latest.json: versions no one is offered; tell only)
# Needs Python 3.13 and PyInstaller on the build PC only (python -m pip install --user pyinstaller),
# and, for the Claude link built into RaceEngineer.exe, Anthropic's package at the version the notices
# credit (python -m pip install anthropic==2.20.0; packaging\claude_packages.py has every pin).
# The Piper voice also needs the project's .venv-voice and voices\ (python tools\setup_voice.py, run
# here if they are missing). Testers need nothing installed: they unzip and double-click RaceEngineer.exe,
# which opens the grey start window (tkinter, with Tcl/Tk packed in); RaceEngineer.exe --server (or any
# other option) is the console race engineer, as before.
param([switch]$SkipTests, [switch]$NoVoice, [string]$Version = "", [string]$UpdateTestRoot = "",
      [string]$Blocked = "", [switch]$ManualOnly)
$ErrorActionPreference = "Stop"

$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $env:LOCALAPPDATA "Programs\Python\Python313\python.exe"
if (-not (Test-Path $python)) { $python = (Get-Command python -ErrorAction Stop).Source }
Set-Location $root

if (-not $Version) {
    $Version = (Select-String -Path "race_engineer\__init__.py" -Pattern '__version__ = "(.+)"').Matches[0].Groups[1].Value
}
if ($Version -notmatch '^\d{1,4}\.\d{1,4}\.\d{1,4}(-(test|rc)\d{1,4})?$') {
    throw "-Version must be X.Y.Z (a release) or X.Y.Z-testN / X.Y.Z-rcN (a test build), not $Version"
}
$version = $Version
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

# The program is built from a copy of run.py and race_engineer\ in build\src, with -Version written into
# its __init__.py, so a test build (0.7.0-test2) knows its own version and the source is never changed.
$src = Join-Path $work "src"
if (Test-Path $src) { Remove-Item $src -Recurse -Force }
New-Item -ItemType Directory -Force $src | Out-Null
Copy-Item (Join-Path $root "run.py") $src
Copy-Item (Join-Path $root "race_engineer") (Join-Path $src "race_engineer") -Recurse
Get-ChildItem $src -Recurse -Directory -Filter "__pycache__" | Remove-Item -Recurse -Force
$init = Join-Path $src "race_engineer\__init__.py"
$initText = [IO.File]::ReadAllText($init) -replace '__version__ = "[^"]*"', "__version__ = `"$version`""
[IO.File]::WriteAllText($init, $initText)

# The race engineer: standard library only (tkinter too, for the start window: PyInstaller packs Tcl/Tk's
# own files with it), apart from the optional Claude link (Anthropic's package
# and what it imports). The speech engine is never packed into it. anthropic loads parts of itself
# lazily, so all of it goes in; httpx2 and httpcore2 read their own version from their metadata, and
# every Claude link package's metadata (its dist-info, with its licence files) goes in with it.
# HTTPS uses Windows' own certificate store (truststore), so no certificate bundle is needed.
# anthropic._vendor is its aiohttp transport: aiohttp is not installed, so it is left out. pydantic's
# mypy plugins are for type-checking only, and would pull in setuptools (through tomli).
# Its icon is packaging\icon\app.ico (tools\make_app_icon.py draws it; the pages' favicon is in web\).
$icon = Join-Path $root "packaging\icon\app.ico"
if (-not (Test-Path $icon)) { throw "The icon is missing: run python tools\make_app_icon.py" }
Push-Location $src
& $python -m PyInstaller run.py --name RaceEngineer --onedir --console --noconfirm --clean `
    --workpath $work --specpath $work --distpath $dist --icon $icon `
    --add-data "$src\race_engineer\web;race_engineer\web" `
    --collect-submodules race_engineer `
    --collect-submodules anthropic --exclude-module anthropic._vendor `
    --hidden-import truststore._windows `
    --hidden-import tkinter --hidden-import tkinter.ttk --hidden-import tkinter.messagebox --hidden-import tkinter.font `
    --copy-metadata anthropic --copy-metadata annotated-types --copy-metadata anyio `
    --copy-metadata docstring-parser --copy-metadata h11 --copy-metadata httpcore2 --copy-metadata httpx2 `
    --copy-metadata idna --copy-metadata jiter --copy-metadata opentelemetry-api --copy-metadata pydantic `
    --copy-metadata pydantic-core --copy-metadata sniffio --copy-metadata truststore `
    --copy-metadata typing-extensions --copy-metadata typing-inspection `
    --exclude-module unittest --exclude-module pydoc --exclude-module aiohttp `
    --exclude-module pydantic.mypy --exclude-module pydantic.v1.mypy --exclude-module setuptools `
    --exclude-module sherpa_onnx --exclude-module onnx --exclude-module numpy
if ($LASTEXITCODE -ne 0) { Pop-Location; throw "PyInstaller failed." }
Pop-Location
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
    # The updater's self-test asks it --version (the engine loads, no voice, nothing said).
    $answer = & (Join-Path $voiceApp "RaceEngineerVoice.exe") --version
    if ($LASTEXITCODE -ne 0 -or -not ($answer | Select-String -SimpleMatch "sherpa-onnx 1.13.8")) {
        throw "The voice helper did not answer --version."
    }

    # voice\voice-id.txt: a hash of what the voice program is built from, so an update whose voice is
    # unchanged fetches only the app zip (PyInstaller's output differs byte by byte between builds).
    $sherpaVersion = & $voicePython -I -c "import importlib.metadata as m; print(m.version('sherpa-onnx'))"
    $voicePyVersion = & $voicePython -I -c "import sys; print(sys.version)"
    $pyiVersion = & $python -m PyInstaller --version
    & $python (Join-Path $PSScriptRoot "release.py") voice-id --helper (Join-Path $root "race_engineer\voice_helper.py") `
        --voice (Join-Path $root "race_engineer\voice.py") --model $voiceSrc --sherpa "$sherpaVersion" `
        --python "$voicePyVersion" --pyinstaller "$pyiVersion" --out (Join-Path $voiceApp "voice-id.txt")
    if ($LASTEXITCODE -ne 0) { throw "Could not write voice\voice-id.txt." }
}

# The whole program starts: every part loads, the pages are there, the start window's Tcl/Tk is in it
# (made and closed again, never drawn) and the voice program answers. No window, nothing said.
$selfTest = & (Join-Path $app "RaceEngineer.exe") --self-test
$selfTest | ForEach-Object { Write-Host "  self-test: $_" }
if ($LASTEXITCODE -ne 0) { throw "The built race engineer failed its self-test (above)." }

# What the tester sees next to the exe.
Copy-Item (Join-Path $PSScriptRoot "READ ME.txt") $app
Copy-Item (Join-Path $PSScriptRoot "Demo race (no game needed).bat") $app
Copy-Item (Join-Path $PSScriptRoot "Set up Claude link.bat") $app    # runs RaceEngineer.exe --setup-claude
Copy-Item (Join-Path $root "LICENSE") (Join-Path $app "LICENSE.txt")   # MIT: the notice goes with every copy
# The Stream Deck key icons (tools\make_streamdeck_icons.py draws them): start.png for a System > Open
# key that runs RaceEngineer.exe, and one for each key action. Program files: on files.txt, so an
# update brings new icons too.
New-Item -ItemType Directory -Force (Join-Path $app "streamdeck") | Out-Null
Copy-Item (Join-Path $root "streamdeck\png") (Join-Path $app "streamdeck\png") -Recurse
# Credits and licences, in every build (with -NoVoice too: Python, PyInstaller and the Claude link's
# packages are in RaceEngineer.exe): the Claude link's packages (Apache-2.0, MIT, BSD, PSF), the voice
# and the speech engine (CC BY 4.0, Apache-2.0, GPL-3.0, MIT, BSD), ONNX Runtime's own
# ThirdPartyNotices.txt (all of packaging\licences goes in), and Python's own licence, taken from the
# Python that built it (it lists bzip2, libffi and OpenSSL as well).
Copy-Item (Join-Path $PSScriptRoot "THIRD-PARTY-NOTICES.txt") $app
Copy-Item (Join-Path $PSScriptRoot "licences") (Join-Path $app "licences") -Recurse
Copy-Item (Join-Path (Split-Path -Parent $python) "LICENSE.txt") (Join-Path $app "licences\python-LICENSE.txt")
New-Item -ItemType Directory -Force (Join-Path $app "tracks") | Out-Null
# Maps already recorded, so the first lap has a map: only the maps committed to the project (git
# ls-files), never one the build PC recorded for itself and never committed.
$shippedMaps = @(& git -C $root ls-files -- "tracks/*.json")
if ($LASTEXITCODE -ne 0) { throw "git ls-files failed: cannot tell which track maps are the project's." }
foreach ($map in $shippedMaps) { Copy-Item (Join-Path $root $map) (Join-Path $app "tracks") }
Write-Host ("Shipped track maps: {0}" -f $shippedMaps.Count)
Set-Content -Path (Join-Path $app "version.txt") -Value "Race engineer $version, built $(Get-Date -Format 'yyyy-MM-dd HH:mm')" -Encoding ascii

# The release files (packaging\release.py): files.txt in the app folder (path, size and SHA-256 of every
# program file, never settings.json, logs\ or update\; shipped maps are listed as tracks/<name>.json,
# and the updater only adds one where no file of that name is, so a driver's recorded map always
# wins), then RaceEngineer-<version>.zip (everything), RaceEngineer-<version>-app.zip (no voice\),
# RaceEngineer-voice-<id8>.zip (voice\ only), latest.json (version, date, the driver notes from the
# CHANGELOG, the release page link, blocked, manual_only, each zip's name, size and SHA-256, the voice
# id) and SHA256SUMS.txt. -UpdateTestRoot copies all of them into a folder for tools\fake_release.py
# (the same files a GitHub release has).
Get-ChildItem $dist -File | Where-Object { $_.Name -like "RaceEngineer-*.zip" -or $_.Name -in @("latest.json", "SHA256SUMS.txt") } |
    Remove-Item -Force
$release = @((Join-Path $PSScriptRoot "release.py"), "publish", "--app", $app, "--dist", $dist, "--version", $version,
             "--changelog", (Join-Path $root "CHANGELOG.md"))
if ($Blocked) { $release += @("--blocked", $Blocked) }
if ($ManualOnly) { $release += "--manual-only" }
if ($UpdateTestRoot) {
    $testRoot = if ([IO.Path]::IsPathRooted($UpdateTestRoot)) { $UpdateTestRoot } else { Join-Path $root $UpdateTestRoot }
    $release += @("--update-test-root", [IO.Path]::GetFullPath($testRoot))
}
& $python @release
if ($LASTEXITCODE -ne 0) { throw "The release files could not be made (above)." }
$zip = Join-Path $dist "RaceEngineer-$version.zip"
Write-Host ("Done: {0} ({1:N1} MB), {2}-app.zip, latest.json and SHA256SUMS.txt" -f $zip, ((Get-Item $zip).Length / 1MB), "RaceEngineer-$version")
