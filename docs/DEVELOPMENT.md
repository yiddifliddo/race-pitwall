# Development

How to run the race engineer from source, how the code is laid out, how it is
tested, and how to add another game.

See also [ARCHITECTURE.md](ARCHITECTURE.md) (how the parts fit together),
[API.md](API.md) (the HTTP endpoints and the state JSON),
[LE-MANS-ULTIMATE.md](LE-MANS-ULTIMATE.md) and [IRACING.md](IRACING.md) (the two
game readers in detail).

## Set up from source on Windows

1. Install Python 3.13 from python.org and tick "Add python.exe to PATH". The
   app is developed and tested with 3.13; other versions have not been tried.
2. Get the code into a folder of your own, for example `C:\path\to\race-engineer`.
3. Open PowerShell in that folder and check it works:

   ```powershell
   python --version
   python -m unittest discover tests
   python run.py
   ```

   `python run.py` starts the simulated race at 20x speed. Open
   `http://localhost:8765` in a browser on the same PC.

Nothing needs installing with pip: the app uses the standard library only.

**The Piper voice (optional).** Without it the calls are said in Windows' own
voice. To set it up, once, from the project folder (about 100 MB to download):

```powershell
python tools/setup_voice.py                 # --force starts again from nothing
```

It makes `.venv-voice` (a separate environment with the exact versions
`sherpa-onnx==1.13.8` and, for the conversion only, `onnx==1.23.2` and the
packages it needs), downloads `en_GB-vctk-medium` (`.onnx`, `.onnx.json`,
`MODEL_CARD`) from `huggingface.co/rhasspy/piper-voices` and espeak-ng's data
from the sherpa-onnx releases on GitHub, checks all four against pinned SHA-256
sums (it stops if Hugging Face changes them; `--ignore-checksums` exists, but
then listen to the voice and check its licence again), converts the voice with
`tools/voice_convert.py` into `voices\en_GB-vctk-medium\`, and checks it with
one line in dry-run. Archives are unpacked with `tarfile`'s safe `data` filter
and the download folder is deleted afterwards (`--keep-downloads` keeps it).
`.venv-voice\` and `voices\` are in `.gitignore`. Stay on sherpa-onnx 1.13.8:
2.x dropped the espeak-ng front end Piper voices need.

Why a conversion: sherpa-onnx needs metadata in the model (`model_type` vits,
`comment` piper, the language, `has_espeak`, the speaker count, sample rate and
so on) and a `tokens.txt` from the voice's `phoneme_id_map`, as its own
`scripts/piper` does. This voice is a "Piper 1.5" voice, trained with each
diphthong ("aɪ", "aʊ", "eɪ", "oʊ", "ɔɪ") as one symbol; sherpa-onnx 1.13.8
sends them as two, and its own script drops them. So `voice_convert.py` also
puts a small step in front of the model that joins the two halves back up, as
Piper 1.5 does (tested against Piper's rule in `tests/test_voice.py`).

The app finds the voice by itself (`voice.find_piper()`): `.venv-voice\Scripts\python.exe`
runs `race_engineer\voice_helper.py` as a separate process. The app never
imports `sherpa_onnx` or `onnx`.

**The Claude link is optional and not needed.** Nobody you give the app to needs
a Claude account or API key: all plans, the recommended plan, the countdown and
the pit calls are worked out on the PC without it. The packaged build has it
built in since 0.5.0 (testers add a key with `Set up Claude link.bat`, which
runs `RaceEngineer.exe --setup-claude`). The link only adds a written opinion
choosing between the calculated plans. To try it from source, run
`python tools/setup_claude.py` (or `python run.py --setup-claude`; both use
`race_engineer/claude_setup.py`): it
installs the `anthropic` package with pip if it is missing (or updates it if it
is too old for the app's request), asks for the key
(hidden), checks it with Anthropic and saves it as the Windows user's
`ANTHROPIC_API_KEY`. The Setup page's Claude link panel (`/setup`) can add the
key too, on the PC running the app, and the start window can remove it. Setting `ANTHROPIC_API_KEY` by hand, or `ant auth login`,
also works; see the [README](../README.md#optional-the-claude-link). It has not
yet been run against the real API. Never put a key in the code, a test or a
commit: the tests use obvious fakes such as `sk-ant-test-0000-...`, a fake
registry and a fake `anthropic` module, and never read or write the real
registry. `--no-claude` turns the link off.

### Useful ways to start it

```powershell
python run.py --help                          # every option
python run.py                                 # simulated race, 20x speed, this PC only
python run.py --speed 1 --race-minutes 20     # a short race in real time
python run.py --voice on                      # hear the pit calls in the simulator
python run.py --race-minutes 60 --weather "rain-at:10,dry-at:30"     # rain from minute 10 to 30
python run.py --weather "start-wet:0.5,dry-at:20" --no-follow-calls  # starts wet; your car ignores tyre calls
python run.py --demo-spin 12                  # your car spins on lap 12: tread lost, damage, a longer next stop (and a Claude re-check with the link on)
python run.py --voice on --speed 1 --voice-engine windows --voice-speed 1   # Windows' voice, its own speed
python run.py --lan                           # reachable from a tablet, e.g. http://192.168.1.50:8765
python run.py --source lmu --lan              # the live game
python run.py --source lmu --no-web-api       # live game, shared memory only
python run.py --source iracing                # live iRacing (not yet checked against the real game)
python run.py --source auto                   # whichever game is running (the packaged default)
python run.py --port 8767                     # if 8765 is taken
```

From source, `logs/`, `tracks/` and `settings.json` (the voice chosen in the
start window or on the Setup page) are relative to the folder you start it in, so start it from the
project folder.

**Dry-run: the voice without a sound.** With `RACE_ENGINEER_VOICE_DRYRUN` set to
a folder, nothing is played: every line either voice would say is written there
as a WAV file instead (the Piper helper's as `0001-urgent-7.wav` and so on, with
`lines.txt` listing their words; the Windows voice's as `windows-<id>.wav`).
Use it for anything automated, and whenever you try "Test voice" on a PC where
nobody should hear it:

```powershell
$env:RACE_ENGINEER_VOICE_DRYRUN = "C:\temp\voice-out"; python run.py --voice on --port 8767
```

Only one copy can use a port. A second copy on the same port stops with
"Cannot open port 8765 ... Is the race engineer already running?".

## Project layout

```text
run.py                         entry point: options, packaged-build defaults, picks the source
race_engineer/
  __init__.py                  __version__
  model.py                     Snapshot, CarSnap, SourceNotReady: what every source provides
  lmu_source.py                Le Mans Ultimate reader (shared memory + the game's web API)
  iracing_source.py            iRacing reader (shared memory, its session text, the recorded map)
  auto_source.py               --source auto: whichever of the two games is running
  simulator.py, track.py       simulated race on a made-up circuit
  engineer.py                  turns snapshots into the state the screens show
  fuel.py, tyres.py            per-lap usage, fuel-to-finish sums, tyre wear (per condition) and sets
  hits.py                      your own spin, contact or lump of tread off the tyres, and the damage it did
  weather.py                   the weather reading, rain starting and stopping, the trend, drying
  compounds.py                 every car's kind of tyre (slicks, inters, wets), the car's compounds, the pit menu's tyres
  crossover.py                 the lap-time crossover: when to box for wets, inters or slicks
  lapprofile.py                how lap time is spread round the lap
  racelength.py                how many laps the race will run
  plans.py                     Plan A/B/C arithmetic, following a locked plan, fixed_plan (stops on given laps)
  raceday.py                   the Race Day Brief's plans: Plan A, B and C from the car book and the race rules,
                               each corner's wear and tyres at every stop, the windows, the wet fills, the checker
  tyreleft.py                  tyre figures as the driver reads them: % left, a new tyre 100% (the plans keep % worn
                               inside; every figure shown or said is turned here)
  schedule.py                  the Race Day Brief's race: lmuportal's calendar (fetched on Refresh only, the copy
                               kept in logs\schedule-cache.json), the Race info link, the race rules prefilled
                               with their sources, the offline / private race
  briefwindow.py               the Race Day Brief dialog (tkinter, from the start window): practice data, the race
                               and its rules, Plans A/B/C drawn as strategy lines, change, name and save
  savedplans.py                the Race Day Brief's saved plans (logs\race-plans.json): many named plans, written
                               whole under a lock held across programs, a damaged or newer file never written over
  raceplan.py                  the race plan: the figures and where each came from, the race length, the pit
                               spreads (and respread in the race), the plan kept (logs\race-plan.json)
  datarun.py                   the practice data run: the car book (logs\car-book.json), the fuel ratio and the
                               lap time per litre fits, the run plan and the DataRun the engineer feeds
  pitbook.py                   the stand book: what a stop takes per class, learnt from the game's results files
                               (logs\stand-book.json), and Learn from past races
  rejoin.py                    where the car comes out after a stop: place, class place, neighbours
  undercut.py                  tyre fade, rivals' next stops, the undercut and cover sums
  stopwatch.py                 every car's pit stops: the evidence, what each was for (seen / strong / guess), the stops file
  results_xml.py               Le Mans Ultimate's results file after each race, read only: the folder, the pending
                               list, safe reading, matching the race, every car's stops from it, the check
  team.py                      team races: who is driving, driving time, which stops are driver swaps
  strategist.py                picks a plan: calculated, or Claude if linked
  bernie.py                    Ask Bernie: one plan for boxing next lap (Claude's, else the app's own sums),
                               compared with the race plan by its name when one is followed
  claudecheck.py               Bernie (Claude) checks the race plan: the Race Day Brief's "Ask Bernie to check
                               these plans", and the re-check in the rain (when it turns wet, every 5 laps, on
                               each Ask Bernie press, once dry), taken up only through the plan's own sums
  claude_key.py                the Claude key: kept in the Windows user's environment, checked before saving
  claude_setup.py              the key set-up: tools/setup_claude.py and RaceEngineer.exe --setup-claude
  launcher.py                  the start window (tkinter): settings, Start/Stop/Restart, runs run.py as a process;
                               live voice changes, Test voice, Remove key, the update buttons and the Race
                               Day Brief button (opens briefwindow.py); in the download, RaceEngineer.exe
                               with no options opens it (--server: the console race engineer)
  sectors.py                   the player's best sector times this session, and when one is beaten
  penalties.py                 penalties given to the player: kind, reason, served or cleared, the words
  traffic.py                   faster cars behind (5, 3, 1 s) and blue flags: the calls and the pit screen's line
  radio.py                     over the line, tyres and wear, temperatures, retirements, stint pace; when to talk (straights, packs); overtakes
  pitlog.py                    the pit-stop log: each stop live, and stops read back from a saved session
  pitcalls.py                  next stop, spoken pit calls (and the gap, sector and plans calls), urgent or not
  keys.py                      the keys while driving (the suggested set, Stream Deck Hotkey buttons): watched, never taken
  voice.py                     saying them: British wording, the queue, the Piper and Windows voices, settings.json
  voice_helper.py              the Piper voice helper, run as its own process (the only user of sherpa_onnx)
  ducking.py                   the game quieter while a call is said (its volume in the Windows mixer), put back after
  radiolog.py                  the radio log: each spoken call, what it was made from and when it was said
  debuglog.py                  for finding a fault afterwards: app.log (every printed line), the game data behind an error
  incidents.py                 cars stopped on track
  history.py                   reads lap logs back, matched by conditions
  netinfo.py                   LAN addresses and the start-up message
  server.py                    polling loop and HTTP server (and /api/update; exit code 3 for a busy port)
  streamdeck.py                one Stream Deck key that starts it: the path to run, the icons folder, the steps
  updater.py                   updates (0.7.0): the check, download, unpack, self-test, the swap at the next
                               start, the trial start and the way back; never while a game runs
  web/                         index.html (/), pit.html (/pit), stops.html (/stops), review.html (/review),
                               setup.html (/setup: voice, Claude link, the LMU results folder,
                               the pit times learnt, updates, Stream Deck key),
                               tabs.css and tabs.js (the touch tabs on every page), favicon.ico and
                               favicon.png (the icon, for the pages and the start window)
tests/                         unittest, one file per area (below)
  data/watkins_glen_race.json  a real race, for the replay test
  data/lmu_pit_menu_gt3.json   Le Mans Ultimate's pit menu for a GT3 (cut down), for the fuel ratio and DRIVER item
  data/lmu_tire_management.json  Le Mans Ultimate's tyre management screen (cut down), for the compound list
  fixtures/lmuportal-schedule.json
                               a trimmed copy of lmuportal.com's public schedule as it was on 22 Dec 2026 (each
                               race's first 2 starts and those from 22 Dec on), for test_schedule.py
  fixtures/results_*.xml       MADE-UP Le Mans Ultimate results files (tools/make_results_fixtures.py): a race with
                               every kind of stop, the same race with fuel hidden; results_race_laps.json, the
                               player's lap times for matching
tracks/                        track maps recorded from the live games (iRacing's start "iracing-")
tools/
  setup_voice.py               sets up the Piper voice from source: .venv-voice and voices/
  setup_claude.py              sets up the optional Claude link: the anthropic package and the API key
                               (from source; the work is in race_engineer/claude_setup.py)
  voice_convert.py             converts the Piper voice for sherpa-onnx (run inside .venv-voice)
  radio_log.py                 reads a radio log (-radio.jsonl): one line per call, late calls, a summary, Ask Bernie
  replay_error.py              runs an error-data file (the game data saved beside an error) through a fresh Engineer
  game_volume_check.py         lists every program's sound session and volume, read only (checks the mixer)
  fake_release.py              serves a release made by build.ps1 -UpdateTestRoot on 127.0.0.1:8799, for trying
                               updates (it can cut a download off, change a byte, go slow or answer nothing)
  fake_game_map.py             makes Le Mans Ultimate's or iRacing's shared memory, so the update gate closes
                               with no game (refuses if the game's own is there)
  check_release.py             checks a published release the way the updater sees it: latest.json, every zip,
                               SHA256SUMS.txt and files.txt
  make_app_icon.py             draws the app's icon (headless Edge): packaging/icon/ and the pages' favicon
  make_results_fixtures.py     makes the made-up results files the tests read (tests/fixtures): an invented track,
                               cars, "Driver NN" and "Team NN"; never from a real race
  make_streamdeck_icons.py     draws the Stream Deck key icons, START and BERNIE too (headless Edge; BERNIE copied to race_engineer/web/bernie.png): streamdeck/
packaging/                     build.ps1, pyi_run.py, claude_packages.py (the Claude link's pinned packages),
                               icon/ (the app's icon: app.ico, its SVG sources, app-256.png),
                               release.py (files.txt, the voice id, the zips, latest.json, SHA256SUMS.txt),
                               READ ME.txt for testers, demo .bat, Set up Claude link.bat (the download's),
                               THIRD-PARTY-NOTICES.txt and licences/ (credits and licence texts)
Set up Claude link.bat         double-click set-up of the Claude link from source (runs tools/setup_claude.py)
Demo race (no game needed).bat double-click demo race from source (run.py --source sim --lan), as the download's
Start race engineer.bat        double-click: opens the start window (Race Engineer.pyw, with pythonw)
Race Engineer.pyw              the start window's entry point (race_engineer/launcher.py); a window that cannot
                               open says so in the download's box (run.window_problem)
docs/                          these documents; USER-MANUAL.md is the one for drivers
logs/                          your lap logs (created at the first completed lap, simulator included) and,
                               beside each, its radio log (<stamp>-radio.jsonl, from the first call: a session
                               with no lap done has only that) and in a race its stops file (<stamp>-stops.jsonl:
                               every car's stops by number, class and model, no names) and, once checked against
                               Le Mans Ultimate's results file, <stamp>-results.json; pending-results.json, the
                               races waiting for theirs and those already checked; race-plan.json (the race plan
                               picked), race-plans.json (the Race Day Brief's saved plans, with
                               race-plans.bad.json when a damaged one was put aside on request),
                               schedule-cache.json (the last copy of the race calendar),
                               car-book.json (what practice data runs measured, per car model) and
                               stand-book.json (the pit times learnt), each with a .bad.json beside it when a
                               damaged one was put aside; not in git
.venv-voice/, voices/          the Piper voice's environment and files (made by tools/setup_voice.py; not in git)
settings.json                  the voice chosen in the start window or on /setup, the start window's settings, and the
                               LMU results folder if set by hand (lmu_results_dir) (not in git)
game-volume.json               the game's volume before a call lowered it, there only part way through a call (not in git)
update/                        the updater's working folder next to the packaged app (never from source; not in git)
build/, dist/                  build output (not in git)
```

## Tests

The tests use `unittest` from the standard library. They never touch a running
game, never use port 8765 (servers in tests bind a free port on 127.0.0.1) and
never make a sound: the speaker is left off, or replaced with a quiet stand-in
or a fake player where a test needs it to speak, and the tests that run the real
Piper helper or Windows voice set `RACE_ENGINEER_VOICE_DRYRUN`, so every line
goes to a WAV file. Never add a test that plays sound. Nor one that shows a
window: `test_launcher.py`'s window test builds the start window withdrawn,
before it is first drawn, so it never appears (a window that appears even for a
moment takes the focus from the game; a test run once froze a race this way).
Nor one that writes into the project's own `logs` folder: a test that starts
`run.py` gives it `--logs` with a temporary folder (the radio log starts at the
first call, so even a few seconds of the demo race write one), and
`test_launcher.py` checks the folder gained no file. Nor one that reaches the
internet: update tests use a fake release on 127.0.0.1 (`tools/fake_release.py`)
and temporary folders, and the start window's update check is switched off in
its tests (`RACE_ENGINEER_NO_UPDATE_CHECK=1`). Nor one that changes a
volume on the PC: the game's volume during calls (`ducking.py`) is tested with a
fake mixer only, and with `RACE_ENGINEER_VOICE_DRYRUN` set the app never makes
the real one (`test_ducking.py` fails if the variable is missing, and the test
that starts `run.py` passes `--duck-game off` as well) (`python tools/game_volume_check.py` reads the real sessions, read
only, when the mixer itself needs checking).

**Never run the tests while Le Mans Ultimate or iRacing is running.** A full
run loads the PC for minutes and can take the focus from the game; it has
frozen a live race. Run them with the game closed, and check first in the same
command, so nothing starts if a game is up:

```powershell
if (Get-Process "Le Mans Ultimate", iRacingSim64DX11, iRacingSim64 -ErrorAction SilentlyContinue) { "A game is running: no tests" } else { python -m unittest tests.test_raceplan }
```

From Git Bash the same check is `tasklist | grep -iE "Le Mans Ultimate|iRacingSim"`:
run the tests only when it prints nothing. While working on one part, run that
part's file (or files) and not the whole suite: the whole suite is for the end,
with the game closed.

```powershell
python -m unittest discover tests                                   # all of them (it prints the count; 2792 took about 36 minutes on 21 December 2026)
python -m unittest tests.test_race_replay                           # one file
python -m unittest tests.test_pitcalls.PitCallTests                 # one class
python -m unittest -v tests.test_pitcalls.PitCallTests.test_take_words   # one test, with its name shown
python -m unittest discover tests -k finish                         # every test with "finish" in its name
python tests\test_racelength.py                                     # a file on its own also runs
```

### What each test file covers

| File | Covers |
|---|---|
| `test_engineer.py` | The maths the driver relies on: burn-rate tracking (clean laps, freak laps, pit laps, provisional figure), fuel-to-finish sums, Plan A/B/C and the time stopped, tyre wear and sets, incidents, a whole simulated race, locked plans and their countdown, the representative-lap rule, race length inside the Engineer, the finish freeze, stops for tyres, bad readings, the calculated recommendation, the reserve kept at every stop, a long race still getting plans, an energy rate with no fuel rate, a saving plan still asking for the saving once on target, "BOX NOW" when the car cannot do another lap (locked or not), the headline agreeing with the pit screen, full-course and local yellows, retirements, pit and tyre wording, a missing player car, a lap position that is not a number, a lap count that goes back; every car's stops in `state["stops"]` and the stops file of a simulated race (no names, not read as a lap log, the other cars' pit lane samples tagged AI), and the stops picked up again by a new Engineer after a restart mid-race and after a long pause (not for a race of its own), the pit figures of every class in the state, each car's `age_known` and model. Every sector lit with no full-course yellow from the source is still a race: the stop costs what it did, "Pit now" is not recommended and nothing is said; `extra["full_course_yellow"]` true is what makes the stop cheap. `TyreTracker` counting the tyres fitted one by one (`tyres_fitted`, `tyres_left`, a stop for the fronts half a set). The lap log keeps the tyre temperature used and which it is (`tyre_temps_from`). |
| `test_claude_key.py` | Adding the Claude key, with a fake registry, a fake `anthropic` module in `sys.modules` and obvious fake keys (never the real registry, the network or the real package): the store (the kind of value kept, the settings-change message, removing, not Windows), the key's shape, the free check (accepted, not accepted, unreachable, other errors), where the credentials come from and in what order, the start-up line and the page's words, a key saved and used at once, a late answer for an old key dropped, removing it, the request sent to `claude-opus-5-5` (no thinking, sampling or `tool_choice` settings, effort set, refusal fallback on), a refusal and other failures falling back to the calculated plan, every rule of `POST /api/claude` (other PCs, content type, origin, size, body, key shape) and `GET /api/claude`, on ports 8780-8789 only (or the range in `RACE_ENGINEER_TEST_PORTS`, such as `8770-8779`, when another program has those), the key never in a reply or the console, the `claude` object in the state (waiting too), the Setup page's panel (after the Voice panel; none of it on the main page), and `tools/setup_claude.py` (install, add, refused, unreachable, nothing typed, `--check`, `--remove`). The download (`strategist.FROZEN` patched): the link works with the package built in, "not included" only without it, the start-up hint names the double-click file (from source too: the project folder has it); `RaceEngineer.exe --setup-claude` (`claude_setup.main(frozen=True)`: never pip, `--check`, `--remove`, a build without the package), `run.py` handing over to it without a second pause, and the download's `Set up Claude link.bat`. |
| `test_gaps.py` | Time gaps between cars at each car's own pace, unknown gaps as null, the class cars ahead and behind, the closing rate, where the pit-lane figure comes from. In a race the Gap column runs in the order of the places (`GapOrderTests`, from Barcelona: P6 +42.0 and P7 +40.9 shown as +42.0 both), the gap to the car ahead still that car's own figure, a lapped car in laps, and practice left as it was. |
| `test_lapprofile.py` | Learning the lap shape, the sector and distance fall-backs, laps that must teach it nothing. |
| `test_lmu_source.py` | The Le Mans Ultimate reader against a stand-in for the game's shared memory (a private memory mapping with the same structures) and a fake web API: structure sizes, waiting messages, every Snapshot field, flags, finish, lap limits, grid and rolling start, pit lane, map and sector recording (the map from whole clean laps only: a session out of the garage along a pit exit road that crosses the line, whole laps, and in along a pit entry road over the line leaves no pit road point in the saved map; no clean lap, no map; the in-lap alone not drawn; a lap with a jump or a stop not drawn; the player's points taking the place of other cars'; an unmarked map from 0.7.5 shown, then replaced by a new one marked `outline_v` 2, the pit lane kept in the file), the lap in progress's sectors and the lap-invalid flag (and the lap before's still showing making no false best), session ids, the App following it, the pit menu's fuel ratio read with GET only, web API answers that start with a byte order mark, the weather from the scoring info (and readings out of range), every car's compound from its telemetry slot, the pit menu's tyres and the tyre management screen's compounds; the chequered flag at the player's own finish from `mFinishStatus` (not the leader's, not after the app started past the line), none for a car out of the race (DNF 2, DQ 3: `CarSnap.out`) and none outside a race; every car's pit detail (its fuel share, pit state, who drives it as player, AI or online, penalties, and from its telemetry slot the wear, dents, model and compound; nothing from an empty slot; never a name) and the message lines by slot number (contact with the other car, damage, a penalty; a force that is not a number left out, never an error; unclosed tags read quickly), the standings' field names only. Windows only (skipped elsewhere). Never a full-course yellow: `extra["full_course_yellow"]` is None with one sector lit, with every sector lit and in game phase 6, which is passed on as lit sectors only. The flat flags and tyre pressures (`mFlat`, `mPressure`) are passed on per wheel, a pressure that is not a number as None. The flags for a part off the car (each wheel's `mDetached` and the car's own) are passed on as `wheel_detached` and `part_detached`. The brake temperatures (`mBrakeTemp`, kelvin) are passed on as `brake_temps_c` in C, none while the game leaves them at 0 or one is not a number. |
| `test_iracing_source.py` | The iRacing reader against a stand-in that writes the SDK layout (header, variable list, rotating rows, session text in iRacing's style) into a private memory mapping: the session-text reader and its quirks, layout checks, picking the newest whole row, every Snapshot field, the "none" and "unlimited" values, caution and local yellow, the finish, pace car and spectators left out, replays, session ids, a lap time that arrives late, own sector times (given as each is done, a missed reading over a split point or over the line and a split point together, the lap count going up before the distance wraps), the map from a lap of dead reckoning (and from Lat/Lon) and reloading it, never from a lap begun on a pit exit road or run onto a pit entry road over the line (out of the stall at the start of a session, and a stop in mid-session), an unmarked map from 0.7.5 shown until a clean lap replaces it (marked `outline_v` 2, the pit lane kept in the file), the weather variables (and none at all), every car's compound through the player's tyre list, the raw printout (with the weather). A whole simulated race written as iRacing would present it and read back: the same stops and box calls as the simulator's own stream (the gap calls on the same laps within 0.5 s, the best sectors within 0.05 s). The chequered flag at the player's own crossing, not the leader's; none for a car that never crosses the line (the cool-down calling every car finished: `player_took_flag`), none for a finish before the app started and none outside a race. `--source auto` picking and switching games. Windows only where shared memory is used. |
| `test_ask_bernie.py` | Ask Bernie (bernie.py), with a fake clock, a fake `anthropic` module and a fake key (never the network, the registry or the voice): the "Key loaded" tick (ok, failing, none, off, and "Claude not installed" with the package missing) and when Claude is used (a failed link tried again); the switch saved in `settings.json` (top level and the start window's); the app's own plan for boxing next lap (the box lap, litres, tyres by cost and wear risk, stop time split into lane and stand, rejoin with the cars either side, stops after, the comparison, the words with "Box"), the comparison with a locked plan that is not A, B or C (stand-in sums, and a second Ask Bernie after locking the first in the demo race), damage putting the repair into the stop and the rejoin (with stand-in sums and in the demo race through `Engineer.ask_plan()`), `Engineer.ask_payload()`; "We are checking." first, a press while checking ignored, one plan and the lock prompt said once, the 15 s starting when the voice is done with the line (or at once with the voice off, or after 60 s), a lock by the key and by `POST /api/bernie`, a lapse saying nothing and keeping the plan in force, a press after it asking again, the box words following the lap (said on the lap of the stop, locked on the next lap: "Box this lap"), a box lap gone by while checking worked out again once and then not offered, a lock after the box lap locking nothing (the key, the button, the radio log), in the pit lane, switched off (the key, the buttons, from the start); Claude: a valid answer used (Claude's litres, corners, rejoin and comparison, `take_set`, the request's model, prompt, shape and 20 s timeout, no temperature or thinking), Claude asked on one lap answering on the next (and after the box lap: asked again), invalid JSON and out-of-range answers (for this race too: more fuel than the room in the tank at the stop, a place past the field, a stop shorter than the lane or the lane and the repair, a next stop after the finish), a failed link tried again and Ask Bernie's own timeout not marking it failing, errors and no answer in 20 s each giving the app's own plan after "Claude didn't answer, here's my own sums." (a late answer dropped, never both); the radio log's `bernie` lines and `tools/radio_log.py`; the POST rules (another site's `Origin`, unknown actions, too long); the key never in the state, `/api/health`, `/api/claude` or `/api/bernie` (over HTTP on a test port), `/bernie.png`; the Pit screen's button and the "Key loaded" tick on the Setup page, Ask Bernie found absent from Main (no button, lock, switch, chip or `drawBernie`), and both pages' take showing Claude's corners, repair and stop time on a locked plan; the Pit screen's line for the plan (`head_words()`: the box words first, Claude's headline after it without its own "Box next lap", what the page shows after the line); the kind of tyre on Claude's take (`take_set`, `take_stop()`: kept tyres when the app's plan fits wets, Claude's wets when it fits none, some corners changing no kind, locked in the demo race and said by `take_words()`). The ASK BERNIE button on Pit has no idle line (only Off, checking, saying the plan, press again to lock; an empty line is hidden), and "✓ API" shows beside the button's name, never under it. A change to slicks in Claude's plan is said and shown by the car's own dry compound ("All New Mediums.", the first dry one in its list, never "All New Slicks."), the Pit screen showing `bernie.brief`'s `tyres`. The chip is shown with a real display value (`inline-block`), as the stylesheet hides it. Where the game has no full-course yellow, an answer whose headline names any yellow is refused and the app's own plan said (the headline is read out; it is looked for where `validate()` puts it, `plan["ask"]`). |
| `test_streamdeck.py` | One Stream Deck key that starts the race engineer: the path (`Start race engineer.bat` from source, `RaceEngineer.exe` when frozen, none when the .bat is missing), the steps, opening the icons folder (a stand-in for Explorer), `GET /api/streamdeck` giving the path to loopback clients only (127.0.0.1, ::1, ::ffff:127.0.0.1) and `{"local": false}` to any other (also over HTTP on a test port), the Setup page's panel (hidden until this PC is confirmed, and while a session is live; not on Main or Pit), the README's icon table (every icon in `streamdeck/png`, each with its suggested key; Ask Bernie's backtick on the BERNIE row), and the START and BERNIE icons (the tool's own SVGs, 144 x 144 PNGs). The start window's Stream Deck box is in `test_launcher.py` (a stand-in clipboard and Explorer). The first step tells the driver to use Open where Stream Deck lists both Open and Open Application, from source and in the packaged build. The steps are the same in the packaged build, with the start window's tick last: `RaceEngineer.exe` opens the start window too. |
| `test_launcher.py` | The start window (launcher.py), without a screen except one withdrawn window test. Among the rest: what it does that the main page's set-up panels did. `update_view()` (the line, only the buttons `can` allows in order, none while a game runs, the cards, What's new and a Tell us address only under the project's issues), `update_modes()` (Fetch for me only when packaged), `update_action()` (each action, OK on each card, an error in words, a real source Updater refusing Check now while a game runs and Install because it is not the download), `update_relay()` (Check now and Not this one passed on to a running race engineer); `session_live()` (only `/api/health`'s `"live": true`, never an empty `waiting`, and still live when a round fails mid-session); `api_post()` against a real server on a test port (no `Origin`, a refusal's JSON read, nothing listening, a broken HTTP answer); `live_voice_body()` (only what changed, `auto` resolved); `say_test()` with a fake speaker (waits for Piper, says `voice.TEST_LINE`, closes, no voice, a speaker that cannot be made) and once with the real Windows voice in dry-run (a WAV in its own folder, no sound); `remove_key()` running and stopped (a fake store and fake post, never the registry); the Race plan button gone and the Race Day Brief button beside Start and Restart opening the dialog (a stand-in) with the race engineer stopped and running; and the window: Test voice with the race engineer stopped, a voice change sent live while it runs (no "press Restart"), Remove key, the LMU results folder row's words and check (never the real registry, processes or game folder: `find_results` is replaced), the Updates row following the Updater, its buttons gone while `"live"` is true and kept straight after Start while it is false, Install refused while a game runs with nothing stopped, Install refused by the Updater after the stop starting the race engineer again with the same command, a refused live voice staying in the note, and Test voice coming back when its thread fails. For the download's start window: `command()` runs `RaceEngineer.exe --server` with the options when packaged, `Engine` gives the race engineer `RACE_ENGINEER_START_WINDOW=1` and never the updater's one-run markers (a stand-in `Popen`), `window_words()` and `here_words()` point the updater's lines at the window's own row ("here", and "the next time this window opens" for when an update goes in, on its row, its card and the start-up check's lines; from source no line changes), the start-up check's lines show in the window and `started` is called once it is built (and the window opens if it raises), and the Stream Deck words end with the tick in the download too. |
| `test_netinfo.py` | LAN address choice, the start-up message (with the Setup page's address), `/api/info`, the busy-port message. |
| `test_server_security.py` | Who may reach the app, through a real server on 127.0.0.1 (other names and LAN addresses go only in the `Host` and `Origin` headers; nothing is looked up, the voice is a list): a rebinding name refused on every page (`/stops`, `/tabs.css` and `/tabs.js` included), GET and POST; IP addresses, `localhost`, this PC's names and `--allow-host` let in; another web site's post to select, voice and Ask Bernie refused; a tablet's own page and a tool with no `Origin` taken; an empty, oversize or unreadable body to `/api/select` is 400 and the lock stays; `{"id": null}` still unlocks. |
| `test_app_icon.py` | The app's icon (`tools/make_app_icon.py`), from the files it wrote (nothing is drawn): `app.ico` has 16, 20, 24, 32, 40, 48, 64 and 256 as RGBA PNGs with a proper directory (256 stored as 0), the favicon's sizes and the same pictures, Windows loads both .ico files at 16 and 32 px (`LoadImageW`), writing and reading an .ico back, the SVGs in `packaging/icon` are the tool's own, no text and only the pit screen's colours, the pixel grids square with a dark edge, the boom mic starting inside the left cup and drawn before it (its round cap never chips the chequered flag); `build.ps1` gives `RaceEngineer.exe` the icon, every page (`stops.html` included) links `/favicon.ico`, and the server sends `/favicon.ico` and `/favicon.png` (on a test port) and nothing else from the folder. The start window's icon is in `test_launcher.py` (`IconTests`: set, the PNG without the .ico, a missing folder or broken files never a failure, an .ico with a good header but cut short or garbage after it passed over for the PNG, and the window opening without it; `IcoCheckTests`: `ico_ok()` reads the whole file, every entry inside it and each a whole PNG or a bitmap). |
| `test_packaging.py` | The packaged build packs the Claude link into `RaceEngineer.exe` (all of `anthropic`, without its aiohttp transport, pydantic's mypy plugins or setuptools; every pinned package's metadata; the pins checked before PyInstaller and the packing after, both stopping the build; the pin check catching a missing or different version), credits every pinned package at its version with its own licence text word for word (compared with the installed copy where there is one) and no leftover licence files, and leaves the speech engine out of `RaceEngineer.exe` and the Claude link out of the voice program; it builds the voice program separately (with the voice venv's own sherpa-onnx, checked to be 1.13.8) and checks it in dry-run; the notices credit every part with its version and its copyright lines word for word (cppjieba, not in sherpa-onnx 1.13.8, is gone), ship ONNX Runtime's own ThirdPartyNotices.txt for the 1.28.2 in `onnxruntime.dll`, give directions to the GPL source (the release tag, sherpa-onnx v1.13.8, the espeak-ng commit and the data's SHA-256) with no written offer, and go into every build, with every file in `licences\`; `.gitignore` has the voice folders and `settings.json`; the set-up downloads only from Hugging Face and the sherpa-onnx GitHub, with exact versions and every download hash-checked; no personal paths in shipped files; the tester's READ ME names every class not yet seen and explains the voice. For updates: build.ps1 makes every release file (`-Version`, `-UpdateTestRoot`, `release.py`, the voice id after the voice answers `--version`), the version is the same in `__init__.py`, the CHANGELOG and the READ ME, the driver notes are 3 to 6 plain lines, and the READ ME has UPDATES, UPDATING FROM 0.6.x BY HAND and ANTIVIRUS. The Stream Deck icons (`streamdeck\png`, with `start.png` and `bernie.png`) are copied into the build before `files.txt` is written, are program files the updater may install, and the READ ME says where they are. The start window in the download (`StartWindowPackagingTests`): tkinter is not left out of `RaceEngineer.exe` and every tkinter part `launcher.py` and `run.py` import is a hidden import, it stays out of the voice program, the built `RaceEngineer.exe --self-test` runs after the voice is in and before the release files and stops the build if it fails, Tcl/Tk 8.6.15 is credited with Tk's licence word for word (checked against the build Python's own copy where it is there), the demo `.bat` and `Set up Claude link.bat` still give options (so they start the console), and the READ ME tells the tester about the start window and `--server`. |
| `test_source_parity.py` | What a driver sees from source is what a downloaded driver sees: the project folder has the download's double-click files (`Set up Claude link.bat`, `Demo race (no game needed).bat` with the same options, CRLF, no personal paths), the missing-key and missing-package hints and the start window's "could not open" box say the same in both (only the program named differs), `Race Engineer.pyw` shows that box when the window cannot open and nothing when it closes normally (the launcher and the box are stand-ins: no window), and only the files with a difference on docs/PACKAGING.md's list (claude_setup, launcher, server, strategist, streamdeck, run.py) ask whether they run as `RaceEngineer.exe`. |
| `test_pages.py` | The pages' words for each state are there and tried in the right order ("BOX NOW" locked or not, "Data stopped", the finish), every `player` field the page scripts read is one the Engineer sends (the main page's "Your best sectors" included; the pit page has no sector or gap line), and the layout rules: the pit screen's call box shrinks to fit, every warning is shown, the plan buttons are not rebuilt when only their words change, and the main page's panels never overlap. Every weather field the pages read is sent; the main page's Weather panel and chip; the pit screen has one short weather line. Updates are on the Setup page (`/setup`: the cards, the what's-new box and the panel), and the main page has no version and no update news at all (no `#h-upd`, no `updHint()`, no `/api/update` fetch, no version text; nothing on `/pit` or `/review` either), only a plain **Setup** link that is always there before a session and hides once one is live; the Setup page's updates hidden while a session is live, never put in with `innerHTML`, link only to the project's own GitHub, and ask before Install and Go back. The Setup page: the main page has none of the set-up panels (Voice, Claude link, Updates, Stream Deck) and keeps the race panels, the Setup page has them all with the tabs bar and no tab current, and `PAGES["/setup"]` serves it. Every `$('id')` the main page's and the Setup page's scripts use is an id on that page. Main on one screen (`MainOneScreenTests`): no 1000 px phone layout, everything under the tabs in the scaled wrapper, the pit countdown on every window, the canvas sizes and limits, which window sizes show all three columns, a window at a time or a stack (worked through with the page's own constants: 1920 x 1080, 1360 x 765, 960 x 540, 800 x 450, upright), shrinking at once and growing back only by 5%, the three windows and window 3 only with weather or drivers, the arrows, the keys, nothing holding window 1 (Ask Bernie, which did, is not on Main), the Screen chip and the map's and timing's floors. `ShownWhenMeantTests`: nothing a stylesheet hides is "shown" by clearing the element's own style, on all five pages (Lock this plan had never been on screen). The fit's sums worked through in Python on the case measured in a browser (1.414 times over at 0.75 where 0.62 fits): one step lands at 0.53, the step back up reaches within 2% of 0.62, and the ten-second check keeps a size within 5% either way while it still fits. `MainPracticeSessionTests`: Ask Bernie gone from Main and still on Pit; the Practice Session button (`#ps-go`) first in window 1, 64 real px tall at least and 40 real px in from the left arrow; its dialog (`#ps-dlg`, in the page, outside the scaled canvas) with 60 minutes, 90 minutes and Cancel, or Stop the data run while one is on, closed by Cancel, a tap outside or Escape and never turned under by the arrow keys; the POST to `/api/datarun` carrying `minutes` 60 or 90 (and `{"on": false}` to stop); a refusal shown in the app's own words with the dialog left open; the button's words following the data run. `PitShortScreenTests`: each gauge a size container, its figure sized from the gauge's own height, the row's floor, Ask Bernie and the plan buttons in one row, the plan on offer and Lock this plan in a row of their own above it (so no button moves), that row wrapping on a narrow screen, and no press taken on a button within 0.7 s of its moving. The Race plan page is gone (`RacePlanPageGoneTests`: no `plan.html`, no link to `/plan` on any page), Setup has no Race plan panel, Main's banner has no link in place of Unlock and the pit screen's row none either; Execute Race Plan stands beside Practice Session at the same size, and its dialog counts as Main's second (the arrow keys idle while either is open). `PartSeenStopTests`: Main's "Last stop" line and the review page say a stop with `entry_seen` false was seen only from part-way through, with no planned time beside it, and the pit log sends that mark (true for a stop driven into, never missing). |
| `test_session_start.py` | A session seen from its very start with every car in its garage and nobody with a lap time (the 18 December practice-to-qualifying crash): a new Engineer gives a state on every update, with no rejoin place until there is a lap time; a track never driven before and a race joined in the garage too. The loop's errors are written to `errors.log` in the log folder once each, by file name only, the file stays small, and a missing or unwritable log folder never stops the loop. A driver who never leaves the garage for a whole practice or qualifying, with the others lapping and with nobody lapping. The session's word (`model.session_kind`) for each session number, in the state and the lap log, on the three pages, and for old logs on the Review page. |
| `test_debuglog.py` | What is kept for finding a fault afterwards (debuglog.py). `app.log`: each printed line with the time, still shown in the window; a line printed in pieces; no window at all (pythonw); a window or a folder that has gone never stops the app; no folder, no log; the newer half of a big old file; one run cannot fill the disk; network addresses, the user's own folder and the computer's name left out; only `run.py` asks for it. The data behind an error: nobody named (drivers, a team list, driver keys, car names, a name inside a message or used as a key; "Med" leaves "Medium" alone), what the fault needs kept, read back as Snapshots a real Engineer takes, a field from a later version passed over, the newest five kept, two in one second, odd values. The loop saves it once for each different error and names it in `errors.log`. `tools/replay_error.py`: data that no longer fails, data that fails again (by file name), a file that is not one. |
| `test_voice.py` | The voice. The British wording of every kind of line PitCalls makes (made by the real functions) and the examples; trailing noughts; "car" not said twice. Every pit call marked urgent and the gap and sector calls not, over a whole simulated race too, and the app passing that on. The queue rules (`Announcer`) with a fake player and a fake clock. Falling back to the Windows voice with a fake helper: missing, fails to start, still loading, not ready in 10 s, a crash with an urgent line unsaid, a failed line, a slow or stuck helper, a broken pipe, restarts once a minute. One voice at a time, in order. The options and `settings.json` (a command-line option wins; only what the page picked is saved). `POST /api/voice` (every bad body gets 400). The Setup page's Voice panel (the pickers, the faster-cars tick and Test voice), the main page with no Voice panel, and the pit page unchanged. No module of the app imports anything outside the standard library (besides `anthropic`, and `sherpa_onnx` in the helper), and none imports the helper. With the voice set up (skipped otherwise): the real helper over pipes in dry-run (ready with sherpa-onnx 1.13.8, cut-in, an unknown speaker, a bad request, quit, every call rendered at a sensible speed and not silent), the Speaker with the real helper, and the diphthong step of the conversion against Piper's own rule. On Windows: the Windows voice in dry-run. |
| `test_ducking.py` | The game quieter during calls, with a fake mixer and a fake clock (never the real mixer, never a real volume): down in 150 ms, the 0.6 s hold, up over 0.5 s to exactly the volume before; every game session on every device; small steps; nothing with no game; the sessions looked for again at each call; a line whose end never comes; calls close together never pumping it; a call during the ramp up; voice off; the driver's own change kept (and the next lowering starting from it); the state file (written before, removed after, no folder names), put back at the next start, or part way down the ramp, and not when the game closed, the process is another, the process id differs or the driver changed the volume; a broken file; closing mid-call; an error turning it off once and quietly; a session whose device went; the game's session going while lowered (put back before it is let go; its replacement on the same device at the lowered volume brought back up to the driver's, at the next call or as the call ends; not carried to another device or game, nor over the driver's change; a gone session that cannot be reached); the voice's events never waiting; the real thread with a fake mixer; the program's name from its session identifier when Windows will not open the process, said once; closing the console window putting it back (and the handler registered only with a ducker outside a dry run); the settings (0 to 60, settings.json, the start window, numbers saved as text such as "35.0", run.py's options winning, the packaged app's settings.json); no real mixer in a dry run (failing, not skipping, without RACE_ENGINEER_VOICE_DRYRUN); the app passing the voice's events, voice off and stopping on, and writing the radio log's "duck" lines. |
| `test_pitcalls.py` | `next_stop`, each spoken call once and at the right time, the speaker (with a quiet stand-in), the pit page's server side, an error in the loop (or on the first read) marking the served state, a new session clearing the last call, every stop of a simulated race called before it happens. The tyre warning only when the tyre will pass the wear limit first: not when the stop it reaches first puts a new tyre on that wheel (all four, a change of kind, or a part change with that corner; a part change without it, or a stop that keeps the tyres, still warns), and by the likely race length (`laps_to_finish_likely`), not the count held a lap long. Its words give the tread as % left ("down to 27 percent left, the limit is 25.", below the limit never rounded up to it), never "worn". |
| `test_gap_sector_calls.py` | The gap and fastest sector calls: the words and rounding (1.0 and 1.04 not said, 1.05 said as 1.1; "1 minute", "2 minutes"; only characters the speaker allows), each rule that holds the gap call back (lap 1, pit laps, a stop due, "Box now", a failed tyre, the 12 s window, a gap that flickers), a sector call said at once and once only, held behind a settling pit call and said after it; `SectorBests` (the first time not said, pit and caution and pre-green sectors, Le Mans Ultimate's invalid lap, bad readings, waiting for a late sector 3, a best by under a hundredth kept but not said, a stale sector 1); bests starting again with a new session; `--gap-calls` and `--sector-calls` reaching `PitCalls` (with `App` and `serve` faked, so nothing starts); simulated races where the pit calls are the same with and without the new calls, and a practice session with sector calls and no gap calls. |
| `test_keys.py` | The plan keys (`keys.py`): the key combinations, the suggested keys and the docs that list them, the key watcher (no real keyboard is watched), what each key does in the app (`App.key_action`, `POST /api/key`), and the plans read out when they are ready (`pitcalls.plans_words`; nothing is played). |
| `test_pit_window.py` | The pit window (`plans.pit_window`): from the earliest lap a stop keeps the fewest stops to the latest the car allows, how it is said (`pitcalls.py`) and how it is carried in the state. |
| `test_tyre_change.py` | Worn tyres (`plans.TYRE_CHANGE_PCT`, `radio.change_words`): a stop takes new tyres when, kept, they would go below 45 percent before the next stop or the finish with five laps or more after it, and the radio says so when a tyre goes below 45. |
| `test_radio.py` | The radio (`radio.py`): over the line, tyres, temperatures, retirements, stint pace, quiet while a car is close, "Clear." and the overtake, in both games and through the server. The tyre temperatures as CrewChief judges them: the real Interlagos figures from the game's Tyres screen (84.3, 88.9, 72.7, 75.6) "All in the window." in every class with no warning over 14 laps; the class lines (GT3, GTE, LMP2, Hypercar, GTP: cold under 55, hot from 95, very hot from 140; another class's wets and inters), never the game's optimal; judged on the lap's peak with the figure now said (the lap before's over the first half of a lap, so a report at the line judges a whole lap; never the old tyres' after a stop); the warning from the third lap, once, again only when it changes, never in the pit lane; the out-lap cold call only out of the pit lane (also after a drive back into it), under 55, once a stint. Le Mans Ultimate's temperature: each point's inner layer averaged with the carcass, else its surface (0, NaN and infinite not given), the three averaged, and the whole way from the game's wheel layout to the radio and the screens' state with the Interlagos readings; iRacing's carcass against the same class lines. |
| `test_traffic.py` | Traffic calls (`traffic.py`): a faster class closing from behind and the blue flag, the words, the order with the other calls, the settings, both games and the server. |
| `test_penalties.py` | Penalties (`penalties.py`): read from both games, tracked, logged, said and shown. |
| `test_punctures.py` | Punctures (`punctures.py`), with no game, server or sound. The watch: the flat flag is a puncture at once (numbers too), never in the pit lane nor before the car has left the pits; a slow loss of 0.5 kPa a second is found only once it is 30 kPa more than any other tyre and has held 2 seconds, a one-second blip is not; under 30 kPa is; the normal heat-up, all four cooling on a slow lap and a lock-up heating one tyre give no call, nor do two tyres drifting down together, new cold tyres after a stop, or figures that are no pressure (zeros, psi-sized, all the same, NaN, a bool). Cleared once the tyre is changed (its tread up in the pits, or air back in it), not by the pit lane alone nor out on the track with the tyre still down; a new tyre anywhere clears it. The call: "Puncture, rear left. Box this lap. Fuel, 40 litres. Rear Tyres. Keep Fronts." at once, urgent, once, as the box call; "... Box this lap." with the stop not this lap; nothing in the pit lane; a failed tyre that is the puncture is one call, with no tyre warning beside it; a lap the car stays out on still gets its own box call, and a stop that left the tyre down does not bring the puncture call again. A big lock-up spike on a front (40 kPa) is no loss: it is never the lowest of the four. Through the Engineer (an LMGT3 on Mediums): a flat front left gives the headline "Box this lap: puncture, front left.", the stop this lap with "Front Mediums. Keep Rears", one call with the fill and no second "Box this lap.", no call in the pits, cleared with the new fronts on and gone after the pit exit; a slow loss on the rear right is found by pressure ("Rear Mediums. Keep Fronts"); in the pits with the tyre still down the stop being made (and the stop box) still says "Front Mediums. Keep Rears"; a locked plan's countdown is made the puncture's stop ("BOX THIS LAP", this lap, the axle), on track and in the pits; with no new set left the stop keeps its fill and fits the axle all the same; on lap 1 with no burn figure the stop is the tyres alone ("Rear Mediums. Keep Fronts.", never "No fuel"); normal running gives no call. The tyre state always has `punctured`, `puncture_by` and `pressure_kpa`; Main, the Pit screen and the tabs show it, the Pit screen before a failed tyre and not in the pits, and Main's countdown shows a stop with no fuel figure as the tyres alone. |
| `test_lostparts.py` | A lost wheel or lost bodywork (`lostparts.py`), with no game, server or sound. The watch: a wheel flag and the car's own flag are lost at once (numbers too; nothing given is nothing); never in the pit lane, at the monitor or with the AI driving, and a part still off when the driver is back in the car is found then; cleared by the flag off in the pits, not by the pit lane alone, and on the track only after 10 s off (a flag on again between starts the clock again); each part more lost is a new episode; the words ("You've lost the front left wheel. Box.", "Bodywork off: heavy damage. Box this lap.", both). The damage state: major with no dents at all, at least 4 dent points of repair with nothing from the game (the learnt rate too), more dents counted as ever, the game's figure winning, nothing lost changing nothing, another game the same. The call: at once, urgent, once, as the box call with the fill and "Repair the damage." ("You've lost the front left wheel. Box. Fuel, 40 litres. ..."); the words alone with the stop not this lap; a lap the car stays out on gets its own box call; something more lost is said again; nothing in the pit lane or at the monitor; a puncture at the same moment named in it once; a puncture or failed tyre on the wheel that is off not called; the stop box's `repair`; the gap call quiet. Through the Engineer (an LMGT3 on Mediums): a wheel off gives the headline "Box this lap: front left wheel lost.", the stop this lap with the repair (in the take, the set-up words, the stop box and every plan's first stop), one call and no second "Box this lap.", the stop being made in the pits repairing it and its record marked `lost_part`, cleared by the repair and gone after the pit exit; no repair rate a dent learnt from a stop with a part off, in the session or from the saved logs; the bodywork; nothing at the monitor and found on coming back; a locked plan counting down to the repair stop; with a puncture too one stop and one call; on lap 1 with no burn figure the repair alone; normal running gives nothing. Main (the wheel marked as a hit, the tyre line first), the Pit screen and the tabs show it, the Pit screen before a puncture (one on the wheel that is off not named) and not in the pits. |
| `test_brakes.py` | Brake temperatures (`brakes.py`), with no game, server or sound. The class lines (CrewChief's iron for LMGT3, GT3 and an unknown class: 150 and 1000 C; ceramic for GTE, LMP2 with its ELMS names, LMP3, Hypercar, "Hyper" and GTP: 150 and 1200); four believable figures or none (NaN, too hot, a bool, three); the words ("Front brakes very hot, peak 1050, 1080.", "All four brakes cold, peak 120 to 135.", a side, one brake, three, cooking with cold). Le Mans Ultimate's `mBrakeTemp` read from kelvin, none unless all four are given. A lap judged: cooking needs a second over the line (one reading is not enough, nor half a second, and 1100 is cooking for iron but not ceramic; hot is not cooking); cold only with the peak under 150 all lap and 30 s above 75 mph (a slow lap, a short one, a brake that warmed once: not cold); never the first lap seen, a lap through the pits, at the monitor, or with no figures. The radio: the warning from the third lap, once, again only after all were back in the window or for a new state, the radio log's figures; nothing for a lap through the pits, at the monitor, one the AI drove, after the flag, with no figures or with the tyre calls off; the pit exit drops a waiting warning, and after a stop the same brakes are news again; `state["radio"]["brakes"]` for Main (none without figures), its place in `HELD_ORDER` and `RELEASE_STATE`. Main's line beside the tyre temperatures reads only fields the radio sends; the demo's brakes always in the window. |
| `test_limiter.py` | The pit limiter (`limiter.py`), with no game, server or sound. The watch: "Limiter." at once at the pit entry with it off (not with it on, not for a car standing still at the entry, not on the first look, not when not driven live or with no limiter, not when the driver takes the car inside the pit lane); "Limiter off." 2 s after the pit exit with it still on, once (nothing when switched off in time, back into the pit lane, on iRacing's approach to the pits until past it, or when the driver leaves the car); each at most once per 30 s on its own clock, a held "Limiter off." said once the 30 s pass, a clock gone back as a new session. The state and when Main shows it; PitCalls: urgent, live, ahead of an info call, nothing after the flag, the radio log; the Engineer's `state["limiter"]` (None when the game gives none); the simulated driver always using it (shown, never said); the Le Mans Ultimate and iRacing readers (the limiter bit, the oval rule, `IsOnTrack`, the approach to the pits, a build without `EngineWarnings`); Main's chip and the CrewChief credit. |
| `test_racelength.py` | Race length: the leader decides, the answer is held steady, one lap of doubt not two, clock and lap limit, which of them ends the race. |
| `test_rejoin.py` | Where the car comes out after a stop: a stop worked by hand, later stops counting the earlier ones, a saving plan, class pace for a car with no laps, more than one class, lapped cars, the player leading, a car in the pit lane now (and one that overruns or is parked), every plan and the locked plan carrying it, "Rejoin P14." with "Box this lap." only, the pages, the simulator's `rival_stops` and `exact_pits`, simulated stops where the place predicted is the place the car comes out in (with and without a rival in the pits), the place counted over a spread of stop laps (a bound such as a tank is not one), a car still in its box behind at both ends of the range, the other cars' worn tyres, a Barcelona-shaped race (31 cars, 16 to 19 lap stints, the lane not sent: the place said one lap, half a lap and at the pit entry within one of where the car comes out, the words holding it, the lane from the other cars' stops), the same race as it was run (half a tank, a 30 s repair, in first on lap 15 before anyone has stopped: within one place, "if the cars ahead stay out" on every call and no "after the stops"; a field on 14 to 17 lap stints; a 35 s lane not yet seen), the same race without the game's estimate and no plan locked (the range reaches the place after a full fill), and the time it takes for 60 cars. A pit entry that was not seen (`UnseenEntryTests`): the lane after the box (32 s lane, 21 s to the box, 5 s raced: 16 s; half the lane with no drive measured), the player first seen standing in its box, first seen moving in the lane (no place), another car first seen in its box, and the Engineer counting such a rival from then. How sure the stop's own cost is (`OwnCostTests`): 6 s for an assumed lane, 2 s seen or measured once, 10 s for a guessed stand; a measured lane says the place flat, an assumed one widens the range and leaves the place, and every plan gets the range. The Barcelona stop of 18 December 2026 on made-up figures (`ResumedInTheBoxTests`: started with the car standing in its box, 48 s still to stand, 31 cars within 72 s): P10 with "Out P9 to P20 if the cars ahead stay out." where the old sum gives P26 and the real 58 s gives P9, holding through the stop, nothing learnt from it, and no place for a car first seen moving in the lane. A car watched on the track for one update before it was rolling in the lane is "first seen there" too, and one watched for longer is an ordinary stop (`UnseenEntryTests`). Another car first seen in its box has half the lane left whatever the player's own drive to its box measured. A guessed stand stops widening the range once the car is leaving its box, and the lane's share of the range is left out for a car whose own stop is over before the player comes out. |
| `test_stoptime.py` | The rejoin place and the stop time, from the Barcelona race of 16 December 2026 (its figures copied in, no real log read): the menu's "Repair Body (30s)" and the estimate's parts (the repair never counted twice), 18.2 s refuel + 30 s repair = 48.2 s standing and about 78 s with the measured 30 s lane; 3 dents with the game saying 0 using the learnt repair (32.8 s), else 11 s a dent; the repair rate from a saved log; the pit lane loss from laps 12 to 18 (about 29.7 s), kept in the track file beside the map and the map saved again keeping it, measured by the Engineer in a simulated race; the in-pit sums (the lane split at the box) and a repair chosen in the box changing the in-pit rejoin (and the place) at once; a figure counting down in the box (iRacing's repair still to do, Le Mans Ultimate's energy part with the dents gone mid-stop) not counted twice, and less chosen in the box taken off; a driver swap in the estimate not taken for the repair, a total with no parts not given the repair twice, and a total above its parts with dents and no repair seconds from the game holding that repair (48.2 s stood, not 81.2); an estimate whose damage part is 0 while the menu says "Repair Body (30s)" (the menu's 30 s added, or found already in a 48.2 s total, never twice); the game's 18.2 s estimate holding no repair (the menu set to repair) and the menu's 30 s added to the first stop of every plan, the stop counted down to and the time stood in the box, with the stop record saying the estimate left it out; tyres chosen in the box not learnt as repair; the saved logs read in the background; a messy stop not kept in the pit lane (two that agree, a spin, a yellow, the lap-invalid flag) and two writers of the track file losing nothing; the box call with no place in it and "Rejoin P_" as its own call after it, the one-lap and half-lap calls each with the place of that moment (waiting for the voice, then the place of then; dropped past their point), an early pit entry's own call, nothing said late, "Out P14." from the box against the rejoin heard (a dropped call does not count) and not when the place holds; the gaps key's words (ahead, behind, leading, last, lapped, multiclass), that it says the figures of that update, its level below the pit calls, "No data yet." with old figures and the pit-lane answer; a damaged simulated race where the place predicted half a lap before the pit entry is within one place of where the car comes out, with the stop record's predictions (plan and locked), exit place, radio-log events and the review rows; and with the simulator's own stop times, "Out P_" said when the place moved; the track file's pit lane block keeping every list across the player's own stop (the other cars' tagged samples, a list a later version adds, the last 20 of each) and an old file read as before, one list it cannot read kept as it was with every other class written back, a file that is not JSON never written over. A stop first seen in the box (`FirstSeenInTheBoxTests`) teaches no pit lane and no repair rate. |
| `test_pitlog.py` | The pit-stop log (`pitlog.py`): a stop live (lane, stood still, fuel, energy, tyres, the plan), contact and a repair in the pit lane, a penalty served, slow against the pit menu, leaving the garage not a stop; the reasons, and a repair the game's estimate did not hold: the Barcelona stop of 16 December 2026 (its figures copied in, no real log read: 18.2 s estimated, 30 s repair, 51.0 s stood) worded by the menu's DAMAGE item at the pit entry (set to repair: "the pit menu's estimate (18 s) left out the repair (30 s)"; "Do Not Repair": "repair chosen in the box (30 s)"; not read: "held no repair") and weighed against the estimate with the repair, live (with `menu_repair_set` recorded) and read back, while the record as that race's log has it still reads "stood 33 s longer than the pit menu's estimate"; stops read back from old logs (inferred, a drive-through), recorded stops, and the demo race's stop saved and read back. A stop first seen standing in the box is kept and marked `entry_seen` false (driven in at 4 mph: seen; under 3 mph: standing there already), and so is one whose car was watched on the track for under 2 s before it was rolling in the lane; the mark is carried to a saved session's stops. A bump of any size in the pit lane is contact, as the hit tracker has it. |
| `test_undercut.py` | Tyre fade (fuel taken out, one slow lap, 5 laps to show it and 8 to offer, the uncertainty, the fuel effect measured only when it can be), the cold out-lap, the rival-stop model (its stints, the class once as many have stopped as are still out, earlier races, not known and never the player's plan, an early single stint, a stint the whole class ran (Barcelona's 16 to 19 laps on a 32-lap tank) as the car's guide, the latest a tank goes, an early stop in the class, overdue, drive-throughs and stops that kept the tyres as their final verdict says, the tyre age put right when the verdict changes or not known, the stand), `history.class_stops`, the gain, its uncertainty, the t-values and the range words worked by hand, the place after the stops worked by hand and said, "ahead of #n" only when that car ends up behind (worked by hand), the offer and its words in simulated races with the class's stops from an earlier run (no box lap past the pit entry, the very plan locked, never recommended, locked it passes the car), no offer without an earlier race, under a full-course yellow or with the pits closed, the usual tyre wear, a locked undercut called off when its car boxes first (said once, with the plan to lock instead), the cover (risk, the cover keeping the place, "#n has boxed. Cover: box next lap." said once), Claude's summary, the outcome tests (26 close cars, mixed plans, no exact pits and no pit lane given; the undercut with the earlier race as this one and three laps early, the undercut covered by its car, the cover with and without an earlier race: the place out the place said within one in every lock but the one race nothing could foresee (said "if the cars ahead stay out"), and the place after the stops against its range, "ahead of #n" never false, no call-off that would have held, wrong figures failing), the range and "if the cars ahead stay out" words, earlier races of another length or tank left out, an only stint short against the tank, stint lengths between stops only, the cover call once a lap and taken back only once said, no cover on a car stopping for fuel only (44 to 46 s, a full fill: the old 90% rule covered it), the pages' fields, `/api/select` answering 409 (not on offer, or moved on to another car or lap), "locked already" meaning the same car and lap, and the simulator's options. A car standing in its box when first seen in the pit lane: the stint ends, the visit is marked `unseen` and partial, no stand, tyres not known, never a drive-through, left out of the class's stint lengths, and the stint after it an ordinary one; a car driving in, or with no clock, timed as before. Seen standing for one update only (iRacing's car that drops out for a moment) it is not a stop at all: the stint, the tyre age and the pace laps go on. First seen rolling down the lane after under 2 s on the track, it is `unseen` as well. Yellows in every sector with no full-course yellow leave the undercut on. |
| `test_stopwatch.py` | Every car's pit stops (`stopwatch.py`), made-up data only: the verdict worked by hand: a 51 s stop for fuel and a repair after contact (3 dents) never read as new tyres (not known with the wear hidden, kept when the wear is seen not rising, "TYRES?" with a damage line and no dents seen); contact alone no repair; a splash with four tyres; a full fill with none and two tyres over it (a guess); a swap under the fuel or on top; a drive-through, a garage visit, an untimed or partial visit; no pit figures no guess; the fuel hidden (estimated from the laps, strong only when even a full tank or no fuel at all decides it); a stop-go that is not service; iRacing guesses only, a long fill hiding the tyres; the wear rise (0.97 to 0.995 counts, 0.003 does not), a new compound, two tyres by side. Through `Stints` and `FieldStops` as the Engineer drives them: the stop record with its evidence, the provisional verdict at the exit and the final one 3 s later setting the tyre age, a drive-through, a garage visit (tyre age not known), a full-course yellow stop, the fuel hidden on a server, a driver change and a penalty served, message lines deduped, the cover rule (a fuel-only stand never boxed for tyres; a dent repair, a swap and a damage line in the box; out again the final verdict decides, the in-box answer until then; iRacing's own rule), damage kept past a drive-through for the repair stop, one drive-through rule with Stints, a garage visit first seen half-way not a stop, a slot handed to another car, four tyres only a guess with dents not shown and contact, no names in the state (number, class and model only); the stops file (its header, one line a stop, no name and no driver key), resumed after a restart (its stints and stop numbers back), after a long pause with a field that fits, a half-written line closed off, and not resumed for another session, an old file or a later stop. A car first seen standing in its box is not a timed stop (not in `stops`, not written to the file, the last visit "partial" with no lane), and the stop after it is an ordinary one. |
| `test_results_xml.py` | Le Mans Ultimate's results file (`results_xml.py`), made-up fixtures only (`tests/fixtures`, from `tools/make_results_fixtures.py`) and made-up strings; never the game's folder, the registry or the repo's logs. Reading: rFactor's own DTD line allowed and names, team names and chat dropped; an outside entity, an extra entity beside rFactor's, a DTD later in the file and a DTD past the byte check (the parser's own handlers) refused; a file cut short or malformed not ready; junk after the last tag cut off; too big refused; still being written not ready; a practice file not a race. Matching: the player's laps pick the file and the car; an old log with no session start; another race's laps (0.37 s off), another track and too few laps (under 5) never matched; a 180-lap race of 20 cars all within one second matched by lap number (the next car at most 0.1), with the log's lap numbers one off, never two off; a lap time worked out from the next lap's start never matched. The stops: box before and after the line (the loss either way), two front tyres, a driver swap, a stop-go served, a change of compound after contact, the field-slow yellow found and its stops kept out of the samples, fuel hidden leaving compounds only, a 0.97 to 0.995 rise, a pit-lane start not a stop, a lap-1 drive-through a stop, a lap with no time written (`--.----`) taking it from the next lap (in-lap and out-lap), wear all at 0.000 not known (kept and changed alike), online every car saying player and none taken as ours, the samples per class (with contacts), a slow stop after contact in repair only. The check: agreed and differed and how, partial tyres, swap, penalty and compound, a stop not in the file and file stops not seen live, the pit lane sample (the loss less the live stand, none with a penalty), a penalty with no kind live agreeing with the file's (and two known kinds differing), the summary (guesses right and wrong), fuel hidden. The folder: the setting, the game's path, the Steam library with race files, none; the setting kept with the rest and never in the status. The pending list: kept over a restart, expired after 7 days ("Results file not found"), nothing read while a game runs or a session is live, found, checked, written (no names, no paths) with the stops file's check line and the summary, a wrong race's file not matched and not read again, a file cut short read once it changes, a file from before the race not looked at, a file written long after the race not looked at (unless the race was that long), an offline race paused overnight finding its file through the entry's latest update (kept over a restart; never more than 6 hours after it), a race left on the results screen for 8 hours finding its file through the game going with the same laps (`touch`), a new stops file or race length for the same laps updating the entry, a race checked or given up on never added back (results written once, one check line, after a restart too), one bad file never stopping the pass (and a slot id "²"), a damaged pending list never stopping the app, the resumed stops file the one checked, online the matched car marked the player's, no logs no list. `POST /api/results-folder`: set and cleared from this PC (never the path back); another PC, another type, another site, a bad body and a folder not there refused; the App building the entry only when the race has new laps, and once more when the player leaves the race (the game gone, a new session) with the same laps, passing `touch` to the Watcher. `Engineer.results_entry()`: LMU races with laps only, with the race's length and the stops file's own name (a resumed one). |
| `test_team.py` | Driver swaps in team races: choosing the swaps (hidden, at a full fill, never over the maximum stint, the minimum before the share, the shown swap held, a 24-hour race fast enough), the plans (solo unchanged, a 6-hour race with three drivers and a 2-hour maximum, the maximum bringing a stop forward, a swap not hidden adding to the stop, the minimum note, `--share`), who is driving, a simulated 6-hour team race end to end (stints, minimums, swaps hidden under fuel stops, "Driver change." said, the driver table), solo races unchanged end to end, the simulator's `team` option, the game's swap time, the Le Mans Ultimate DRIVER item and swap time (one GET a path a round), the pages, the options. |
| `test_fuel_ratio.py` | The fuel ratio for Le Mans Ultimate cars whose pit menu has no fuel item: reading the pit menu, the ratio a stint needs, plans (and a menu whose top ratio is too low getting more energy instead), the Engineer through simulated races and a stop, the voice, the pages. |
| `test_fixed_plan.py` | `plans.fixed_plan`, a plan with its stops on given laps: each fill sized for the stint to the next planned stop (the last for the finish), with the same reserves, fuel ratio and time stood still as `build_plans`; litres cars, fuel ratio cars and cars with a fuel item; the owner's 94-lap example (stops at 30, 60 and 90; 4, 34 and 64; 24, 47 and 71); None for a stop the car cannot reach, a stint longer than a load or laps that do not reach the finish; `build_plans` and `follow_plan` unchanged. A stop for some corners (a tuple or list of corners): its `corners` given, four tyres to a set (`tyre_sets_used` rounded up, a new set refused after part stops use the last one), all four or none written as corners, a diagonal left to the tyre rules, each wheel followed through the stop when its tread and rate are given, and a change of kind and every stop after it all four. |
| `test_raceplan.py` | `raceplan.py`: the figures layered best first (typed, measured, game, history, assumed) and a value out of range passed over; the race length (laps, minutes as `floor(time / lap) + 1`); the spreads (the 94-lap example three ways, every spread finishing with the reserves, the stops `fixed_plan`'s own, quickest first and how far off, the slack inside every load, every spread (laps or minutes) fitting the race up to `EXTRA_LAPS` (2) laps longer with the room in the last stint only, the tyre choice inside the sets and above the wear limit, the start load in the game's order with the owner's GT3: 88% (29.7 laps), 0.84, 73.9 L); `respread` in a race under way (the driver's tyres kept, never more stops than the plan had, a splash added late); no yellow or safety car words; the saved plan clean, atomic, a newer file left alone. Nothing written outside a temporary folder. |
| `test_baseline.py` | The race plan the engineer follows (`Engineer.set_baseline`, `state["baseline"]`), driven through the real update with the simulator: every stop called and made as planned, fills worked out live, the start call once; drift spread again with one "Plan changed"; a race where nothing happens following the plan as given, seed after seed (no change, no false box call, no wrong fill); rain ("Box for wets" through, then one "Plan changed"); a missed stop; letting go; a lock suspending and unlocking resuming; a ratio car; the data run's plan; the words of the plans read-out and the Strategy note. `ExtraLapsTests`: a race 1 or 2 laps longer than planned (or as planned) followed as given in each kind of car, and the plan made for 34 laps that ran 36. `ClockReadsLongTests`: the stops still to come counted in laps (`_stops_laps`), a race that reads long by its stops not spread again on lap 3, and a fill before the last keeping its margin. Bounded, but slow: about five minutes on its own (99 tests, 21 December 2026). |
| `test_raceday.py` | `raceday.py`, the Race Day Brief's plan engine, with no server and no game: the race rules and their defaults; the tyre names (a GT3 only ever Medium and Wet, a typed tyre the car lacks refused with a note, another class's own list); the fixed tyre wording for every change; no practice session done is Practice Track Data Required; Plans A, B and C (each its own kind, the recommended the quickest that passes, Plan A the fewest stops inside the wear limit with more stops than the fuel needs when the tyres need them and C one more, Plan A only with no stop, "No different strategy" for a copy); every stint with room and each tyre stop placed for the tyres (the Spa demo's Plan A on lap 13, not lap 24, "Lap 13: both front sets do 13 to 14 laps", window lap 4 to 13, the flag "Flag: new fronts FL 64% FR 58% · rears RL 61% RR 55%"; lap 24 refused, "Front right 19% left at box lap 24 if you box 2 laps late: limit 25% left.", lap 22 passing; no ok plan with a corner past the limit less the room at a stop; a later lap only on the measured fade and 5 s quicker ("Lap 18: 4 s quicker than lap 13, counting the tyre fade" with the gain asked lower), never on the assumed fade; nothing said for a stop the fuel leaves one lap or a plan the checker works; B's short first stop and C's even stints kept; the placed words, each group said where the sets changed have different laps behind them ("Lap 42: front sets do 21 laps, rear sets do 42 to 43 laps"); every corner, new or kept and in the first stint too, with the room in the tyre choice; a lap looked at strictly failing as the full check does; a 12-hour race at Spa with the 13 stops its tyres need (the fuel's 10 and 2 more not enough), passing and taking 2 more; the flag line for fronts, rears, one tyre, all four, none, the worst tyre only and no figure); each stop in the game's order then the wear then the tyres; the fills `fixed_plan`'s own and the same as `raceplan.spreads` gives and as the checker gives again; each corner's wear from the formation laps and the wear multiplier; the fuel multiplier; the windows (both ends work, one lap past does not); fronts only, one tyre, the worst tyre only for an old entry; the fewest tyres at each stop (the Spa demo's Plan C second stop "Front Mediums. Keep Rears." with "Rears 70% left: kept, 55% left at the flag", its first "All four kept, front right 43% left at lap 18": every tyre figure % left, the reasons "Front right 7% left at the flag: limit 25% left."; a race on 3 sets fitting by part changes and failing with all four or none; a learnt two-tyre time 9 s quicker per part stop, said in the notes and kept in the figures, `two_tyre_s` against a learnt four; a measured fade fitting all four "new as well, 7 s quicker", or with a quick two-tyre stop keeping the rears saying "new 7 s quicker", never on the assumed or a small fade; every corner with 2 laps of room past every stop, none in the race; of two choices as good the fewer tyres first (195 minutes, Plan C the fronts then all four, never "new as well"); each why phrase); 40 random cars keeping every rule (never three tyres or a diagonal, never a compound the car lacks, no stop before lap 3 or on the last lap, the tyres inside the sets, every corner inside the limit, and at every stop with 2 laps of room); a litres car's start and stops in litres and laps; the checker's one-line reasons (a stop too far on the start energy or a full load with the latest lap, a corner past the limit and at 2 laps longer, never said as the limit itself, tyre picks refused and never swapped, laps out of order, too few or too many stops, too few tyres; a race with no stop passing with its own start load held and failing a percent, or a lap's litres, less); the wet fills (estimate without wet figures, none with them or for a plan made from wet practice, fewer laps in a timed race, on the same figures and laps the stop's own fill at every stop (the last too, energy and litres cars), none without wets, and their one line "If wet: ... (estimate)"); the card lines ("Tyres left: FL 59%  FR 57%  RL 70%  RR 69%"); pure sums, no yellow or safety car words. The corners of a plan re-worked in the race (`race_corners`): the plan's kept while they hold, worked again from the wear now when they do not (never more new tyres than are left), more stops than the brief plans with pairs all four or none, nothing on bad input. |
| `test_tyre_left.py` | Tyres as % left (`tyreleft.py`), with no server, window or game: % left is 100 less the wear, whole percent with past the limit never read as the limit (75.4% worn is "24%"), a plan's wear as left, Claude's "% worn" said as left; and a test that fails if any driver-facing tyre text gives a percentage as worn: every string of the Race Day Brief's plans (corners, worst tyre only, litres, a long race, a measured fade), each stop's and the flag's `left`, the card words labelled "Tyres left", the "why" lines and the tyre reasons ("Front right 7% left at the flag: limit 25% left."), new fronts four laps from the flag reading "FL 92%  FR 91%" on the strategy lines and "Flag: new fronts FL 92% FR 91% · rears RL 61% RR 55%" (that plan, the front right at the limit on lap 24, refused for the room), the saved plan's brief and Bernie's spoken brief, the tyre warning, the radio's last-stint tyre ("at about 35 percent left"), what Claude reads (`tyres_left_pct`, never `wear`) and Claude's words shown (the plan check, the rain check, the in-race pick and Ask Bernie's headline through a fake `anthropic`), and every web page (Main's tyre panel, incident line and RACE BRIEF card, the Pit page's gauge, the Review page's tread columns labelled left and the wear beside them "wear / lap"). |
| `test_schedule.py` | `schedule.py`, the Race Day Brief's race, on a saved copy of lmuportal's calendar (`tests/fixtures/lmuportal-schedule.json`) and a fake opener: never the internet (`make_opener` is replaced for every test). The calendar read (weeks, races, the change-over time, starts from `events[]`, a week to come's daily times, dates × times without events, accents kept, "?" no class, every odd field checked, not a calendar); the game's track names against the calendar's (Spa, Portimão as Portimao, Le Mans, Sebring; never another track); the classes ("LMP2 (ELMS)" and "LMP2_ELMS" are LMP2); the races for a track and class (the next start after now, "expected" weeks from the change-over and after the last start out, classes not listed kept and marked, other classes left out, no start left this week, a week over left out, a weekly race with no times); local times and the words (+N more today, every hour, every 2 hours); the Race info pages for each type and level, nothing else opened; the race rules with their sources (calendar, setting, practice, default; a GT3 is Medium; a driver-swap race); the offline / private race (each wrong box's one line, Practice Track Data Required, a car's own tyres, no wets on a car without, a decimal comma, a local start time to UTC); the fetch (the request's headers and nothing private, gzip (and gzip cut off part way), other encodings, not JSON, too big as sent or unpacked, another site, 304, HTTP errors and no answer, the allowed addresses, a redirect elsewhere stopped, an opener with no http, file, ftp or data); Refresh (never while a game runs or when that cannot be told, the copy kept with no temporary file, its age, not changed since, a failure keeping and showing the copy, a bad answer keeping nothing, a damaged copy no copy). |
| `test_briefwindow.py` | `briefwindow.py`, the Race Day Brief dialog, in temporary folders: step 1's rows from the car book, read only (60 and 90 done or not, the sessions done in a big green label and only what is still to do in the status, Practice Track Data Required, worst tyre only, no book or a damaged one), the wet entry with its dry row; step 2's calendar list from the saved lmuportal copy (that track and class, the fetched age; no copy; iRacing not on it), a GT3 only offered Medium, the rules boxes read back keeping their sources until changed (an offline race prefilled the same way, a box changed saying "you" at once) (a decimal comma, blank tyre sets for no limit, laps for minutes) and each wrong box's one line, the offline race's row; step 4's `Draft` (a picked plan can be saved, a stop moved too far red with one line and Save refused, the start energy typed held and checked, the tyres picked never swapped with the exact wording, stops added up to the most and taken away to the fewest, a litres car), saved then opened again the same (Save keeps the id, Save as new does not) and one with no practice data here refused; the car book's wet figures saved with the plan, the multipliers in, so its brief's wet fills are the dialog's and not estimates; a stand book's learnt two-tyre time for the class read only into the practice row, the plans' notes and pit time, step 4's figures and the saved plan, its brief saying the same why; a no-stop plan (30 and 45 minutes at Spa, energy and litres, 0, 1 and 3 formation laps) re-checked with its own start held, taken down a percent (or a lap's litres) and back, and saved and opened again, green each time; step 3's layout (one row a plan in order, stops left to right inside the line, below each stop the energy, ratio and litres, then the tread left ("Tyres left" over "FL 59%  FR 57%"; the flag's on the right, the flag line saying which tyres are new since the last stop on two lines ("Flag: new fronts FL 92% FR 91%" over "rears RL 61% RR 55%"; "Flag: all four new" over the four); a corner past the limit red), then the tyres, then why those tyres in grey, then Plan A's placed line ("Lap 15: ...") in grey, then the "if wet" fill in its own teal, marked "(estimate)" unless on wet figures and gone with no wets (the start's load before its tyres too), no texts running into each other even with many stops, a red plan's reason and a corner past the limit in red, the car's white new tyres); tkinter only imported in functions; and the window withdrawn: the four steps with an offline race, the tick needed, each stop's teal "if wet" fill on the strategy lines and in step 4's rows, Use Plan A, a change that does not work greying Save, saving into the temporary folder, delete asking first, a saved plan opening at step 4, closing stopping its timer. |
| `test_session_rules.py` | Race rules from the game: `lmu_source.parse_session_rules` on canned `/rest/sessions` answers (tyre wear at 1x, 2x and 3x, the fuel multiplier, "x1.5"; "Normal", a bare "2", "0x", "11x" and "Off" never guessed, the words kept; the formation laps, the length to laps or to time ("1h 30m"; "Laps & Time" none), the tyre rules; the keys in either case; no settings None); through a stand-in game (Windows) the reader asking once a session, again after a new one, GET only, and `live_session_rules` with the track and class, nothing asked with no game, None for a broken answer; the car book keeping a 2x fuel and 3x wear run at 1x with `"x"` (the ratio, lap and tank not scaled), `at_rules` back at 2x, 1x or 3x and as driven when the session's are not known, a run with none read and an entry from before taken as 1x, the same run written again never divided twice; the data run keeping the session's multipliers; the Engineer's book burn and wear at the session's multipliers (as driven with none); `schedule.race_rules` with no game as before, the practice's multipliers, the game's at 1x, 2x and 3x wear (formation laps, an offline race's length, limited tyres off: no limit) with their notes and the plans on them, a calendar race keeping its own length against a game session of another (minutes or laps) with the note, a game value that does not read left to the driver and named; `briefwindow.game_rules` only for that track, class and game; the notes for an entry that does not say its multiplier; a practice data run through the real Engineer and simulator at a 2x session (its load planned on the book's 1x burn at 2x, its writes as it goes and its last one at close with the multipliers, the burn kept at 1x with `"x": 2`); `/api/plan/figures` for the live car at the session's multipliers and another track's as driven; and the dialog withdrawn, its boxes filled from a stand-in game, changed by the driver, a late answer never changing the offline race's name or rules typed, ticked or taken on with Next, and as before with none. |
| `test_savedplans.py` | `savedplans.py`, the Race Day Brief's saved plans, in temporary folders: a plan as kept (each field checked, three tyres or a diagonal refused, the wet figures kept as numbers or none, whether the fade was measured and the two-tyre time kept only when sound), the default name and the one-line summary, a plan made from `raceday.plan_race` for a calendar race and for an offline race (its race, rules and sources kept, worked out again by `raceday.check` to the same fills, with its start held too, a plan with no stop included); many named plans (newest first, no temporary file or lock left), saving again by id and under a new name, a name taken (refused, or replaced when asked), delete, the most plans; a damaged, newer or too big file never written over (nor a save that would make it too big), a damaged one put aside when asked and never over an earlier one, a newer one never put aside, a plan this version cannot read kept as it is (its name stays taken, even when asked to save over it); the lock across programs (another program's lock waited on then busy, a stopped program's lock taken, reading with no lock), and two other programs and this one saving 12 plans each at once, all 36 kept; the plans for a game, track and class. |
| `test_datarun.py` | `datarun.py` and the data run inside the engineer: the car book (one entry per game, track, car and kind of tyre, merging, a damaged file or one from another version put aside, no names; each corner's wear kept all four or none beside the worst tyre's, the tyre names, an older book still loading with the worst tyre only, `read_book` never writing or putting a file aside), the fuel ratio from clean laps, the lap time per litre fit (within 20% of the simulator's own figure, refused when the loads are too close), the stand checked against the game's estimate, the run plan (the session length chosen on Main, 60 or 90 minutes, as the run's length with no game clock, a shorter clock winning, the length counted from when the run began, only 60 or 90 taken, and none planned on the clock as before; the Engineer handing the minutes to the run); a whole simulated practice through the real Engineer, PitCalls and Simulator (each corner's wear and the tyre names in the car book, the phases in order, each line said once, the stop called with four new tyres, the garage return, a litres-only car, switched off early, refused in a race, a fault), the lap log header (`car`, `capacity_l`, `fuel_ratio_max`); the run written to the car book as it goes (once a lap and at the stop, one run however often it is written, never marking a session done early), ended and written when the game goes away, on a new session or a console close, kept on through a short wait (a replay, a stall); the ratio line (what the car needs against what it is on, with the tyres; "The car reads 0.85, not the 0.60 in the pit menu" when the car's figure is not the one set) and the repeat key saying it; the load read from the car out of the pits (`RealLoadTests`: a start call with nothing known never saying the menu's ratio or litres, the out-lap check said once, the lap to box on said once the stop is first planned when nothing was known as the car left, a full start planned in the garage on the menu's ratio planned again on the load the car really left with (0.60 menu and 85 L, 0.85 menu and 60 L), the tank read once moving and again when the fuel rises, a 60 started full on Bernie's call with a 0.60 load planned from the fuel and an 85 L load followed as the car reads it, both counting as the 60 with each stint's own ratio kept, a full start the driver chose against her light call not counting, the car book's `starts`, and Main's done and still-to-do lines). Files in temporary folders only. |
| `test_race_uses_practice.py` | A race plans from the car book by itself (`TheRaceUsesTheBookTests`), driven with the simulator through the real Engineer and PitCalls, the car book and lap logs in temporary folders: from lap 1 the plans take the book's burn, lap time, pit lane, wear and fuel ratio, each stop is costed at the book's pit lane, the first box call states the book's ratio, the fuel effect, fade and cold out-lap come from the book until the session has its own, a wet track on slicks never uses the dry run's lap and burn, a change to wets is planned on a run on wets, the run's stand time over the game's, the top of the ratio menu from the book when the game gives none, the entry read once a session, a damaged book is no book, and with no entry for the car the race runs exactly as before. `PracticeRequiredTests`: **Practice Track Data Required** with no practice data at all (an earlier practice session, a test day, another copy of the app's session or a book entry on any tyre all count), gone in practice once the session has laps of its own, Main's words for it, the sessions done in big green and only what is still to do in yellow (a run's session shown done at once), no `plan.html`, and the user manual saying the main screen and the Race Day Brief show it. |
| `test_plan_page.py` | The race plan's endpoints through a real server on a port from `RACE_ENGINEER_TEST_PORTS`: `/plan` gone (`404`), `GET /api/plan`, `GET /api/plan/figures`, `POST /api/plan/spreads`, `POST /api/plan`, `POST /api/datarun` (bad bodies refused with their status and words, `minutes` 60 or 90 taken and kept by the run, anything else refused and nothing started, another site refused, a tablet allowed), logs off, the saved plan taken up by a race at its track, a data run refused in a race, the car book given to each new Engineer, `baseline` and `data_run` always in `/api/state`. |
| `test_partial_stops.py` | The race follows a saved plan's part tyre changes, driven through the real Engineer, PitCalls and Simulator (the simulator's driver fits only the corners a stop says): a plan with "Front Mediums. Keep Rears." on lap 9 says it in the countdown at 5, 3 and 1 laps and on the box lap, in Main's stop box (`next_stop.countdown.tyres`) and the repeat key's words, the late "Box, box." never "All New", the fronts only fitted and counted as two tyres, the next stop keeping its tyres; with one new set for the race, the two new tyres left after the fronts still enough for a second "Front Mediums. Keep Rears." (no whole set left); "Left Mediums. Keep Rights." the same; a missed stop keeping the plan's corners ("Plan changed" ending "Front Mediums. Keep Rears."); corners that no longer hold (the rears planned, the fronts wearing three times as fast) planned again from the wear now as soon as the fronts' measured wear says they will not last (lap 4, "The tyres will not last to the finish.") and again after the missed stop, with no corner past the limit, and with little fade a lap planned again as "Front Mediums. Keep Rears." (the brief's own rule, not a new set by default); and the rain (seed 7, heavy from minute 10) giving "Box for wets." with All New Wets, never "Front Wets". About 45 seconds. |
| `test_replays.py` | Replays, the monitor and the AI in Le Mans Ultimate (`lmu_source.live_player`, `model.not_driven`), against the stand-in for the game's shared memory, with no game, sound or log folder. A replay (the player's car with `mControl` 3 or -1, or every car the replay's with no player's car) is the wait `REPLAY` and the same session comes back after it (its earlier clock never a restart); no player's car with live control is still "waiting for your car"; a remote driver is live. Through the App's real loop: during a replay the state is `{"waiting": "Replay playing. ..."}` (what Main shows), and the replay's lap and its 90 L are never counted, logged or said. Live laps are counted as before (fuel 3 L and energy 5% a lap, a wear rate, clean laps); laps at the monitor (the AI driving or not) or by the AI in the car give no fuel, energy, wear or lap time figure, are never clean and are marked `not_driven` (`monitor`, `ai`); a lap left for the monitor part way is not clean either (marked `monitor` even with the AI driving after it), gives the car's own lap times nothing, is spoiled for the pit lane, and its sector at the monitor feeds no sector best or crossover figure; an out-lap at the monitor or by the AI gives no cold-tyre figure; back in the car the live laps count again. The map: drawn live, never at the monitor nor from the AI's laps in the player's car, and a lap with one moment at the monitor in it is not drawn. The calls: live laps get the lap calls, at the monitor not one call, and the repeat key still answers; in the garage at the monitor the pit menu is read and the data run's start line is said; on track at the monitor no box countdown (said in the car); no cold-tyre call at the monitor, said once back in the car; the traffic calls quiet at the monitor. |
| `test_race_brief.py` | Execute Race Plan and the race brief (plan phases 6 and 11). The sums (`raceday.brief`, `executed`, `from_executed`): a saved plan worked out again on its own figures, the start in the game's order, each stop's exact tyre words (All New Mediums, Front Mediums. Keep Rears., Left, Right, Rear, Just Front Left., Keep These Tyres; never a compound a GT3 lacks), a car on litres and the worst tyre only, each stop's "if wet" fill (an estimate, not one with the wet figures saved or a plan from wet practice, none without wets or with no fuel figure), the plan as the race follows it (title, id, kind and tyre name kept; the corners each stop changes, `tyre_corners`, and each corner's wear, `corner_wear`, kept, and dropped when they are not the driver's wording) and its brief when the saved plan has gone (its part stops as planned; a plan from before them all four or none); junk never raises. The words (`pitcalls.brief_*`): the full brief, the warm-up's ending, the first stop's wet fill once and short at its end ("If it rains, the first wet stop is about 55 percent.", litres "in the tank") and never in the short brief or the reminders, the short brief, the 5 and 2 minute reminders, a litres car, the race start line with a saved plan's own name. The timing (`PitCalls.update`): on joining once a session in the garage or pits only, after the data run's lines and only with the voice free; each press again, anywhere; the reminders once each in their windows, never in warm-up; one line for another track, class or car. Through a real server on a port from `RACE_ENGINEER_TEST_PORTS` over the demo race as practice (session 3): `GET /api/plans` (every plan before a session, this game, track and class in one, logs off, the wrong method), `POST /api/plan {"use"}` (the file kept with its title and id, the brief in the state with each press counted, the repeat key's short brief, every refusal changing nothing), a plan for another track or car, no brief in a race, a plan for another class not followed, a plan with a "Front Mediums. Keep Rears." stop handed to the race with its corners; Main's button, picker and card, with each stop's why in grey and its "if wet" fill in teal after the tyre call, and the flag's line on two lines (`brFlag`); each stop's why in the brief as the dialog said it, and the flag's "Flag: new fronts ... · rears ..." line; each stop's and the flag's tyres as whole % left (`left`), on Main's card ("Tyres left") and in Bernie's brief ("Tyres about 54 percent left, front right the lowest."). |
| `test_chequered.py` | The chequered flag at the player's own finish (`state["chequered"]`, `Engineer._note_chequered`, `CHEQUERED_SHOW_S`): only in a race, never for the leader's finish while the player still has a lap to drive, never for a car stopped early or with `player_took_flag` False, never for a finish the app did not see happen; one `id` per finish, gone after 15 s; the demo race ending with it. The Main and Pit pages' flag (muted, once per `id`, tap to close, nothing shown if the video fails). Through a real server on a port from `RACE_ENGINEER_TEST_PORTS`: `/chequered-flag.mp4` and `.jpg` with GET and HEAD, byte ranges (`byte_range`: 206, 416), never cached, the safety headers and host rules, other methods refused (405), nothing else from the folder. |
| `test_pitbook.py` | The stand book (`pitbook.py`), made-up stops only: the fit (fill, four and two tyres, each track's fixed part, swaps, repairs), stops that only go wrong one way, AI and online crews apart, how sure each figure is, the file (a damaged one put aside, a slow disk never keeping a reader waiting), Learn from past races (`Backfill`), no names kept; the tyre times for the Race Day Brief (`tyre_times`: a sure two-tyre time and the four beside it, read only, by the class's own name too; none without a sure two-tyre time; no book or a damaged one None and never put aside). |
| `test_pitbook_wiring.py` | The stand book in use: what each sum does with a learnt figure (a rival's stop, the undercut, the rejoin, stops left), a stop under way kept on the figures it began with, the learnt lane, the start window's part, and a bad book never stopping an update (the copy dropped, the problem said once, today's figures used). |
| `test_weather.py` | The weather helpers (compound kinds, wetness and rain words, bands, iRacing's wetness steps and `Precipitation` scale), `WeatherTracker` (rain starting and stopping with holds, rain at the first reading, the trend, drying, the dry line, each lap's conditions, the page state), `CompoundBook` (game, mapped, inferred and assumed tyres, the lap-time check, a car the game stopped naming, the compound list and pit menu), wear per condition in `TyreTracker`, and history matched by conditions (bands, kinds, the temperature check, the game, old logs read as dry). |
| `test_crossover.py` | `Crossover` on its own: which sectors and laps are dropped (pits, yellows, spins, warm-up, outliers either side), the like-for-like comparison (each car's pace taken out, the time span matched, sized by current lap times), the decision (margins, holds, hysteresis, next stop or box, both ways, no wets on a dry track), thin evidence (earlier sessions, dry pace, slicks on a drying track), the dry kind named by the car's dry compound (`to_word` "Mediums", "slicks" only with none known), slicks at a planned stop when class rivals are already on them, and wets the same way in the rain (`RivalsOnWetsTests`: not overruled by the player's own thin laps, only by the rivals' lap times), and fixes from review. |
| `test_crossover_strategy.py` | The crossover in the plans and calls: a change of tyre kind in `build_plans` (new tyres of that kind, wear after it, the cost of laps on the wrong tyres, a box call offering a stop now, no sets left, the laps after the change at the new kind's pace and burn, capped by a lap limit, team stints after it timed at the new pace), wear by condition in the plans, the spoken tyre calls (box for wets, next stop, pit menu, locked-plan news, "Box for Mediums.", reminders not stacked; back to the dry kind "Box for Mediums. Mediums 3 seconds a lap quicker.", "Mediums at the next stop.", "No Mediums after all.", "slicks" only with no compound known), the strategist's pick and no-hurry rule, whole simulated races, a locked plan that stops later, slicks fitted at the planned stop with rivals already on them (no extra stop), the stop for slicks sized for the laps on slicks (no splash on the last lap, a far-off lap limit with the clock changes nothing), "Box for Mediums" never on a plan costed slower, and the pages (a change of kind shown by the compound's own name, never "All New Slicks"). A change to slicks with no name for them is said "All New Mediums." (or the name of the dry tyres on the car). |
| `test_rain_plan.py` | Changing weather with a saved race plan (Race Day Brief plan, phases 7 to 9). The calls on states made by hand: "Wets at the next stop." taken back once ("No wets after all. Box lap 12. Keep These Tyres.", with "Set Mediums in the pit menu." when the menu line was said), not on a flicker, said again when wets come back, nothing after the stop or a change of kind; "You're still on Mediums." at the pit exit only after a stop called for a change of kind (not after wets were taken back on the stop's own lap), the car's own compound named first; the compound's name, never "Slicks" (`kind_noun`, the late reminder, the pit menu line, and the crossover's calls: "Mediums at the next stop.", "No Mediums after all.", `kind_word`, "slicks" only with no compound known); the wet-start line once, in a race only. The engineer: the plan's `kind` kept by `set_baseline` and handed over by the server, the wet start decided once on lap 1, the re-work after a change of kind on the new kind's wear, burn and lap time (`_base_spread`; the out-lap is not a lap on the new tyres); tyres that will not last on figures made by hand (`_tyres_last_lap`: the last lap they reach, only on this set's measured wear on the kind on the car; `_base_tyre_stop`: new tyres at a stop by then, else the stop brought forward, else one added). Simulated races (weather in race minutes): a shower that calls wets then takes them back (Main shows "No wets after all." through the next lap), a dry plan on a wet start (said once, followed, "Box, box. All New Mediums."), the crossover weighed against the race plan's own stops, rivals on wets fitting wets at the planned stop (no extra stop), a three-stop plan dropping a stop once it rains (and not in the dry). The tyre warning in "rain-at:10,dry-at:30" races: not said when the wets last to the flag (the held race length read a lap the race most likely does not run), and, when the wets kept at the lap-22 stop would pass the limit on the dry track before the flag, "Box for Mediums." said on lap 26, weighed against the stop for tyres they need anyway (not a whole extra stop), and never "Plan changed. ... All New Wets." first (`_xo_tyres_coming`, also on figures made by hand): the Mediums go on, no tyre warning, the wets never below the limit, "BOX FOR MEDIUMS" on the screens, never "slicks". About a minute. |
| `test_claude_rain.py` | Claude in the rain (Race Day Brief plan, phases 10 and 12, section 8 decisions 3 and 4), with a fake Claude only (a strategist whose `ask_once` answers from the test: never the network or a real key). Ask Bernie: compared with the race plan by its name ("8 seconds quicker than your race plan, ELMS Super 60 Spa."), an Inter, Soft or Hard answer (or headline) on a GT3 refused and the app's own plan said, the pair and single-tyre words exact, three tyres and diagonals refused, and words that are no tyre ("push hard", "a medium fuel load", "inter-class traffic") not refused. The rain check on its own (`check_rain`: stops in order, after the lap under way, before the flag, no missing tyre, no yellow outside iRacing; `RainCheck` timing: wet, every 5 laps, a press, dry once, one at a time, 30 s), the swing said once by the compound's name and not again after a check with no swing between (only after the dry check), an answer after a missed stop dropped with nothing on Main. Simulated wet races (GT3, rain from minute 5): checked when wet and every 5 laps, Claude's stops taken up through the plan's own sums ("Plan changed. Box lap 11."), a change the car cannot drive not taken, an Inter answer not used, nothing asked in the dry or without a key, the summary's `race_plan` in place of `driver_locked_plan`, Ask Bernie pressed in the rain. Ask Bernie to check these plans: the pick in words and the plans unchanged, refusals (a plan not shown, a missing tyre, a yellow, no why, not JSON), no link, the start window's `brief_link`, and the dialog's button opened without being shown (the link made only on a press, a failure said). About 25 seconds. |
| `test_simulator_weather.py` | `parse_weather` (good forms, a bad part named) and the lap-time model crossing near 29%, the simulator's rain (the same race without it, the track wetting and the field changing tyres on different laps both ways, a dry line, `compound_stops`, the player fitting the take's compound, `follow_calls`), the Engineer with weather (rain all race, no weather, earlier sessions in these conditions seeding the burn), and the `--weather` / `--follow-calls` options (bad or misplaced ones refused at start-up). |
| `test_hits.py` | Your own hits (`hits.py`), the wear after one (`tyres.py`), the repair in the plans (`plans.py`) and the Engineer's part. Detection: a lump over two seconds opens a hit, ordinary wear and a 1.5% lock-up do not, a wheel with no rate allows for ordinary wear, nothing in the pit lane, with new tyres or before the racing. Fast wear (the quick-loss rule): a lump then faster wear on that tyre still closes and the next lap is clean, a tyre with no rate wearing 4.2% a lap opens nothing, wets on a drying track never open one, a real 5% lump opens and closes with the right loss, a hit still growing closes at `MAX_OPEN_S`, one open at the line closes there. Settling, two hits as two records, new tyres ending one, `lap_hit` at the line. The kind: a stop on track (or just before) is a spin, damage rising is contact, damage alone opens one. Repaired: the damage level going down, the repair time reading 0 (on Le Mans Ultimate only with the menu read as repairing), a missing repair time on track not clearing it but one in the pit doing so on iRacing, the figure seen before the close kept, a hit with no repair at the close staying until new tyres. iRacing's points: two off-tracks apart are no hit, two points within 3 s open one, four points apart are not contact and four together are, one point with the car stopped is a spin. The rate after a hit (one lap the higher, two laps their own, a new set ending it, `forget_last_lap`); the repair on the first stop only and a new set at `tyre_fresh_rate` (also through `follow_plan`); `_fresh_rate` (no hit, no tread lost, undamaged at the rate before, still damaged at the raised rate); the hit lap never setting the rate; the lap-log `incident` field (damage before and after, a hit near the line on its own lap); `_damage_state`'s rules; which hits ask Claude to re-check (not points alone or a 1.5% flat spot; not with one plan or after the finish); `drop_pending` called once when the session is over. Damage with nothing hit (`DamageWithNothingHitTests`): one dent with no impact and no tread lost is kind "damage" and `minor`; an impact long before is not what did it; one just before, or reported while the hit is open, makes it contact, whatever its size (a size of 5 counts as one of 400 does); tread lost with the dent is still contact; two points is damage but not minor, and nor is one more point on a car that already has damage; a stop on track is still a spin; a source with no impact reading calls it contact as before; and the Engineer still plans the repair and asks Claude. |
| `test_strategist_incident.py` | The Claude link after a hit (`Strategist.request`), with a fake `anthropic` module and obvious fake keys: the 5 s gap; sent within 5 s with the plans unchanged; never lost while a call runs or replaced by a lap trigger; dropped with fewer than two plans, by `drop_pending` (a running one finishes but is not sent again) and by `new_session` (an answer still on its way is dropped); `checked_incident` sticky; sent again once if the plans move while it runs (attached to an ordinary request waiting; not when they did not move); sent after a refusal of the same plans; a newer request replacing one not yet sent; a failed re-check not shown as running; ignored without a link; ordinary answers saying their trigger and no incident; the 20 s rule unchanged. The system prompt's paragraph on the incident, damage, repair and uneven wear, no new required answer fields, "Box" never "Pit" in stop headlines. A new Engineer starting a new Claude session, after putting the last race on the results list as left (`_queue_results(left=True)`), and a strategist without `new_session` still working. |
| `test_radio_incident.py` | The radio's incident call and the "Plans re-checked" call. The words: a spin with an estimated repair and Claude, each kind, the repair and Claude parts, iRacing ("tyre wear is measured at the stop"), the incident first in `HELD_ORDER`. The radio: said once when it settles; Claude's part (checking only while this incident is re-checked, re-checked once answered or kept by `checked_incident`); before a waiting lap call; no repeated wear step or "lost N that lap"; the line crossed while open; dropped at the pit exit and with new tyres; old news and tyre calls off; shorter calls not jumping ahead of a waiting incident; the lap time not held. The pit call: the plan letter, never the headline; a locked plan; not before Claude answers or before the radio's call; waiting while the radio is busy; latched when the answer shows and said after it goes stale (also from `checked_incident`); not while asked again; let go after a while, with new tyres and at the pit exit. Damage with nothing hit: "Body damage, 1 point. Repair adds about 12 seconds.", "Body damage, 2 points.", "Body damage." with the rise not known, and "Plans re-checked after the damage." |
| `test_touch_tabs.py` | The touch tabs on every screen (`web/tabs.css`, `web/tabs.js`): each of the four pages has one `nav.tabs` with `aria-label="Screens"`, the four links in order with the right addresses and words, one `aria-current="page"` on its own link, the same block on every page, first in `<body>`, `tabs.css` linked after the page's own `<style>` and `tabs.js` with `defer`, `theme-color` and no `viewport-fit`, and the old links gone; the bar above everything on Pit and Main, so the top bar never sits beside Lock, Unlock or Ask Bernie; the CSS floors (tabs at least 64 px tall, 12 px gaps, 16 px clear below, labels 20 px, 17 px when narrow, 2 px side padding up to 419 px wide so "Review" fits from 360 px), sticky at the top, no `:hover`, `touch-action: manipulation`, a dashed white focus outline and never the wet blue, the current tab's look, the BOX cue's colours, the rail only for phones on their side with a `vh` fallback before `dvh`, a strip at its foot and the content at least 40 px clear of the rail; `tabs.js` read from the file (no `innerHTML`, no key handlers, no query strings, one navigation per tap cleared on `pageshow` and after 3 s, `/api/info` with an `AbortController` and 800 ms, the "App not answering" notice, only the four fixed addresses, the BOX cue in the same states as the pit screen's call and every field it reads sent by the Engineer, no cue for a state with `error`, the cue cleared to plain Pit after 3 s with no state, and Main and Setup calling `tabsCall` straight after the state arrives, before drawing); and through a real server on a test port, `/stops`, `/tabs.css` and `/tabs.js` with their types, and `nosniff`, `X-Frame-Options: DENY` and `frame-ancestors 'none'` on every answer, refusals and error pages included. The start window's four screen buttons are checked in `test_launcher.py` (`ScreenButtonTests`, and the window test). Main's window arrows keep the tabs' own distances from the buttons that change the plan (64 px wide, 16 px under the banner, the Practice Session button 40 px in, and the same 40 px beside the plan cards in window 2), nothing holding the arrows, the page order with the Practice Session button in Main's first column (no Ask Bernie on Main) and Ask Bernie in Pit's `#actions` row under the offer's own row, and the real sizes of Main's buttons on a scaled-down screen (the Practice Session button 64 px, Unlock plan 48 by 96, the Screen chip's words 13). |
| `test_pages_incident.py` | Your own hit on the three pages, read from the page text as `test_pages.py` does: every incident, damage, tyre and call field the scripts read is one the Engineer sends; the review page's note reads only the lap log's `incident` fields; no `innerHTML`; the kind words; the main page's hit wheels, incident line (above the set line, "still measuring" while open, iRacing's words), Strategy line (re-checking only for the incident on show, nothing after the finish) and plan-card repair; the pit screen's alerts row (every warning still shown, the incident line's words, clearing when stale) and the four-corner tyre gauge only after a hit that took tread; wheel order as `tyres.WHEELS`; and an Engineer state with `incident`, `damage`, `rate_since_hit` and `uneven_pct` (null `incident` in a clean race). The kind "damage" with its words on each page ("Body damage", "BODY DAMAGE", "no contact seen"), the record's `impact` and `minor`, and a minor one off the pit screen after 60 s (`INC_MINOR_S`), not held by its repair, while one more point on a car already damaged (not minor) stays for its repair. |
| `test_spin_sources.py` | Hits as the sources give them. Le Mans Ultimate: the pit estimate's `damage` part and the pit menu's DAMAGE item (the captured GT3 menu), both from paths already fetched; the repair time and the menu setting reaching the snapshot, nothing to repair and "Do Not Repair", a finished repair reading 0. iRacing: `repair_values()` on its own and through the stand-in with the variables absent and present (`tread_live` False). `parse_spins` (good forms, bad ones named). The simulator's spin: no option changes nothing, the crawl, the lump, damage and repair keys, the front left wearing faster until new tyres, the next stop repairing it and standing longer, a spin due in the pit lane dropped; at high playback speed the first snapshot shows the crawl, the hit tracker reads it as a spin, and the snapshots do not change the race. `--demo-spin` accepted or refused (exit code 2) and the start window's "Spin on lap" field (check, arguments, saved). |
| `test_radio_fresh.py` | Calls worded when said and never said late, and the radio log. A held gap call says the gaps of the moment it goes (made, held "car close", reworded in the log), and is dropped when the gap is 1 s or less or another car is on that side; a held wear call says the tread of the moment; a tyre call on new tyres, a window call with a tyre out of it, a temperature back within 5 C are dropped. Info calls wait while the voice is busy (held "voice busy", once), the pit calls' gap call too, with the gaps of the moment it goes and `LIVE_STALE_S`; a live call behind 7 s of urgent speech is dropped as stale; `Speaker.free()`. The radio log: made, held, queued, started (voice, data age, session time, lap, lap fraction), finished and end; nothing without a session; a write error never raises; the app's radio log is named after the lap log and not read as one. One call at a time around a pit call: an info call made with an urgent one goes on the next update; `Radio.hold_back` puts a released call back and undoes what saying it changed; the app holds the radio back when an urgent pit call goes, and hands over no info call with a traffic call. The re-check call says the plan locked when it goes; an incident call waits while a newer one is open; "Tyres are cold" has `LIVE_STALE_S`; a line whose speech takes it past its limit is dropped; no Windows voice reports the line dropped; "queued" names the voice that takes it; the voices' reasons hold no error text or folder. The session's log: closed when the game goes away and on exit, going on if the same session comes back; a last-session line not written into the new log; held calls dropped "session over"; the repeat keeps the data age of the call it repeats. `tools/radio_log.py` on a sample (the words as said, held for, dropped and why, the summary, `--late`) and its columns lining up for a call never said. |
| `test_lap_keys.py` | The pace, sector time and consistency keys. The words: the last lap with ", best lap" (from the second clean lap), ", through the pits", ", invalid" and ", not counted"; the last five (three) average; the best lap; the stint against the car ahead quicker, slower and on the same pace, only this stint's laps, only in a race, never in the pit lane; `Radio.lap_report()` from a state with a car ahead in the class (said in a race, not in the pit lane, not out of a race, not this stint's too few laps, not when leading the class); "No lap time yet."; the sectors against the clean laps' bests (not those of the opening, pit or invalid laps), "best", hundredths under a tenth (7 hundredths, and 0.096 as a tenth), the lap before by number after a pit lap, never an older lap ("No clean lap since lap 6."), "Sector times not known for the last lap." (and for the lap before), sectors over a minute, the ideal lap, "Sector times not known.", "No sector times yet.", "No clean lap yet."; the lap spread and the sector that varies most (rounded to the tenth, and a sector spread beyond the lap spread), "within a tenth", fewer than three clean laps, pit, invalid and old laps left out, no sectors. The lap log's `invalid` mark: the flag in the middle of a lap, and one carried over the line counted for the lap before. In the app with the demo race: "No data yet." before the first update, with an update 5 s old and between sessions (no figures); the words of that very update, a lap later the new lap's; the gaps key's level, stale limit and tag, worded at the press, the radio log's figures those of the moment; the pit lane; the sector key not taking the session's fastest-sector bests; no sectors from the game; `POST /api/key` for each (and its 403s and 400), and over HTTP on a test port. |
| `test_limits.py` | Le Mans Ultimate's track limits points (limits.py): points and the limit from steps (whole, half, third and quarter points), the figures as said (2.5, 2.33, 3), the colour (grey, amber one point before the penalty or two with whole points, red at the last step and at the penalty), "next one is a penalty", the penalty reached; not known with no figures, zeros, a penalty under a point, bools, negatives or text; each change of the raw figures kept once for the radio log, capped; the state's `track_limits` block from the Engineer (not known in the demo race), a new session starting again. The radio call: not the first figures, only when the count goes up, "Next one is a penalty.", never at the penalty, a count going down, new rules, not known, `--limits-calls off`, the info level, `LIVE_STALE_S`, tag and radio log figures, worded at release with the figures of that moment (dropped when gone down, at the penalty, new rules or not known), a short gap in the figures keeping the count last known (the next rise still said; a waiting call dropped if still not known when said), a newer count replacing a waiting call said once, not after the finish, waiting for the pit exit, a restart. The `limits` key: "No data yet." before an update and with old figures or waiting, "Track limits not known." in the demo race, the words, level, stale limit, tag and figures, `POST /api/key`; `RADIO_CALLS`; the radio log's `limits` lines (a moment with no figures making no line; the lines not opening the log, the first one written with the figures as they are when its first call opens it) and `tools/radio_log.py`; Shift+8 (suggested, parsed, kept off when the driver uses it, run by the watcher); the pages (every field read is in the block, hidden when not known, the flag, the colours, the main page's top bar with no words beside the flag and long figures smaller so it stays on one row, no `innerHTML`); the key tables and docs. |
| `test_updater.py` | The updater (`updater.py`) on its own, with fakes and temporary folders only: versions and their order, the loopback-only test address and the redirect allowlist, `latest.json` checks, `files.txt`, zip-slip and size-bomb checks, the download with Range, the game gate (LMU's map counts only while its window is open), the folder lock, the swap and its journal, the trial start, the rollback and Go back, skip, block and the modes. Also the review fixes: an undo cut short (at each move back, or straight after a whole undo) run again, no second hand-over after a busy port, a locked file, no room, a file in the way or a damaged copy, Go back's copy kept, the back-off after a failed fetch, no console line if a game starts during the self-test, a repair that waits while a game runs, work staged from a local fake release not used without it, the one-start markers never passed on (and the test fail switch left out when the old version starts again), nothing written into a source folder, and every Windows device name refused. And the second review: a race engineer opens after a swap finished from an earlier trial (from `--recover` and from the updater's own copy) and only once while the trial start is up, no repair inside the running race engineer that would remove its own exe, an unreadable journal put aside (at start and by `--recover`), a stuck repair starting the race engineer held with no second hand-over, the apply window waiting when nothing can start, the tidy-up waiting for no game, a damaged shipped map not copied in, no What's new for a failed version, and no "Updates are on" card when `settings.json` says tell or off. And the third review: the updater's own copy started by hand changing nothing and starting nothing while a game runs and the folder holds a whole version (and still putting it right with the program missing), and `--recover` that finds no journal starting the race engineer as normal, not held. And the start window (`StartedByTheWindow`): a packaged race engineer started by it (`RACE_ENGINEER_START_WINDOW=1`) checks only on Check now, never fetches, says nothing, has no Download, Install or Go back (each refused with `BY_WINDOW`) and shows `by_window`, while the window's own Updater fetches as before and the update then shows ready on both (its `line` pointing at the start window's Updates row); from source, or with any other value, nothing changes; and `child_env()` leaves the marker out. |
| `test_update_wiring.py` | Updates wired into the app: `/api/update` (status for anyone, the buttons from this PC only, JSON only, from the app's own page only, 409 while a session is live or a game runs), nothing about updates in `/api/state`, `"update"` in `/api/health`, `"live"` in `/api/health` (false before the first round and while waiting, true with a session), exit code 3 for a busy port, `started.json` only after the port, `App.start()` and one poll pass, `run.py`'s `--self-test`, `--apply-update` (refused from source), `--no-update-check`, the hand-off at the top of `run_packaged()` (and the race engineer still starting, after a pause, if the updater goes wrong there), the apply program's "Press Enter", no "Press Enter" on a trial start, and the voice program's `--version`. The download's start window (`StartWindowTests`): `opens_window()` only with no options (`--server`, the demo's options, `--version` and the rest start the console), `--server` accepted and listed by `--help`, `run_packaged()` with no options opening the window after `at_start()` with its lines (and not when the updater handed over), `run_window()` giving the lines and a `started` that writes `started.json` on a trial start only (and takes the trial marker out), a window that cannot open shown in a box, a "-test" build failing at start before the window, `hide_console()` letting go only of the program's own console (a stand-in kernel32), and the packaged self-test reporting a missing Tcl/Tk. |
| `test_release_tools.py` | The release files and the tools: `packaging/release.py` on a stand-in build (files.txt, the voice id, the three zips, `latest.json` accepted by the updater, `SHA256SUMS.txt`, the driver notes from the CHANGELOG), `tools/fake_release.py` (Range, cut off, changed byte, no answer), `tools/check_release.py` against it, the updater fetching from it (the voice reused, a download carried on, a damaged one refused), and `tools/fake_game_map.py` closing the gate under names of the test's own (and marking the game closed when it ends, even with another program holding the map). Never the internet. |
| `test_lmu_yellows.py` | Yellow flags in a game with no full-course yellow, from the Barcelona race of 18 December 2026. Only the source can say a full-course yellow (`model.full_course_yellow`, `has_full_course_yellow`), never the flag or the sector lights. Le Mans Ultimate with every sector yellow is still a race: the stop is not cheap, "Pit now" not recommended, the laps (the driver's and another car's) count, the undercut sums stay on, and `session.full_course_yellow` is null. iRacing's caution still makes the stop cheap and switches the undercut off. The simulator has none either. Traffic and the radio are quiet only under a real one. A yellow at the pit entry is local however many sectors are lit. The prompts (Ask Bernie's and the plan picker's) say what a yellow is in each game, and Claude's words are checked where the game has none (`no_yellow_words`, `names_neutralisation`: any yellow, a pace car, a caution, a slow zone and Code 60 count; a pick that rests on one, by its headline or by the recommended plan's reason, is refused whole, while the reason of a plan not picked and the watch line are only blanked). A flag change asks Claude again only where the game has full-course yellows, or at the finish. The pages say "Full course yellow" only when the state says so and name the lit sectors, three of them too. |
| `test_race_replay.py` | The first real race replayed through the Engineer and checked against the game's own results (see below). |

### Driving the simulator in a test

`Simulator.poll()` advances by wall-clock time, so tests step it by hand. With a
seed, the same race comes out every time.

```python
from race_engineer.engineer import Engineer
from race_engineer.pitcalls import PitCalls
from race_engineer.simulator import Simulator

sim = Simulator(race_minutes=30, seed=1)      # speed does not matter when stepping by hand
# Options, all off by default: fuel_ratio=0.45 (a car filled to energy x fuel ratio),
# rival_stops={9: [12]} (car 9 also pits at the end of lap 12), exact_pits=True (stops take
# exactly what the app's sums say, so the predicted rejoin place can be checked),
# exact_rival_pits=True (the other cars' stops too), tyre_fade_s=0.3 (laps slower by about
# 0.3 s per lap on the tyres), cold_tyre_s=1.0 (first lap on new tyres), fuel_s_per_l=0.02
# (lap time per litre on board), tyre_wear=2.0 (tyres wear twice as fast),
# team=("Test Driver", "Test Driver 2") (a team car: the driver changes at a swap stop of a
# locked plan, or of the recommended plan given by sim.advise(state["next_stop"]) with nothing
# locked; follow_swaps=False keeps the same driver in),
# weather=parse_weather("rain-at:10,dry-at:30") (rain; also "rain-at:10:0.9" and "start-wet:0.5"),
# follow_calls=True (box when sim.advise(state["next_stop"], crossover=state["crossover"]) says),
# player_spins=[12] or [(12, 0.3)] (your car spins on lap 12: tread lost, damage, a longer next
# stop; parse_spins("12,30") reads the --demo-spin text; [] turns the damage keys on with no spin).
# For close-pack tests: grid=[("LMP2", 26)] (one class of 26 cars), pace_spread=0.004 (each car's
# pace within 0.4% of the class's), lap_noise=(0.997, 1.003) (each lap's draw), pit_lane_s=30.0 (the
# pit speed set so the lane costs that), rival_plans={5: {"stand": (10, 13), "tyres": False}}
# (car 5 stands 10 to 13 s and keeps its tyres), game_estimate=True (the pit menu's estimate is
# published, as Le Mans Ultimate does, and the player stands exactly that).
# For a practice data run: session=1 (a practice session, not a race) and in_garage=True (the
# player starts in the garage); sim.leave_garage(energy_pct=100, fuel_ratio=0.99) drives out on the
# load the driver set, sim.to_garage() goes back to the garage by the menu. Each class's car has a
# made-up model name (simulator.CAR_MODELS), given as extra["car"].
# A race plan to follow: eng.set_baseline({"key": "raceplan", "name": "Short first",
# "shape": "short_first", "stop_laps": [9, 22], "new_tyres": [True, True], "timed": True}).
eng = Engineer(log_dir=None)                  # log_dir=None: write no lap logs
calls = PitCalls()                            # gap_calls=False, sector_calls=False: pit calls only
for _ in range(1200):                         # 10 simulated minutes in 0.5 s steps
    sim.step(0.5)
    state = eng.update(sim.snapshot())
    sim.follow(eng.orders)                    # the simulated driver obeys a locked plan
    said = calls.update(state)                # what would be spoken
eng.select_plan("A")                          # lock Plan A; taken on the next update
```

For a situation the simulator does not produce, build `CarSnap` and `Snapshot`
objects directly (as `test_gaps.py` and `test_race_replay.py` do). To test the
HTTP side, make an `App` with a simulator factory and serve
`make_handler(app)` from a `ThreadingHTTPServer` on `("127.0.0.1", 0)`
(as `test_netinfo.py` and `test_pitcalls.py` do). Requests to it must name it
as `127.0.0.1`, `localhost` or another address (urllib does this by itself): any
other `Host` is refused, and a post with an `Origin` must carry the same name
and port (see `test_server_security.py`).

A test that calls `app.start()` must close the app when it is done
(`self.addCleanup(app.close)`): `close()` stops the update loop. Left running, its
thread goes on for the rest of the test run and takes the CPU from every test after it
(at `hz=1000` the whole suite slows to a crawl).

## Checking behaviour against a real race

`tests/test_race_replay.py` replays the app's first real race (11 December 2026,
Watkins Glen, 45 minutes, rolling start, 30 GT3 cars; the player started 30th
and won after 24 laps with no pit stop) and checks what the Engineer works out
against the game's own results.

The fixture `tests/data/watkins_glen_race.json` holds:

| Key | What it is |
|---|---|
| `about` | How the data was collected |
| `truth` | The game's own figures: race laps (24), clock start and end, the player's finish time, fuel and energy per lap, the real rear-right wear range |
| `track`, `track_length_m`, `sector_ends`, `cls`, `capacity_l` | Session facts |
| `player_laps` (`player_laps_cols`) | Lap start time, lap time and sector times from the game's results file |
| `leader_laps` (`leader_laps_cols`) | Lap start time and lap time (no sectors) for the car that started on pole and led until the player passed it on lap 8 |
| `rows` (`cols`) | The app's own state as a watcher sampled it every 5 s (and at each change): session time, time left, finished, laps, lap fraction, place, in pit, fuel, energy, four treads |

`snapshots()` in the test rebuilds a `Snapshot` per row with two cars (the
player and the pole car), and `replay()` runs them through a fresh `Engineer` and
`PitCalls`. The checks are named for the faults the race showed: the opening lap
setting no rates, the first-lap crash never reading as tyre wear, no pit call
said in a race with no stop (only the gaps, once a lap from lap 2), race length within a lap on lap 2 and steady from lap 3,
freezing at the line, gaps matching the game's timing at the line, the cars named
ahead and behind being the ones there now, and the closing rate waiting for two
crossings of the line against the same car.

The replay is coarser than live (one row every 5 s against ten updates a second),
and it has one rival car, not 29. The fixes it pins down have not yet been seen
in a second real race.

To add another real race: keep the same layout, take the "truth" from the
game's results file, and write the checks against those figures. The watcher
that sampled the first race is not part of the repository; any loop that reads
`/api/state` every few seconds and keeps the fields listed in `cols` will give the
same kind of rows. (Suggestion, not yet done.)

## Coding conventions

What the existing code does, and new code should match:

- **Standard library only** in the app. The one optional import (`anthropic`)
  sits inside a `try` and the app works without it. The packaged app carries it
  (and what it uses) for the Claude link; the project's own code still imports
  nothing else outside the standard library. The speech engine
  (`sherpa_onnx`) is imported only in `voice_helper.py`, which runs as its own
  process; never import it, or the helper, from the app (`test_voice.py`
  scans for this).
- **Read-only on the game**: open shared memory for reading only, never take
  the game's locks, send the web API GET requests only.
- `from __future__ import annotations` and type hints throughout; `X | None` for
  values that can be unknown.
- **Unknown is `None`**, never a made-up 0.0. The pages show a dash or
  "measuring" for it.
- **Small functions and small classes**, one job per module. Pure logic
  (`fuel.py`, `plans.py`, `racelength.py`, `lapprofile.py`) knows nothing about
  where the numbers come from.
- **Comments say why**, often with the real case that caused the rule ("three of
  those once read as fuel for 59 laps with 24 in the car"). Module docstrings
  explain the rule the module follows.
- Tuning numbers are named constants or dataclass fields with a comment
  (`Assumptions` in `plans.py`, `BAND_LAPS` in `racelength.py`, `MIN_LAPS` in
  `tyres.py`).
- Values are rounded for display where the state is built (`_r()` in
  `engineer.py`) or where a result is handed back (the stop figures in
  `plans.py`), not in the middle of a calculation.
- Test names are sentences saying what must hold
  (`test_a_failed_tyre_is_called_once`). Tests put the project root on
  `sys.path` themselves, so they run from anywhere.
- **Words on screen and spoken**: plain everyday English, short sentences, no
  jargon the driver has to decode. Every pit call uses "box": "Box in 3 laps.",
  "Box next lap.", "Box this lap.", "Box, box. Box this lap.", "Box now.".
- **Speeds in mph** on screen. The state carries km/h (`speed_kph`); the pages
  convert.
- **Spoken figures are worded at speak time** (`voice.spoken()`), British style:
  build call text with figures, as the screens show it, and let the voice say
  "one point nought five" ("nought point ninety-five" for a fuel ratio). Mark a new call urgent (a pit call) or not with
  `pitcalls.Call`.
- Nothing may pop up over the game: both voice processes (the Piper helper and
  the Windows voice's PowerShell) run with no window.
- **Never play sound from a test or script.** Use a fake player or
  `RACE_ENGINEER_VOICE_DRYRUN`.

## Adding a game (e.g. iRacing)

This section sets out exactly what a new telemetry source must do, worked out from
how `server.App` and `Engineer` use `LmuSource` and `Simulator`.

iRacing is now done this way: `iracing_source.py` (December 2026) was built to
this contract from the public iRacing SDK, without iRacing on the PC, and is
tested against a stand-in. It has **not yet been checked in the real sim**.
It is a second worked example; [IRACING.md](IRACING.md) says how each iRacing
value is read and has its list to check live. `auto_source.py` adds
`--source auto`, which uses whichever of the two games is running.

### The contract in short

A source is an object made by a **factory with no arguments** (`make_source` in
`run.py`). `App` calls the factory once at start-up (and, in the simulator,
again for each new race). The source must:

1. have `poll()`, returning a `model.Snapshot`, or raising
   `model.SourceNotReady("<message for the screen>")` while there is nothing to
   show;
2. have `track_outline()`, returning the map as `[x, y, lap_frac]` rows (an empty
   list if there is no map yet). This one is **required**: `App` calls it at
   least once per session;
3. optionally have `session_id`, `outline_rev`, `track_extra()` and `close()`
   (below). Do **not** give a real game's source a `follow()` or `advise()`
   method: they are for the simulated driver only.

`poll()` is called about ten times a second. After the first call (below) it is
always called from the one polling thread, and the same thread calls
`track_outline()` and `track_extra()`. Keep `poll()`
fast (well under 100 ms); do anything slow, such as HTTP requests to the game, in
a background thread the way `lmu_source._WebApi` does, and hand over the latest
values.

The **first** `poll()` happens inside `App.__init__`, before the web server
starts. There, `SourceNotReady` makes the app wait, and any other exception is
shown the way the loop shows it (below); the app still starts and the loop
tries again. After that, any exception from `poll()` is caught by the loop: the
last good state stays on screen marked "Data stopped", the error is shown at
`/api/health` and in the state's `error` key, and its traceback is printed to
the console once for each different error. The same once, it is written to
`errors.log` in the log folder (`App._keep_error`: the time, the version, the
track and session number, and each frame as file name, line and code; never a
whole path and nothing from the game's data; kept under about 200 KB), and the
state's `error_log` key names the file so the pages can say where the details
are. Nothing is written with no log folder. This came from the 18 December
crash at a practice-to-qualifying change (`tests/test_session_start.py`), whose
only traceback was in a window that had been closed.

Two more things are kept for finding a fault afterwards (`debuglog.py`,
`tests/test_debuglog.py`):

- **`app.log`** in the log folder: every line the app prints from `serve()` on,
  each with the time. `run.py` asks for it (`serve(..., console_log=True)`); the
  tests' servers never do, so no test takes over stdout or writes it. The file is
  opened, added to and closed at each write (never held open). Network addresses
  other than 127.0.0.1, the user's own folder and the computer's name are left
  out. A start that finds it over 2 MB keeps the newer half; one run writes at
  most 4 MB. It works with no stdout at all (pythonw).
- **`error-data-<time>.json`** beside `errors.log`: the last three snapshots the
  source gave before the error (`App._recent`), as plain data with nobody named:
  each car's driver becomes "Driver <car id>", everything under a key that can
  hold a name (`driver`, `team`, `name`, `model`, `vehicle`, `steam`, `chat`,
  `user`, `nick`, `mail`; numbers stay, `track_name` stays) becomes
  "(removed)", and any of that text found anywhere else becomes "(name)". The
  entry in `errors.log` names the file (`data: error-data-...json`). The newest
  five are kept. `python tools/replay_error.py <file>` feeds them to a fresh
  Engineer and prints where it fails; a fault that needs what the app had
  learnt earlier in the session will not show from three updates, and the tool
  says so.

### The Snapshot a source returns

`model.Snapshot`, one per poll:

| Field | Type | Unit | Meaning |
|---|---|---|---|
| `elapsed_s` | float | s | Session time. Must only go forward within a session (pit-call timing, lap starts and hold-offs use it). If the game's clock goes back, treat it as a new session (`session_id`). |
| `time_left_s` | float | s | Time left in the session, 0 or more. For a race with a lap limit, fold the laps left into it (as `LmuSource` does) and send the clock alone as `extra["clock_left_s"]`. |
| `flag` | str | | `"green"`, `"yellow"` or `"finish"`. `"yellow"` is for show only: a yellow is out somewhere. It never makes a full-course yellow by itself, however many `yellow_sectors` are true. The Engineer counts a full-course yellow (the whole field slowed: that is what makes a stop cheap) only when `extra["full_course_yellow"]` is `True` (`model.full_course_yellow`). A source for a game that has one (iRacing's pace car) sends it as `True` or `False`; a source for a game that has none sends `None` or leaves it out. Le Mans Ultimate has no safety car and no working full-course yellow, only local yellows that do not slow the field, so its reader always sends `None`. Up to 0.7.1 `"yellow"` with all three sectors lit counted as one: at Barcelona on 18 December 2026 that called stops cheap with the field at racing speed. `"finish"` once the chequered flag is out. |
| `yellow_sectors` | list of 3 bool | | Local yellow in sectors 1, 2, 3. All three true is still three local yellows. |
| `cars` | list of `CarSnap` | | Every car in the session, **including the player's** (leave out pace and safety cars, such as iRacing's pace car) |
| `player_id` | int | | The `CarSnap.id` of the player's car |
| `fuel_l` | float | L | Fuel in the player's tank |
| `fuel_capacity_l` | float | L | Tank size. Must be above 0. |
| `energy_pct` | float or None | % | Virtual energy left, 0..100; None if the car has none |
| `track_name` | str | | Track name. Used for the log folder, the saved map and history, so keep it the same between sessions. |
| `track_length_m` | float | m | Lap length |
| `finished` | bool | | The session's finish: true once the chequered flag is out (the leader has finished). Default False. |
| `tyre_tread_pct` | list of 4 float or None | % | Tread left per wheel, FL, FR, RL, RR; 100 = new. None if unknown. |
| `tyre_compound` | str or None | | Compound name |
| `weather` | `weather.Weather` or None | | The weather: `rain` (0..1), `wetness`, `wetness_min`, `wetness_max` (0..1), `words` (the game's wetness words, or None), `track_temp_c`, `air_temp_c`, `wind_ms` (m/s), `clouds` (0..1), `declared_wet` (iRacing; None elsewhere), `source` (`"lmu"`, `"iracing"`, `"sim"`). Any field can be None. None when the source gives no weather (the simulator without `--weather`). Default None. |
| `extra` | dict | | Optional extras (below). Default `{}`. |

`model.CarSnap`, one per car:

| Field | Type | Unit | Meaning |
|---|---|---|---|
| `id` | int | | Stable id for the car within the session |
| `number` | str | | Car number as painted on the car |
| `driver` | str | | Driver name |
| `cls` | str | | Class. The main page has colours for `"Hypercar"`, `"LMP2"`, `"LMP3"`, `"LMGT3"` and `"GTE"`, and for iRacing's `"GTP"`, `"GT3"`, `"GT4"` and `"TCR"`, so map the game's own class names to these (as `LmuSource` and `IracingSource` do with their `CLASS_NAMES` tables). Any other name is shown as given, and its cars are grey on the map. The player's class decides who counts as a class rival. |
| `place` | int | | Overall position, 1 = leader. Keep places unique: cars are sorted by place and the first is taken as the leader. |
| `laps` | int | | Laps completed. Goes up by one as the car crosses the line. |
| `lap_frac` | float | 0..1 | How far round the current lap; 0 at the line |
| `x`, `y` | float | m | World position on the ground plane, in the same frame as `track_outline()`. The page draws `y` upwards. |
| `speed_kph` | float | km/h | Speed. Used for incident detection (below 25 km/h for 3 s) and to spot laps spoiled by a stop on track. |
| `in_pit` | bool | | In the pit lane **or** the garage |
| `last_lap_s` | float or None | s | Last lap time; None if there is none (not -1 or 0) |
| `best_lap_s` | float or None | s | Best lap time; None if none |
| `last_sectors` | 3 floats or None | s | The last lap's three sector times, each on its own (not cumulative), adding up to `last_lap_s` |
| `cur_sectors` | 1 or 2 floats, or None | s | Sectors 1 and 2 of the lap in progress, each on its own, given as each is done (None before sector 1 is). Only the player's is used (the "Fastest sector" call, in `sectors.py`). Never send the lap before's times here after the line. Default None. |
| `pit_stops` | int | | Stops so far. Default 0. |
| `lap_start_s` | float or None | s | Session time (same clock as `elapsed_s`) at which the current lap began; None if unknown, and the Engineer uses when it first saw the lap |
| `compound` | str or None | | The game's name for the compound the car is on now ("Medium", "Wet", "Medium / Wet" when front and rear differ); None when the game does not say (the app then works it out). Default None. |
| `compound_from` | str or None | | `"game"`, or `"mapped"` (iRacing: a car of another model, read through the player's tyre list: a guess). Default None. |
| `pit_detail` | dict or None | | What the app judges this car's pit stops from (stopwatch.py); None when the source gives nothing. Any of: `fuel` (share of the tank 0 to 1, or None), `wear` (four wheels FL, FR, RL, RR, 1 = new, or None when its telemetry slot is empty), `dents` (the sum of its dent levels, or None), `slot` (its telemetry slot was filled), `pit_state` (LMU 0 none, 1 request, 2 entering, 3 stopped, 4 exiting), `garage`, `in_stall` (iRacing: in its pit stall), `penalties` (outstanding count), `driver_key` (`stopwatch.driver_key(name)`: a salted short hash, never the name), `control` (`"player"`, `"ai"`, `"online"`), `model`. Default None. |

`model.SourceNotReady`: raise it from `poll()` with a short, plain message for
the screen, for example "Waiting for the game. Start it, then join a session."
or "Session found. Waiting for your car to join it." The message replaces the
whole state until a poll succeeds. A replay playing is such a wait too (both
games' readers: "Replay playing. ..."), so nothing from a replay ever reaches
the Engineer: raise it before anything the session keeps is changed, so the
same session goes on when the replay ends.

A snapshot must include the player's car. If one comes without it, the
Engineer raises `SourceNotReady("Waiting for your car's data")` until there has
been a good update, and after that sends the last good state again with
`waiting` set. A `lap_frac` that is not a number (NaN or infinite) is replaced
by that car's last good one, and a player lap count that goes down within one
session is held at the count already seen. Even so, send good values: these
are guards, not features.

### Snapshot.extra keys the app reads

All optional. Leave a key out if the game does not give it.

| Key | Type | What the app does with it | LMU sends it | iRacing sends it | Simulator |
|---|---|---|---|---|---|
| `full_course_yellow` | bool or None | `True`: the whole field is slowed. The lap does not count for rates, no provisional burn figure from it, a stop under it is cheaper in the plans, no undercut or cover, the traffic calls and the radio are quiet, and sectors driven under it do not count as bests. `False`: the game has full-course yellows and none is out. `None` or left out: the game has none (`model.has_full_course_yellow`), so `session.full_course_yellow` in the state is null and Claude is told never to plan for one | always `None` (the game has none) | yes, `True` or `False` (caution bits) | no (left out) |
| `no_racing` | bool | Grid, formation or start running: no provisional burn figure, no incidents, no sector bests | yes (in a race, until 15 s after the green flag) | yes (the same rule) | no |
| `sector_ends` | `[f1, f2]` or None | Where sectors 1 and 2 end as lap fractions: lap-profile fall-back and incident sectors | yes, once learned | yes, from the session text | yes |
| `session` | int | Session number, 10 and up = a race (the numbering Le Mans Ultimate uses). Only a race ends on the leader, and the gap call is made in races only (`session.race` in the state). Missing is taken as a race. | yes | yes (mapped to LMU's numbers) | no |
| `max_laps` | int or None | Lap limit of a lap-limited race | yes | yes | no |
| `clock_left_s` | float or None | The clock alone, used with `max_laps` | yes | yes | no |
| `player_finished` | bool | The player's own race is over. Without it, `Snapshot.finished` is taken as the player's finish (right for the simulator, where all cars stop at once). | yes | yes | no |
| `player_took_flag` | bool or None | The player's car has crossed the line under the chequered flag. `False` stops the chequered flag on the screens (`state["chequered"]`) for a car the game calls finished without that crossing; `None` or left out: not said, `player_finished` is taken. | no (a DNF or DQ is `CarSnap.out`) | yes, in a race once the flag is out (iRacing calls every car finished at the cool-down) | no |
| `new_tyres_left` | int or None | Unused single tyres left; beats counting tyre changes | from the web API | when the series limits tyres | no |
| `pit_times` | dict or None | The game's pit timing, keyed by `plans.Assumptions` field names (`refuel_l_per_s`, `energy_pct_per_s`, `tyre_change_s`, `stationary_s`, and `pit_lane_loss_s` if the game gives it). A name `Assumptions` does not have makes the app ignore the whole dict. | from the web API | no | no |
| `pit_menu_stop_s` | float or None | The game's own estimate of the stop as set in its pit menu (shown, not used in the sums) | from the web API | no | no |
| `team_drivers` | list of str or None | The team's drivers, in the game's order. Two or more make it a team race (else `--drivers` is used) | from the web API (the pit menu's DRIVER item) | no | with `team=` |
| `driver_name` | str or None | Who is driving the player's car now, matched to the team | yes | yes (the driver's `UserName`; in a team race the car is named by its team) | with `team=` |
| `pit_menu_driver` | str or None | The driver chosen in the pit menu's DRIVER item: checked against the plan's swap | from the web API | no | no |
| `driver_swap_s` | float or None | The game's driver swap time, used instead of the 20 s assumed. Only while the pit menu has a swap set | from the web API (pit estimate `driverSwap`) | no | no |
| `swap_alongside` | bool or None | The swap runs alongside the refuelling (true) or on top (false); None = cannot tell | from the web API (pit estimate total) | no | no |
| `team_racing` | bool | The session is a team race. Not read by the Engineer yet | no | yes (`TeamRacing`) | no |
| `lap_invalid` | bool | The game says the player's lap in progress will not count: its sectors are not counted as bests. A flag still up in the first second after the line is taken as the lap before's | yes (telemetry `mLapInvalidated`; not seen live yet) | no (iRacing has no usable flag) | no |
| `game` | str | Which game (`"lmu"`, `"iracing"`, `"sim"`): the lap log's header, and matching earlier sessions by game | yes | yes | yes |
| `compounds_available` | list of str | The player's car's compounds: whether it has wets or inters, and the names to fit | from the web API (tyre management) | yes (`DriverTires`) | yes (`Medium`, `Wet`) |
| `compounds_new_offered` | list of str | The compounds offered as new sets: a change to one not offered is not called | from the web API | no | no |
| `new_tyres_by_compound` | dict | New single tyres left per compound | no (the game counts only in all) | no | no |
| `pit_menu_tyres` | str or None | The compound set in the pit menu for the next stop ("No Change", "Medium", "Wet"); None for no change. The key being there means the menu is known: "Pit menu: set New Wet" when it differs from the call | from the web API | yes (`PitSvTireCompound`, None when `PitSvFlags` ticks no tyre) | no |
| `pit_menu_tyres_mixed` | bool | The pit menu has different tyres on different wheels (no warning then) | from the web API | no | no |
| `pit_menu_tyre_options` | list | The TIRES item's settings. Not read by the Engineer | from the web API | no | no |
| `damage` | int | The car's damage level, 0 to 16: a rise opens a hit, a fall means repaired (`hits.py`), `state["damage"]["level"]`, the 11 s a point repair estimate (Le Mans Ultimate: learnt per class from repaired stops); the pit log's repair | yes (the sum of `mDentSeverity`; seen live at Barcelona on 16 December 2026: 0 to 1 in a spin, 1 to 2 and 2 to 3 in contact, down at the stop that repaired it) | no | with `player_spins` |
| `tyre_flat`, `tyre_pressure_kpa` | list of 4 (FL FR RL RR): bool, float or None | The puncture watch (`punctures.py`): the game's flat flag per wheel, and each tyre's pressure in kPa (None for a figure that is not a number). A flat flag is a puncture at once; the pressures by the 30 kPa rules. Four equal figures, or none at 60 kPa or more, are not read | yes (`mWheel[].mFlat`, `mWheel[].mPressure`; not yet seen live on a puncture) | no (no live pressure or flat flag) | no |
| `wheel_detached`, `part_detached` | list of 4 bools (FL FR RL RR), bool | The lost-part watch (`lostparts.py`): each wheel's flag that it has come off, and the car's own flag that a part of it (the bodywork) has come off. Either one is major damage (`state["damage"]["major"]`), found only out on the track with the car driven live, cleared by the repair | yes (`mWheel[].mDetached`, the car's `mDetached`; not yet seen live with a part off) | no | no |
| `limiter` | dict | The pit limiter (`limiter.py`): `{"available", "on", "live"}` (iRacing adds `near_pits`), booleans: the reminders and Main's chip (`state["limiter"]`). Absent: no reminders | yes (`mSpeedLimiterAvailable`, `mSpeedLimiter`, `mInRealtime` and `mControl`; not seen live) | yes, when `EngineWarnings` is published (bit 0x10; not on ovals; `IsOnTrack`; not seen live) | yes (on in the pit lane) |
| `in_realtime`, `player_control` | bool, str | The driver in the car (`True`), or at the monitor or in the garage screen (`False`: `model.not_driven` "monitor": no lap counts, the driving calls stop, the garage's calls go on); and who has the player's car: `"player"`, `"ai"` (its laps are not clean: "ai") or `"online"`. Absent: driven live | yes (`mInRealtime`, the player's `mControl`; a replay, `mControl` 3, is a wait instead: `lmu_source.REPLAY`; not seen live) | no (a replay is a wait: `iracing_source.REPLAY`) | no |
| `impact_s`, `impact_force` | float | The last impact's session time and size: the pit log's contact in the lane, and `hits.py`'s kind "damage" (the damage rose with no impact, of any size, in the 5 s before or since, and no tread lost; only the time is used there, not the size). Having the key at all, even as `None`, is what tells `hits.py` the source can say; without it a rise in damage is "contact" as before | yes (`mLastImpactET`, `mLastImpactMagnitude`) | no | with `player_spins`, after a spin |
| `pit_repair_s` | float | Seconds the repair adds to the next stop, **0 included** (0 = nothing to repair, so a finished repair clears the old figure); absent = not known. Used whenever present, before the 11 s a point estimate (Le Mans Ultimate: only above 0; with dents and 0 the dents are counted) | from the web API (the pit estimate's `damage` part, whenever it gives one; not seen live with damage) | yes (`PitRepairLeft`, whenever the build publishes it; not seen live) | yes (5 s a damage point, 0 with none), with `player_spins` |
| `pit_menu_repair_s` | float | The seconds in the pit menu's DAMAGE text ("Repair Body (30s)" = 30.0, "Do Not Repair" = 0.0): the game's repair when its estimate gives no part for it (`stoptime.game_repair_s`) | from the web API (seen live 16 December 2026) | no | no |
| `pit_menu_estimate` | dict | The pit estimate's parts, `{"total", "fuel", "ve", "tires", "damage", "driverSwap"}` (those it gives): the time stood still at the next stop (`stoptime.game_stop`) | from the web API | no | with `game_estimate` |
| `pits_open` | bool | The pits open (false: no undercut or cover is offered) | no | `PitsOpen` | no |
| `pit_opt_repair_s` | float | iRacing's optional repair, 0 included: makes `state["damage"]` non-null when above 0 (`optional_s`); not added to the plans | no | yes (`PitOptRepairLeft`; not seen live) | no |
| `repair_set` | bool or None | The pit menu's DAMAGE item: True = repair, False = "Do Not Repair" (the repair counts as 0; after a hit that took 2% or more of tread, with a damage level above 0, a new set is planned at the raised wear), None = not read | from the web API (always sent, None until read) | no | True, with `player_spins` |
| `incident_points` | int | The player's incident points so far: 2 or more within 3 s open a hit (4 or more: contact), 1 with the car stopped on track a spin | no | yes (`PlayerCarMyIncidentCount`; not seen live) | no |
| `tread_live` | bool | False: the tread is measured only in the pit stall, so `hits.py` claims no tyre loss on track. Absent = measured on track | absent | always False | absent |
| `stream_events` | list of dict | The message stream's lines as events, parsed by slot number with the names dropped (`lmu_source.parse_stream`, through `safe_stream`: a line it cannot read gives none and never fails the poll): `{"kind": "contact" / "damage" / "penalty", "car", "other", "force", "part", "penalty", "s", "et"}` (the keys that kind has). Every car's stops (`stopwatch.FieldStops.stream`) | yes (not seen live) | no | no |
| `standings_fields` | list of str | The field names of `/rest/watch/standings` only, never the values: the stops file's header records what the game offers | from the web API | no | no |

`LmuSource` also sends `game_phase`, `raining`, `track_temp_c`, `ambient_temp_c`
and `wetness` in `extra` (the same figures now go in `Snapshot.weather`), and
`IracingSource` sends `session_state` and `session_flags`; nothing reads them.

### Optional attributes and methods

| Name | What `App` does with it |
|---|---|
| `session_id` | Read after every poll. When it differs from the value seen when the current Engineer was made, the app starts a new Engineer and PitCalls (fresh fuel, tyre, lap, race-length and best-sector records) and republishes the track. Any comparable value. Change it for a new track, session, car, or a restart. Without it, a whole run is one session. |
| `outline_rev` | Read after every poll. When it changes, `/api/track` is rebuilt from `track_outline()` and `track_extra()`. Bump it as a recorded map grows or sector ends are learned. Without it, the track is published once per session. |
| `track_outline()` | **Required** (see above). `[x, y, lap_frac]` rows ordered round the lap. |
| `track_extra()` | A dict merged into `/api/track`. The main page reads `complete` (draw a closed loop) and `sector_ends`. |
| `close()` | `LmuSource` has one to stop its web-API thread. `App` does not call it at present; the thread is a daemon and ends with the process. |
| `follow(orders)` | Called after every update with `Engineer.orders` (`{"stop_lap", "take", "fuel_target"}` or None). Only for a simulated driver. |
| `advise(next_stop, crossover=)` | Called after `follow()` with the state's `next_stop` and `crossover`. Only for a simulated driver: the simulator's team car uses it to stop and swap as the recommended plan says when nothing is locked, and with `follow_calls` the player boxes when the crossover says box. |

### Wiring a new `--source` choice in run.py

`run.py` is the only place that knows which sources exist. For a new game:

1. Add the name and its start-up words to `SOURCES` in `run.py` (today `sim`,
   `lmu`, `iracing`, `auto`); the `--source` choices come from it.
2. Add a branch next to the others that imports the new module and defines
   `make_source()`. Import inside the branch, so one game's code is never loaded
   for another.
3. Spoken calls default to on for every source but `sim`.
4. `restart_after_finish` should stay true for the simulator only.
5. The packaged build defaults to `--source auto`. To have `auto` find the new
   game too, add it to `make_auto()` in `auto_source.py`, with a check that only
   opens the game's shared memory to see whether it is there.

Elsewhere: the Claude link's instructions in `strategist.py` do not name a game;
the page class colours are in `web/index.html`. `packaging/build.ps1` collects
every module in `race_engineer`, so a new module there is included in the build
without changes.

Add a `tests/test_<game>_source.py` that runs the reader against a stand-in for
the game (as `test_lmu_source.py` does with a private memory mapping and a fake
web API), so the tests never need the game.

### Checking a new source against the live game

This is the list the Le Mans Ultimate reader went through on 11 December 2026.
Do it in this order, with the raw-value printout (write one like
`python -m race_engineer.lmu_source`) next to the game's own screens.

**Solo practice, a few laps:**

- [ ] The data layout matches the game's SDK (sizes checked; the reader refuses
      to run on a mismatch).
- [ ] Track name and length, session time left, driver name, class.
- [ ] Fuel, virtual energy and tyre wear, in the garage and on track, with the
      units right (LMU gives energy as a 0..1 fraction and wear as 1.0 = new).
- [ ] Burn per lap looks right (LMU at Watkins Glen in a GT3: about 2.8 L and
      3.0% energy a lap in practice; 2.84 L and 3.02% in the race, from the
      game's own figures).
- [ ] Lap and sector times; laps counted at the line; the out-lap ignored.
- [ ] The recorded map: complete after a lap, not mirrored; sector boundaries in
      the right places.
- [ ] Local yellows light the right sectors (check the order of the game's
      sector flags).
- [ ] A car stopped on track is detected, in the right sector.

**A real race, against the game's results file:**

- [ ] Lap times, position at every lap line, fuel, energy, tread lap by lap,
      laps completed and the finish (LMU: exact, lap times to 0.001 s).
- [ ] The derived figures: burn and wear rates not skewed by the opening lap,
      race length right early and steady to the end, gaps close to the game's,
      the cars ahead and behind current, nothing live-looking after the flag,
      the player's own spin not listed as an incident.
- [ ] The game runs cleanly with the app attached. (With LMU the game's window
      froze twice on the first day, cause not established; the 45-minute race
      later that day ran cleanly with the app attached. See
      [LE-MANS-ULTIMATE.md](LE-MANS-ULTIMATE.md#open-problem-the-games-window-froze-twice).)

**Not yet seen with LMU either**, so check when they come up: a lap-limited
race, a standing start, finishing behind the leader or a lap down, game phase 6
(rFactor 2's full-course yellow: Le Mans Ultimate has no safety car and no
working full-course yellow, so the reader passes it on as lit sectors only),
how big a real hit reads in the last-impact size (not measured, so the app
does not use the size: an impact of any size counts), other classes, gaps in a multi-class race, a real pit stop
(refuel and tyre detection, stop-time estimate with the repair, the pit lane
measured from the stop and saved in the track file, the rejoin calls and "Out
P14", the spoken calls), the new-tyre count going down when a set is fitted, a car without
virtual energy, damage on the car (the pit estimate's repair time and the pit
menu's DAMAGE item with damage to repair, and the hit that caused it).

Then save the race as a fixture and add a replay test (see
[Checking behaviour against a real race](#checking-behaviour-against-a-real-race)).

### Checking the iRacing reader against the live game

The iRacing reader was written without iRacing on the PC, from the public SDK and
from what other open-source tools do. Nothing in it has been seen live. The list
above, adapted for iRacing and with the guesses that need checking (the map's
heading sign, tyre wear only in the pit stall, lap counts at the start, lap times
at the line, the "none" values, replays, team races), is in
[IRACING.md](IRACING.md#checking-it-against-the-live-sim). Run
`python -m race_engineer.iracing_source` next to the sim while going through it.

## Debugging tips

- **What does the reader see?** With Le Mans Ultimate running:

  ```powershell
  python -m race_engineer.lmu_source
  ```

  It first prints the structure sizes it expects, then any waiting message.
  Once a second it prints the shared-memory size, game version, track, session
  and phase, the time and flag values, your car's raw telemetry next to what the
  app makes of it, the recorded map and the web-API values. Ctrl+C stops it. It
  only reads, like the app (shared memory read-only, web API GET only).

  With iRacing, `python -m race_engineer.iracing_source` does the same: the
  mapping size, the variables the reader uses that the sim does not publish,
  then once a second the session, time and flag values, your car's raw values
  next to what the app makes of them, fuel, tyre wear and the map. See
  [IRACING.md](IRACING.md#diagnostic-printout).

- **Is the loop healthy?** `/api/health` shows the last error and any waiting
  message:

  ```powershell
  Invoke-RestMethod http://localhost:8765/api/health
  (Invoke-RestMethod http://localhost:8765/api/state).player
  ```

  If the pages say "Data stopped", the loop is failing and serving the last
  good state: the console window has the traceback (printed once per different
  error), and `/api/health` and the state's `error` key have the message.
  `server_time` in `/api/state` stops changing at the same time.

- **What would Claude see?** `/api/summary`, even with the link off.
- **Lap by lap:** `logs/<track>/<date>-<time>.jsonl`, one JSON line per lap
  after a header line, or `/api/laps` for the session running now.
- **Was a call late, or said with old figures?** The radio log beside it,
  `logs/<track>/<date>-<time>-radio.jsonl`: `python tools/radio_log.py <file>`
  lists the calls said with figures more than 2 s old (`--all` every call), with
  when each was made and said, how long it was held and why it was dropped.
- **Rule the web API in or out:** `--no-web-api`.
- **Hear the calls without the game:** `python run.py --voice on`, or the pit
  screen's "Test voice" button (or the start window's, or the Setup page's).
- **See what the voice would say, without a sound:** set
  `RACE_ENGINEER_VOICE_DRYRUN` to a folder (see
  [Useful ways to start it](#useful-ways-to-start-it)); the WAV files and the
  helper's `lines.txt` land there.
- **Which voice, and why not Piper?** `voice` in `/api/state`: `engine`,
  `helper` (`missing`, `off`, `starting`, `ready`, `failed`), `fallback` and
  `piper_problem`. The start-up message has a "Voice:" line.
- **Talk to the helper by hand** (dry-run, so nothing is heard):

  ```powershell
  $env:RACE_ENGINEER_VOICE_DRYRUN = "C:\temp\voice-out"
  '{"id": 1, "say": "Box this lap.", "speaker": "p254", "speed": 0.85, "urgent": true}' | .venv-voice\Scripts\python.exe -I race_engineer\voice_helper.py --voice-dir voices\en_GB-vctk-medium
  ```

  It prints its `ready` line (with `load_s`), then `queued`, `playing` (with
  `synth_s`, the time to make the line, and `audio_s`) and `done`.
- **Try a state in Python:** drive an `Engineer` with the simulator as in
  [Driving the simulator in a test](#driving-the-simulator-in-a-test) and print
  `state["player"]`, `state["plans"]` or `state["next_stop"]`.
- **Port already in use:** another copy is running. Close it, or use `--port`.

## Building the tester package

The full steps, and how to publish a release, are in
[PACKAGING.md](PACKAGING.md). In short:

```powershell
python -m pip install --user pyinstaller        # once, on the build PC only
powershell -ExecutionPolicy Bypass -File packaging\build.ps1               # runs the tests first
powershell -ExecutionPolicy Bypass -File packaging\build.ps1 -SkipTests
powershell -ExecutionPolicy Bypass -File packaging\build.ps1 -NoVoice      # Windows voice only, about 8.5 MB
```

It uses the Python 3.13 in `%LOCALAPPDATA%\Programs\Python\Python313\` if it is
there, else `python` on the PATH. It makes `dist\RaceEngineer\` and
`dist\RaceEngineer-<version>.zip` (about 100 MB with the voice, 73 MB of it the
voice): a PyInstaller one-folder build with `RaceEngineer.exe`, the web
pages, `READ ME.txt`, `Demo race (no game needed).bat`,
`Set up Claude link.bat`, the recorded track maps,
`THIRD-PARTY-NOTICES.txt` and `licences\`, a `version.txt`, and the voice
program `voice\RaceEngineerVoice.exe` with the voice in
`voice\en_GB-vctk-medium\` (built by `.venv-voice`'s Python, which
`build.ps1` sets up with `tools\setup_voice.py` if it is missing). The build
checks the voice program says one line in dry-run with sherpa-onnx 1.13.8. Testers need nothing installed. Double-clicked, the exe
starts with `--source auto` (whichever game is running) and `--lan`, keeps `logs\` and `tracks\` next to
itself, and keeps its window open on an error. The version comes from
`race_engineer/__init__.py`.

The Claude link is in the build since 0.5.0: `build.ps1` packs `anthropic`
2.20.0 and the packages it uses into `RaceEngineer.exe`, after
`packaging\claude_packages.py check` has made sure the build Python has exactly
the pinned versions (the ones credited in `THIRD-PARTY-NOTICES.txt`), and
checks afterwards that each was packed. Install them on the build PC with
`python -m pip install anthropic==2.20.0`. The speech engine is left out of
`RaceEngineer.exe` by name (`sherpa_onnx`, `onnx`, `numpy`), and the voice
program leaves out `anthropic`. See [PACKAGING.md](PACKAGING.md).
