# Changelog

All notable changes to this project are written down here.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and
version numbers follow [Semantic Versioning](https://semver.org/spec/v2.0.0.html).
While the version starts with 0, anything can still change between versions.

## [Unreleased]

### Added

- MIT licence (`LICENSE`). The tester zip carries it as `LICENSE.txt`.
- **iRacing reader** (`--source iracing`). Reads iRacing's shared memory
  read-only, from the public SDK layout, and refuses to run on a layout it does
  not know. **Not yet checked in the real sim**: iRacing was not available, so it
  is tested against a stand-in that writes the SDK layout, including a whole
  simulated race read back through it. Details in
  [docs/IRACING.md](docs/IRACING.md).
  - iRacing measures tyre wear in the pits only, so with iRacing the app shows
    the last measured tread and never a wear rate: no tyre warnings, and no tyre
    words in the box call.
  - iRacing has no virtual energy: fuel alone decides the stops.
  - The map is recorded from one clean lap of your own car and saved as
    `tracks/iracing-<track>.json`, apart from Le Mans Ultimate's maps. Other cars
    are drawn on it by how far round the lap they are.
  - Your own sector times are timed by the app; other cars have none.
  - The pace car and spectators are left out; replays show "Replay playing.
    Waiting for live driving."
  - `python -m race_engineer.iracing_source` prints the raw sim values next to
    what the app makes of them.
- `--source auto`: uses whichever game is running, Le Mans Ultimate or iRacing,
  and switches when that game goes. The packaged app now starts with it.
- Page colours for iRacing's GTP, GT3, GT4 and TCR classes.
- `docs/IRACING.md`: how the iRacing reader works and the list to check in the
  real sim.

### Changed

- The packaged app's default source is now `auto` instead of `lmu`. Spoken
  calls are on by default for `iracing` and `auto`, as for `lmu`.
- The Claude link's instructions no longer name Le Mans Ultimate.

## [0.2.0] - 2026-12-11

The first version that follows the real game. Set up on the sim PC, checked in
solo practice at Watkins Glen and in one 45-minute race (30 GT3 cars, 24 laps, no
pit stops), and fixed from what that race showed.

### Added

- **Le Mans Ultimate reader** (`--source lmu`). Reads the game's own shared memory
  (`LMU_Data`) read-only, using the layout in the SDK headers the game ships. It
  never writes to the game and never takes its lock. It refuses to run if the
  memory is smaller than the layout expects (a sign that a game update changed
  it).
- Plain waiting messages until there is data: waiting for the game, for a
  session, or for telemetry from your car. Fresh fuel, tyre and lap records
  whenever the track, session or car changes.
- Track maps recorded from the cars' positions as they go round, saved in
  `tracks/` and reused next time. Real sector boundaries are learned the same
  way. `--tracks` sets the folder.
- Extras from the game's local web API (port 6397), GET requests only: new tyres
  left in the allocation, the game's own refuelling, energy and tyre-change
  rates, and how long the stop set in the pit menu would take. Falls back to
  `--tyre-sets` and assumed pit times when it does not answer. `--no-web-api`
  turns it off.
- Car numbers taken from the entry name, which is the number on the car.
- A tyre the game reports with no tread left is shown as failed, with a spoken
  call to pit.
- `python -m race_engineer.lmu_source` prints the raw game values next to what the
  app makes of them.
- **Pit screen** (`/pit`): one big instruction for driving, laps left on fuel,
  energy and tyres, and large buttons to lock a plan.
- **Spoken pit calls** through Windows' own voice on the PC running the app:
  "Box in 3 laps.", "Box next lap.", "Box this lap." with what to take, "Box, box.
  Box this lap." three-quarters of the way round the in-lap, "Box now. Not enough
  fuel to complete another lap." when the car cannot do another lap (a plan
  locked or not), and tyre warnings. `--voice on|off`; a voice switch and "Test
  voice" button on the pit screen.
- "Data stopped: <error>" on both pages when the app's loop hits an error. The
  last good state stays on screen, the state carries an `error` key, and the
  console prints each different error once.
- Lap shape: how much of the lap time each part of the lap takes, learned as you
  drive. Gaps and race length use it.
- Start-up message prints the address other PCs should use, and the main page
  shows it (`/api/info`).
- Options `--tracks`, `--no-web-api`, `--voice`, `--no-lan` and `--version`.
- A version number in the code (`__version__` in `race_engineer/__init__.py`),
  shown at start-up and by `--version`.
- **Packaged build for testers**: `packaging/build.ps1` makes
  `dist/RaceEngineer-<version>.zip` (about 8 MB) with PyInstaller. Double-click
  `RaceEngineer.exe` to follow the live game with `--lan` on; logs and track maps
  are kept next to the exe; the window stays open on an error; a demo `.bat`
  and a "READ ME.txt" for testers are included. See
  [docs/PACKAGING.md](docs/PACKAGING.md).

### Changed

- Speeds are shown in mph.
- The recommended plan is no longer simply the lowest estimated time cost.
  Plans within 10 seconds of the cheapest count as a tie and the one that stops
  latest wins; "Pit now" is not recommended while waiting a lap would cost next
  to nothing; a plan that runs a set of tyres until it fails is not recommended
  if another plan avoids it.
- Plans now keep 0.15 of a lap of fuel and energy in hand when they choose the
  stop lap, because burn varies by about 2% from lap to lap. A stop can come a
  lap earlier than before.
- The most stops a plan may have now grows with the race (12, or the laps to
  the finish plus 2 if that is more), so a 24-hour race gets plans.
- Gaps to the cars ahead and behind now use each car's own pace and the lap
  shape, instead of distance and your own lap time. The cars named ahead and
  behind are worked out live, not once a lap. An unknown gap shows as a dash.
- Race length now uses a time-true lap shape, the class's best lap before your
  own, and the leader's position, and holds its answer instead of flipping.
- A second copy started on the same port now stops with a plain message ("Is the
  race engineer already running?") instead of sharing the port. On Windows the
  port is now taken exclusively.
- The Claude link reports "not included in this build" in the packaged app, and
  the build leaves it out by name (`--exclude-module anthropic`).

### Fixed

All found in the 11 December race and covered by `tests/test_race_replay.py`,
which replays it. Not yet seen in a second real race.

- The opening lap (formation running plus a crash) was counted in fuel and wear
  rates: range read up to 5.6 laps short for six laps, and rear-right wear read
  7.7% a lap against a real 0.55%. The opening lap, laps under a full-course
  yellow and laps with pit time no longer count, a single freak lap cannot move
  a rate, and tyre wear needs two whole laps.
- Race length was 4 laps short on lap 2 and flipped between 24 and 25 laps four
  times in the last minute.
- Gaps were up to 10 s out, and the leader gap read 0.0 on lap 1.
- After the flag the app showed "lap 25" and then a full tank. It now freezes at
  the line and shows "Finished: 24 laps".
- Your own spin was listed as an incident.

Also fixed before release, found by checking the code and by tests, not in a
race:

- "Box now" was only called for a locked plan. Now, with no plan locked and not
  enough fuel or energy to reach the line again, the voice says "Box now. Not
  enough fuel to complete another lap." ("energy" when that runs out first),
  and both screens show "BOX NOW".
- "BOX NOW" no longer has "then to the finish" under it, and the main page's
  headline says what the pit screen's big call says, in the same order (a
  failed tyre first, then "BOX NOW").
- The pit screen's "Save fuel" instruction no longer disappears once you are on
  the target: the plan still needs the saving.
- The fuel sums no longer crash when there is an energy rate but no fuel rate
  yet.
- No tyre warning when the race ends before the tyre reaches the wear limit. A
  failed tyre is still called at once.
- The spoken litres round as the pit screen shows them (halves up): "Fuel, 3
  litres." for 2.5 L, "Fuel, 1 litre." for one, and "No fuel." when it rounds to
  nothing. The pit screen and the main screen say "No fuel" then too.
- "Last call:" on the pit screen is cleared when a new session starts. The voice
  on/off setting is kept.
- A lap count that goes back within a session (a bad reading) no longer logs laps
  twice: the app keeps the highest count seen until the session changes.
- An error on the very first read no longer stops the app before the web server
  starts: it is shown as "Data stopped", and the app keeps trying.
- A reading without your car in it no longer stops the data: the last good
  state stays, with "Waiting for your car's data".
- A lap position that is not a number (NaN) is replaced by the car's last good
  one, so it never reaches the sums or the pages.

### Known issues

- The game's window froze twice on 11 December with the app attached. The cause
  is not established. A later 45-minute race ran cleanly with the app attached.
  See [docs/LE-MANS-ULTIMATE.md](docs/LE-MANS-ULTIMATE.md).
- No real pit stop has been seen yet. The 32 s pit-lane time is an assumption.
- The Claude link has never been run against the real API.
- Four design questions are still open: a cheaper "Pit now" can interrupt the
  countdown when no plan is locked; a countdown that is withdrawn is not
  cancelled aloud; gaps use the pace of the car behind, not the car ahead as
  the game does; gaps on lap 2 swing more than the game's. See
  [docs/STRATEGY.md](docs/STRATEGY.md#known-limits).

## [0.1.0] - before 2026-12-11

The first version, simulator only. It existed before the app was set up on the
sim PC on 2026-12-11; its exact date was not recorded. It had no version number
in the code: "0.1.0" is the name given to it afterwards.

### Added

- Built-in simulated multiclass race that stands in for the game, including cars
  that stop on track, at `--speed` times real time (20 by default) and
  `--race-minutes` long (120 by default).
- Web server on port 8765 (`--port`) and the full-screen page (`/`): track map
  with incident locations, fuel and virtual energy, tyre wear and sets left,
  timing.
- Fuel, energy and tyre-wear rate tracking.
- Plan A/B/C pit strategy with an estimated time cost for each. The plan with
  the lowest estimated time cost was recommended.
- Locking a plan, with a countdown banner that turns amber with "BOX THIS LAP"
  and shows fuel to add, energy target and tyres. "Unlock plan" clears it.
- Lap-by-lap logs in `logs/<track>/` (`--logs`).
- Review page (`/review`): every logged lap per track.
- Optional Claude link: with the `anthropic` package and Claude API credentials
  (an API key in `ANTHROPIC_API_KEY`, or a browser sign-in with Anthropic's
  `ant` tool), Claude picks between the calculated plans and explains why.
  Without it the app shows the calculated recommendation. `--no-claude`
  switches it off. Never run against the real API.
- `--lan` for opening the pages from another device, and `--tyre-sets` (4 by
  default, 0 = unlimited).
- `--source lmu`, but the game reader was only a placeholder.
- 23 automated tests (unittest).

[Unreleased]: ../../compare/v0.2.0...HEAD
[0.2.0]: ../../releases/tag/v0.2.0
