# Packaging and releases

How to build the tester zip, what is in it, and how to publish it as a GitHub
Release. Back to the [README](../README.md).

## Contents

- [What the packaged build is](#what-the-packaged-build-is)
- [Prerequisites](#prerequisites)
- [Building the zip](#building-the-zip)
- [What build.ps1 does, step by step](#what-buildps1-does-step-by-step)
- [What is in the zip](#what-is-in-the-zip)
- [From source and the download](#from-source-and-the-download)
- [The icon](#the-icon)
- [Bumping the version](#bumping-the-version)
- [Publishing a GitHub Release](#publishing-a-github-release)
- [Trying an update before publishing](#trying-an-update-before-publishing)
- [Blocking a bad release](#blocking-a-bad-release)
- [What testers will see](#what-testers-will-see)
- [Antivirus false positives](#antivirus-false-positives)
- [Code signing (future)](#code-signing-future)

## What the packaged build is

A folder with `RaceEngineer.exe` and its own copy of Python, made with
PyInstaller in "onedir" mode and zipped. Testers unzip it and double-click the
exe, which opens the same grey start window as running from source
(`race_engineer/launcher.py`: the settings, Start, Stop and Restart, the voice,
the Claude key, updates and the Stream Deck key); its **Start** runs
`RaceEngineer.exe --server` with the chosen options. `RaceEngineer.exe --server`,
or any other option, is the console race engineer, as before the start window
came to the download. They do not need Python, a Claude account or an API key. All the strategy
works without the Claude link. Since 0.5.0 the packaged build includes it
(Anthropic's `anthropic` package and what it uses, inside `RaceEngineer.exe`),
so a tester who has a key can add it with `Set up Claude link.bat` or on the
Setup page (`/setup`), with nothing else to install.

The engineer's Piper voice is a **second program**, `voice\RaceEngineerVoice.exe`,
another PyInstaller one-folder build with sherpa-onnx 1.13.8 (and so espeak-ng
and ONNX Runtime) inside, and the converted voice next to it in
`voice\en_GB-vctk-medium\`. `RaceEngineer.exe` is the project's
standard-library code plus the optional Claude link's packages: it starts the
voice program and talks to it through a pipe. Two one-folder builds
cannot share one `_internal`, so the voice program has its own, in `voice\`.
`-NoVoice` builds without it (Windows' own voice only).

## Prerequisites

Only on the PC that builds the zip:

- Windows.
- Python 3.13. `build.ps1` first looks for
  `%LOCALAPPDATA%\Programs\Python\Python313\python.exe` (where the python.org
  installer puts it for one user) and otherwise uses `python` from PATH.
- PyInstaller, installed into that Python:

  ```powershell
  python -m pip install --user pyinstaller
  ```

  The 0.2.0 zip was built with PyInstaller 6.22.3. The voice program is built
  with this same PyInstaller (see step 6 below); it is not installed into
  `.venv-voice`.
- For the voice: the project's `.venv-voice\` and `voices\en_GB-vctk-medium\`,
  made by `python tools\setup_voice.py` (see
  [DEVELOPMENT.md](DEVELOPMENT.md#set-up-from-source-on-windows)). `build.ps1`
  runs it for you if either is missing, which downloads about 100 MB from
  Hugging Face, PyPI and the sherpa-onnx GitHub releases.
- **The Claude link's packages, at the pinned versions**, installed into that
  same Python: Anthropic's `anthropic` 2.20.0 and what it uses (annotated-types,
  anyio, docstring-parser, h11, httpcore2, httpx2, idna, jiter,
  opentelemetry-api, pydantic, pydantic-core, sniffio, truststore,
  typing-extensions, typing-inspection).

  ```powershell
  python -m pip install anthropic==2.20.0
  ```

  `packaging\claude_packages.py` holds every pin. `build.ps1` runs it before
  PyInstaller and stops if a package is missing, is not the pinned version, or
  (for `anthropic`) is too old to send the app's request
  (`claude_key.package_too_old`). The pins are the versions credited in
  `THIRD-PARTY-NOTICES.txt`, so to move to a new version, update the pin, the
  notices and the licence file in `packaging\licences\` together (each
  package's licence file is copied word for word from its own `.dist-info`
  folder; `tests\test_packaging.py` checks they match the installed copy).
  After PyInstaller, `build.ps1` checks PyInstaller's analysis
  (`build\RaceEngineer\Analysis-00.toc`) holds each package's code.

## Building the zip

From the project folder:

```powershell
powershell -ExecutionPolicy Bypass -File packaging\build.ps1
```

To build without running the tests first (for example when you have just run
them):

```powershell
powershell -ExecutionPolicy Bypass -File packaging\build.ps1 -SkipTests
```

To build without the Piper voice (Windows' own voice only, no `voice\`
folder):

```powershell
powershell -ExecutionPolicy Bypass -File packaging\build.ps1 -NoVoice
```

For updates (0.7.0), more options:

| Option | What it does |
|---|---|
| `-Version 0.7.1-test1` | Build as another version (default: `__version__`). `X.Y.Z` for a release, `X.Y.Z-testN` or `X.Y.Z-rcN` for a test build. The version is written into a copy of the code in `build\src`; the source is never changed. A test build takes the driver notes of its release (or "Test build X.") and is the only kind that honours `RACE_ENGINEER_TEST_FAIL_START`. |
| `-UpdateTestRoot dist\update-test` | Also copy every release file into this folder, for `tools\fake_release.py`. |
| `-Blocked "0.7.1,0.7.2"` | Versions the updater must never put in (see [Blocking a bad release](#blocking-a-bad-release)). |
| `-ManualOnly` | This release cannot be fetched for you: the updater tells drivers to download it by hand. |

The output is:

| Path | What it is |
|---|---|
| `dist\RaceEngineer\` | The unzipped app, ready to try on this PC. |
| `dist\RaceEngineer-<version>.zip` | The zip to hand out (everything). About 100 MB with the voice (104,310,854 bytes for 0.6.0; the voice model alone is 73 MB), about 17 MB with `-NoVoice`. The Claude link's packages add about 9 MB. The build itself takes under a minute without the tests. |
| `dist\RaceEngineer-<version>-app.zip` | Everything but `voice\`: what an update downloads when the voice has not changed. |
| `dist\RaceEngineer-voice-<id8>.zip` | `voice\` only, named after the first 8 characters of the voice id (not in `-NoVoice` builds). |
| `dist\latest.json` | What the updater reads first: schema 1, the version, the date, the 3 to 6 driver notes from the CHANGELOG, the release page link, `blocked`, `manual_only`, and each zip's name, size and SHA-256 (and the voice id). |
| `dist\SHA256SUMS.txt` | The SHA-256 of the three zips and `latest.json`, for anyone checking by hand. |
| `build\` | PyInstaller's working files and spec files, `src\` (the copy that is packed), and `voice-check\`, the dry-run WAV from the voice program's check. |

The zip is named after the version only, so building again without a new
`__version__` replaces the zip of that version (see
[Bumping the version](#bumping-the-version)).

`build/` and `dist/` are in `.gitignore`; never commit them.

## What build.ps1 does, step by step

1. Finds Python (see [Prerequisites](#prerequisites)) and reads the version from
   `__version__` in `race_engineer\__init__.py`, unless `-Version` is given
   (checked: `X.Y.Z`, `X.Y.Z-testN` or `X.Y.Z-rcN`).
2. Checks that PyInstaller is installed, and stops with the install command if
   not. Runs `packaging\claude_packages.py check`: it stops if the Claude link's
   packages are missing, not the pinned versions, or too old for the app's
   request (see [Prerequisites](#prerequisites)). Unless `-NoVoice` is given,
   runs `tools\setup_voice.py` if `.venv-voice` (with sherpa-onnx) or the
   converted voice is missing.
3. Unless `-SkipTests` is given, runs the whole test suite
   (`python -m unittest discover -s tests`) as a separate process. It shows the
   last lines of the report and stops without building if any test fails. The
   full report is kept in `%TEMP%\race-engineer-tests.txt`.
4. Deletes any old `dist\RaceEngineer\` folder, and copies `run.py` and
   `race_engineer\` into `build\src\` with the version written into its
   `__init__.py`.
5. Runs PyInstaller on that copy of `run.py`: name `RaceEngineer`, one folder, console window,
   a clean build, with `packaging\icon\app.ico` as the program's icon (it stops if the icon is
   missing). It adds the web pages from `race_engineer\web\`, collects every
   module of the `race_engineer` package, and packs the Claude link: every
   module of `anthropic` (it loads parts of itself lazily), and the metadata
   (`.dist-info`, with its licence files) of every pinned package, because
   httpx2 and httpcore2 read their own version from it. HTTPS uses Windows' own
   certificate store through truststore, so no certificate bundle is needed. It
   packs `tkinter` (named as hidden imports: `tkinter`, `tkinter.ttk`,
   `tkinter.messagebox` and `tkinter.font`) for the start window and its Race
   Day Brief, and PyInstaller's own tkinter
   hook packs Tcl/Tk with it (`tcl86t.dll`, `tk86t.dll` and their script
   folders under `_internal\`). It leaves out `unittest` and `pydoc`, which the
   app does not need;
   `anthropic._vendor` and `aiohttp` (anthropic's optional aiohttp transport;
   aiohttp is not installed); pydantic's mypy plugins and `setuptools` (they
   would only pull in build tools); and `sherpa_onnx`, `onnx` and `numpy` (the
   speech engine belongs to the voice program only). Then
   `packaging\claude_packages.py packed` checks the analysis holds each Claude
   link package, and stops if not.
6. Unless `-NoVoice` is given, builds the voice program:
   - runs PyInstaller on `race_engineer\voice_helper.py` (name
     `RaceEngineerVoice`, one folder, console, because it talks through its
     stdin and stdout; the app starts it with no window) with `.venv-voice`'s
     Python, through
     `packaging\pyi_run.py`, which adds the build PC's PyInstaller folder to the
     *end* of the search path. So the venv's own pinned sherpa-onnx is the one
     packed, never another copy in the build PC's packages. It collects
     sherpa-onnx's binaries and leaves out `tkinter`, `onnx`, `numpy`, `ssl` and
     `hashlib`, which the helper does not need;
   - moves it to `dist\RaceEngineer\voice\`, deletes sherpa-onnx's C API DLLs
     and `.lib` files (not used), and copies the converted voice into
     `voice\en_GB-vctk-medium\`;
   - asks it `--version`, which must say `sherpa-onnx 1.13.8` (the updater's
     self-test asks the same), then writes `voice\voice-id.txt` with
     `packaging\release.py voice-id`: a SHA-256 of `voice_helper.py`,
     `voice.py`, every file of the converted voice, and the sherpa-onnx, Python
     and PyInstaller versions. An update with the same voice id keeps the
     installed voice and downloads only the app zip;
   - checks it: pipes one line ("Box this lap. Fuel, sixty-four litres.") to
     `RaceEngineerVoice.exe` with `RACE_ENGINEER_VOICE_DRYRUN` set to
     `build\voice-check\`, so the line is written to a WAV file and never played.
     It stops if no WAV was made, or if the ready line does not say
     `"engine": "sherpa-onnx 1.13.8"`.
7. Runs the built `RaceEngineer.exe --self-test` and stops if it fails: every
   module loads, the pages are there, the Claude link's package loads, a Tk
   window is made and closed again before it is ever drawn (so Tcl/Tk is
   really in), and the voice program answers `--version`. No window shows and
   nothing is said. (The updater runs the same self-test on every new version
   before it is used.)
8. Copies into the app folder what the tester sees next to the exe:
   `packaging\READ ME.txt`, `packaging\Demo race (no game needed).bat`,
   `packaging\Set up Claude link.bat`, the
   project's `LICENSE` as `LICENSE.txt`, `packaging\THIRD-PARTY-NOTICES.txt` and
   `packaging\licences\` (in every build, `-NoVoice` too: Python, PyInstaller
   and the Claude link's packages are in `RaceEngineer.exe`), Python's own `LICENSE.txt` from the
   Python that built it as `licences\python-LICENSE.txt`, the Stream Deck key
   icons from `streamdeck\png\` (with `start.png`, for a key that runs
   `RaceEngineer.exe`; they are program files, so they go on `files.txt` and an
   update brings new ones), and the track maps
   committed to the project in `tracks\` (`git ls-files`, so a known track has a map from the
   first lap; a map the build PC recorded but never committed is not shipped).
9. Writes `version.txt`, for example `Race engineer 0.7.0, built 2026-12-17
   18:48`.
10. Runs `packaging\release.py publish` (after deleting old release files from
   `dist\`): writes `files.txt` in the app folder (the path, size and SHA-256
   of every program file; never `settings.json`, `logs\` or `update\`; shipped
   maps as `tracks/<name>.json`, which the updater only adds where no file of
   that name is), then the three zips (each with everything under
   `RaceEngineer/`), `latest.json` (checked with the updater's own
   `parse_manifest()`) and `SHA256SUMS.txt`, and prints the sizes. For a
   release it stops if the CHANGELOG's driver notes for the version are not 3 to
   6 plain lines of at most 300 characters with no file names or code.

## What is in the zip

Everything sits in one top-level folder, `RaceEngineer\`:

| File or folder | What it is |
|---|---|
| `RaceEngineer.exe` | The app. Double-click it for the grey start window (choose the settings, then Start; its "Start the race engineer when this window opens" tick starts it by itself). `RaceEngineer.exe --server` starts the race engineer straight away in a console window, following whichever live game is running (Le Mans Ultimate or iRacing); so does any other option. |
| `Demo race (no game needed).bat` | Runs a simulated race with `--source sim --lan`. |
| `Set up Claude link.bat` | Runs `RaceEngineer.exe --setup-claude` and waits for a key press: asks for the Claude API key (hidden), checks it with Anthropic and saves it for the Windows user. No Python needed. (The project folder's own `Set up Claude link.bat` is different: it runs `tools\setup_claude.py` with the PC's Python.) |
| `READ ME.txt` | Short instructions for testers. |
| `version.txt` | Version and build time. Ask testers to send it back. |
| `files.txt` | Every program file's SHA-256, size and path, for the updater. The first line names the version. |
| `voice\voice-id.txt` | The voice id (not in `-NoVoice` builds). |
| `LICENSE.txt` | The project's MIT licence. |
| `THIRD-PARTY-NOTICES.txt` | Credits and licences for everything inside the two programs, each at the version built in, with its copyright lines as its project writes them: the voice (VCTK and Hi-Fi TTS, CC BY 4.0, and the voice's model card), sherpa-onnx 1.13.8 (Apache-2.0) and the parts built into it, espeak-ng (GPL-3.0 or later, with directions to the voice program's source), ONNX Runtime 1.28.2 (MIT) and its parts, the Claude link's packages (anthropic 2.20.0 and what it uses), Python and PyInstaller. |
| `licences\` | The licence texts: `sherpa-onnx-Apache-2.0.txt`, `espeak-ng-GPL-3.0.txt`, `espeak-ng-Unicode-data.txt`, `onnxruntime-MIT.txt`, `onnxruntime-ThirdPartyNotices.txt` (ONNX Runtime's own list for 1.28.2), `MIT-and-BSD-components.txt` (each MIT or BSD part's licence in its own words), `python-LICENSE.txt`, `tcl-tk-8.6.15-license-terms.txt` (Tcl/Tk's licence, for the start window's toolkit), one `<package>-<version>-licence.txt` for each Claude link package (its own licence files, word for word), and the CycloneDX lists of the Rust parts of pydantic-core and jiter. `build.ps1` copies the whole folder. |
| `streamdeck\png\` | The Stream Deck key icons, 144 x 144: `start.png` for a **System > Open** key that runs `RaceEngineer.exe`, which opens the start window (its tick "Start the race engineer when this window opens" makes one press start everything; the start window's Stream Deck box and the Setup page, `/setup`, show the exe's path, on this PC only), `bernie.png`, and one for each key action. `tools\make_streamdeck_icons.py` draws them. |
| `tracks\` | Track maps recorded so far. New maps are added here. |
| `_internal\` | Python, its libraries, Tcl/Tk (for the start window), the Claude link's packages (with their `.dist-info` folders) and the web pages. Testers leave it alone. |
| `voice\RaceEngineerVoice.exe` and `voice\_internal\` | The voice program (not in `-NoVoice` builds). Under the GPL 3 as a whole, because it contains espeak-ng. |
| `voice\en_GB-vctk-medium\` | The voice: `en_GB-vctk-medium.onnx` (73 MB, converted for sherpa-onnx), `en_GB-vctk-medium.onnx.json`, `tokens.txt`, `MODEL_CARD` (shipped as Piper publishes it), `SOURCE.txt` (the original files and their checksums) and `espeak-ng-data\` (the English part only, under 1 MB). |

A `logs\` folder appears next to the exe after the first logged lap,
`settings.json` once a voice or speed or the update choice is picked on the main
page, and `update\` once the updater has checked (its state, downloads, the new
version and the one before).

## From source and the download

What a driver sees running from source, a downloaded driver sees too: the same
start window, the same Race Day Brief (all four steps), the same Main, Pit,
Stops, Review and Setup pages with the same buttons, and the same flow. The web
pages are the same files in both (`_internal\race_engineer\web\` is a copy of
`race_engineer\web\`). Both folders have the same double-click files: the start
(`RaceEngineer.exe`, or `Start race engineer.bat` from source),
`Set up Claude link.bat` and `Demo race (no game needed).bat`. Both start
windows say a window that cannot open in the same small box, and both tell a
driver with no Claude key to double-click `Set up Claude link.bat`.

The differences that cannot go, and why:

- **The Stream Deck key's file.** The start window's Stream Deck box and the
  Setup page give `RaceEngineer.exe` in the download and `Start race engineer.bat`
  from source: the file that opens the start window in that folder.
- **The Claude package** is built into `RaceEngineer.exe`; from source,
  `Set up Claude link.bat` (`tools/setup_claude.py`) installs it with pip first.
  So "Claude's package not installed" can only be said from source, and "not
  included in this build" only in the download.
- **The Piper voice** is built into the download (`voice\`); from source it is
  set up once with `python tools/setup_voice.py`, and until then the Setup page
  says so, and the Windows voice speaks unless a Piper voice was picked.
- **Updates.** The download can fetch and put in a new version by itself, so
  its update choice has **Fetch new versions for me**, and its update row has
  Download, Install and Go back. A source folder (a git checkout) is never
  changed by the updater, so from source it only says a new version is out
  ("Stop the race engineer, then git pull, or download the new source zip.").
- **The program named** where a command or a firewall rule must name it:
  `RaceEngineer.exe --server` or `python run.py`; "allow this program" or "allow
  Python" through Windows Firewall.
- **The console defaults** (no start window: `python run.py` or
  `RaceEngineer.exe --server`). The start window gives every option itself, so
  both start windows start the same race engineer; only a bare `python run.py`
  is the demo race on this PC (the developers' quick check), where a bare
  `RaceEngineer.exe --server` follows the live game with other PCs allowed.

`tests/test_source_parity.py` keeps it so: only the files with a difference on
this list may ask whether they run as `RaceEngineer.exe`.

The app checks whether it is running as `RaceEngineer.exe` and changes a few
defaults. Every option can still be given on the command line or in a shortcut.

| | From source (`python run.py`) | Packaged (`RaceEngineer.exe`) |
|---|---|---|
| Data source | Simulator (`--source sim`) | Whichever live game is running (`--source auto`); the 0.2.0 build used `--source lmu` |
| Other PCs | Not allowed unless `--lan` | Allowed; `--no-lan` turns it off |
| Spoken calls | Off in the simulator, on with the live game | On (live game); off in the demo |
| Piper voice | `.venv-voice\Scripts\python.exe` runs `race_engineer\voice_helper.py`, voice in `voices\en_GB-vctk-medium\` (after `python tools\setup_voice.py`); else the Windows voice (with "auto" picked) | `voice\RaceEngineerVoice.exe`, voice in `voice\en_GB-vctk-medium\`; else the Windows voice (with "auto" picked) |
| `settings.json` (the voice picked on the page) | In the folder you start it from | Next to the exe |
| `logs\` and `tracks\` | In the folder you start it from | Next to the exe, wherever it is started from |
| On an error | Python prints the error and exits. A start window that cannot open (`Race Engineer.pyw`) says so in the same small box as the download's, with `python run.py --source auto --lan` as the way round it | The console race engineer's window stays open with "Press Enter to close this window." so the tester can read it. A start window that cannot open says so in a small box of its own, with `RaceEngineer.exe --server` as the way round it |
| Claude link | Optional (`Set up Claude link.bat`, which runs `python tools/setup_claude.py`, or `python run.py --setup-claude`: they install the package with pip if needed, or the Setup page's Add key box once the package is installed) | Built in (`anthropic` 2.20.0). Add the key with `Set up Claude link.bat` (`RaceEngineer.exe --setup-claude`, never pip) or the Setup page's Add key box (`/setup`). With no key, calculated plans only |
| Start-up hint with no key | "double-click "Set up Claude link.bat"" (the project folder's runs `tools/setup_claude.py`) | "double-click "Set up Claude link.bat"" |
| Demo race | `Demo race (no game needed).bat` in the project folder (`run.py --source sim --lan`) | `Demo race (no game needed).bat` next to the exe (`RaceEngineer.exe --source sim --lan`) |
| Firewall hint at start-up (with `--lan`) | Names "Python" | Names "this program" |
| Start window | `Start race engineer.bat` or `Race Engineer.pyw` (settings, Start, Stop, Restart); its Start runs `run.py` | `RaceEngineer.exe` with no options (a double-click, a shortcut, the Stream Deck key, or the updater starting it again): the same window. Windows opens a console for the exe (it is a console program, for `--server`, the updater and `--setup-claude`); the start window lets it go so it closes, unless it is a command prompt's own console. Its Start runs `RaceEngineer.exe --server` with the options, with no window of its own. `--server` or any other option: the console race engineer, straight away |
| Updates with the start window | The start window and `run.py` only say a new version is out | The start window's Updater fetches and installs (it holds the folder while it is open, and Install stops the race engineer it started first). The race engineer it started is told so (`RACE_ENGINEER_START_WINDOW=1`): its Setup page shows the state and can check, but never downloads, installs or goes back, so two programs never fetch into one `update\` folder. A new version's trial start is the start window: it writes `update\started.json` once it is built |
| Version | `--version` | `--version` and `version.txt` |

## The icon

The race engineer's icon is a radio headset with a boom mic and an amber "((o))" signal, white on
the pit screen's dark tile. In the big sizes each ear cup has a chequered flag and the headband's
last third is dim, as a stint gauge. `tools/make_app_icon.py` (standard library and headless Edge,
like `tools/make_streamdeck_icons.py`) draws it:

| File | What it is |
|---|---|
| `packaging\icon\app.svg` | The 256 master (drawn at 256 and 128). |
| `packaging\icon\app-<size>.svg` | One for each small size, on its own pixel grid so the lines land on whole pixels: 64, 48, 40 and 32 drawn, 24, 20 and 16 pixel by pixel. Written by the tool from its numbers and grids: change the tool, not these. |
| `packaging\icon\app.ico` | 16, 20, 24, 32, 40, 48, 64 and 256, PNG-compressed: `RaceEngineer.exe`'s icon (`build.ps1` passes `--icon`). Windows uses 16, 20 and 24 for the title bar at 100, 125 and 150% scaling, and 24 to 48 for the taskbar (it has no 30 or 36, so at 125 and 150% Windows scales the next size). |
| `packaging\icon\app-256.png` | The master as a picture. |
| `race_engineer\web\favicon.ico`, `favicon.png` | 16 to 64, and 64: the pages' tab icon (`/favicon.ico`, `/favicon.png`) and the start window's. They go into the build with the pages. |

To change it, edit the numbers or grids in `tools/make_app_icon.py`, then, with no game running:

```powershell
python tools\make_app_icon.py                    # the SVGs, the PNGs and both .ico files
python tools\make_app_icon.py --sheet icon.png   # and a preview of every size on dark and light
python tools\make_app_icon.py --out somewhere    # a trial run: everything into another folder
```

`tests/test_app_icon.py` checks the files match the tool, that Windows loads the .ico, and that the
build, the pages and the server use it.

## Bumping the version

1. Change `__version__` in `race_engineer\__init__.py`. It is the only place the
   version is set; the start-up message, `--version`, `version.txt` and the zip
   name all take it from there.
2. Move the notes under "Unreleased" in [CHANGELOG.md](../CHANGELOG.md) into a
   new section with the version and date (`## [0.7.0] - 2026-12-17`), leave an
   empty `## [Unreleased]` above it, and update the links at the bottom. Start
   the new section with 3 to 6 plain lines for drivers (`- ` lines before the
   first `###`): what changes for them, no file names, no code. They become
   `latest.json`'s notes, shown in the Updates panel and on the "Updated to"
   card. Change "NEW IN THIS VERSION" in `packaging\READ ME.txt` too; the tests
   check all three agree.
3. Run `packaging\build.ps1` (with the tests).
4. Try `dist\RaceEngineer\RaceEngineer.exe --version`, and the demo `.bat`, on
   the build PC.
5. Check the Claude link without spending anything: in a PowerShell window, set
   `$env:ANTHROPIC_API_KEY` to an obvious fake such as
   `sk-ant-test-0000-ffffffffffffffffffff` (the app's own environment wins over
   a saved key) and `$env:RACE_ENGINEER_VOICE_DRYRUN` to an empty folder, then
   run `RaceEngineer.exe --source sim --port 8770`. The start-up line should
   say "Claude link: ready (key in this app's environment)", and after the
   first plans `/api/claude` should say `"installed": true` and then "Anthropic
   did not accept the key": the packed package reached Anthropic over HTTPS.
   `RaceEngineer.exe --setup-claude --check` should say "Claude's package:
   built in, version 2.20.0".

## Publishing a GitHub Release

Before publishing, check the zip has nothing personal in it. The zip is public
once released, and so is everything in the repository once pushed.

- Open `packaging\READ ME.txt` and make sure the example addresses are made-up
  ones (such as `http://192.168.1.50:8765`), not your own PC's. If you change
  it, build the zip again: the zip carries a copy.
- `logs\` is not copied into the zip and is in `.gitignore`. Keep it that way.
- The track maps in `tracks\` hold only the track name, length, sector
  boundaries and outline points.
- `settings.json` is not copied into the zip and is in `.gitignore`.

For the voice, before a release that carries it:

- Listen to it. Run the app with `--voice on` (or press **Test voice**) on the
  build PC and check the calls sound right, words with diphthongs especially
  ("nine", "now", "rejoin", "change", "tyres"). The tests and the build check
  only write WAV files. For 0.4.0 the owner listened to samples made by the
  voice program itself, with the diphthong fix, and approved them; it has not
  yet been used in a race.
- Tag the exact commit the zip was built from, as `v` and the version (for
  example `v0.6.0`). The GPL section of `THIRD-PARTY-NOTICES.txt` gives the
  voice program's source as directions, not an offer: the project's code at the
  tag matching `version.txt` (and the release page's source archive), and
  sherpa-onnx, espeak-ng and its data at their exact versions. Without the tag,
  those directions lead nowhere, so never publish a zip from an untagged
  commit, and do not move or delete a tag once released.
- The other sources are on their own projects' pages. If one of those links
  ever stops working, upload a copy of that source to the release.
- Check `THIRD-PARTY-NOTICES.txt` and `licences\` are in the zip and up to date
  with what is packed. After a new sherpa-onnx, ONNX Runtime, Python or
  PyInstaller, check every version and copyright line again against that
  version's own files (sherpa-onnx's `cmake\*.cmake` files pin its parts;
  ONNX Runtime's `cmake\deps.txt` pins its), and replace
  `licences\onnxruntime-ThirdPartyNotices.txt` with the file from the matching
  ONNX Runtime tag.
- The same for the Claude link's packages after any new version: the pins in
  `packaging\claude_packages.py`, the THE CLAUDE LINK section of the notices,
  and each `licences\<package>-<version>-licence.txt` (from that package's own
  `.dist-info` folder). The build and the tests stop until all three agree.

On the GitHub website:

1. Commit and push the version bump and the changelog.
2. Go to the repository's **Releases** page and choose **Draft a new release**.
3. Create a new tag, for example `v0.6.0`, on the commit you built from.
4. Title it, for example "Race engineer 0.6.0 (test build)".
5. Paste that version's section from [CHANGELOG.md](../CHANGELOG.md) as the
   release notes. Add one line saying testers need no Python, and no API key
   unless they want the optional Claude link.
6. Upload all five release files as assets: `RaceEngineer-0.7.0.zip`,
   `RaceEngineer-0.7.0-app.zip`, `RaceEngineer-voice-<id8>.zip`, `latest.json`
   and `SHA256SUMS.txt` (four, with no voice zip, for a `-NoVoice` build). The
   updater needs `latest.json` and the zips it names; it finds them by name in
   the release tagged `v0.7.0`.
7. Leave **Set as a pre-release** unticked and keep **Set as the latest release**
   ticked, then publish. Every tester build since 0.5.0 goes out this way. The
   update check reads `releases/latest/download/latest.json`, which follows
   GitHub's "latest" release only: a pre-release is never offered, and a real
   release published as a pre-release would never reach anyone. Never use
   `--prerelease` for a real release.

If you use the GitHub CLI (`gh`), the same thing is (with the notes saved to a
file first):

```powershell
gh release create v0.7.0 dist\RaceEngineer-0.7.0.zip dist\RaceEngineer-0.7.0-app.zip dist\RaceEngineer-voice-<id8>.zip dist\latest.json dist\SHA256SUMS.txt --title "Race engineer 0.7.0 (test build)" --notes-file notes.md --latest
```

Then check what was published, the way the updater will see it (with no game
running):

```powershell
python tools\check_release.py --version 0.7.0
```

It fetches `latest.json` and every asset from GitHub and checks each zip's size
and SHA-256 against `latest.json` and `SHA256SUMS.txt`, and every file in the
app and voice zips against `files.txt`. If it finds a problem, take the release
out of "latest" (edit it, tick pre-release, or delete it) before anyone fetches
it, fix it, and publish again.

`SHA256SUMS.txt` is there for testers who check by hand:

```powershell
Get-FileHash dist\RaceEngineer-0.7.0.zip -Algorithm SHA256
```

Releases are not signed (see [AUTO-UPDATE-PLAN.md](AUTO-UPDATE-PLAN.md)): a
release is only as safe as the GitHub account that publishes it. Keep two-factor
sign-in on, and never publish from a PC you do not trust.

## Trying an update before publishing

On this PC, with a fake release (no game running, and never on port 8765):

1. Build the version to update *from* as a test build and unzip it to a
   temporary folder:
   `packaging\build.ps1 -SkipTests -Version 0.7.0-test1`, then unzip
   `dist\RaceEngineer-0.7.0-test1.zip` straight away (the next build deletes
   it).
2. Build the version to update *to*, with a fake release folder:
   `packaging\build.ps1 -SkipTests -Version 0.7.0-test2 -UpdateTestRoot dist\update-test`.
3. Serve it: `python tools\fake_release.py dist\update-test` (on
   `http://127.0.0.1:8799`; `--drop-at`, `--drop-once`, `--bad-hash`, `--slow`
   and `--off` make it go wrong on purpose).
4. Start the unzipped test1 with
   `RACE_ENGINEER_UPDATE_URL=http://127.0.0.1:8799/latest.json` (honoured only
   for 127.0.0.1, ::1 and localhost), `--port 8770` and
   `--keys off --duck-game off --no-lan --voice off --no-claude`.
   It checks about 20 seconds after it starts, fetches test2, and installs it at
   the next start. `python tools\check_release.py --url http://127.0.0.1:8799/latest.json`
   checks the fake release the same way as a real one. The Updates panel is
   hidden during the demo race, so to press its buttons start with
   `--source auto` and no game running. Started with options, test1 is the
   console race engineer and comes back with the same options. To try the
   start window's own updates (its Updates row, and a trial start that is the
   start window), start test1 with no options, the same
   `RACE_ENGINEER_UPDATE_URL`, and set its Port to 8770 before pressing Start.
5. Close the race engineer you use, and its start window, first: while the
   fake map is there, every race engineer on this PC sees a game.
   `python tools\fake_game_map.py lmu` (or `iracing`) makes the game's shared
   memory, so the gate closes with no game: the download pauses and nothing
   goes in. It refuses if the game's own is there. When it ends it marks the
   game closed, so a race engineer started with `--source auto`, or the start
   window, that opened the map meanwhile stops seeing a game.
6. To try the rollback, start test1 with `RACE_ENGINEER_TEST_FAIL_START=1` set
   once test2 is ready. test2's trial start stops at once (a "-test" build
   stops with it; a release ignores it) and test1 comes back. The updater
   starts test1 again without the switch, so it runs as normal.

**The rc dry run** (before the first real release with updates): build
`-Version 0.7.0-rc1` and publish it **as a pre-release** (`gh release create
v0.7.0-rc1 ... --prerelease`), so GitHub's "latest" link never offers it.
Download its `latest.json` and zips from the release page into a folder, serve
that folder with `tools\fake_release.py` and point the override there (the
override never points at GitHub itself): this tries what GitHub really serves.
Then publish the real release (not a pre-release) and run
`tools\check_release.py --version 0.7.0`. Delete the rc release and its tag
afterwards. Not done yet for 0.7.0.

## Blocking a bad release

If a published release is bad (it does not start on some PCs, or worse):

1. Mark the release before it as **Set as the latest release** again, and
   replace that release's `latest.json` with one that lists the bad version in
   `blocked` (add `"blocked": ["0.7.1"]` by hand, then put its new SHA-256 in
   that release's `SHA256SUMS.txt`). Nobody is offered the bad version again.
   A copy that has it downloaded but not yet in throws it away at its next
   daily check, which can be up to a day away; a start before then still puts
   it in, because the start-up hand-over does not check first. Bear in mind
   that its self-test has already run its code on every PC that fetched it.
   Copies already on it stay on it until the fix, or until the driver presses
   Go back.
2. Publish the fixed release with the bad version in `blocked` too:
   `packaging\build.ps1 -Blocked "0.7.1"`. Copies on the bad version are
   offered the fix like any new version.
3. If the fix cannot be fetched for you (for example the updater itself is
   broken), build it with `-ManualOnly`: the updater then tells drivers to
   download it by hand.

Drivers who chose "Just tell me" never get a version without pressing Download.

## What testers will see

- **Windows SmartScreen:** "Windows protected your PC". The exe is not signed and
  is new, so Windows has no reputation for it. Testers click **More info**, then
  **Run anyway**.
- **Windows Firewall:** with `--lan` on (the packaged default), Windows asks
  whether `RaceEngineer.exe` may use the network. Allow it on **private**
  networks so a tablet or another PC can connect. If they only use one PC they
  can cancel; `http://localhost:8765` still works.
- **The grey start window** when they double-click `RaceEngineer.exe` (a black
  console window may flash and close first). Its Start starts the race
  engineer; the box on its right shows the addresses to open. Closing it stops
  the app. With `--server` (or any option, such as the demo `.bat`) they see
  **the black console window** with the addresses instead; closing that stops
  the app.
- **The Claude link line** at start-up: "Claude link: no key - add one on the
  Setup page or double-click "Set up Claude link.bat"" until they add a key. It
  is optional; the plans work without it.
- **"Cannot open port 8765"** if a copy is already running. The message asks
  "Is the race engineer already running?" and says to close it or start with
  another `--port`. The window then waits for Enter, so the tester can read it.

## Antivirus false positives

Programs made with PyInstaller are sometimes flagged by antivirus software,
because the same packing method is also used by real malware. This app also
starts two hidden processes for the spoken calls (the voice program
`voice\RaceEngineerVoice.exe`, and PowerShell for the Windows voice), which
behaviour-based scanners may notice. If the voice program is blocked, the calls
are not spoken until the Windows voice is picked. If a tester's antivirus blocks or deletes
either exe:

- Do not ask testers to turn their antivirus off.
- Check the zip yourself, for example by uploading it to an online multi-engine
  scanner, to see which products flag it.
- Report it to the vendor as a false positive. Microsoft Defender has a
  submission page for this; most vendors do too.
- Publish the SHA-256 checksum with each release (see above), so a tester can
  confirm their file matches yours.
- Testers who prefer can [run from source](../README.md#run-from-source)
  instead; it needs only Python (and, for the British voice,
  `python tools/setup_voice.py` once).
- A rebuild with a newer PyInstaller sometimes changes what is flagged.

## Code signing (future)

The build is not signed. Signing `RaceEngineer.exe` and
`voice\RaceEngineerVoice.exe` would make the SmartScreen warning go away over
time and makes antivirus false positives less likely. It needs a code-signing
certificate from a certificate authority, or a cloud signing service, and costs
money every year. When that is in place, both exes would be signed (with
Microsoft's `signtool`) after PyInstaller and before the zip is made, which
means a new step in `build.ps1` between steps 6 and 9. Not started.
