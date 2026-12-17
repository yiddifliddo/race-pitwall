# Packaging and releases

How to build the tester zip, what is in it, and how to publish it as a GitHub
Release. Back to the [README](../README.md).

## Contents

- [What the packaged build is](#what-the-packaged-build-is)
- [Prerequisites](#prerequisites)
- [Building the zip](#building-the-zip)
- [What build.ps1 does, step by step](#what-buildps1-does-step-by-step)
- [What is in the zip](#what-is-in-the-zip)
- [How the packaged app differs from running from source](#how-the-packaged-app-differs-from-running-from-source)
- [Bumping the version](#bumping-the-version)
- [Publishing a GitHub Release](#publishing-a-github-release)
- [What testers will see](#what-testers-will-see)
- [Antivirus false positives](#antivirus-false-positives)
- [Code signing (future)](#code-signing-future)

## What the packaged build is

A folder with `RaceEngineer.exe` and its own copy of Python, made with
PyInstaller in "onedir" mode and zipped. Testers unzip it and double-click the
exe. They do not need Python, a Claude account or an API key. All the strategy
works without the Claude link. Since 0.5.0 the packaged build includes it
(Anthropic's `anthropic` package and what it uses, inside `RaceEngineer.exe`),
so a tester who has a key can add it with `Set up Claude link.bat` or on the
main page, with nothing else to install.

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

The output is:

| Path | What it is |
|---|---|
| `dist\RaceEngineer\` | The unzipped app, ready to try on this PC. |
| `dist\RaceEngineer-<version>.zip` | The zip to hand out. About 100 MB with the voice (104,310,854 bytes for 0.6.0; the voice model alone is 73 MB), about 17 MB with `-NoVoice`. The Claude link's packages add about 9 MB. The build itself takes under a minute without the tests. |
| `build\` | PyInstaller's working files and spec files, and `voice-check\`, the dry-run WAV from the voice program's check. |

The zip is named after the version only, so building again without a new
`__version__` replaces the zip of that version (see
[Bumping the version](#bumping-the-version)).

`build/` and `dist/` are in `.gitignore`; never commit them.

## What build.ps1 does, step by step

1. Finds Python (see [Prerequisites](#prerequisites)) and reads the version from
   `__version__` in `race_engineer\__init__.py`.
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
4. Deletes any old `dist\RaceEngineer\` folder.
5. Runs PyInstaller on `run.py`: name `RaceEngineer`, one folder, console window,
   a clean build. It adds the web pages from `race_engineer\web\`, collects every
   module of the `race_engineer` package, and packs the Claude link: every
   module of `anthropic` (it loads parts of itself lazily), and the metadata
   (`.dist-info`, with its licence files) of every pinned package, because
   httpx2 and httpcore2 read their own version from it. HTTPS uses Windows' own
   certificate store through truststore, so no certificate bundle is needed. It
   leaves out `tkinter`, `unittest` and `pydoc`, which the app does not need;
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
     sherpa-onnx's binaries and leaves out `onnx`, `numpy`, `ssl` and
     `hashlib`, which the helper does not need;
   - moves it to `dist\RaceEngineer\voice\`, deletes sherpa-onnx's C API DLLs
     and `.lib` files (not used), and copies the converted voice into
     `voice\en_GB-vctk-medium\`;
   - checks it: pipes one line ("Box this lap. Fuel, sixty-four litres.") to
     `RaceEngineerVoice.exe` with `RACE_ENGINEER_VOICE_DRYRUN` set to
     `build\voice-check\`, so the line is written to a WAV file and never played.
     It stops if no WAV was made, or if the ready line does not say
     `"engine": "sherpa-onnx 1.13.8"`.
7. Copies into the app folder what the tester sees next to the exe:
   `packaging\READ ME.txt`, `packaging\Demo race (no game needed).bat`,
   `packaging\Set up Claude link.bat`, the
   project's `LICENSE` as `LICENSE.txt`, `packaging\THIRD-PARTY-NOTICES.txt` and
   `packaging\licences\` (in every build, `-NoVoice` too: Python, PyInstaller
   and the Claude link's packages are in `RaceEngineer.exe`), Python's own `LICENSE.txt` from the
   Python that built it as `licences\python-LICENSE.txt`, and the track maps
   from `tracks\*.json` (so a known track has a map from the first lap).
8. Writes `version.txt`, for example `Race engineer 0.6.0, built 2026-12-16
   18:48`.
9. Zips `dist\RaceEngineer\` into `dist\RaceEngineer-<version>.zip`, replacing
   any old zip of the same version, and prints its size.

## What is in the zip

Everything sits in one top-level folder, `RaceEngineer\`:

| File or folder | What it is |
|---|---|
| `RaceEngineer.exe` | The app. Double-click to follow whichever live game is running (Le Mans Ultimate or iRacing). |
| `Demo race (no game needed).bat` | Runs a simulated race with `--source sim --lan`. |
| `Set up Claude link.bat` | Runs `RaceEngineer.exe --setup-claude` and waits for a key press: asks for the Claude API key (hidden), checks it with Anthropic and saves it for the Windows user. No Python needed. (The project folder's own `Set up Claude link.bat` is different: it runs `tools\setup_claude.py` with the PC's Python.) |
| `READ ME.txt` | Short instructions for testers. |
| `version.txt` | Version and build time. Ask testers to send it back. |
| `LICENSE.txt` | The project's MIT licence. |
| `THIRD-PARTY-NOTICES.txt` | Credits and licences for everything inside the two programs, each at the version built in, with its copyright lines as its project writes them: the voice (VCTK and Hi-Fi TTS, CC BY 4.0, and the voice's model card), sherpa-onnx 1.13.8 (Apache-2.0) and the parts built into it, espeak-ng (GPL-3.0 or later, with directions to the voice program's source), ONNX Runtime 1.28.2 (MIT) and its parts, the Claude link's packages (anthropic 2.20.0 and what it uses), Python and PyInstaller. |
| `licences\` | The licence texts: `sherpa-onnx-Apache-2.0.txt`, `espeak-ng-GPL-3.0.txt`, `espeak-ng-Unicode-data.txt`, `onnxruntime-MIT.txt`, `onnxruntime-ThirdPartyNotices.txt` (ONNX Runtime's own list for 1.28.2), `MIT-and-BSD-components.txt` (each MIT or BSD part's licence in its own words), `python-LICENSE.txt`, one `<package>-<version>-licence.txt` for each Claude link package (its own licence files, word for word), and the CycloneDX lists of the Rust parts of pydantic-core and jiter. `build.ps1` copies the whole folder. |
| `tracks\` | Track maps recorded so far. New maps are added here. |
| `_internal\` | Python, its libraries, the Claude link's packages (with their `.dist-info` folders) and the web pages. Testers leave it alone. |
| `voice\RaceEngineerVoice.exe` and `voice\_internal\` | The voice program (not in `-NoVoice` builds). Under the GPL 3 as a whole, because it contains espeak-ng. |
| `voice\en_GB-vctk-medium\` | The voice: `en_GB-vctk-medium.onnx` (73 MB, converted for sherpa-onnx), `en_GB-vctk-medium.onnx.json`, `tokens.txt`, `MODEL_CARD` (shipped as Piper publishes it), `SOURCE.txt` (the original files and their checksums) and `espeak-ng-data\` (the English part only, under 1 MB). |

A `logs\` folder appears next to the exe after the first logged lap, and
`settings.json` once a voice or speed is picked on the main page.

## How the packaged app differs from running from source

The app checks whether it is running as `RaceEngineer.exe` and changes a few
defaults. Every option can still be given on the command line or in a shortcut.

| | From source (`python run.py`) | Packaged (`RaceEngineer.exe`) |
|---|---|---|
| Data source | Simulator (`--source sim`) | Whichever live game is running (`--source auto`); the 0.2.0 build used `--source lmu` |
| Other PCs | Not allowed unless `--lan` | Allowed; `--no-lan` turns it off |
| Spoken calls | Off in the simulator, on with the live game | On (live game); off in the demo |
| Piper voice | `.venv-voice\Scripts\python.exe` runs `race_engineer\voice_helper.py`, voice in `voices\en_GB-vctk-medium\` (after `python tools\setup_voice.py`); else the Windows voice | `voice\RaceEngineerVoice.exe`, voice in `voice\en_GB-vctk-medium\`; else the Windows voice |
| `settings.json` (the voice picked on the page) | In the folder you start it from | Next to the exe |
| `logs\` and `tracks\` | In the folder you start it from | Next to the exe, wherever it is started from |
| On an error | Python prints the error and exits | The window stays open with "Press Enter to close this window." so the tester can read it |
| Claude link | Optional (`python tools/setup_claude.py` or `python run.py --setup-claude`, which install the package with pip if needed, or the main page's Add key box once the package is installed) | Built in (`anthropic` 2.20.0). Add the key with `Set up Claude link.bat` (`RaceEngineer.exe --setup-claude`, never pip) or the main page's Add key box. With no key, calculated plans only |
| Start-up hint with no key | "run python tools/setup_claude.py" | "double-click "Set up Claude link.bat"" |
| Firewall hint at start-up (with `--lan`) | Names "Python" | Names "this program" |
| Start window | `Start race engineer.bat` or `Race Engineer.pyw` (settings, Start, Stop, Restart) | None: it starts straight away; options go in a shortcut |
| Version | `--version` | `--version` and `version.txt` |

## Bumping the version

1. Change `__version__` in `race_engineer\__init__.py`. It is the only place the
   version is set; the start-up message, `--version`, `version.txt` and the zip
   name all take it from there.
2. Move the notes under "Unreleased" in [CHANGELOG.md](../CHANGELOG.md) into a
   new section with the version and date.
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
6. Upload `dist\RaceEngineer-0.6.0.zip` as an asset.
7. Leave **Set as a pre-release** unticked and keep **Set as the latest release**
   ticked, then publish. Every tester build since 0.5.0 goes out this way, so
   GitHub's "latest" link (and, from 0.7.0, the update check) finds it. Pre-release
   is only for a trial build that testers should not be offered.

If you use the GitHub CLI (`gh`), the same thing is (with the notes saved to a
file first):

```powershell
gh release create v0.6.0 dist\RaceEngineer-0.6.0.zip --title "Race engineer 0.6.0 (test build)" --notes-file notes.md --latest
```

It helps to publish the zip's SHA-256 checksum in the release notes, so testers
can check they got the right file:

```powershell
Get-FileHash dist\RaceEngineer-0.6.0.zip -Algorithm SHA256
```

## What testers will see

- **Windows SmartScreen:** "Windows protected your PC". The exe is not signed and
  is new, so Windows has no reputation for it. Testers click **More info**, then
  **Run anyway**.
- **Windows Firewall:** with `--lan` on (the packaged default), Windows asks
  whether `RaceEngineer.exe` may use the network. Allow it on **private**
  networks so a tablet or another PC can connect. If they only use one PC they
  can cancel; `http://localhost:8765` still works.
- **The black console window** with the addresses to open. Closing it stops the
  app.
- **The Claude link line** at start-up: "Claude link: no key - add one on the
  main page or double-click "Set up Claude link.bat"" until they add a key. It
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
fall back to the Windows voice. If a tester's antivirus blocks or deletes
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
