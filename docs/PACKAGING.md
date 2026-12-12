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
works without the Claude link, and the packaged build does not include it.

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

  The 0.2.0 zip was built with PyInstaller 6.22.3.
- **The `anthropic` package is left out.** `build.ps1` excludes it
  (`--exclude-module anthropic`), so it is not packed in even if it is installed
  in that Python. (The first 0.2.0 zip was built before this was added, on a
  Python without the package. Build again before publishing.) After building,
  check that
  `dist\RaceEngineer\_internal\` has no `anthropic` folder, and that the
  start-up message says "Claude link: Claude link not included in this build
  (calculated plans only)".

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

The output is:

| Path | What it is |
|---|---|
| `dist\RaceEngineer\` | The unzipped app, ready to try on this PC. |
| `dist\RaceEngineer-<version>.zip` | The zip to hand out. About 8 MB for 0.2.0. |
| `build\` | PyInstaller's working files and spec file. |

`build/` and `dist/` are in `.gitignore`; never commit them.

## What build.ps1 does, step by step

1. Finds Python (see [Prerequisites](#prerequisites)) and reads the version from
   `__version__` in `race_engineer\__init__.py`.
2. Checks that PyInstaller is installed, and stops with the install command if
   not.
3. Unless `-SkipTests` is given, runs the whole test suite
   (`python -m unittest discover -s tests`) as a separate process. It shows the
   last lines of the report and stops without building if any test fails. The
   full report is kept in `%TEMP%\race-engineer-tests.txt`.
4. Deletes any old `dist\RaceEngineer\` folder.
5. Runs PyInstaller on `run.py`: name `RaceEngineer`, one folder, console window,
   a clean build. It adds the web pages from `race_engineer\web\`, collects every
   module of the `race_engineer` package, and leaves out `tkinter`, `unittest`
   and `pydoc`, which the app does not need, and `anthropic` (the Claude link),
   which the tester build must not carry.
6. Copies into the app folder what the tester sees next to the exe:
   `packaging\READ ME.txt`, `packaging\Demo race (no game needed).bat`, and the
   track maps from `tracks\*.json` (so a known track has a map from the first
   lap).
7. Writes `version.txt`, for example `Race engineer 0.2.0, built 2026-12-11
   22:23`.
8. Zips `dist\RaceEngineer\` into `dist\RaceEngineer-<version>.zip`, replacing
   any old zip of the same version, and prints its size.

## What is in the zip

Everything sits in one top-level folder, `RaceEngineer\`:

| File or folder | What it is |
|---|---|
| `RaceEngineer.exe` | The app. Double-click to follow whichever live game is running (Le Mans Ultimate or iRacing). |
| `Demo race (no game needed).bat` | Runs a simulated race with `--source sim --lan`. |
| `READ ME.txt` | Short instructions for testers. |
| `version.txt` | Version and build time. Ask testers to send it back. |
| `tracks\` | Track maps recorded so far. New maps are added here. |
| `_internal\` | Python, its libraries and the web pages. Testers leave it alone. |

A `logs\` folder appears next to the exe after the first logged lap.

## How the packaged app differs from running from source

The app checks whether it is running as `RaceEngineer.exe` and changes a few
defaults. Every option can still be given on the command line or in a shortcut.

| | From source (`python run.py`) | Packaged (`RaceEngineer.exe`) |
|---|---|---|
| Data source | Simulator (`--source sim`) | Whichever live game is running (`--source auto`); the 0.2.0 build used `--source lmu` |
| Other PCs | Not allowed unless `--lan` | Allowed; `--no-lan` turns it off |
| Spoken calls | Off in the simulator, on with the live game | On (live game); off in the demo |
| `logs\` and `tracks\` | In the folder you start it from | Next to the exe, wherever it is started from |
| On an error | Python prints the error and exits | The window stays open with "Press Enter to close this window." so the tester can read it |
| Claude link | Optional (`pip install anthropic` and a key) | Not included; calculated plans only |
| Firewall hint at start-up (with `--lan`) | Names "Python" | Names "this program" |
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

## Publishing a GitHub Release

Before publishing, check the zip has nothing personal in it. The zip is public
once released, and so is everything in the repository once pushed.

- Open `packaging\READ ME.txt` and make sure the example addresses are made-up
  ones (such as `http://192.168.1.50:8765`), not your own PC's. If you change
  it, build the zip again: the zip carries a copy.
- `logs\` is not copied into the zip and is in `.gitignore`. Keep it that way.
- The track maps in `tracks\` hold only the track name, length, sector
  boundaries and outline points.

On the GitHub website:

1. Commit and push the version bump and the changelog.
2. Go to the repository's **Releases** page and choose **Draft a new release**.
3. Create a new tag, for example `v0.2.0`, on the commit you built from.
4. Title it, for example "Race engineer 0.2.0 (test build)".
5. Paste that version's section from [CHANGELOG.md](../CHANGELOG.md) as the
   release notes. Add one line saying testers need no Python and no API key.
6. Upload `dist\RaceEngineer-0.2.0.zip` as an asset.
7. Tick **Set as a pre-release** while it is a test build, then publish.

If you use the GitHub CLI (`gh`), the same thing is (with the notes saved to a
file first):

```powershell
gh release create v0.2.0 dist\RaceEngineer-0.2.0.zip --title "Race engineer 0.2.0 (test build)" --notes-file notes.md --prerelease
```

It helps to publish the zip's SHA-256 checksum in the release notes, so testers
can check they got the right file:

```powershell
Get-FileHash dist\RaceEngineer-0.2.0.zip -Algorithm SHA256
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
- **"Cannot open port 8765"** if a copy is already running. The message asks
  "Is the race engineer already running?" and says to close it or start with
  another `--port`. The window then waits for Enter, so the tester can read it.

## Antivirus false positives

Programs made with PyInstaller are sometimes flagged by antivirus software,
because the same packing method is also used by real malware. This app also
starts a hidden PowerShell process for the spoken calls, which behaviour-based
scanners may notice. If a tester's antivirus blocks or deletes the
exe:

- Do not ask testers to turn their antivirus off.
- Check the zip yourself, for example by uploading it to an online multi-engine
  scanner, to see which products flag it.
- Report it to the vendor as a false positive. Microsoft Defender has a
  submission page for this; most vendors do too.
- Publish the SHA-256 checksum with each release (see above), so a tester can
  confirm their file matches yours.
- Testers who prefer can [run from source](../README.md#run-from-source)
  instead; it needs only Python.
- A rebuild with a newer PyInstaller sometimes changes what is flagged.

## Code signing (future)

The build is not signed. Signing `RaceEngineer.exe` would make the SmartScreen
warning go away over time and makes antivirus false positives less likely. It
needs a code-signing certificate from a certificate authority, or a cloud
signing service, and costs money every year. When that is in place, the exe
would be signed (with Microsoft's `signtool`) after PyInstaller and before the
zip is made, which means a new step in `build.ps1` between steps 5 and 8. Not
started.
