# iRacing: how the app reads the sim

This page covers everything specific to iRacing: how the sim's data is read,
how each value the app needs is worked out, the quirks and how they are handled,
and what still has to be checked in the real sim. For setting up and using the
app, see the [user manual](USER-MANUAL.md) and the [README](../README.md). For the same page about the other game, see
[LE-MANS-ULTIMATE.md](LE-MANS-ULTIMATE.md).

**Nothing on this page has been seen in the real sim yet.** iRacing was not
installed on the PC the reader was written on (December 2026). The reader was
built from the public iRacing SDK layout and from what other open-source tools
do, and it is tested against a stand-in that writes that layout (see
[What has been checked](#what-has-been-checked)). Treat every iRacing figure as
unconfirmed until the [live checklist](#checking-it-against-the-live-sim) has
been done.

In short: the app reads iRacing's shared memory, read-only. Nothing is
installed into the sim, nothing in the sim is changed, and none of the SDK's
"broadcast" messages (which change things in the sim) are ever sent.

## Contents

- [Start it with iRacing](#start-it-with-iracing)
- [How the shared memory is read](#how-the-shared-memory-is-read)
- [What the app takes from iRacing](#what-the-app-takes-from-iracing)
- [Quirks and how they are handled](#quirks-and-how-they-are-handled)
- [Track maps](#track-maps)
- [What the app does without](#what-the-app-does-without)
- [What has been checked](#what-has-been-checked)
- [Checking it against the live sim](#checking-it-against-the-live-sim)
- [Diagnostic printout](#diagnostic-printout)
- [Waiting messages](#waiting-messages)
- [--source auto](#--source-auto)

## Start it with iRacing

From the source folder:

```powershell
python run.py --source iracing --lan
```

or, to use whichever game is running:

```powershell
python run.py --source auto --lan
```

The packaged build (`RaceEngineer.exe`) starts with `--source auto` when you
double-click it, so it finds iRacing on its own.

Start the app before or after the sim. Until there is data, the screen says
what it is waiting for (see [Waiting messages](#waiting-messages)). The first
line of the start-up window names the source, for example
`Race engineer 0.6.0 (live iRacing)`, or with `auto`
`Race engineer 0.6.0 (live Le Mans Ultimate or iRacing, whichever is running)`.

iRacing needs no setting switched on: the SDK documents its shared memory as
published whenever the sim is running. (Not yet seen here.)

## How the shared memory is read

The reader is `race_engineer/iracing_source.py`.

| Question | Answer |
|---|---|
| What is read? | The mapping named `Local\IRSDKMemMapFileName`. It holds a 112-byte header, a list of variable headers (144 bytes each), up to four telemetry rows that the sim writes in turn, and the session text (YAML: track, sessions, drivers, sector splits). |
| Where does the layout come from? | The public iRacing SDK (`irsdk_defines.h` and `irsdk_utils.cpp`), as copied in open-source projects: [pyirsdk](https://github.com/kutu/pyirsdk), [iRon](https://github.com/lespalt/iRon), [SIMRacingApps](https://github.com/SIMRacingApps/SIMRacingApps) and the [iracing-telem](https://docs.rs/iracing-telem) crate. |
| How often is it read? | About ten times a second. Each read opens the mapping, copies what it needs and closes it again, so the app never keeps a closed sim's memory alive. |
| Can it write to the sim? | No. The mapping is opened read-only (`OpenFileMappingW` with read access only). Python's `mmap` with a tag name is never used, because that would create an empty mapping when the sim is not running. |
| How are variables found? | By name, never by position, because the list changes between iRacing builds. A variable the sim does not publish reads as "missing" and the value it feeds is left out. Nine are required (`SessionTime`, `SessionNum`, `SessionState`, `SessionFlags`, `PlayerCarIdx`, `FuelLevel`, `CarIdxLapCompleted`, `CarIdxLapDistPct`, `CarIdxTrackSurface`). |
| How does it get a whole row? | It takes the row with the highest tick, copies it, then reads the tick again. If the tick moved (or, on newer SDK builds, the "tick being written" field says the row is being rewritten), the copy is thrown away. Two tries on the newest row, then the row before it. If every try fails, the last snapshot stays on screen. |
| How often is the session text read? | Only when its counter in the header changes. If the counter changes while the text is being copied, it is copied again (up to three times); if it never settles, the last good text is kept. |
| What if the layout has changed? | The reader checks the SDK version (2), that the header, every row and every variable lie inside the mapping, and that the required variables are there. On a mismatch it refuses to run and says so (see [Waiting messages](#waiting-messages)). |
| What if the sim restarts? | When the tick goes back, the variable list and session text are read again from scratch. |

### The session text

iRacing's session text is not strict YAML (names with `:` or apostrophes are not
quoted), so it is read by a small, tolerant reader in the same file, not a YAML
library:

- a value runs from after the first `": "` to the end of the line, so `:`, `#`,
  apostrophes and backslashes are kept (`TimeOfDay: 8:13 am`, `Sean O'Brien`);
- one pair of outer quotes is removed; nothing else is unescaped;
- indents of 1, 2 or 3 spaces, list dashes at the same column as their key, and
  Windows line ends all work; `---` and `...` lines are skipped;
- only `WeekendInfo`, `SessionInfo`, `DriverInfo`, `SplitTimeInfo` and
  `QualifyResultsInfo` (the grid) are read (the car setup that follows is long
  and not needed);
- the text is UTF-8 when it says so at the top, otherwise Windows-1252, with the
  five bytes that code page has no letter for read as spaces (as pyirsdk does);
- numbers with units are read from the start of the value (`5.43 km` is 5.43;
  `unlimited` is no number).

### After an iRacing update

1. Run the [diagnostic printout](#diagnostic-printout). If the layout is
   refused, it prints the reason.
2. Compare the SDK's `irsdk_defines.h` with the constants at the top of
   `iracing_source.py` and update them.
3. If "used and missing" lists a variable the reader needs, find its new name.
4. Run the tests (`python -m unittest discover tests`) and check the printout
   again in the sim.

## What the app takes from iRacing

Your car is the one `PlayerCarIdx` names (or `DriverCarIdx` in the session
text). Every per-car value comes from the `CarIdx...` arrays at that car's index.

### Session and timing

| Snapshot field | From iRacing | Notes |
|---|---|---|
| `track_name` | `TrackDisplayName` (or `TrackName`) plus `TrackConfigName`, from the session text | The layout name is added unless it is already in the track name. Kept the same between sessions, because the log folder and the saved map are named after it. |
| `track_length_m` | `TrackLength` in the session text (`5.43 km`) | Miles and metres are read too. If it is missing: `LapDist` / `LapDistPct`, once the car is over a fifth of the way round. |
| `elapsed_s` | `SessionTime` | Never goes back within a session: a small step back is held at the last value; a step back of more than 5 s is a new session. A row whose `SessionTime` is not a number is treated as no new row. |
| `time_left_s` | `SessionTimeRemain` | See [Time left](#time-left) below. |
| `finished` | `SessionState` 5 (checkered) or later, or the checkered flag bit in `SessionFlags` | A race: at once (the leader has the flag). Practice, qualifying and warm-up: only once the lap you are on as the clock runs out is finished at the line, or you are in the pits, or at the cool-down (`SessionState` 6): see [The end of practice and qualifying](#the-end-of-practice-and-qualifying). |
| `extra["clock_lap"]`, `extra["clock_lap_done"]` | `SessionState`, the checkered bit, your lap count | Outside a race, as Le Mans Ultimate's: `clock_lap` while the lap after the clock is driven, `clock_lap_done` (and `player_finished`) from the update that crossed the line with it (`lapcount.ClockLap`). Always False in a race. **Not yet seen live.** |
| `extra["white_flag"]`, `extra["race_end_laps"]` | The `white` bit (0x2) of `SessionFlags`; the leader's lap count | A race: the white flag (the last lap), and once it has been shown the leader's laps at the flag (None before). For the race length: see [Timed races: the white flag](#timed-races-the-white-flag). False and None outside a race. **Not yet seen live.** |
| `extra["grid_order"]` | `QualifyResultsInfo` in the session text, `CarIdxLap` | True while a race's places are the grid (until the leader starts lap 1): see [Places](#places). **Not yet seen live.** |
| `extra["session"]` | `SessionType` (or `SessionName`) of the session `SessionNum` names | Le Mans Ultimate's numbering, which the app uses: a race or heat is 10, warmup 9, qualifying 5, practice 1, anything else (testing) 0. |
| `extra["lone_qualify"]` | `SessionType` "Lone Qualify" | True in Lone Qualify (still session 5, qualifying): you are alone on the track. The other cars are still in the telemetry (iRacing shares it since 2024 Season 4), but on their own track, so no call is made about any of them: no faster car behind, no slower class ahead, no blue flag, no "Clear." and no fight or pack holding a call, no stopped or slow car ahead, and no incident logged. They stay in the standings (see [Cars that come and go](#cars-that-come-and-go)). The idea comes from [CrewChief V4](https://gitlab.com/mr_belowski/CrewChiefV4) (MIT licence), which keeps its multi-class, pit-exit traffic, yellow and stopped-car calls out of Lone Qualify; our code is our own. **Not yet seen live.** |
| `extra["not_driving"]` | `IsReplayPlaying`, `IsOnTrack` with your car's `CarIdxTrackSurface`, `TeamRacing` | Why you are not driving your car now, or None: "replay" (a replay playing, at live time too: watching the race from outside the car, or the app started during a replay), "team-mate" (a team race, and your car in the world with `IsOnTrack` false for a second: a team-mate's stint), "not in car" (the same outside a team race). Then `extra["in_realtime"]` is False, as at Le Mans Ultimate's monitor: see [Not driving the car](#not-driving-the-car). **Not yet seen live.** |
| `extra["no_racing"]` | `SessionState` | In a race, true until 15 s after `SessionState` first reaches 4 (racing), as with Le Mans Ultimate. Never set in practice or qualifying. |
| `extra["sector_ends"]` | `SplitTimeInfo` sector starts | With three sectors, the starts of sectors 2 and 3. With more, the two split points nearest a third and two thirds of the lap. Saved with the map. |
| `extra["session_state"]`, `extra["session_flags"]` | `SessionState`, `SessionFlags` | Sent for checking; nothing in the app reads them. |

#### Time left

- `SessionTimeRemain` is the clock. A value of 604,800 s (one week, or within
  1,000 s of it) is iRacing's "no time limit": the app then has no clock.
- Before the green flag (`SessionState` below 4) it is said to be -1. The app
  then uses the whole session length from the session text.
- Once racing, a value below 0 means the clock has run out: it reads 0.
- iRacing may set the clock going again at the white flag (to let slower
  classes finish) or once it reaches 0 (CrewChief V4 notes both). From the
  white flag, or from the clock run out after it was seen running, the app
  holds the clock to when it was to run out as last read running (so a clock
  set going again on the very update the white flag comes out is held too): a
  clock set going again adds nothing (the -1 iRacing may send for a moment as
  the race goes green is not "run out"). **Not yet seen live.**
- If a build has no `SessionTimeRemain`, the session length from the session
  text minus `SessionTime` is used.
- Lap limit (races only): `SessionLapsTotal`, or `SessionLaps` from the session
  text, when it is above 0 and below 32,000 (32,767 is iRacing's "no lap
  limit"). It is sent as `extra["max_laps"]`. With the clock it also says when
  the last 3 laps of a race begin: the radio's quiet end of the race
  (`radio.end_laps`; see [STRATEGY.md](STRATEGY.md#the-last-laps-the-quiet-end-of-the-race)).
- With a lap limit, `time_left_s` is the leader's laps left times the leader's
  best lap (or last lap, or the class's estimated lap time from the session
  text), or the clock if that is shorter, as `LmuSource` does. The clock alone
  is sent as `extra["clock_left_s"]` (None when there is no clock or it has run
  out).
- Practice or testing with no time limit sends `time_left_s` 0, as Le Mans
  Ultimate does with no clock. Plans then show no stop needed.

#### Timed races: the white flag

iRacing ends a timed race at the leader's first crossing of the line after the
**white flag**, and it shows the white flag at a crossing from the leader's
predicted lap time. So the race can run a lap past the first crossing after
the clock: the leader crosses with a little more time left than its predicted
lap, gets no white flag, runs a slower lap, and the clock runs out on it; that
next crossing is the white flag, not the finish. CrewChief V4 found this
(its fuel sums add 10 s for it; iRacing does not publish the rule). The app:

- reads the `white` bit (0x2) of `SessionFlags` (`extra["white_flag"]`). Once
  it is out, the leader is on the last lap: its laps at the flag are sent
  (`extra["race_end_laps"]`; a leader over the line whose lap count is not up
  yet, or still in the last tenth of the lap as the flag is first seen, is on
  the lap after: the flag is shown at the line, and a lap too many is put right
  by the chequered flag, where a lap too few would end the race a lap early)
  and the race length takes them as a fact, as a lap limit is, the clock no
  longer counting;
- until then, never takes the race as over because the clock has run out and
  the leader has crossed the line: with no white flag shown, at least one more
  lap follows the one the leader is on;
- gives the clock 10 s more in the held race length and the most laps the race
  can still run (not in the plain forecast), so the extra lap is in the fuel to
  the end and the laps left as soon as it could come.

The chequered flag (`SessionState` 5 or the checkered bit) is the finish, as
before. Le Mans Ultimate and the demo race are as they were: their timed races
end at the leader's first crossing after the clock. **Not yet seen live.**

### Every car

| CarSnap field | From iRacing | Notes |
|---|---|---|
| `id` | The car index | |
| `number` | `CarNumber` in the session text | Kept as text, so leading zeros stay ("007"). |
| `driver` | `UserName`; `TeamName` in team races (`TeamRacing` 1) | |
| `cls` | `CarClassShortName`, one name for each `CarClassID` | See [Classes](#classes). |
| `laps` | `CarIdxLapCompleted` | -1 (on the grid, or not started) reads as 0. |
| `lap_frac` | `CarIdxLapDistPct` | See [Laps at the line](#laps-at-the-line). |
| `place` | See [Places](#places) | Always 1..N, no two the same. |
| `x`, `y` | The recorded map, at the car's lap fraction | iRacing gives no position for other cars. (0, 0) until the map exists. See [Track maps](#track-maps). |
| `speed_kph` | Your car: `Speed` (m/s). Others: how fast their lap distance grows, over about 0.5 s | iRacing gives speed for your car only. A speed no car can do, over 110 m/s or below -20 m/s (`SPEED_MAX_MS`, `SPEED_MIN_MS`: CrewChief V4's limits), is never used: the car keeps its last good speed. See [Speed spikes](#speed-spikes). |
| `in_pit` | `CarIdxOnPitRoad` (and `OnPitRoad` for your car), or `CarIdxTrackSurface` in the pit stall, or not in the world | |
| `pit_stops` | Counted by the reader | One each time the car goes onto pit road. A drive-through counts; leaving the garage does not. A lap on pit road, or with this count going up, has no closing rate to that car (a stop is not pace). |
| `last_lap_s` | `CarIdxLastLapTime` | See [Lap times](#lap-times). |
| `best_lap_s` | `CarIdxBestLapTime` | None when 0, below 0 or not a number. |
| `last_sectors` | Your car only, timed by the reader | See [Sector times](#sector-times). |
| `cur_sectors` | Your car only, timed by the reader | Sectors 1 and 2 of the lap in progress, each as it is done; None until sector 1 is. See [Sector times](#sector-times). |
| `extra["lap_invalid"]` | Not sent | iRacing gives no lap-invalid flag the reader can use (`LapDelta..._OK` only says a delta exists). The reader's own reading is `lap_counts` below. |
| `extra["lap_invalid_why"]` | What marked your lap in `lap_counts` | `{"lap": [...], "last": [...]}`: `off_track` (`PlayerTrackSurface`), `incident_1x` (a 1x), for the lap in progress and the lap completed last; the lap log's `invalid_from` takes them. |
| `lap_start_s` | Timed by the reader at each crossing | The first lap of a race starts at the green flag. |
| `compound`, `compound_from` | `CarIdxTireCompound`, an index named through your car's `DriverTires` list in the session text | Cars of your model (`CarPath`): `game`. Other models in your class: `mapped`, a guess (the lists usually run dry first, Wet last), shown in grey italics. Other classes: not named (their lists differ); the app works their tyres out from when they pit. |
| `pit_detail` | `CarIdxTrackSurface` (in the pit stall, or not in the world: the garage), `UserName`, `CarIsAI` | For judging each stop (see [STRATEGY.md](STRATEGY.md#every-cars-stops)): `in_stall`, `garage`, `driver_key` (a short salted code made from the name and held in memory only, never the name; in a team car its change starts that car's pace laps again, `rivallaps.py`), `control` (player, AI or online). iRacing gives no other car's fuel, tyre wear, dents or service, and its crew fills and changes tyres at the same time, so every verdict on another car's stop is a guess, worked out from the time stood and the laps since its last fill, and a long fill hides a tyre change (tyres not known). |
| `lap_counts`, `last_lap_counts` | Inferred from `PlayerTrackSurface` (your car) and `CarIdxTrackSurface` (every car) | Whether a lap counts for pace (Le Mans Ultimate's `mCountLapFlag`). iRacing gives no such flag for any car, so the reader infers one: a lap on which the car is seen off the track (surface 0, OffTrack: all four wheels off) is a lap that does not count for pace. Your car: one reading of `PlayerTrackSurface` (else its `CarIdxTrackSurface`); another car: two readings in a row, as its position comes over the network and one stray reading is not an off. Not judged in the pit lane or out of the world. `lap_counts` is False from the off to the line and `last_lap_counts` False for that lap at the line; otherwise both are None (never True: iRacing itself says nothing). Such a lap is left out of pace, best laps, sector bests, the practice data run and the car book exactly as a lap Le Mans Ultimate does not count, and the lap log says `invalid_from` `off_track`. Your lap is also marked by a 1x: `PlayerCarMyIncidentCount` up by exactly 1 (iRacing's four wheels off; 2x and 4x are a loss of control or contact, not a cut), as [CrewChief V4](https://gitlab.com/mr_belowski/CrewChiefV4) (MIT licence) marks the lap invalid; the lap log says `incident_1x`. Not on the out-lap (a lap with any time on pit road or out of the world), not before a race's green flag (the grid, the pace laps), not while you are not driving (the count is read afresh when you are back), and a 1x within 3 s after the line, with the car seen off the track on the lap before and not since, is that off's, counted a moment late. A best lap iRacing gives (`CarIdxBestLapTime`) that is a lap so marked is replaced by your best before it or the laps seen not marked. iRacing itself still counts such a lap in a race (it gives incident points instead), and a cut that keeps two wheels on the track still counts. **Not yet seen live.** |
| `est_frac` | `CarIdxEstTime` over the car's class `CarClassEstLapTime` | Where the car is in the lap's time (0 to 1), from iRacing's own estimate. Sent only for a car in the world whose estimate is from 0 to 1.05 times its class lap (just over is taken as the line) and within a quarter of a lap of its `CarIdxLapDistPct` (across the line the two can disagree for an update); None otherwise, or when the build does not publish `CarIdxEstTime`. Used for the gaps in seconds until the app's lap profile has a lap of its own (the first lap of a race, after a reset): see [STRATEGY.md](STRATEGY.md#gaps-and-rivals). **Not yet seen live.** |
| `behind_leader`, `behind_next` | Not sent | The game's own timing gaps, used in a Le Mans Ultimate race. iRacing's `CarIdxF2Time` (the time behind the leader in a race, the best lap otherwise) is not read: [CrewChief V4](https://gitlab.com/mr_belowski/CrewChiefV4) never uses a game gap for iRacing either, and it has not been checked live here. So iRacing's gaps in a race stay the app's own, from each car's pace and the lap shape. In practice, qualifying and warm-up they are the differences in best laps (`best_lap_s`), as in Le Mans Ultimate (see [STRATEGY.md](STRATEGY.md#gaps-and-rivals)). |
| `off_track`, `side` | `CarIdxTrackSurface` 0 (OffTrack); no side | For the stopped or slow car call (`hazards.py`): "Stopped car ahead, off track." iRacing gives no side for another car, so `side` is None and the call never says left or right. `pit_detail["approaching_pits"]` (surface 2) keeps a car slowing for the pits from being called slow. **Not yet seen live.** |

#### Classes

| iRacing says (`CarClassShortName`, any case, " class" removed) | Shown as |
|---|---|
| gtp, lmdh, hypercar | GTP |
| lmp2 | LMP2 |
| lmp3 | LMP3 |
| gt3, gtd | GT3 |
| gte, gtlm | GTE |
| gt4 | GT4 |
| tcr | TCR |

iRacing's own names are kept (GTP, GT3), because those are what an iRacing
driver knows. On the main page GTP has the Hypercar colour and GT3 the LMGT3
colour; GT4 and TCR have colours of their own. Any other name is shown as iRacing
gives it, with grey cars on the map. The short name is often empty in AI and
hosted sessions: then a class word in the car's name ("Porsche 911 GT3 R" is
GT3), then "Class" and iRacing's class number.

A class is iRacing's class (`CarClassID`), named once for all its cars
(`iracing_source.class_names`): the first short name one of its cars has,
else a class word in one of its cars' names, else "Class" and the number.
Before, each car was named on its own, so with the short names empty one
class could split ("Porsche 911 GT3 R" in GT3, "Chevrolet Corvette Z06
GT3.R", with no plain "GT3" word, in a class of its own), and that gave wrong
class places, class best laps and traffic calls. Two class numbers never
share a name either: if two map to the same name (GTD and GT3 are both
"GT3"), your class keeps it (else the lower number) and the other takes its
own short name as iRacing gives it ("GTD"), or "Class" and its number. A
session with one class (`WeekendInfo` `NumCarClasses` 1) is one class, every
car in yours. The grid, the class places and the class speeds
(`CarClassRelSpeed`, `CarClassEstLapTime`) all go by these names. The idea
comes from [CrewChief V4](https://gitlab.com/mr_belowski/CrewChiefV4) (MIT licence), which keys its classes by
`CarClassID` and reads `NumCarClasses`; our code is our own. **Not yet seen
live.**

The traffic calls use these classes in iRacing too: a faster class closing
from behind, and, driving a GTP or an LMP2, the slower classes ahead ("GT3s
ahead, two cars, 3 seconds.", once per group; see the user manual's
[Slower classes ahead](USER-MANUAL.md#slower-classes-ahead)). Which classes are
slower comes from `CarClassRelSpeed` first (when the classes' figures differ),
then the session's best laps, then `CarClassEstLapTime`: early in a session,
with no laps yet and no relative speed published, the classes' estimated laps
alone say which is slower, as CrewChief V4 takes the estimate for a class's
pace (tested with a GTP on 95 s against GT3s on 110 s). A car is stopped (never called)
when its `speed_kph` above, from how fast its lap distance grows, is under 11
mph; a car on pit road or out of the race (`ReasonOutStr`) is never called
either. In Lone Qualify none of these calls is made, nor the blue flag, and
the traffic box shows no car (`state["traffic"]["quiet"]` "lone qualify"): the
other cars are on their own track.

A car of your own class a lap or more up that comes up behind you to lap you
is called once in a race, 4 to 0.6 seconds behind ("Class leader behind, car
#7, 2 seconds. He's lapping you.", "Car #7 behind, a lap up, 2 seconds. He's
lapping you."; see the user manual's
[A car of your class lapping you](USER-MANUAL.md#a-car-of-your-class-lapping-you)),
from each car's completed laps and `CarIdxLapDistPct`, at most once per car
every 4 minutes. Never with either car on pit road, under a full-course
yellow, in practice, qualifying or Lone Qualify.
**Not yet seen live:** the call in a real race.

A stopped or slow car on the road ahead is said in iRacing too
("Stopped car ahead, off track.", "Slow car ahead."; see the user manual's
[Stopped or slow car ahead](USER-MANUAL.md#stopped-or-slow-car-ahead)), from
every car's lap distance and its speed as above, and `CarIdxTrackSurface` for
off the track. Never in Lone Qualify; under a caution only a stopped car is
said, never a slow one. **Not yet seen live.**

### A local yellow ahead: a car off the track

iRacing gives no place for a local yellow: only your own flag, shown near the
incident. So Le Mans Ultimate's "Yellow in sector two." (its sector flags) is
not said with iRacing, and the yellow ahead is worked out from the cars, as
[CrewChief V4](https://gitlab.com/mr_belowski/CrewChiefV4) (MIT licence) does
with its "improvised incident calling" (a car stopped ahead within 1000 m, not
on ovals, not under a caution) and its reading of `CarIdxTrackSurface` (a car
not on the track is off the road); our code is our own (`yellows.CarsOffAhead`,
`yellows.OffAheadWatch`, `state["off_ahead"]`):

- A car off the track: `CarIdxTrackSurface` 0 (OffTrack) and slower than 37
  mph (60 km/h), both for a second without a break: a car running wide at
  speed is not an incident. Never a car on pit road, in its
  garage, out of the race, on the approach to the pits (surface 2) or out of the
  pit lane less than 10 s ago.
- Said once, as it comes within 1000 m ahead on the road (no more than half a
  lap), while still beyond 400 m (nearer, the stopped or slow car call above says
  it): "Yellow in sector two, car off the track.", "Yellow in sector two, two
  cars off the track." (the sector of the nearest, from `SplitTimeInfo`;
  "Yellow ahead, car off the track." without it). Once for each off: again only
  after the car has been back on the track or in the pits for 5 s and goes off
  again, and never within a minute of the last time. A car parked off the track
  lap after lap is said once.
- Never on pit road, with you not driving, at the start (`no_racing`), with
  your own car under 31 mph, with most of the field slow, under a full-course
  caution, on an oval (`TrackType`), in Lone Qualify, or after the flag. A car
  off while nothing may be said counts as said, so there is no burst of calls
  after.
- Urgent and short, dropped rather than said late, news only: it changes no
  stop, plan or box call.

**Not yet seen live:** how soon `CarIdxTrackSurface` reads OffTrack for a car
in the gravel, and whether iRacing's own local yellow comes with it.

### Flags

| What | How it is read |
|---|---|
| Full-course caution | The `caution` or `cautionWaving` bit of `SessionFlags`. The flag is "yellow", all three sectors are yellow, and `extra["full_course_yellow"]` is true (false with no caution out). That key, not the flag or the sector lights, is what makes a stop cheap in the plans: Le Mans Ultimate has no full-course yellow and its reader never sends it. |
| Local yellow | The `yellow` or `yellowWaving` bit. iRacing shows it to the driver near an incident, without saying where, so the app lights the sector your car is in. The flag stays "green". Bernie's "Yellow in sector two." from the sector flags (`yellows.py`) is not said with iRacing: it is only for a game whose yellows are all local (Le Mans Ultimate), and iRacing's yellow sectors are the driver's own flag or the caution. With iRacing the yellow ahead is a car off the track ahead: see [A local yellow ahead: a car off the track](#a-local-yellow-ahead-a-car-off-the-track). |
| Finish | `SessionState` 5 or later, or the `checkered` bit. No yellow is shown after it. In practice, qualifying and warm-up the lap after the clock comes first: see [The end of practice and qualifying](#the-end-of-practice-and-qualifying). |
| White flag | The `white` bit (0x2): a race's last lap (`extra["white_flag"]`, `extra["race_end_laps"]`): see [Timed races: the white flag](#timed-races-the-white-flag). |
| Pits closed | `PitsOpen` false while the caution is out (`extra["pits_open"]`; `model.pits_closed`, `state["session"]["pits_closed"]`). iRacing closes the pits as its caution comes out, until the field is behind the pace car, and a stop then is penalised. While they are closed no stop is cheap (the plans are worked out as under green), no undercut or cover is offered, and nothing said has "box" in it: the box calls, the countdown and the rest are held until the pits open, a puncture, a failed tyre, a lost wheel and a penalty are said with "Pits closed." in place of the box words, and only an emergency (fuel or energy that will not last until one lap past the next pit entry) gets "Pits closed. Fuel won't last: box as soon as they open." When they open with something held: "Pits open.", then the box call due. Main and the Pit screen say "Full course yellow · Pits closed" and **PITS CLOSED** for a box-this-lap call. Pits open under the caution: the stop is cheap as before. The idea comes from [CrewChief V4](https://gitlab.com/mr_belowski/CrewChiefV4) (MIT licence), whose iRacing reader splits a caution into its pits-closed and pits-open phases from `PitsOpen`; our code is our own. **Not seen live.** |
| Black flag, furled black flag | The player's `CarIdxSessionFlags`: a penalty to serve (`extra["penalties"]` 1, kind "black flag") only when the `black` bit (0x10000) is set and the `furled` bit (0x80000) is not. A furled black flag (Furled in `CarIdxSessionFlags` or the player's `SessionFlags`) is the warning for a cut or a blocking move, never a stop: `extra["slow_down"]` true, "Slow down. Give the place back or lose the time." once (after 2.5 s), "Slow-down cleared." once it has gone (2 s), never "box" and never a penalty in the lap log. In qualifying (and Lone Qualify) a furled flag is neither a penalty nor a slow-down. Read as [CrewChief V4](https://gitlab.com/mr_belowski/CrewChiefV4) reads it (a pit stop only for Black without Furled, a slow-down for Furled outside qualifying); the idea and the bits are CrewChief's, the code is our own. **Not seen live:** that iRacing sets Black and Furled together is taken from CrewChief's test. |

### Your car: fuel, energy, tyres

| Snapshot field | From iRacing | Notes |
|---|---|---|
| `fuel_l` | `FuelLevel` (litres) | A reading that is not a number keeps the last good one, so it never shows as an empty tank. |
| `fuel_capacity_l` | `DriverCarFuelMaxLtr` x `DriverCarMaxFuelPct` from the session text | A series can limit the tank. A share above 1.5 is read as a percentage. With no tank size, the most fuel seen (never 0). |
| `energy_pct` | Always None | iRacing has no virtual energy. The screens show "n/a". |
| `tyre_tread_pct` | `LFwearL` ... `RRwearR`: three strips across each tyre | The most worn strip per wheel, 1 = new shown as 100%. A build sending 0..100 is coped with. None while every value is 0 (nothing measured yet), so nothing reads as a failed tyre. A tyre changed in the stall, or after a garage visit, shows 100 until the next stall reading (see [New tyres and the garage](#new-tyres-and-the-garage)). |
| `tyre_compound` | `PlayerTireCompound`, matched to `DriverTires` in the session text | |
| `extra["tyre_temps_c"]` | Never sent (None) | iRacing measures the tyre temperatures only in the pit stall (see [Tyre temperatures only in the pit stall](#tyre-temperatures-only-in-the-pit-stall)), so none is sent as a live figure: no cold or hot call on track, no lap peak, none in the lap log. |
| `extra["tyre_stall"]` | `LFtempCL`, `LFtempCM`, `LFtempCR` ... (the hottest of the three, per tyre), the tread, `PlayerCarInPitStall` (else `CarIdxTrackSurface` in the pit stall) | The last pit stall reading (`iracing_source.StallTyres`): `seq` (one a visit to the stall with new figures), `at_s`, `age_s`, `temps_c`, `tread_pct` (as read then: the tyres it was taken on), `new` (the tyres changed since), `lap`, `in_stall`. Sent in the stall, and for 2 minutes once out (`STALL_KEEP_S`, as CrewChief), then None. **Not seen live.** |
| `extra["tyre_change"]` | `PitSvFlags` (the four tyre bits), `PitRepairLeft`, `SessionFlags` (Servicible, 0x40000), `IsInGarage` | The tyre fittings so far: `{"n", "wheels"}` (the wheels of the last; one fitting a stall visit). The tyre tracker counts the set at once from it, the pit stop log names the tyres. **Not seen live.** |
| `extra["oval"]` | `WeekendInfo` `TrackType` | An oval or a super speedway: the tyres at the stop give the fronts and never a cold tyre. |
| `extra["new_tyres_left"]` | `LFTiresAvailable` ... `RRTiresAvailable`: 4 x the fewest left on any corner | 255 means unlimited (None). Without the per-corner values, 4 x `TireSetsAvailable`. Without either, the app counts sets against `--tyre-sets`. |
| `extra["compounds_available"]` | `DriverTires` in the session text | Whether the car has wets: no box call for wets without them. |
| `extra["pit_menu_tyres"]` | `PitSvTireCompound`, named through `DriverTires` | Only when `PitSvFlags` ticks a tyre change (the four tyre bits); otherwise None, and the app knows new tyres are not set ("Pit menu: set New Wet" if the crossover calls for them). |
| `extra["pit_menu_fuel"]` | `PitSvFuel` (litres to add), `PitSvFlags` (its FuelFill bit, 0x10) | The fuel set in the pit menu (`iracing_source.pit_menu_fuel`), in the same form as Le Mans Ultimate's `FUEL:` item: a "+" setting (`add` true) of `set_l` litres, `text` "+30L", no menu steps, `ticked`, and `menu_l` (the amount the menu holds). `PitSvFuel` is the litres to ADD at the stop, and goes in only when fuel is ticked: unticked, `set_l` is 0 and `text` "+0L, fuel not ticked". It is checked against the next stop as Le Mans Ultimate's item (`menufuel.py`): Main's fuel panel shows "Pit menu fuel: set +30L · needs +42L", the Pit screen warns "Pit menu fuel too low: set +42L" (or "Pit menu fuel not ticked: set +42L"), and Bernie says "Pit menu fuel too low. Set plus 42 litres." or "Pit menu fuel not ticked. Set plus 42 litres." once a stint, straight after the 3-laps countdown. What goes in is capped at the room in the tank (iRacing fills only to the limit). The rejoin's range from a lap out runs to the stop with the menu's fill instead of a full tank (`Engineer._plan_fill`, `fill_from` "menu"). Held at its last reading while you are not driving. None when either variable is not published or `PitSvFuel`'s unit is not litres (an electric car's kWh). The idea and the bits come from [CrewChief V4](https://gitlab.com/mr_belowski/CrewChiefV4) (MIT licence), which reads the same two variables; our code is our own. Read only: the app never changes the pit menu. **Not seen live:** whether iRacing unticks fuel after each stop, and the unit with imperial units set. |
| `extra["tread_live"]` | Always False | Tells the app the tread is measured only in the pit stall (see [Tyre wear only in the pits](#tyre-wear-only-in-the-pits)), so a hit on track never claims tyre loss. |
| `extra["incident_points"]` | `PlayerCarMyIncidentCount` | Your incident points so far, 0 or more. Used to see your own spin or contact (see [Your own spin or contact](#your-own-spin-or-contact)). Left out when the build does not publish it. **Not seen live.** |
| `extra["pit_repair_s"]` | `PitRepairLeft` (seconds) | The required repair still to do in the pits. Sent whenever it is published, 0 included (0 = nothing left to repair, so a finished repair clears the old figure). Added to the first stop of every plan. A value that is not a number, below 0 or 36,000 s or more is left out. **Not seen live.** |
| `extra["pit_opt_repair_s"]` | `PitOptRepairLeft` (seconds) | The optional repair, read the same way. Passed on in the state (`damage.optional_s`) but not shown on the pages and not added to the plans. **Not seen live.** |
| `extra["brake_temps_c"]` | Never sent | iRacing publishes no brake temperature (CrewChief's iRacing side says the same), so Main shows no brakes and the brake warning (`brakes.py`) is never said. |
| `extra["limiter"]` | `EngineWarnings` (its pit speed limiter bit, 0x10), `WeekendInfo` `TrackType`, `IsOnTrack`, `PlayerTrackSurface` | For the pit limiter reminders (`limiter.py`; the idea, the bit and the oval rule from [CrewChief V4](https://gitlab.com/mr_belowski/CrewChiefV4), MIT licence): `on` from the bit, `available` unless the track type is an oval (any "oval" type, or "super speedway"; iRacing does not say which cars have a limiter, and CrewChief takes none on ovals), `live` from `IsOnTrack` (you in the car) and only while you drive it (not while a replay plays at live time or a team-mate drives: `extra["not_driving"]`; a replay gone back in time is never read at all), `near_pits` on the approach to the pit lane (`PlayerTrackSurface` 2). "Limiter." at the pit entry with it off; "Limiter off." 2 s after the pit exit with it still on, once the car is past the approach to the pits (at some tracks the pit exit runs straight into it). Left out when the build does not publish `EngineWarnings`: no reminders then. **Not seen live.** |

### Weather

| Snapshot.weather field | From iRacing | Notes |
|---|---|---|
| `wetness`, `words` | `TrackWetness`, an enum 1..7 | Mapped to 0, 0.07, 0.22, 0.37, 0.55, 0.75, 0.92, with iRacing's own words ("Dry", "Mostly dry", "Very lightly wet", "Lightly wet", "Moderately wet", "Very wet", "Extremely wet"). "Mostly dry" counts as a dry track. 0 (unknown) gives none. iRacing gives no driest or wettest part. |
| `rain` | `Precipitation` | Read as 0 to 1, until a value above 1 is seen: from then on the session is read as 0 to 100. **The scale is not confirmed.** |
| `declared_wet` | `WeatherDeclaredWet` | Shown as "declared wet"; with no rain figure it counts as rain. |
| `track_temp_c`, `air_temp_c` | `TrackTempCrew` (else `TrackTemp`), `AirTemp` | |
| `wind_ms` | `WindVel` (m/s) | Shown in mph. |
| `clouds` | `Skies` (0..3) / 3 | |

Each variable is looked up by name; a build that publishes none of them gives no
weather, and the app runs as before. iRacing publishes no forecast, so the app
reacts to what is happening, and Claude is told there is none (the race
picture's `forecast` is `{"available": false}`). **Not seen in the real sim:** how `TrackWetness`
moves in rain, the `Precipitation` scale, and the compounds and pit service
flags with wets. See
[STRATEGY.md](STRATEGY.md#weather-tyres-and-the-crossover) for what the app does
with them.

## Quirks and how they are handled

### Tyre wear only in the pits

iRacing is said to measure tyre wear only when the car is in its pit stall; on
track the values stay where they were. So the tread on screen is the last
measurement, and **the app never has a tyre wear rate with iRacing**: the tyre
tracker learns a rate only from laps out of the pits that use some tread, and
with iRacing there are none. A test pins that this gives no rate, never a wrong
one.

What that means on screen and in the calls:

- tread per wheel shows; "wear rate: measuring" stays;
- no tyre warnings and no tyre-limited plans ("Stop for tyres" never appears);
- the "Box this lap." call says what fuel to take but no tyre words ("Keep These
  Tyres." / "All New Tyres.", or the compound's name);
- a failed tyre shows only once a measurement in the pits gives under 2%, so a
  tyre destroyed on track is not seen until then;
- no puncture call: iRacing's live telemetry has no tyre pressure and no flat
  flag (only the cold pressures set in the garage, `LFcoldPressure` ...;
  CrewChief does not call punctures in iRacing either), so the puncture watch
  is given nothing there;
- no lost wheel or lost bodywork call: iRacing gives no flag for a part off the
  car, so the lost-part watch (`lostparts.py`) is given nothing there and the
  damage comes from the repair time alone;
- sets used are counted as the tyres are changed in the stall (see [New tyres and the garage](#new-tyres-and-the-garage)), else from the jump in tread at the next stall reading;
- a spin or crash that takes a lump of tread off a tyre is not seen as tyre
  loss (see [Your own spin or contact](#your-own-spin-or-contact)).

Not built: an estimate of wear per stint from the tread before and after a stop.

### Tyre temperatures only in the pit stall

iRacing measures the tyre temperatures, like the tread, only with the car in
its pit stall; on track the figures stay at the last stall reading (CrewChief
V4 says so twice and builds its iRacing tyre calls around it). So the app sends
no live tyre temperature from iRacing (`tyre_temps_c` None) and never makes a
cold or hot call on track, a lap peak or a lap log entry from them. Instead:

- the stall reading (the hottest of each tyre's three carcass strips, as
  CrewChief takes it) goes in `extra["tyre_stall"]` with its age and the tyres
  changed since;
- Bernie says it once after the stop, out of the pit lane, within 2 minutes of
  the reading, as CrewChief does: "Tyres at the stop: front right 70, rear left
  78 percent left. Temperatures all in the window." (the worst front and worst
  rear as % left; "Front right hot, 97." for a tyre kept on out of its window;
  "New tyres are cold. Take care." after a change), only with a lap or more done
  and never after the finish;
- on an oval (`TrackType`) it gives the two fronts, front right first (their
  temperatures while both are 95% or more left), and never calls a tyre cold:
  CrewChief's "cold tyres are a good thing in ovals";
- Main shows "Temps at the stop" in the stall and for 2 minutes after, with its
  age, then nothing; the **Tyre report** key adds it while it is shown.

### New tyres and the garage

iRacing does not measure the tyres it fits until the next visit to the stall,
and its garage resets the tyres without the telemetry showing it. So, as
CrewChief V4 infers it (`iRacingGameStateMapper`, `TyreMonitor`), our own code
(`iracing_source.StallTyres`):

- a tyre is changed when, in the stall, its `PitSvFlags` change bit (LF 0x01, RF
  0x02, LR 0x04, RR 0x08) was set in the update before and is clear now, while
  `SessionFlags` has Servicible (0x40000) and `PitRepairLeft` is 0 or less;
- that tyre shows 100% left at once and stays so until its tread reads
  differently after that visit (the next stall reading);
- each stall visit with a change is one fitting: one set, each tyre changed one
  tyre ("Front Mediums. Keep Rears." half a set), counted at once, and the pit
  stop log names the tyres;
- in the garage (`IsInGarage`) all four are new, one fitting if any was worn,
  and the stall reading is dropped.

Unticking a tyre while in the stall reads as a change, and a change made while
the car went to the garage is missed (CrewChief notes both). The idea is
CrewChief's (MIT licence); the code is our own. **Not seen live.**

### Your own spin or contact

With Le Mans Ultimate the app sees a hit from the tread a tyre loses at once,
and from the damage level. iRacing gives neither on track, so here a hit is seen
only from your incident points. The speed decides whether it was a spin, and
the repair time goes on the plans and decides when the hit is over (see
[STRATEGY.md](STRATEGY.md#your-own-spin-contact-or-tyre-hit)):

- **Incident points** (`PlayerCarMyIncidentCount`): 2 or more within about 3
  seconds start a hit (two separate 1x off-tracks do not); 4 or more within 3
  seconds make it contact.
- **Speed**: 1 point with the car stopped on track (below 25 km/h, about 15
  mph) within 5 seconds of it is a spin, and a hit with the car stopped during
  it, or just before, is called a spin.
- **The repair time** (`PitRepairLeft`): it goes on the first stop of every
  plan. For a hit that left a repair to make, the hit stops showing once it
  reads 0, or once the car has been in the pit since and no repair time is
  left. A hit with no repair to make shows until new tyres are fitted (the pit
  screen's alert goes 90 seconds after the hit began).
- **No repair-or-carry advice.** Le Mans Ultimate's measured damage cost and
  "Damage costs 0.8 a lap. ... not worth repairing." (`damagecost.py`) are not
  made in iRacing: the required repair (`PitRepairLeft`) is made at any stop,
  so there is nothing to choose, and the optional repair is left as it was.
  iRacing gives no car condition figures like Le Mans Ultimate's `wearables`
  either (`state["condition"]` stays null).

No tyre loss is claimed: the main screen says "Incident on lap 12: tyre wear is
measured at the stop", and the radio "Incident. Tyre wear is measured at the
stop." ("Spin." or "Contact." for those kinds), with the repair time if there
is one. There is no damage level, so the 11 seconds a damage point estimate is
never used here. **These rules are tested only on made-up readings**, and none
of the three variables has been seen live.

### No virtual energy

`energy_pct` is always None. The screens show "n/a", plans give no energy
target, and fuel alone decides when to stop.

### Laps at the line

- On the grid `CarIdxLapCompleted` is -1 and the car sits just before the line.
  A car with no laps that has not yet set off is placed at the start of lap 1,
  not 98% of the way round.
- If the lap distance goes back to 0 before the lap count goes up, the car is
  held at the line (99.99% of the lap) until the count catches up, for 3 s at
  most, so it does not drop a place for a moment. If the count goes up first,
  the distance is taken as 0, and stays 0 until the distance wraps too (so the
  readings still just short of the line are not taken as the car passing both
  split points).
- A lap count that goes back (a reset) times nothing across it.

### Lap times

- -1 or 0 means no lap time: sent as None.
- iRacing may update `CarIdxLastLapTime` a moment after the lap count goes up.
  On the update the count goes up, the app reads the last lap time, so the
  reader sends its own time for the lap (from the crossing it saw, worked out
  between two readings) until iRacing's figure changes, for 3 s at most.
- A lap whose start was not seen (the first one, or back from the garage) has
  no time of the reader's own.

### Sector times

iRacing gives no sector times. The reader times your car's sectors itself at
the split points in `SplitTimeInfo`, and works out sector 3 as the lap time
minus sectors 1 and 2, so the three always add up to `last_lap_s`. Other cars
have no sector times.

- Each crossing (the line and each split point) is placed between the two
  readings either side of it, by `SessionTime` and `LapDistPct`. A gap in the
  readings that spans a split point, or the line and a split point together, is
  timed the same way.
- Sectors 1 and 2 of the lap in progress are sent as `cur_sectors` as each is
  done, so "Fastest sector 1" and "2" are said mid-lap; sector 3 comes with
  `last_sectors` at the line.
- The sectors are the app's own three. With three splits in `SplitTimeInfo`
  they are iRacing's; with more, the app uses the split points nearest a third
  and two thirds of the lap, so its "sector 2" is not iRacing's sector 2 as the
  sim shows it. With fewer than two split points inside the lap (and none saved
  with the track map) there are no sector times and no sector calls.
- iRacing has no lap-invalid flag the reader can use. A lap on which you leave
  the track (`PlayerTrackSurface` OffTrack) or pick up a 1x is taken as one that
  does not count, so no sector of it from the off is a best; a cut that stays on
  the track with no 1x can still count as a best. Sectors partly in the pit lane, under a
  full-course caution, or in the first seconds after the green never count.

### Places

- In a race once it is running: the live order by laps plus lap distance, with
  iRacing's position as a tie-break. iRacing's own `CarIdxPosition` only changes
  at timing lines.
- After the chequered flag: finishers in the order they crossed the line (the
  leader at the flag first), so a winner who pits on the slowing-down lap stays
  first. A car is finished when it crosses the line after the flag;
  `extra["player_finished"]` is set when your car does (or when `SessionState`
  reaches cool-down). `extra["player_took_flag"]` says whether your car really
  crossed the line under the flag: a car parked, retired or in the garage is
  "finished" at the cool-down too, and gets no chequered flag on the screens.
- On the grid: a race's places are the grid from the qualifying results in
  the session text (`QualifyResultsInfo`: `Position`, 0 up, overall, and
  `ClassPosition` within each class; each class's cars go into its overall
  slots in their class order, so the class places are the qualifying class
  places too) until the leader starts lap 1: once racing, a car's `CarIdxLap`
  at 1 or more (iRacing counts that lap at the first crossing, where
  `CarIdxLapCompleted` does not go up), or the green itself with a build that
  does not publish `CarIdxLap`. Cars with no qualifying row come after the
  grid. Before, the order on the grid and through the pace laps was the car
  index, because `CarIdxPosition` is 0 then. After it the places come from
  the road, and the grid breaks a tie between cars level on it (held at the
  line at a standing start). `extra["grid_order"]` is true while the grid
  holds. With no qualifying results (none run), as before. The idea comes from
  [CrewChief V4](https://gitlab.com/mr_belowski/CrewChiefV4) (MIT licence),
  which reads the same results and uses them until the green and lap 1; our
  code is our own. **Not yet seen live.**
- Before the green with no qualifying results, and in practice and
  qualifying: iRacing's own `CarIdxPosition`; cars without one come last.

### The end of practice and qualifying

iRacing shows the chequered flag (`SessionState` 5) as the practice,
qualifying or warm-up clock runs out, while the lap you are on still counts
once you finish it. The app used to take the flag as the end of the session,
so Bernie went quiet on that lap (no faster car behind, no lap or sector
call on a final qualifying lap). Now, as for Le Mans Ultimate
(`lapcount.ClockLap`), the session is over only once that lap is finished at
the line (the update that crosses the line still logs, calls and counts it,
the next one is over), or you are in the pits or the garage, not in the car,
10 minutes after the flag, or at the cool-down (`SessionState` 6), which is
where CrewChief V4 has iRacing's practice and qualifying finished. Crossing
the line on the very update the flag comes out ends it there (the lap begun
then does not count). Lone Qualify the same. A race is as it was: the leader's
flag ends it, and you finish at your own next crossing. **Not yet seen live.**

### Values that mean "none"

| Value | Meaning | What the app does |
|---|---|---|
| `CarIdxLapCompleted` -1 | Not started | 0 laps |
| `CarIdxLapDistPct` -1, or `CarIdxTrackSurface` -1 | Not in the world | In the pits, standing still; left out if never seen this session |
| Lap times -1 or 0 | No lap | None |
| `CarIdxPosition` 0 | No position yet | Placed last where iRacing's position is used (before the green, practice, qualifying) |
| `SessionTimeRemain` 604,800 | No time limit | No clock |
| `SessionTimeRemain` -1 before the green | Not started | Whole session length |
| `SessionLapsTotal` 32,767 | No lap limit | No lap limit |
| Tyres available 255 | Unlimited | None |
| Tyre wear all 0 | Nothing measured | No tread figures |
| NaN or infinite numbers | A broken reading | `SessionTime`: no new row. Fuel: last good value. Best lap: None. Lap distance for the track length: wait for a session. |

### Cars that come and go

- In a race, a car never in the world this session is left out.
- Outside a race (practice, qualifying, Lone Qualify, warm-up) a car never in
  your world is kept all the same when it has a place (`CarIdxPosition`, else
  the session's `ResultsPositions` `Position`), a best lap (`CarIdxBestLapTime`,
  else its `FastestTime`) or a results row: in the pits, standing still, its
  laps the larger of `CarIdxLapCompleted` and the results' `LapsComplete`, its
  last lap the results' `LastTime`. In Lone Qualify the other cars are on their
  own track, and a car can be in the garage since before the app started;
  without this the standings held you alone. Outside a race the results'
  `Position` also places any car whose `CarIdxPosition` is 0. As
  [CrewChief V4](https://gitlab.com/mr_belowski/CrewChiefV4) does it (MIT
  licence: practice and qualifying places from `CarIdxPosition`, else the
  results, and the results' lap count for a car not in the world); our code is
  our own. **Not yet seen live.**
- A car that goes to the garage stays in the list, in the pits, standing still,
  with its last laps, so the classification holds.
- Spectators (`IsSpectator`) are left out.
- A car slot taken over by a different driver: in open practice and hosted
  sessions a driver who leaves frees the slot (`CarIdx`) for the next to
  join. Outside a team race, a change of `CarNumber`, `UserID` or `CarPath`
  at the same slot is a different car (`iracing_source.driver_ident`): it
  starts a fresh record, so the old car's stops, lap timing and speed are not
  carried over. One of the three missing from the session text for an update
  is not a change (`new_driver`). The new car's stop count starts at 0, and
  that drop is not taken as a stop: no re-check is sent to Claude for it. In a
  team race a driver change is the same car, as before. As
  [CrewChief V4](https://gitlab.com/mr_belowski/CrewChiefV4) does it (MIT licence: it drops and rebuilds its
  opponent when the car number at a slot changes, outside team racing); our
  code is our own. **Not yet seen live.**
- More than 64 cars: iRacing's telemetry arrays hold 64 cars unless
  `irsdkLogAllCar` is set to 1 under `[Misc]` in iRacing's `app.ini`
  (`Documents\iRacing\app.ini`). A car past them is not in the telemetry, so
  it is left out of the standings and the traffic calls. If your own car is
  past them, Main says so, with the setting that fixes it (see
  [Waiting messages](#waiting-messages)), instead of waiting for your car for
  good. The app only reads: it never edits `app.ini`. The idea comes from
  [CrewChief V4](https://gitlab.com/mr_belowski/CrewChiefV4) (MIT licence), which reads the same setting;
  our code is our own. **Not yet seen live.**

### The pace car

The pace car (`PaceCarIdx` in the session text, or a driver with
`CarIsPaceCar`) is left out of the car list, so it never leads, never counts as
a rival and is never an incident.

### Replays

- `SimMode` "replay" in the session text (a replay file from disk) shows
  "Replay playing. Waiting for live driving."
- `IsReplayPlaying` with `SessionTime` more than 1 s behind the latest seen (you
  opened the replay mid-session) shows the same message.
- This is checked before the restart rule, so coming back to live carries on in
  the same session. While the message shows, no old snapshot is served as
  current.
- `IsReplayPlaying` with the clock at live time (watching the race from outside
  the car, or the app started during a replay) is not a wait: the standings go
  on, but nothing is taken from your car (see
  [Not driving the car](#not-driving-the-car)). Main says "Replay playing".

### Not driving the car

You are not driving your car when a replay is playing (`IsReplayPlaying`, at
any clock), or when your car is in the world with `IsOnTrack` false for a
second (a team-mate's stint; the second keeps the moment of getting in from
counting). `extra["not_driving"]` says which: "team-mate" in a team race,
"replay", or "not in car" outside a team race. Then:

- The standings go on, from the `CarIdx` arrays, your car's place and laps
  included.
- Your own car's telemetry is not read as live: `FuelLevel`, the tread, the
  tyre temperatures, `PitRepairLeft`, `PitOptRepairLeft` and
  `PlayerCarMyIncidentCount` stay at their last readings with you driving
  (iRacing sends a team member who is not driving no fuel figure, so the tank
  never reads empty), and your car's speed, pit road and off-track reading come
  from the `CarIdx` arrays, not `Speed`, `OnPitRoad` and `PlayerTrackSurface`.
  These are held from the first moment `IsOnTrack` goes false. During a
  replay with your car in the garage they are read as before (the fuel set
  there, the garage's new tyres).
- `extra["in_realtime"]` is False, as at Le Mans Ultimate's monitor: no lap
  time, fuel or energy burn, tyre wear, practice data run or car book figure is
  taken from the car (every lap with any of it not driven by you is not a clean
  lap, and the lap log says why: `not_driven`), and no call is made at all, in
  the pit lane too (the stop is not yours to hear). The plans, the brief and
  the keys go on.
- Main shows "Replay playing", "Team-mate driving" or "Not in the car" beside
  the flag.

Back in the car, everything is read live again at once; the first lap is not a
clean one. The idea comes from [CrewChief V4](https://gitlab.com/mr_belowski/CrewChiefV4)
(MIT licence), whose fuel sums stop while `IsReplayPlaying` is set, as the data
then "tends to be junk"; our code is our own. **Not yet seen live:** what
iRacing sends a team member who is not driving.

### Speed spikes

iRacing sends the odd wild speed: over 400 m/s for your car now and then
(`Speed`), and other cars' positions come over the network and are put right
in jumps, so a speed worked out from their lap distance can spike too. A
speed over 110 m/s (about 246 mph) or below -20 m/s is never used
(`iracing_source.plausible_speed`, CrewChief V4's limits): the car keeps its
last good speed. The map's check for a car too slow to map takes that last
good speed too, so a spike neither counts for the map nor throws away the lap
being drawn. A little below 0 reads as standing still. So no spike reaches the straight-line speeds, the
traffic calls, the stopped or slow car check or the incident detector. The
idea and the limits come from [CrewChief V4](https://gitlab.com/mr_belowski/CrewChiefV4) (MIT
licence; its own crash detection is off on iRacing for the same spikes); our
code is our own. **Not yet seen live.**

### Sessions and restarts

The app starts new fuel, tyre and lap records when any of these change:
`SessionID`, `SubSessionID`, `SessionNum`, `SessionUniqueID`, the track, your
car, or your car index. It also does when `SessionTime` goes back by more than
5 s (a restart). A restart in the first 5 s that keeps the same
`SessionUniqueID` is not seen as a new session: the clock just holds until it
passes its old value.

### Data stopping

If no new row arrives for 30 s, the screens say "iRacing has stopped sending
data. Waiting for it to start again." Until then the last snapshot stays.

## Track maps

iRacing's live data has no position for other cars, and probably none for your
car either (`Lat` and `Lon` are said to be in iRacing's `.ibt` files only). So
the map is recorded from your own car over one clean lap:

- If the sim publishes `Lat` and `Lon`, they are used (metres east and north of
  the first point).
- Otherwise by dead reckoning: each step is the distance run (`LapDist`) in the
  direction the car faces (`YawNorth`, taken as a compass heading: 0 = north, a
  quarter turn = east). **Not yet checked**: if the map comes out mirrored, flip
  `_LapRecorder.HEADING_SIGN` in `iracing_source.py`.
- A lap counts only if it is clean from line to line: not in the pits, on
  track (`PlayerTrackSurface` and `IsOnTrack`), above 17 m/s (about 38 mph), and
  with no jump or step back in lap distance.
- It must also be clear of pit road at both ends: a lap that began less than 20
  seconds after you were on pit road is not used, and a finished lap waits 20
  seconds before it is drawn and is dropped if you go onto pit road meanwhile.
  So where a pit exit or entry road crosses the line off pit road, it is never
  drawn: never the out-lap or the in-lap.
- Dead reckoning drifts, so the lap does not quite close. The gap is shared out
  along the lap. A gap of more than a tenth of the lap means the sums were wrong
  (a reset, a wrong heading), and that lap is not used.
- The finished lap is resampled to about one point per 12 metres (120 to 900 in
  all) and saved in the `tracks/` folder as `iracing-<track>.json`, for example
  `iracing-watkins-glen-international-boot.json`. The file format is the same as
  Le Mans Ultimate's, but the `iracing-` prefix keeps the two games' maps of the
  same track apart. A saved map is reused if the track length matches within 1%.
  It is marked `"outline_v": 2`; a map saved without the mark (0.7.5 or earlier)
  is shown until your next clean lap draws it again.
- Every car is then drawn on the map at its lap fraction.

Until the map exists, the map panel stays empty and the cars are sent at
(0, 0). Le Mans Ultimate's map grows on screen a clean lap at a time; iRacing's
appears whole after the first clean lap. An incident logged before the map
exists keeps (0, 0), which is where the line is on the recorded map.

Sector boundaries come from `SplitTimeInfo` in the session text, so they are
known from the start. They are saved with the map.

Where the `tracks/` folder is, and how to record a map again, is the same as for
Le Mans Ultimate: see
[LE-MANS-ULTIMATE.md](LE-MANS-ULTIMATE.md#track-maps).

## What the app does without

| Missing with iRacing | Effect |
|---|---|
| A web API like Le Mans Ultimate's | Pit timing (refuelling rate, tyre-change time) is the app's own assumption (`pit_times.source` "assumed"). No pit-menu stop estimate. `--no-web-api` does nothing with iRacing. The crew changes the tyres while the fuel goes in, so the plans give a stop with both the longer of the two, not their sum (`pit_times.tyres_with_fuel` true; see [STRATEGY.md](STRATEGY.md#the-pit-stop-time-estimate)). |
| A tyre wear rate | See [Tyre wear only in the pits](#tyre-wear-only-in-the-pits). |
| Virtual energy | Fuel alone decides the stops. |
| Other cars' sector times | Only your own are shown. |
| Other cars' fuel, tyre wear and service | Every answer about another car's stop is a guess, clearly marked. For the cover, a car behind counts as boxed for tyres once it has stood longer than its likely fuel (the laps since its last fill) plus 0.6 of what tyres would add beyond it, or, when a long fill would hide the tyres, 90% of a tyre change (0.7.1's rule); once out again, a guess of two or four tyres, or tyres not known after that long a stand. See [STRATEGY.md](STRATEGY.md#every-cars-stops). |
| Other cars' speed | Worked out from their lap distance. |
| Other cars' positions on the map | Placed on your recorded lap by their lap fraction. |
| The team's drivers | The telemetry does not list them, so for driver swaps start the app with `--drivers "Test Driver,Test Driver 2"` (and the race's `--max-stint-min`, `--min-drive-min`). Who is driving is the player car's `UserName`, sent as `driver_name` with `team_racing`; it is taken to be the driver in the car now (not checked). A driver swap time is not given: the app's 20 s is used. See [STRATEGY.md](STRATEGY.md#driver-swaps-team-races). |
| A race calendar | The start window's Race Day Brief reads Le Mans Ultimate's calendar only. Plan an iRacing race with its **Offline / private race**: a name, a track and car practised in iRacing (the 60 and 90-minute practice sessions), the length in minutes or laps, the tyre sets, the multipliers and the formation laps. With no virtual energy the plans, the RACE BRIEF card and the spoken brief give litres and laps only ("Race start: fuel 60 litres, 22 laps."). The pace car is iRacing's own and is followed in the race as before; no plan counts on one. Not tried in iRacing yet. |
| Track Guide Mode | Not in iRacing yet: the mode (the start window's **Mode**, a short tip before each corner) is for Le Mans Ultimate only for now. Started in it with iRacing, the track guide screen says DISABLED, "It works in Le Mans Ultimate only for now.", and Bernie says "Track Guide Mode disabled." once. See the user manual's [Track Guide Mode](USER-MANUAL.md#track-guide-mode). |

There is no damage level. Your incident points and the repair time left
(`PitRepairLeft`, `PitOptRepairLeft`) are read, when the build publishes them,
for your own spins and contact (see
[Your own spin or contact](#your-own-spin-or-contact)); none has been seen live.
The weather and every car's tyres are read too (see [Weather](#weather)), but
iRacing has no forecast and no driest or wettest part of the track.

## What has been checked

**Nothing in the real sim.** The reader is tested against a stand-in
(`tests/test_iracing_source.py`): a private memory mapping with a different name,
laid out as the SDK describes (header, variable headers in a made-up order,
rotating rows, session text in iRacing's style). The tests cover the session-text
reader and its quirks, the layout checks, picking the newest whole row, every
Snapshot field, the "none" values, flags, the finish, the pace car and
spectators, replays, session changes, lap times arriving late, your own sector
times, the map (from dead reckoning and from Lat/Lon, saved and reloaded), the
weather variables (and a build with none), every car's compound through your
car's tyre list, and the raw printout. `tests/test_spin_sources.py` adds the
incident points and repair times, with the variables absent and present.
`tests/test_iracing_end.py` adds the grid from the qualifying results, the end
of practice and qualifying after the lap in progress, and the white flag with
the race length and the clock set going again. `tests/test_iracing_quirks.py`
adds a car slot taken over by a different driver, the classes by
`CarClassID`, the speed spikes and your car past the 64 cars.
`tests/test_iracing_queued.py` adds the 1x lap, the pit menu's fuel, the
limiter during a replay, the slower classes from `CarClassEstLapTime` and the
car off the track ahead.

One test runs a whole 60-minute simulated race through the stand-in as iRacing
would present it: car 0 is the pace car, laps start at -1 on the grid, the last
lap time arrives two updates late, tyre wear changes only in the pits, and there
is no virtual energy. The app reading it gives the same pit laps, the same box
calls on the same laps (word for word, apart from the tyre words), fuel per lap
within 0.02 L, and the same race laps, laps done and place before the flag as
the simulator's own stream (the stand-in shows the white flag on the leader's
last lap, as iRacing does). The gap calls come on the same laps, within 0.5 s,
and the session's best sectors agree within 0.05 s (the reader times the
sectors itself, so they differ slightly from the simulator's own). The map it records matches the simulator's track
within 15 m.

These tests prove the reader's logic against the SDK as published. They cannot
prove the sim fills the values in the way assumed.

## Checking it against the live sim

Adapted from the list the Le Mans Ultimate reader went through (see
[DEVELOPMENT.md](DEVELOPMENT.md#checking-a-new-source-against-the-live-game)).
Do it in this order, with the [diagnostic printout](#diagnostic-printout) next to
the sim's own screens:

```powershell
python -m race_engineer.iracing_source
```

**Solo practice or test drive, a few laps:**

- [ ] The layout is accepted, and "used and missing" lists only `Lat` and `Lon`
      (if Lat/Lon are there, the map uses them).
- [ ] Track name and length, session time left, driver name, number and class
      (what `CarClassShortName` says in an AI race and online; it can be
      empty), and the class colours on the map.
- [ ] Fuel and tank: `DriverCarFuelMaxLtr` x `DriverCarMaxFuelPct` against the
      garage screen, including a series that limits the tank. Burn per lap looks
      right.
- [ ] Tyre wear: the `wear` values are 0..1 with 1 = new, and they change only
      in the pit stall. (If they change on track, the app could learn a wear rate
      after all.) Compound names from `DriverTires`. The new-tyre count
      (`*TiresAvailable`) in a series that limits sets.
- [ ] Lap times: how long `CarIdxLastLapTime` lags the lap count (the reader
      waits up to 3 s). Laps counted at the line; the out-lap reads -1. Your own
      sector times against iRacing's split times.
- [ ] Which comes first at the line: `CarIdxLapDistPct` going back to 0 or
      `CarIdxLapCompleted` going up (if the count first, the lap after must
      still be timed, and no tiny sector times appear).
- [ ] How many split points `SplitTimeInfo` has on a few tracks, and whether
      "Fastest sector" calls match the sim's own sector numbers.
- [ ] The recorded map: complete after one clean lap, closes up at the line, not
      mirrored (else flip `_LapRecorder.HEADING_SIGN`). It is saved as
      `tracks/iracing-<track>.json`. Sector boundaries match iRacing's splits.
- [ ] Practice and qualifying places (iRacing's own position).
- [ ] Watching live from outside the car (`IsReplayPlaying` at live time): Main
      says "Replay playing" beside the flag, the standings move, and the fuel
      shown is the last figure from your own driving.
- [ ] Replays: opening the replay mid-session says "Replay playing", and coming
      back to live carries on in the same session. A replay file from disk says
      the same.
- [ ] Session changes (practice to qualifying to race, an offline restart) start
      a new session in the app.

**A real race:**

- [ ] Before the green: `SessionTimeRemain` (said to be -1); the header clock
      should show the whole session length while gridding and on the pace laps.
- [ ] The lap count at the start: `CarIdxLapCompleted` after a rolling start's
      pace lap and after a standing start (the app counts from the green). The
      start is not read as a field of incidents.
- [ ] Places at every lap line against iRacing's own timing; places after the
      flag.
- [ ] The grid: on the grid and through the pace laps the places (and class
      places) are the qualifying order (`QualifyResultsInfo` rows in the
      printout, `grid_order` true), `CarIdxLap` going to 1 as the leader
      starts lap 1 (`grid_order` false from then), and the places from the
      road after it, at a rolling and at a standing start.
- [ ] A timed race's end: the white flag bit (`white flag True` in the
      printout) as the leader starts the last lap, `race end laps` the
      leader's laps then plus one, and whether `SessionTimeRemain` jumps up at
      the white flag (the app's clock should not). A race where the clock runs
      out with the leader a few seconds past the line: the white flag at the
      next crossing, not the finish, and the laps left and fuel to the end
      with that lap in them.
- [ ] `SessionTimeRemain` in a timed race, in a lap race (604,800 expected) and
      after the clock runs out; `SessionLapsTotal` in a lap race; the race length
      forecast, and the quiet end of the race beginning with 3 laps to go (in a
      timed race only once it is sure).
- [ ] A full-course caution gives a yellow flag in all three sectors; a local
      yellow lights your own sector only.
- [ ] `PitsOpen` goes false as the caution comes out and true once the pits
      open: "Full course yellow · Pits closed" on Main and the Pit screen, no
      "box" said while they are closed, "Pits open." when they open with a
      stop due, and "Pit now ... while the yellow makes it cheap." only after.
- [ ] A cut or a blocking warning: whether `CarIdxSessionFlags` (and
      `SessionFlags`) show Black and Furled together, "Slow down. Give the
      place back or lose the time." and "Slow-down cleared.", and no penalty
      in the lap log; a real black flag still gets "Black flag. Box this lap
      to serve it."
- [ ] The chequered flag, your own finish behind the leader, "Finished" on the
      pit screen. The chequered flag video on Main and Pit at your own line
      (not the leader's), and none for a car parked or in the garage at the
      cool-down (`player_took_flag` False).
- [ ] A real pit stop: the stop counted, tread measured, the set counted, and
      the spoken box calls (with no tyre words).
- [ ] The tyres at the stop: `LFtempCL` ... change only in the pit stall (on
      track they stay put), "Tyres at the stop: ..." once after the stop with
      the figures the sim showed in the stall; with new tyres, `PitSvFlags`'
      tyre bits clear as the crew finishes, the tread shows 100% at once, the
      set is counted at the stop, and the next stall reading measures them.
      A garage visit: all four 100%. `IsInGarage` and `PlayerCarInPitStall`
      published.
- [ ] How the stops worked out: after your stop and a class rival's within 3
      laps, once the gap has settled after both out-laps, "Undercut worked.
      You're ahead of car #23 by 1.8, ..." (or "Place kept.", "Car #23 stayed
      ahead.", ...) once, with the gap close to the sim's own; nothing after a
      drive-through. Each stop is timed from the cars' speed, as for Le Mans
      Ultimate (`pitcycle.py`); a full-course caution in the cycle lets it go.
- [ ] Catch or defend at the end: with 3 laps to go (in a timed race, once
      sure), "Car #7 ahead, 2.1 seconds. Closing 0.6 a lap. You'll be on him on
      the last lap." (or "Car #23 behind, 1.5. ... You'll keep it.") once, with
      the gaps close to the sim's own; nothing for a car more than 30 s away or
      about to pit, nothing under a caution or with the pace car out
      (`endgap.py`).
- [ ] The pit limiter: `EngineWarnings` with the limiter on and off (the
      printout's "pit limiter" line), "Limiter." at the pit entry with it off,
      "Limiter off." after the exit with it on, `TrackType` on an oval, and no
      reminder while watching a replay at live time.
- [ ] A lap off the track: `PlayerTrackSurface` 0 when all four wheels are off
      (and not for two), the lap left out of the pace and the best lap, the lap
      log's `invalid_from` `off_track`; another car's off read twice in a row.
- [ ] A 1x: `PlayerCarMyIncidentCount` up by 1 for four wheels off (the
      printout's "lap counts" line: this lap False, `incident_1x`), how soon
      after the off it comes (the app takes a 1x within 3 s of the line after
      an off seen on the lap before as that lap's), none on the out-lap, and
      the lap left out of the pace and the best lap.
- [ ] The pit menu's fuel: `PitSvFuel` (the printout's "pit menu fuel" line,
      with its unit) as you set the fuel to add, `PitSvFlags` 0x10 with fuel
      ticked and not, whether iRacing unticks it after a stop, and the
      unit with imperial units set; "Pit menu fuel: set +30L · needs +42L" on
      Main, and "Pit menu fuel too low. Set plus 42 litres." (or "not
      ticked") once a stint after the 3-laps countdown.
- [ ] A car off the track ahead: `CarIdxTrackSurface` 0 for a car in the
      gravel 400 to 1000 m ahead, "Yellow in sector two, car off the track."
      once, nothing for a car running wide at speed, on an oval, under a
      caution or in Lone Qualify.
- [ ] `CarIdxEstTime`: published by the build, from 0 at the line to about the
      class's `CarClassEstLapTime`, and the first lap's gaps in seconds close
      to the sim's own.
- [ ] A car stopped or crawling ahead: `CarIdxTrackSurface` 0 for a car off
      the track, "Stopped car ahead, off track." about 8 seconds before it,
      no call for a car on the pit approach (surface 2), and nothing in a Lone
      Qualify session (`SessionType` "Lone Qualify").
- [ ] Lone Qualify: the other cars in the standings with their places and best
      laps (`CarIdxPosition`, the session's `ResultsPositions`), whether they
      are in the world (`CarIdxTrackSurface`) or not, and no traffic call, no
      blue flag, no "Clear." and no incident about them.
- [ ] The end of practice and qualifying: `SessionState` 5 as the clock runs
      out with you on a flying lap, Bernie still calling it (`clock lap True`
      in the printout), the lap and best lap at the line, then quiet; quiet at
      once if you drive into the pits instead, and at `SessionState` 6.
- [ ] A spin and some contact: `PlayerCarMyIncidentCount` going up by the
      points iRacing shows (and how quickly), `PitRepairLeft` and
      `PitOptRepairLeft` after damage, counting down in the stall and reading 0
      after the repair. The app's hit, its kind and the repair on the plans'
      first stop against what happened.
- [ ] The gap call: once a lap from lap 2, a few seconds after the line, with
      the gaps the Timing panel shows; none on the lap before a stop, the in-lap
      or the out-lap.
- [ ] A team race: whose name is shown, and what fuel reads while a team-mate
      drives (`FuelLevel`, `IsOnTrack` false with the car on the track: Main
      says "Team-mate driving" and no call is made). Whether `UserName` changes to the driver in the car at a swap
      (the driver table on the main screen says "from the game"), and whether
      the session id stays the same through a swap.
- [ ] The sim runs cleanly with the app attached, and polls stay fast with a full
      grid and a large session text.
- [ ] Classes: in an AI race and a hosted session with the short class names
      empty, every car of one class shows the same class; `NumCarClasses`
      against the number of classes on the grid.
- [ ] A driver leaving open practice and another joining in the same slot: the
      new car's stops start from 0. Whether `UserID` is in the driver list.
- [ ] Wild speeds: the printout's `Speed` now and then over 110 m/s, and other
      cars jumping, with the app's speeds steady.
- [ ] A session of more than 64 cars with `irsdkLogAllCar` off: whether the
      telemetry arrays stay at 64 and Main shows the `app.ini` message when your
      car is past them.

**A wet session (dynamic weather or a wet track):**

- [ ] `TrackWetness` steps against the sim's own track state, and how fast it
      moves as rain starts and the track dries.
- [ ] `Precipitation`: its unit (the printout shows it) and whether it runs 0 to
      1 or 0 to 100.
- [ ] `WeatherDeclaredWet` when the session is declared wet.
- [ ] `CarIdxTireCompound` for cars of your model and of other models, and
      `PitSvTireCompound` with `PitSvFlags` when wets are ticked in the pit
      service.
- [ ] The weather panel, the Tyre column, and the crossover calls ("Box for
      wets.", and back by the car's own dry compound, such as "Box for
      Mediums.") against what the field is doing.

**With `--source auto`:** it picks iRacing when iRacing is running, switches
correctly between the games, and prints the right start-up line. With both
games' shared memory present and nothing to show, it shows one steady message.

Then save a race as a fixture and add a replay test, as was done for Le Mans
Ultimate (see
[DEVELOPMENT.md](DEVELOPMENT.md#checking-behaviour-against-a-real-race)).

## Diagnostic printout

This prints, once a second, the raw values from the sim next to what the app
makes of them, so you can compare them with the sim's own screens:

```powershell
python -m race_engineer.iracing_source
```

Run it from the project folder. It needs Python, so the packaged build cannot
run it. It does not open a web port and does not save track maps, so it can run
alongside the app. It only reads. Press Ctrl+C to stop it.

It shows:

- once: the mapping size, the tick rate, the number of variables, the variables
  the reader uses that the sim does not publish ("used and missing"), and
  whether `Lat` and `Lon` are live;
- the tick, the session text counter, the track and length (with the raw
  `TrackLength`), the sim mode, the number of cars and the raw class names and
  numbers;
- the clock: `SessionTime`, `SessionTimeRemain`, laps total and left, and the
  time left, lap limit and clock the app makes of them;
- the session number, unique id, state, flags in hex and replay state, and the
  flag, yellow sectors, `no_racing`, session number and sector ends the app
  makes of them;
- the end and the grid: the white flag and the leader's laps at it, the lap
  after the clock (`clock_lap`, `clock_lap_done`), the number of
  `QualifyResultsInfo` rows, whether the places are the grid, and `CarIdxLap`
  for the first cars;
- your car raw (lap count, lap distance, speed, `YawNorth`, last lap, pit road,
  track surface, on track) and as the app sees it (number, driver, class, place,
  lap, speed in mph, pit state, lap and sector times, this lap's sectors so
  far, stops);
- raw fuel, tank size and share, the twelve tyre wear values and tyres
  available, then fuel, tank, tread, compound and new tyres left as the app sees
  them, and how far the map has got;
- once: the weather and compound variables the sim does not publish;
- the raw weather: `TrackWetness`, `Precipitation` with its unit and the scale
  the app reads it in, `WeatherDeclaredWet`, `Skies`, `TrackTempCrew`,
  `TrackTemp`, `AirTemp`, `WindVel`, and the weather the app makes of them;
- the tyres: `DriverTires`, `CarIdxTireCompound` for the first cars,
  `PitSvTireCompound` and `PitSvFlags`, and each car's compound and where it
  comes from;
- once: the incident and repair variables the sim does not publish;
- the incidents: raw `PlayerCarMyIncidentCount`, `PitRepairLeft` and
  `PitOptRepairLeft`, and the incident points and repair times the app makes of
  them;
- once: the pit menu fuel variables the sim does not publish;
- the pit menu's fuel: raw `PitSvFuel` with its unit and `PitSvFlags`, and the
  setting the app makes of them (`extra["pit_menu_fuel"]`);
- the lap counts: the incident points and `PlayerTrackSurface`, and whether the
  lap in progress and the last lap count, with what marked them.

While there is no data it prints the waiting message instead, once each time it
changes.

## Waiting messages

While the app has nothing to show, the main screen and the pit screen show one
of these messages.

| Message | What it means | What to do |
|---|---|---|
| Waiting for iRacing. Start it, then join a session. | The shared memory is not there, or the sim says it is not connected. | Start iRacing. |
| iRacing is running. Waiting for a session to load. | No drivers, track or track length in the session text yet. | Join a session. |
| Session found. Waiting for your car to join it. | You are not in the driver list, are a spectator, or your car has not been in the world yet. | Get in the car. |
| Your car is not in iRacing's telemetry: this session has more cars than the 64 iRacing sends to apps. Close iRacing, then in Documents\iRacing\app.ini under [Misc] set irsdkLogAllCar=1, and start iRacing again. | Your car's index is past the telemetry arrays (`PAST_ARRAYS`): iRacing sends 64 cars unless `irsdkLogAllCar` is on. | Do what it says. The app never edits `app.ini` itself. |
| Replay playing. Waiting for live driving. | A replay is playing. | Go back to live. |
| iRacing has stopped sending data. Waiting for it to start again. | No new data for 30 s. | Check the sim is still running. |
| iRacing's shared memory does not have the layout this reader expects (...). | An iRacing update has probably changed the layout. | See [After an iRacing update](#after-an-iracing-update). |
| Could not read iRacing's shared memory (Windows error ...). | The memory is there, but Windows refused to let the app read it. | Note the error number and report it. |
| The iRacing reader only works on Windows, on the PC running iRacing. | The app was started on another system. | Run it on the PC that runs iRacing. |
| Waiting for your car's data | A reading came without your car in it (from the app itself, not the reader). | Usually nothing: it clears with the next good reading. |

With `--source auto`, the first message is instead "Waiting for Le Mans Ultimate
or iRacing. Start one, then join a session."

For "Data stopped", no voice, port and network problems, see
[LE-MANS-ULTIMATE.md](LE-MANS-ULTIMATE.md#troubleshooting): they are the same
for both games.

## --source auto

`--source auto` (the packaged default) is in `race_engineer/auto_source.py`.

- It waits with "Waiting for Le Mans Ultimate or iRacing. Start one, then join a
  session." until one game publishes its shared memory. For iRacing, the
  connected bit must also be set.
- The check only opens each game's shared memory read-only, the same way the
  readers do.
- Le Mans Ultimate is tried first when both are there. The game in use is kept
  while it is running. If it has gone, or has nothing to show while the other
  game has something, the app switches. If neither has anything to show, it stays
  with the game in use and shows that game's message, so the screen does not
  flick between the two.
- Each game's reader is made the first time its game is seen and then kept, so
  a map being recorded survives a switch and back.
- The game is part of the session id, so a switch always starts a new session in
  the app.
- `--no-web-api` still applies to Le Mans Ultimate inside `auto`.
