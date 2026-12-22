# Auto-update plan (for 0.7.0)

This was the plan, written for the project owner and for whoever builds it, and
it is now the design as built for 0.7.0. The owner's decisions of 17 December
2026 are folded in: no signing key, "Fetch new versions for me" on by default,
and no built-in 0.6.0 file list. The updater is `race_engineer/updater.py`
(tests: `tests/test_updater.py`), wired into run.py, server.py, launcher.py,
the Setup page (the main page until 0.7.1) and build.ps1 (tests: `tests/test_update_wiring.py`,
`tests/test_release_tools.py`). See [What was built](#what-was-built) for what
is done and what is not yet tried.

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
- It only installs files this project published on GitHub, fetched over HTTPS
  from addresses built into it, and checked by size and SHA-256.

0.6.0 has no updater, so everyone downloads 0.7.0 by hand once. After that it
updates itself.

## What the driver sees

**The download has no start window.** build.ps1 leaves tkinter out, so
RaceEngineer.exe is the black console plus the web pages. The update screens
for the download live on the Setup page (`/setup`) and in the console. The Tk
start window (launcher.py) is only for people who run from source.

**Since then (after 0.7.4): the download has the start window.** build.ps1
packs tkinter and Tcl/Tk, and RaceEngineer.exe with no options opens the start
window (run.py `run_window()`), after `at_start()` as before; `--server` or any
option is the console race engineer. The start window's Updater fetches and
installs (its process holds the folder's lock while it is open; Install and Go
back stop the race engineer it started first). That race engineer gets
`RACE_ENGINEER_START_WINDOW=1`, so its own Updater (`by_window`) only checks
when asked and has no Download, Install or Go back: two updaters never fetch
into one `update\` folder. The trial start of a new version started from the
window is the start window itself, which writes `started.json` once it is
built. The self-test also makes and closes a Tk window, so a version with no
Tcl/Tk never goes in. The Setup page keeps its Updates panel for the console
race engineer and for a tablet.

**Moved after 0.7.1 (not yet released).** In 0.7.0 and 0.7.1 the cards, the
grey "Update ready" chip and the Updates panel below were on the main page
(`/`). The cards and the panel moved, as they were, to the Setup page
(`/setup`), so the main page keeps its room for the race. The "Update ready"
chip is gone: the Setup page's Updates panel says when a version is ready. The
main page keeps, before a session only, a plain **Setup** link
in its top bar, and shows no version and no update news at all (the owner:
no version on the start-up screen). The
start window got the same buttons as the panel (`launcher.update_view()`), so
a source install can check, skip and open the release page there (its Check
now and Not this one are passed on to a running race engineer, whose own
Updater keeps a source check in memory only); it also knows the packaged buttons, for when the
download gets a start window. The console line now says "press Install and
restart now on the Setup page (/setup)". Where this section says "main page"
below, read "Setup page" from then on.

**First start of 0.7.0.** Updates are on from the start ("Fetch new versions
for me"). A card at the top of the main page says so, once:

> Updates are on: new versions download while the game is closed and go in
> next time you start the race engineer.
> [Keep that] [Just tell me] [Never check]

The choice is saved in settings.json as `"update": {"mode": "auto"}` (or
`"tell"` or `"off"`), with `"card_done": true` once the card is answered. It
can be changed any time in the Updates panel. `--no-update-check` turns
updates off for that run only.

**In the garage** (app running, no game, no live session):

- A grey "Update ready" chip in the main page header (the version is in its
  tooltip, so the header stays on one line). Grey, not orange, so it never
  looks like a warning.
- An Updates panel on the main page, under the Claude link panel. It shows the
  version, a status line ("Up to date", "Downloading 0.7.1: 12 of 18 MB",
  "0.7.1 is ready: used next time you start.", "Could not check (no
  internet?)"), a Release page link while a new version is out, the driver
  notes for every version you skipped, and buttons: Download, Install and
  restart now, Not this one, Check now, Go back to 0.7.0. There is no "Paused"
  line: while a game runs the whole panel is hidden.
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
    journal.bad             a journal that could not be read, put aside
    previous\               the version before, plus a copy of settings.json
    previous.old\           previous\ set aside during a swap: put back if the
                            swap is undone, removed once the new version is in
    started.json            written by the new version once it is up
```

From source nothing is written: the check state is kept in memory, so a source
run checks once each time it starts.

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
2. **Validate.** Check the schema and every field (the version must be
   `X.Y.Z`; the zip names must be exactly `RaceEngineer-X.Y.Z-app.zip` and
   `RaceEngineer-voice-<first 8 of the voice id>.zip`). Offer the version only
   if it is newer, not skipped, not failed here before, and not on the
   manifest's `blocked` list. With `"manual_only": true` the driver is only
   told: the updater never downloads that version, by itself or by button.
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
   ("Download damaged, try again"). A failed fetch waits before it is tried
   again, per version: after a download cut off part way 5 minutes, then 20,
   80 and so on up to a day; after anything else (damaged, a file not found,
   a refused redirect, a file in the way, no room) 1 h, 6 h, then 24 h.
   Download in the panel tries at once. No retry loops.
6. **Unpack** into `update\new.tmp`. Refuse absolute paths, `..`, drive letters
   and oversized totals. Check every file against the new files.txt. Rename to
   `update\new`.
7. **Self-test**, still with no game running, at idle priority:
   `update\new\RaceEngineer.exe --self-test`. It imports every module, reads the
   web pages and runs the voice helper's `--version`. This makes antivirus scan
   the new files now, not at race time. It is the new version's own code
   running, as soon as it is downloaded (see "What is left" below). If it
   fails, or the exe has vanished: "Windows Security blocked the new version.
   You are still on 0.7.0." Nothing switches.
8. **Mark ready.** Write `pending.json` last, with where it came from (GitHub,
   or the loopback override's address). The chip and panel appear in the
   garage. If a game started during the self-test, the console line waits
   for a pass with no game running. If the new exe goes later (antivirus), the
   ready copy is thrown away and fetched again.
9. **Swap at the next start.** At the top of `run_packaged()`:
   - If `journal.json` exists, an earlier swap was cut short: finish it or undo
     it first. With a game running and RaceEngineer.exe there (it moves out
     first and comes in last, so the folder then holds one whole version),
     start as normal and put it right at the next start with no game. A
     journal that cannot be read is put aside as `journal.bad` and the
     current version starts. On the start the apply program makes after it
     could not put it right (`RACE_ENGINEER_UPDATE_HELD`) there is no second
     hand-over. With no copy to put it right from, only a repair that moves
     no program file is done in the running race engineer (its own files are
     in use); otherwise the driver is told what to do.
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
    Add shipped track maps only where no file of that name exists. Go back's
    copy in `previous\` is first set aside as `previous.old\`, and put back if
    the swap is undone. The undo marks each stage done in the journal (the
    new files removed, the old ones moved back), so an undo cut short, or a
    power cut just after a whole undo, is safe to run again.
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
    Whenever the update does not stay in (a busy port, a file in use, no room,
    a file in the way, a damaged `update\new`), the old version is started
    with `RACE_ENGINEER_UPDATE_HELD` set to the reason: that start says why and
    runs as normal, without handing over again, so nothing loops. A damaged
    `update\new` is thrown away (pending.json at once, the folder at the next
    good start) and fetched again. `RACE_ENGINEER_TRIAL` and
    `RACE_ENGINEER_UPDATE_HELD` are for one start each: they are left out of
    every program the updater starts later, and the trial marker is removed
    from the new version's own environment once it has written started.json.
    A race engineer always opens at the end if one can, as the start that
    handed over said: an update finished from an earlier trial's
    started.json (the apply program closed before it was done) starts it as
    normal, and a repair that is stuck starts the version in the folder with
    `RACE_ENGINEER_UPDATE_HELD`. If none can start, the apply program's
    window waits for Enter so its last line can be read.
13. **Clean up** on the next good start with no game running: delete
    `update\new` and `update\download`. Keep `previous\` for Go back.

### The game gate

One function, `updater.game_running()`, true if any of these hold:

- a program in `keys.GAME_PROGRAMS` is running (ctypes process list, which also
  covers menus and loading screens);
- `auto_source.iracing_running()` (its header says the sim is connected);
- `auto_source.lmu_window_alive()`: LMU's shared memory names the game's
  window (`SharedMemoryGeneric.appInfo.mAppWindow`, 72 bytes in,
  `auto_source.LMU_WINDOW_AT`) and that window is open (`user32.IsWindow`).
  LMU's shared memory stays there after the game closes while any program
  keeps it open (a dashboard, or a race engineer that read it), so the map on
  its own would hold updates back for good; the window it names closes with
  the game;
- `auto_source.lmu_running()` (the map is there at all), but only when the
  process list cannot be read;
- the App is connected to a live game (`App.live_game()`: a live session that
  is not the demo race).

The page and `/api/update` also hide everything while any session is live,
the demo race included (`App.update_hidden()`). During the demo race the gate
stays open, so a check or a download may run in the background then; nothing
shows.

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
- **No built-in 0.6.0 file list** (decided 17 December 2026). 0.7.0 goes in
  by hand over 0.6.0, and from then on files.txt is always there. A packaged
  folder with no files.txt is treated like a from-source install: tell only.

## Safety and integrity

There is no signing key (decided 17 December 2026). This is what the updater
relies on instead, and what it does not protect against.

- **HTTPS only**, checked against the Windows certificate store.
- **Fixed addresses.** Every address is built from the fixed repo
  `https://github.com/yiddifliddo/race-pitwall` and a strictly checked version
  (`X.Y.Z`, figures only). Nothing in latest.json is used as an address: not
  the zips, not the notes link.
- **Redirects** are followed only to https `github.com`,
  `objects.githubusercontent.com` or another `*.githubusercontent.com` host,
  and checked again on every hop (at most 5). http, other hosts, other ports
  and user names in the address are refused.
- **Sizes and SHA-256.** latest.json gives the size and SHA-256 of each zip;
  the download must match both or it is deleted. files.txt, inside the zip,
  gives the size and SHA-256 of every file; each unpacked file must match,
  and is checked again just before the swap (shipped track maps that will be
  copied in too).
- **Safe unpacking.** Absolute paths, drive letters, `..`, Windows device
  names (CON, PRN, AUX, NUL, COM0 to COM9 and LPT0 to LPT9 with the
  superscript 1, 2 and 3 forms too, CONIN$, CONOUT$, CLOCK$, also with a space before
  the dot), files not on files.txt and oversized totals are refused. Nothing is
  written outside `update\new.tmp` until everything has passed.
- **Self-test and trial start** catch a version that does not run, and
  **rollback** puts the old one back by itself. Go back is there for later
  problems.
- **The test override** (`RACE_ENGINEER_UPDATE_URL`) is used only when it
  points at this PC: 127.0.0.1, ::1 or localhost. Only then is http allowed,
  and only then are `-testN` and `-rcN` versions accepted. latest.json in
  state.json and pending.json record where they came from, and work staged
  from a local fake release is not used (pending.json is dropped) once the
  override is gone.
- **Antivirus**: unpacked by our own code, so the new exe gets no
  "downloaded from the internet" mark and SmartScreen does not ask. Defender
  may still quarantine it: the self-test catches that before any switch, and
  the trial start catches it after.
- **Locked files**: retries, then a clean undo. A named mutex per folder stops
  a swap while another copy runs.
- **Offline**: one quiet line, back-off, nothing else.
- **Crash or power cut mid-swap**: the journal lets the next start finish or
  undo it, so you always have one whole version. A journal that cannot be
  read is put aside (`journal.bad`) and the race engineer starts as it is.

**What is left.** SHA-256 proves a file is whole, not who made it. Someone who
took over the project's GitHub account could publish a harmful release with a
matching latest.json. Drivers in "Fetch new versions for me" would fetch it at
their next daily check, and its self-test runs its own code straight away,
with no window: so a harmful release would run on their PCs within about a
day, before anyone starts it. To make that unlikely, the owner uses two-factor
sign-in on GitHub. If a bad release ever goes out, it is pulled by marking the
previous release as Latest again and listing the bad version in latest.json
`blocked`. Then:

- nobody who has not yet fetched it is offered it;
- a copy that has it ready but not yet in drops it at its next check, which can
  be up to a day away; the start-up hand-over does not check first, so a start
  before then still puts it in;
- drivers already on it keep it until they press Go back or download a good
  version by hand (and a harmful build could switch its own updater off).

Drivers who want to choose each update themselves can pick "Just tell me":
nothing is downloaded, and so nothing runs, until they press Download.

## From-source installs

Tell only, never install. The Tk start window and the run.py console show
"0.7.1 is out", a What's new button, and "Stop the race engineer, then git
pull, or download the new source zip. Your settings.json and logs stay in this
folder." The same game gate and on/off setting (saved under settings.json
`"update"`, which only changes when the driver picks one). A git
checkout may have local edits, and the live copy must only change by hand, so
the updater writes nothing into a source folder: the check state (last check,
back-off, skipped) is kept in memory, and a source run checks once each time
it starts.

## What each release must publish

Tag `vX.Y.Z`, published as a normal release marked **Latest**.

- `RaceEngineer-X.Y.Z.zip`: the full zip for new testers, as today.
- `RaceEngineer-X.Y.Z-app.zip`: everything except voice\ (about 18 MB).
- `RaceEngineer-voice-<id8>.zip`: the voice\ folder. Uploaded every release so
  each stands alone; fetched only when the id changed.
- `latest.json`: `schema` (1), version, date, driver notes, `blocked`,
  `manual_only`, and name, size and SHA-256 of each zip, plus the voice id.
  The exact format is in `parse_manifest()` in updater.py.
- `SHA256SUMS.txt`: for people who check by hand.

files.txt (in the app zip and next to RaceEngineer.exe) starts with the line
`# Race engineer X.Y.Z program files: SHA-256, size in bytes, path`, then one
line a file: `<sha256> <size> <path>`, the path relative to the app folder and
written with `/`. Shipped track maps are listed as `tracks/<name>.json`;
files.txt itself, settings.json, logs\ and update\ never are. A zip's entries
may all sit under one `RaceEngineer/` folder; the updater takes it off.

**Release practice:** GitHub's "latest" link skips prereleases, so real
releases must not be marked prerelease. 0.5.0 and 0.6.0 already went out as
normal "Latest" releases, and PACKAGING.md now says so. Prerelease is kept for release-candidate dry runs, which testers
are then never offered.

**Driver notes:** each CHANGELOG version starts with 3 to 6 short plain lines
for drivers (no file names). The build copies them into latest.json.

**Pulling a bad release:** mark the previous release as Latest again and upload
a latest.json there listing the bad version in `blocked`. Nobody is offered it
again. A copy that has it ready but not yet in drops it at its next daily check
(a start before then still puts it in). Anyone already on it goes back by
hand (Go back). See "What is left" above.

## Testing without publishing

Never while LMU or iRacing is running on the PC.

- **Unit tests** (`tests/test_updater.py`), fakes only, no network: version
  compare; manifest rejects (bad JSON, missing fields, bad version, wrong hash,
  oversize, blocked, manual_only); redirect allowlist, https to http and other
  hosts; the override only on loopback; resume with 206 and 200; pause when
  the gate closes; zip-slip; files.txt check; settings, logs and recorded maps
  byte-identical after an update and after a rollback; voice reuse; a locked
  file; a crash after every journal step; trial timeout and attempts; exit 3 not
  counted; off, tell and auto; never touching a git checkout. Also: an undo cut
  short at each move back, or straight after a whole undo, run again; no second
  hand-over after a busy port, a file in use, no room, a file in the way or a
  damaged copy; Go back's copy kept; the back-off after a failed fetch; no
  console line when a game starts during the self-test; a repair that waits
  for no game; work staged from a local fake release not used without it; the
  one-start markers never passed on; every Windows device name refused. And
  (the second review): a race engineer opens after a swap finished from an
  earlier trial's started.json, from `--recover` and from the updater's own
  copy, and only once when the trial start is up; no repair inside the
  running race engineer that would remove its own exe; an unreadable journal
  put aside at start and by `--recover`; a stuck repair starts the race
  engineer held, with no second hand-over; the apply window waits when
  nothing can start; the tidy-up waits for no game; a damaged shipped map is
  not copied in; no What's new for a failed version; no "Updates are on" card
  when settings.json says tell or off. And (the third review): the updater's
  own copy started by hand puts nothing right while a game runs and the folder
  holds a whole version (it still does with the program missing); `--recover`
  that finds no journal starts the race engineer as normal, not held.
- **Local fake release.** `build.ps1 -Version 0.7.0-test1` and
  `-Version 0.7.0-test2 -UpdateTestRoot dist\update-test`.
  `tools\fake_release.py` serves that folder on `http://127.0.0.1:8799`. Start
  test1 with `RACE_ENGINEER_UPDATE_URL=http://127.0.0.1:8799/latest.json`. The
  override is accepted only for 127.0.0.1, ::1 or localhost, and the zips are
  then fetched from beside that latest.json. The server can drop mid-file,
  serve a bad hash, be slow or be switched off.
- **Fake game.** `tools\fake_game_map.py` creates the LMU or iRacing shared
  memory name, so the gate closes without a real game.
- **Scenarios:** happy path; voice unchanged (only about 18 MB fetched); voice
  changed; resume after a drop; bad hash; offline; a test build that fails at
  start (`RACE_ENGINEER_TEST_FAIL_START=1`, honoured only in `*-test*` builds);
  a second copy running; fake game during download and at start; a OneDrive
  Desktop folder; Defender on.
- **GitHub dry run:** publish `v0.7.0-rc1` as a prerelease, download its
  latest.json and zips, serve them with `tools\fake_release.py` and point the
  override there (the override never points at GitHub itself), then publish
  the real release and run
  `tools\check_release.py`, which fetches the live latest.json and every asset
  and checks them.
- **Clean PC:** 0.6.0 to 0.7.0 by hand, then 0.7.0 to 0.7.1-test by button, on
  a second PC or a tester's PC.

## Work list for 0.7.0, in order

1. build.ps1 writes files.txt and voice\voice-id.txt. (Done, in
   `packaging\release.py`; not yet run as a real build.)
2. build.ps1 makes the app zip and voice zip as well as the full zip, and
   writes SHA256SUMS.txt. (Done, as 1.)
3. build.ps1 writes latest.json from the CHANGELOG driver notes; add
   `-Version` and `-UpdateTestRoot`. (Done, as 1; also `-Blocked` and
   `-ManualOnly`.)
4. (Dropped 17 December 2026: no signing key.)
5. `tools\check_release.py`; update PACKAGING.md (asset list, no
   `--prerelease` for real releases, rc dry run, blocking a release). (Done;
   not yet run against GitHub.)
6. server.py: exit code 3 for a busy port. (Done.)
7. run.py: `RACE_ENGINEER_TRIAL` skips the Press Enter pause; `--self-test`.
   (Done.)
8. updater.py: version compare, manifest read, URL building and redirect
   allowlist. (Done.)
9. updater.py: `game_running()`. (Done.)
10. updater.py: `check()` with state.json, back-off and the 24-hour rule.
    (Done.)
11. updater.py: download with resume, throttle, background mode, gate,
    disk/path/writable checks. (Done.)
12. updater.py: safe unpack, files.txt check, self-test, pending.json. (Done.)
13. updater.py: apply, journal, recover, rollback, attempts. (Done; no 0.6.0
    list.)
14. tests/test_updater.py for 8 to 13. (Done.)
15. run.py: `--apply-update`, `at_start()` (recover, hand off, clean up),
    started.json after the first loop pass, `--no-update-check`. (Done.)
16. server.py: Updater thread, `GET`/`POST /api/update` (loopback and
    same-origin for actions), `update` in `/api/health`. (Done.)
17. index.html: first-run card, grey chip, Updates panel, updated and rollback
    cards, all garage-only. Nothing on pit.html or review.html. (Done.)
18. launcher.py and run.py console: tell-only line for from-source installs.
    (Done.)
19. `tools\fake_release.py`, `tools\fake_game_map.py`; run every scenario.
    (Done on the build PC on 17 December 2026 with real test builds, loopback
    only: see "The packaged test" below. Not yet: voice changed, OneDrive,
    Defender, a clean PC.)
20. GitHub rc dry run; clean-PC check. (Not yet.)
21. Docs: READ ME.txt (Updates, Updating from 0.6.x by hand, Antivirus),
    USER-MANUAL.md, API.md, ARCHITECTURE.md, README, CHANGELOG. Bump
    `__version__`, build, publish, run check_release.py, commit and push.
    (Docs, CHANGELOG and `__version__` done; build, publish, check, commit and
    push not yet.)

Later, not 0.7.0: a Tk start window inside the exe; moving data to
%LOCALAPPDATA% if ever needed.

## What was built

As of 17 December 2026, for 0.7.0:

- **`race_engineer/updater.py`**: everything under "How it works" and "Safety
  and integrity" above.
- **`run.py`**: `at_start()` at the top of `run_packaged()` (not for
  `--apply-update`, `--self-test` or `--setup-claude`), `--apply-update`
  (`updater.apply_main()`; refused unless run from `update\new` or
  `update\previous`), `--self-test` (`self_test()`: every module in `MODULES`,
  the anthropic package when packaged, the three pages, and the voice program's
  `--version`), `--no-update-check`, no "Press Enter" on a trial start, a
  "-test" build failing at start with `RACE_ENGINEER_TEST_FAIL_START=1`, and an
  `Updater` given to `serve()` with `started=mark_started`. If `at_start()`
  goes wrong, the window says so and waits, then the race engineer starts as
  it is; the apply program waits for Enter when nothing could be started.
- **`server.py`**: exit code 3 on a busy port; `App.updater` set before
  `App.start()` and the updater's thread started after it; `GET`/`POST
  /api/update` (actions from this PC only, JSON only, from the app's own page
  only, refused while a session is live or a game runs); `"update"` in
  `/api/health`; nothing in `/api/state`; `when_ready()` writes started.json
  once the port is bound, `App.start()` has run and the poll loop has been round
  once.
- **`voice_helper.py`**: `--version` loads sherpa-onnx and says its version, no
  voice and nothing said.
- **`auto_source.py`**: `lmu_window_alive()` for the gate.
- **`web/index.html`**: the first-run card, the grey "Update ready" chip (the
  version in its tooltip), the Updates panel under the Claude link panel (with
  a Release page link while a new version is out), the "Updated to X" card and
  the rollback card with [Tell us] (a pre-filled GitHub issue on this
  repository only). All garage-only, text only (no `innerHTML`); nothing on
  pit.html or review.html.
- **`launcher.py`**: an Updates box (tell only: "Just tell me" or "Never
  check"), the line "Race engineer X is out. Stop the race engineer, then git
  pull, or download the new source zip. Your settings.json and logs stay in
  this folder." and a What's new button. The console of a source run says the
  same line.
- **`packaging/build.ps1` and `packaging/release.py`**: files.txt,
  voice\voice-id.txt, the full, app and voice zips, latest.json and
  SHA256SUMS.txt; `-Version`, `-UpdateTestRoot`, `-Blocked`, `-ManualOnly`.
  The program is built from a copy in `build\src` with the version written in.
- **`tools/fake_release.py`, `tools/fake_game_map.py`,
  `tools/check_release.py`**.

Not yet done: the voice-changed, OneDrive and Defender scenarios, the GitHub
rc dry run, a clean-PC check, and the release itself.

## The packaged test (17 December 2026)

Real builds, `0.7.0-test1` and `0.7.0-test2` (`-UpdateTestRoot
dist\update-test`), on the build PC with no game running. test1 was copied to
a temporary folder with a made-up settings.json, a log file, a recorded map and
a shipped map recorded over. `tools\fake_release.py` served test2 on
127.0.0.1:8799, and each start had the override, `--port 8771 --no-lan
--keys off --duck-game off --voice off --no-claude`, and `--source sim` or,
to press the panel's buttons, `--source auto`.

- **Happy path:** checked 20 s after the start, fetched, self-tested,
  pending.json. The next start said "Installing 0.7.0-test2", swapped, tried
  it (started.json) and kept it. The start after cleaned up update\new and
  update\download. The data was byte for byte the same.
- **Voice unchanged:** only latest.json and the 18.6 MB app zip were fetched.
- **Resume:** cut off at 3,000,000 bytes, the panel said "The download stopped
  part way", and 5 minutes later it carried on with `Range: bytes=3000000-`.
- **Bad hash:** refused, the part file deleted, "Download damaged, try
  again.", next try in an hour. Download with a good server went through.
- **Offline:** no console line; the panel said "Could not check (no
  internet?)"; next check in an hour.
- **Failing start:** test2's trial stopped at once; test1 was back in 3 s with
  the data unchanged, the rollback card showed, and test2 was never fetched
  again.
- **Go back:** back on test1 in about 4 s, test2 skipped, data unchanged.
- **A second copy running:** that copy did not hand over; Install now waited
  30 s, then started test1 again with the update still ready. The next start
  on its own put it in.
- **Fake game:** the download stopped while the fake iRacing map was there and
  carried on with a Range request once it went. A start with the fake game
  said "A game is running, so 0.7.0-test2 goes in next time" and ran test1.
- **Just tell me** (from the first-run card): checked, said "is out", fetched
  nothing. **Never check** and `--no-update-check`: no request at all.
- `--self-test` passed on both builds.

It found two faults, both fixed with a test:

- With `RACE_ENGINEER_TEST_FAIL_START=1`, the old "-test" build started again
  after the rollback stopped too, so no race engineer was left running. The
  apply program now leaves the switch out for that start (`held_env()`).
- `tools\fake_game_map.py` left the map saying "game running" when another
  program had opened it (here the start window of the race engineer in use on
  that PC), so the gate stayed shut. It now marks the game closed before it
  lets go, as the games do.

## Open questions for the owner

1. **Prerelease: settled.** Tester builds go out as normal "Latest" releases
   (0.5.0 and 0.6.0 already did); PACKAGING.md says so.
2. **Signing key: decided, no** (17 December 2026; this replaces the 16
   December "yes"). Integrity comes from HTTPS, fixed addresses, the redirect
   allowlist, sizes and SHA-256, the self-test, the trial start and rollback.
   The Safety section says what that leaves open.
3. **0.6.0 is out without the check** (16 December 2026). Its users download
   0.7.0 by hand once; the 0.7.0 release notes and READ ME say how to carry
   settings.json, logs and tracks across.
4. **"Fetch new versions for me" in 0.7.0: decided, yes, and it is the
   default** (17 December 2026). The first-run card says updates are on and
   offers [Keep that] [Just tell me] [Never check].
