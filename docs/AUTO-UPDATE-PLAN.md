# Auto-update plan (for 0.7.0)

This is a plan. No code has changed yet. It is written for the project owner and
for whoever builds it.

## Goal

From 0.7.0, the race engineer can tell you a new version is out, fetch it, and
put it in place by itself. It does this safely and never mid-race.

- It never checks, downloads, unpacks or installs while Le Mans Ultimate or
  iRacing is running. It never restarts by itself.
- A new version goes in only when you start the race engineer with no game
  running, or when you press Install with the game closed.
- Your settings, lap logs, track maps, voice choice and Claude key always come
  with you.
- If the new version does not start, the old one comes back by itself.
- It only installs files this project published on GitHub, checked by SHA-256
  and a signature.

0.6.0 has no updater, so everyone downloads 0.7.0 by hand once. After that it
updates itself.

## What the driver sees

**The download has no start window.** build.ps1 leaves tkinter out, so
RaceEngineer.exe is the black console plus the web pages. The update screens
for the download live on the main page (`/`) and in the console. The Tk start
window (launcher.py) is only for people who run from source.

**First start of 0.7.0.** A card at the top of the main page, asked once:

> Keep the race engineer up to date?
> [Fetch new versions for me] downloads while the game is closed; used next time you start it
> [Just tell me] shows when a new version is out; you choose when
> [Never check]
> It never downloads or installs anything while a game is running.

Until it is answered, it behaves as "Just tell me". The console says once:
"Updates: choose on the main page." The choice can be changed any time in the
Updates panel, or with `--no-update-check`.

**In the garage** (app running, no game, no live session):

- A grey "Update ready: 0.7.1" chip in the main page header. Grey, not orange,
  so it never looks like a warning.
- An Updates panel on the main page, under the Claude link panel. It shows the
  version, a status line ("Up to date", "Downloading 0.7.1: 12 of 18 MB",
  "Paused: a game is running", "0.7.1 is ready: used next time you start",
  "Could not check (no internet?)"), the driver notes for every version you
  skipped, and buttons: Download, Install and restart now, Not this one,
  Check now, Go back to 0.7.0.
- One console line, once: "Race engineer 0.7.1 is ready. It goes in the next
  time you start the race engineer, or press Install on the main page."

**Buttons only work on the race PC.** Like the Claude key panel, the buttons
are loopback only. A tablet sees the status and "Install on the race PC".

**Never mid-race.** While a game runs or a session is live, nothing shows: no
chip, no panel, no console line, nothing spoken. `/pit` and `/review` never show
update information. `/api/state` carries no update fields.

**After an update:** a one-time card, "Updated to 0.7.1", with 3 to 6 driver
notes and a link to the full notes.

**After a rollback:** "0.7.1 did not start on this PC, so you are back on
0.7.0. Nothing was lost. It will not try 0.7.1 again." Plus [Tell us], which
opens a pre-filled GitHub issue. The driver reads it and sends it themselves.

## How it works

### Folder layout (download)

The app folder stays where the tester unzipped it. RaceEngineer.exe keeps its
path, so shortcuts, Stream Deck buttons and the Windows Firewall rule (which
Windows ties to the exe path, and the tablet needs) all keep working.

```
RaceEngineer\
  RaceEngineer.exe, _internal\, voice\, *.bat, READ ME.txt,
  LICENSE.txt, THIRD-PARTY-NOTICES.txt, licences\, version.txt,
  files.txt                 PROGRAM: every file listed in files.txt
  settings.json, logs\, tracks\ (shipped and recorded maps)
                            DATA: never listed, never touched
  update\                   the updater's own folder
    state.json              last check, latest seen, skipped, failed and why
    download\*.part         partial downloads
    new\                    the checked, unpacked new version
    pending.json            written last, once everything is checked
    journal.json            each step of the swap, for crash recovery
    previous\               the version before, plus a copy of settings.json
    started.json            written by the new version once it is up
```

files.txt lists path, size and SHA-256 for every program file. The updater only
moves files on that list. Anything else (settings, logs, recorded maps, files
the user added) is never moved, overwritten or deleted.

`voice\voice-id.txt` holds a hash of the voice build's inputs (voice_helper.py,
the sherpa-onnx version, the voice model, the Python and PyInstaller versions).
Inputs, because PyInstaller output differs byte by byte between builds. If the
id has not changed, the voice (about 90% of the zip) is not downloaded again.

### Step by step

1. **Check.** At app start, in a background thread, then at most once every
   24 hours. Only if checking is on and no game is running. One HTTPS GET of
   `https://github.com/yiddifliddo/race-pitwall/releases/latest/download/latest.json`
   (5 s timeout, 64 KB cap). This is a release download, not the REST API, so
   the 60-an-hour limit does not apply. Offline or any error: one quiet status
   line, then wait 1 h, 6 h, 24 h. No retry loops.
2. **Validate.** Check the signature, the schema and the fields. Offer the
   version only if it is newer, not skipped, not failed here before, and not on
   the manifest's `blocked` list.
3. **Download** (after Download is pressed, or by itself in "Fetch for me"
   mode). Background thread in Windows background mode
   (THREAD_MODE_BACKGROUND_BEGIN), so disk and network stay low priority too.
   256 KB chunks, capped at about 4 MB/s, written to `update\download\*.part`
   with SHA-256 worked out as it goes. Before each chunk it checks the game
   gate. If a game appears, it stops and keeps the `.part`. It carries on when
   the game is closed, with an HTTP Range request (asking github.com again,
   because its redirect link expires).
4. **Before downloading**, it checks: the folder is writable (not Program Files,
   not a OneDrive placeholder: "Move the race engineer folder to Documents to
   get updates"); the longest path stays under 240 characters; free space
   covers the download, `new\` and `previous\`.
5. **Verify.** Size and SHA-256 must match the manifest, or the file is deleted
   ("Download damaged, try again").
6. **Unpack** into `update\new.tmp`. Refuse absolute paths, `..`, drive letters
   and oversized totals. Check every file against the new files.txt. Rename to
   `update\new`.
7. **Self-test**, still with no game running, at idle priority:
   `update\new\RaceEngineer.exe --self-test`. It imports every module, reads the
   web pages and runs the voice helper's `--version`. This makes antivirus scan
   the new files now, not at race time. If it fails, or the exe has vanished:
   "Windows Security blocked the new version. You are still on 0.7.0." Nothing
   switches.
8. **Mark ready.** Write `pending.json` last. The chip and panel appear in the
   garage.
9. **Swap at the next start.** At the top of `run_packaged()`:
   - If `journal.json` exists, an earlier swap was cut short: finish it or undo
     it first.
   - If a game is running, or another race engineer from this folder is
     running, start the current version as normal and leave the update for next
     time. A start during a race is never delayed.
   - Otherwise print "Installing 0.7.1: this window closes and the race
     engineer opens again in a few seconds." Start
     `update\new\RaceEngineer.exe --apply-update` in a new console and exit.
     Install and restart now does the same, refused while a game is connected.
10. **Apply** (the new exe, running from `update\new`). Wait for the old
    process to exit. Copy settings.json into `previous\`. Rename each program
    item from the old files.txt into `previous\` (skip `voice\` if reused),
    writing each step to the journal first. A locked file is retried 10 times,
    1 s apart; if it is still locked, undo and say "A file is still in use:
    close every race engineer window and start again". Copy the new items in.
    Add shipped track maps only where no file of that name exists.
11. **Trial start.** Start RaceEngineer.exe with the original arguments and
    `RACE_ENGINEER_TRIAL=1`, which skips the "Press Enter" pause so a failure
    exits at once. The app writes `started.json` once the port is bound,
    `App.start()` has run and one poll-loop pass is done ("waiting for a game"
    counts as fine). Wait up to 90 s (Defender scans a new exe on first run).
12. **Result.** Marker seen: clear the journal and pending, record the update.
    Early exit, timeout or missing exe: stop it, put `previous\` back, start
    the old version, record 0.7.1 as failed with the reason. A busy port (new
    exit code 3) is not a failed update. If the trial is killed twice (console
    closed, say), the attempts counter in the journal rolls back.
13. **Clean up** on the next good start: delete `update\new` and
    `update\download`. Keep `previous\` for Go back.

### The game gate

One function, `updater.game_running()`, true if any of these hold:

- `auto_source.lmu_running()` or `auto_source.iracing_running()`;
- a program in `keys.GAME_PROGRAMS` is running (ctypes process list, which also
  covers menus and loading screens);
- the App is connected to a live game.

It gates the check, the download, the unpacking, the self-test, the swap and
Install now.

## Keeping settings, logs and the key safe

- **They do not move.** settings.json, logs\ and tracks\ stay next to
  RaceEngineer.exe, where READ ME says they are. The files.txt rule keeps the
  updater's hands off them.
- **The Claude key** is a Windows user setting (HKCU), not a file in the
  folder. No update touches it.
- **The voice choice** is in settings.json, so it stays.
- **Settings rule, from now on:** only ever add settings keys; never rename or
  remove one. history.py ignores log fields it does not know. Then a rollback
  can always read what a newer version wrote. settings.json is copied into
  `previous\` before each swap.
- **Migrating 0.6.0 (one manual hop).** Unzip RaceEngineer-0.7.0.zip to the
  same place, so its RaceEngineer folder lands on the old one, and answer
  "Replace the files" with Yes. The zip has no settings.json or logs\, so yours
  stay. Or unzip somewhere new and copy settings.json, logs\ and tracks\
  across. READ ME will say both.
- updater.py carries a built-in list of 0.6.0's program files, so it can later
  swap a folder that never had a files.txt.

## Safety and integrity

- **HTTPS only**, using the Windows certificate store. Download links are built
  from the fixed repo address, never taken from the manifest. Redirects are
  followed only to https github.com or `*.githubusercontent.com`.
- **SHA-256** of every zip in the manifest, and of every unpacked file in
  files.txt.
- **Signature.** SHA-256 only proves the file is whole. Someone who took over
  the GitHub account could replace the zip and the manifest together. So
  latest.json is signed with RSA-3072 (PKCS#1 v1.5, SHA-256). Checking it is
  about 25 lines of stdlib Python (`pow()`). The public key is built into
  0.7.0, so there is no "trust the first one" step. The private key is made
  with the openssl that comes with Git for Windows, kept off the repo, with a
  USB backup. If it is ever lost, publish a release with `"manual_only": true`
  and a `next_key`.
- **Rollback**: automatic on a failed first start; Go back button for later
  problems.
- **Antivirus**: unpacked by our own code, so the new exe gets no
  "downloaded from the internet" mark and SmartScreen does not ask. Defender
  may still quarantine it: the self-test catches that before any switch, and
  the trial start catches it after.
- **Locked files**: retries, then a clean undo. A named mutex per folder stops
  a swap while another copy runs.
- **Offline**: one quiet line, back-off, nothing else.
- **Crash or power cut mid-swap**: the journal lets the next start finish or
  undo it, so you always have one whole version.

## From-source installs

Tell only, never install. The Tk start window and the run.py console show
"0.7.1 is out", a What's new button, and "Stop the race engineer, then git
pull, or download the new source zip. Your settings.json and logs stay in this
folder." The same once-a-day check, game gate and on/off setting (saved under
settings.json `"update"`). A git checkout may have local edits, and the live
copy must only change by hand.

## What each release must publish

Tag `vX.Y.Z`, published as a normal release marked **Latest**.

- `RaceEngineer-X.Y.Z.zip`: the full zip for new testers, as today.
- `RaceEngineer-X.Y.Z-app.zip`: everything except voice\ (about 18 MB).
- `RaceEngineer-voice-<id8>.zip`: the voice\ folder. Uploaded every release so
  each stands alone; fetched only when the id changed.
- `latest.json`: version, date, driver notes, notes link, `blocked`,
  `manual_only`, and name, size and SHA-256 of each zip, plus the voice id.
- `latest.json.sig`: the signature.
- `SHA256SUMS.txt`: for people who check by hand.

**Release practice:** GitHub's "latest" link skips prereleases, so real
releases must not be marked prerelease. 0.5.0 and 0.6.0 already went out as
normal "Latest" releases, and PACKAGING.md now says so. Prerelease is kept for release-candidate dry runs, which testers
are then never offered.

**Driver notes:** each CHANGELOG version starts with 3 to 6 short plain lines
for drivers (no file names). The build copies them into latest.json.

**Pulling a bad release:** mark the previous release as Latest again and upload
a freshly signed latest.json listing the bad version in `blocked`. Nobody is
offered it again, and it is never trialled.

## Testing without publishing

Never while LMU or iRacing is running on the PC.

- **Unit tests** (`tests/test_updater.py`), fakes only, no network: version
  compare; manifest rejects (bad JSON, missing fields, wrong hash, bad
  signature, blocked); redirect allowlist; resume with 206 and 200; pause when
  the gate closes; zip-slip; files.txt check; settings, logs and recorded maps
  byte-identical after an update and after a rollback; voice reuse; a locked
  file; a crash after every journal step; trial timeout and attempts; exit 3 not
  counted; the 0.6.0 list.
- **Local fake release.** `build.ps1 -Version 0.7.0-test1` and
  `-Version 0.7.0-test2 -UpdateTestRoot dist\update-test`.
  `tools\fake_release.py` serves that folder on `http://127.0.0.1:8799`, signed
  with a test key. Start test1 with
  `RACE_ENGINEER_UPDATE_URL=http://127.0.0.1:8799/latest.json`. The override
  and the test key are accepted only for loopback addresses. The server can
  drop mid-file, serve a bad hash, be slow or be switched off.
- **Fake game.** `tools\fake_game_map.py` creates the LMU or iRacing shared
  memory name, so the gate closes without a real game.
- **Scenarios:** happy path; voice unchanged (only about 18 MB fetched); voice
  changed; resume after a drop; bad hash; offline; a test build that fails at
  start (`RACE_ENGINEER_TEST_FAIL_START=1`, honoured only in `*-test*` builds);
  a second copy running; fake game during download and at start; a OneDrive
  Desktop folder; Defender on.
- **GitHub dry run:** publish `v0.7.0-rc1` as a prerelease, point the override
  at its latest.json, then publish the real release and run
  `tools\check_release.py`, which fetches the live latest.json and every asset
  and checks them.
- **Clean PC:** 0.6.0 to 0.7.0 by hand, then 0.7.0 to 0.7.1-test by button, on
  a second PC or a tester's PC.

## Work list for 0.7.0, in order

1. build.ps1 writes files.txt and voice\voice-id.txt.
2. build.ps1 makes the app zip and voice zip as well as the full zip, and
   writes SHA256SUMS.txt.
3. build.ps1 writes latest.json from the CHANGELOG driver notes; add
   `-Version` and `-UpdateTestRoot`.
4. Make the signing key; build.ps1 signs latest.json; key backed up.
5. `tools\check_release.py`; update PACKAGING.md (asset list, no
   `--prerelease` for real releases, rc dry run, blocking a release).
6. server.py: exit code 3 for a busy port.
7. run.py: `RACE_ENGINEER_TRIAL` skips the Press Enter pause; `--self-test`.
8. updater.py: version compare, manifest read, RSA verify, URL building and
   redirect allowlist.
9. updater.py: `game_running()`.
10. updater.py: `check()` with state.json, back-off and the 24-hour rule.
11. updater.py: download with resume, throttle, background mode, gate,
    disk/path/writable checks.
12. updater.py: safe unpack, files.txt check, self-test, pending.json.
13. updater.py: apply, journal, recover, rollback, attempts, 0.6.0 list.
14. tests/test_updater.py for 8 to 13.
15. run.py: `--apply-update`, `at_start()` (recover, hand off, clean up),
    started.json after the first loop pass, `--no-update-check`.
16. server.py: Updater thread, `GET`/`POST /api/update` (loopback and
    same-origin for actions), `update` in `/api/health`.
17. index.html: first-run card, grey chip, Updates panel, updated and rollback
    cards, all garage-only. Nothing on pit.html or review.html.
18. launcher.py and run.py console: tell-only line for from-source installs.
19. `tools\fake_release.py`, `tools\fake_game_map.py`; run every scenario.
20. GitHub rc dry run; clean-PC check.
21. Docs: READ ME.txt (Updates, Updating from 0.6.x by hand, Antivirus),
    USER-MANUAL.md, API.md, ARCHITECTURE.md, README, CHANGELOG. Bump
    `__version__`, build, publish, run check_release.py, commit and push.

Later, not 0.7.0: a Tk start window inside the exe; moving data to
%LOCALAPPDATA% if ever needed.

## Open questions for the owner

1. **Prerelease: settled.** Tester builds go out as normal "Latest" releases
   (0.5.0 and 0.6.0 already did); PACKAGING.md says so.
2. **Signing key: decided, yes, in 0.7.0** (16 December 2026). The private key
   is made once, kept on a USB stick plugged in only while a release is built (with a second copy
   somewhere safe), and used for every release; only the public half goes
   in the app. Losing it means a new key and a manual download for everyone
   once, so keep both copies.
3. **0.6.0 is out without the check** (16 December 2026). Its users download
   0.7.0 by hand once; the 0.7.0 release notes and READ ME say how to carry
   settings.json, logs and tracks across.
4. **Offer "Fetch new versions for me" in 0.7.0,** or only "Just tell me" and
   "Never check" until the first real update has worked for testers?
