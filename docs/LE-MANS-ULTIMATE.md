# Le Mans Ultimate: how the app reads the game

This page covers everything specific to Le Mans Ultimate (LMU): the game setting
it needs, how the game's data is read, what has been checked in the real game,
how to troubleshoot, and one open problem. For setting up and using the app, see
the [user manual](USER-MANUAL.md) and the [README](../README.md).

In short: the app reads the game's built-in shared memory and asks the game's
local web API for a few extras. It only reads. Nothing is installed into the
game, and nothing in the game is changed.

## Start it with the live game

From the source folder:

```powershell
python run.py --source lmu --lan
```

The packaged build (`RaceEngineer.exe`) starts with `--source auto` when you
double-click it: it uses Le Mans Ultimate when the game is running (and
iRacing when that is running instead; see [IRACING.md](IRACING.md#--source-auto)).

Start the app before or after the game. Until there is data, the screen says
what it is waiting for (see [Waiting messages](#waiting-messages)).

## The game setting it needs

The game must have **"Enable external plugins"** switched on. Without it the
game does not publish its shared memory, and the app keeps saying it is
waiting for Le Mans Ultimate.

The setting is stored in the game's settings file:

```text
<LMU install>\UserData\player\Settings.JSON
```

It is the line `"Enable external plugins": true` in the `"Game Options"`
section. If you edit the file by hand, close the game first. The game's own
note on this setting says you can switch it off when no plugins are needed, to
save some performance.

The same file holds `"WebUI port"` in the `"Miscellaneous"` section (6397 on the
PC this was developed on). That is the port of the game's local web API. The
app always uses 6397 and has no option to change it: if your game uses another
port, the web API extras will be missing, but everything else works.

## How the shared memory is read

The game publishes its data in a shared memory block named `LMU_Data`. The app
reads it in `race_engineer/lmu_source.py`.

| Question | Answer |
|---|---|
| Where does the layout come from? | The SDK headers the game ships in `<LMU install>\Support\SharedMemoryInterface\` (`InternalsPlugin.hpp` and `SharedMemoryInterface.hpp`, as installed in December 2026). The structures in `lmu_source.py` are copied from them. |
| How often is it read? | About ten times a second. Each read opens the block, copies what it needs and closes it again. |
| Can it write to the game? | No. The block is opened read-only. The reader never writes, never takes the game's shared-memory lock, never waits on the game's events, and never opens the game process. |
| How does it get a consistent copy without the lock? | It copies the scoring part (the session and every car) twice. When two copies in a row agree, it uses that one; if they keep differing, it uses the latest copy after a few tries. It does the same for your car's telemetry. |
| How does it know the game is still running? | The block holds the game's window handle. If that window no longer exists, the app treats the game as closed, even if another program keeps the memory alive. |
| What if the layout has changed? | If the block is smaller than the layout the app expects, it refuses to run and says so (see [Waiting messages](#waiting-messages)). |

### After a game update

A game update can change the SDK headers. If it does:

1. Run the [diagnostic printout](#diagnostic-printout). The first line shows the
   size the app expects; the next lines show the size the game published and
   the values read. If the game's memory is too small, it prints a message with
   both sizes instead.
2. If the app reports that the memory is smaller than it expects, or the values
   look wrong against the game's own screens, compare the headers in
   `<LMU install>\Support\SharedMemoryInterface\` with the structures in
   `lmu_source.py` and update the structures to match.
3. Run the tests (`python -m unittest discover tests`) and check the printout
   again in the game.

The size check only catches a block that got smaller. A field that moved inside
a block of the same size would not be caught, which is why step 2 compares the
values with the game's own screens.

## What the app takes from the game

Your own car is the one the game marks as the player's. Its telemetry is found
in the slot the game names, and checked by car ID; if that slot does not match,
the app searches the other slots.

### Session and timing

| What | From the game | Notes |
|---|---|---|
| Track name and length | Scoring info | Also used to name the saved track map. |
| Session type | Session number | Session numbers 10 and up are races. |
| Time left | Session end time minus current time, or the game's "time remaining" when there is no end time | In a race with a lap limit, the time left is also worked out from the leader's laps left and best lap; the smaller of the two is used. |
| Lap limit | Maximum laps, in races only | Ignored when it is 0 or absurdly large (no lap limit). With the clock it also says when the last 3 laps of a race begin: the radio's quiet end of the race (`radio.end_laps`; see [STRATEGY.md](STRATEGY.md#the-last-laps-the-quiet-end-of-the-race)). |
| Start and finish | Game phase, and your car's finish status | The green flag is when the game phase reaches "green". In a race, before the green flag and for 15 seconds after it, the app treats the field as not racing yet, so cars on the grid are not shown as incidents. In a race the session counts as finished when the game phase says the session is over or your car has a finish status. In practice, qualifying and warm-up the game goes straight to "session over" (phase 8) as the clock runs out, while the lap you are on still counts once it is finished: there the session counts as finished only once that lap is finished at the line, or your car is back in the pits or the garage, at the monitor, out (DNF or DQ), or 10 minutes after the clock ran out (`lapcount.ClockLap`, shared with the iRacing reader). Until then the lap time, sector and best lap calls go on as on any lap, and the update that crosses the line still logs and counts the lap (the practice data run's last lap too); from the next one the session is over. While that lap is driven `extra["clock_lap"]` is true; from the line on `extra["clock_lap_done"]` is, and so is `extra["player_finished"]`. **Not seen live yet:** the game counting that lap (the lap count going up, the finish status 1 at the line). Your own finish status (`mFinishStatus` not 0) is `extra["player_finished"]`: in a race it starts the chequered flag video on the Main and Pit screens, but not for a status of DNF (2) or DQ (3), which make your car "out" (`CarSnap.out`), not for a car stopped well short of the finish, and only if the app saw your finish happen: it saw your car racing before the flag, or saw you cross the line (an app started after your finish shows none). |
| Every car | Position, completed laps, lap distance, speed, pit state, number of stops, last and best lap, last sector times, lap start time, driver, class | Speed is worked out from the car's velocity and shown in mph. Lap times of -1 (none) are ignored. |
| Sector times | Last lap, last sector 1 and last sector 2 (`mLastLapTime`, `mLastSector1`, `mLastSector2`) | The game gives running totals; the app splits them into three sector times. Your sector 3 for the "Fastest sector" call comes from here at the line. |
| Sectors of the lap in progress (`cur_sectors`) | Current sector 1 and current sector 2 (`mCurSector1`, `mCurSector2`, running totals) | Sent as each sector is done, for the "Fastest sector" call. A value equal to the last lap's (`mLastSector1`/`mLastSector2`) is taken as the lap before's still showing, not this lap's; and a sector 2 is taken only with the sector 1 already taken on that lap. **Not seen live yet:** when the game clears these for a new lap. |
| Lap invalid (`extra["lap_invalid"]`) | Telemetry `mLapInvalidated` (your car) | A sector on a lap the game marks invalid is not counted as a best, and the lap is no clean lap (see the next row). A flag still up in the first second after the line is taken as the lap before's. **Not seen live yet:** how it behaves at the line. |
| Laps the game does not count (`CarSnap.lap_counts`, `last_lap_counts`) | Scoring `mCountLapFlag`, every car: 2 "count lap and time", 1 "count lap but not time", 0 "do not count lap" | The second word on lap validity, and the only one for the other cars (`lapcount.py`). The idea comes from [CrewChief V4](https://gitlab.com/mr_belowski/CrewChiefV4) (MIT licence; thanks to its authors: its LMU mapper marks an opponent's lap invalid when the flag is not 2, and the player's lap invalid when the flag is not 2 on a lap that is not an out-lap or an in-lap, keeping it so for the rest of the lap); the rules are the app's own code. A lap is marked not counted when the flag, having been seen at 2 on that lap, drops below 2, and stays marked to the line; a flag below 2 before it has been seen at 2 on the lap is taken as the lap before's carried over the line (an out-lap is below 2 all the way). Out-laps and in-laps (any time in the pit lane or the garage on the lap) are left aside, as CrewChief does. At the line the lap gets its verdict, `last_lap_counts`: false (not counted), true (at 2 all the lap, seen from its start) or None (not known). A lap not counted is not used for pace (your lap times, every car's pace, the gaps worked out from it, your stint against the car ahead, the tyre book, the stints, the crossover), best laps, sector bests (the timing table colours none of its sectors), the practice data run or the car book; your own lap is also marked `invalid` in the lap log, with `invalid_from` saying which flag said so (`count_lap_flag`, `lap_invalidated`), and `counted` beside it. When the game's best lap (`mBestLapTime`) is a lap it did not count, the best lap used is the quicker of the game's best before it and the laps seen counted. The lap time stays on the timing screens, and the live fuel, energy and tyre wear figures still count the lap (counted as it is driven; the saved session's averages, from clean laps only, do not). The app only reads. **Not seen live yet:** the flag on a lap with track limits or a cut, and which lap it describes in the update the car crosses the line (the app reads it only during the lap). |
| Cars on the grid | Lap distance before a car's first line crossing | A car with no laps that sits just before the line is treated as at the start of lap 1, not at 98% of a lap. |
| The game's own gaps (`CarSnap.behind_leader`, `behind_next`) | `mLapsBehindLeader` / `mTimeBehindLeader` and `mLapsBehindNext` / `mTimeBehindNext`, every car, in a race only | Passed on as (whole laps, seconds) by `lmu_source.game_gap`: the leader is (0, 0.0) behind itself with nobody ahead; a car that is not leading and reads 0 laps and 0.0 s behind has a figure the game has not filled, and a figure that is not a number, below 0 or absurd is none. **Not seen live yet:** how often the game refreshes them. |

**Gaps between cars.** In a race, for two cars of your class on the same lap,
the app uses the game's own time gap where it is valid (the car behind's
`mTimeBehindNext` when the two are next to each other overall, else the
difference of their `mTimeBehindLeader` when both are the same number of laps
behind the leader; never below 0 or a lap time or more). Otherwise (other
classes, cars a lap or more apart, no valid figure) it works the gap out from
each car's own pace and the lap shape, as before. Each gap says which it is
(`gap_from`: `game` or `estimate`), and each lap the game's gap to the class
cars ahead and behind is logged beside the app's own (`game_gaps`). In
practice, qualifying and warm-up the places go by best lap, and every gap is
the difference in best laps (`best_lap`), not distance on the road. Both ideas
come from [CrewChief V4](https://gitlab.com/mr_belowski/CrewChiefV4) (MIT
licence; thanks to its authors: its game state mapper uses the game's gap
ahead in a single-class Le Mans Ultimate race on the same lap, and outside a
race it sets the gaps ahead and behind in class as the difference in best laps,
"not on track delta but diff on fastest time"); the rules are the app's own
code. The app only reads these figures.

**Race pace and the gap trend.** Each car's race pace (`pace_s`, the middle of
its last five laps that count: none the game took away by `mCountLapFlag`) is
on Main's timing table, and in a race your pace against the fastest of your
class ("Class pace: you're 0.3 off the fastest.", in the lap call every 5
laps at most). The gap trend to the class cars ahead and behind ("Closing 0.4
a lap on the car ahead, gap 2.1.") follows the gap the app uses, the game's
own or its estimate, and starts again when that changes from one to the other:
the two are different sums. Nothing here uses a yellow: a local yellow never
stops the trend or the pace (see [STRATEGY.md](STRATEGY.md#gaps-and-rivals)).

**How the stops worked out.** After your stop and a class rival's (the
undercut's or cover's car, else the class car just ahead or behind), within 3
laps of each other, Bernie says once how they went, from the same gaps, the
game's own where valid: "Undercut worked. You're ahead of car #23 by 1.8, you
gained 4 seconds in the stops." Each stop must be a real standstill for service
by its stop record: a drive-through, a penalty (`mNumPenalties` falling in the
visit, or one you still had to serve) or a repair that makes it unfair, and
nothing is said. A yellow never lets the cycle go: Le Mans Ultimate has no
full-course yellow (see [STRATEGY.md](STRATEGY.md#after-the-stops-how-the-cycle-worked-out)).

**Catch or defend at the end.** With about 3 laps to go, once a race, Bernie
projects the gap to the class car ahead and behind to the flag, from the same
gaps (the game's own where valid) and how fast they closed over your last few
clean laps: "Car #7 ahead, 2.1 seconds. Closing 0.6 a lap. You'll be on him on
the last lap." In a race to time the last laps begin only once the app is sure
of them. A lap with a local yellow lit anywhere on the track is left out of the
closing rate (a car may have lifted for it), and so is one the game did not
count; that is all a yellow does here: Le Mans Ultimate has no full-course
yellow, so nothing stops the call for one. Only a car under 30 seconds away, and
never one in the pits or with a stop still to make (see
[STRATEGY.md](STRATEGY.md#catch-or-defend-at-the-end)).

Le Mans Ultimate has no safety car and no working full-course yellow: it has
local yellow flags only, and they do not slow the field (see [Flags](#flags)).
As a precaution, any car whose class name contains "pace" or
"safety" is left out of the car list.

### Replays, the monitor and the AI

The idea comes from [CrewChief V4](https://gitlab.com/mr_belowski/CrewChiefV4)
(MIT licence; thanks to its authors: its LMU mapper reads nothing while no
player's car has a live driver, which is a replay, and takes the driver as in
the car only while `mInRealtime` is 1; its spotter is off at the monitor). The
rules below are the app's own code. The app only reads: shared memory, and GET
on the web API. It never drives the car or sets the pit menu.

| What | From the game | What the app does |
|---|---|---|
| A replay playing | Your car (`mIsPlayer`) with no live `mControl` (0 you, 1 the AI, 2 a remote driver): 3 (replay) or -1 (nobody). Or no car marked as yours and every car's `mControl` 3. | A short wait, like iRacing's replay: Main and the Pit screen say "Replay playing. Paused until you are back in the live session." Nothing from the replay is read: no lap, fuel, energy, tyre wear, lap time, map point or practice figure is counted, logged, learnt or said. When the replay ends the same session goes on (the replay's clock is not taken as a restart), and a practice data run carries on with it. |
| At the monitor or in the garage screen | `mInRealtime` 0 (`extra["in_realtime"]` False) | No lap is clean (no fuel, energy, wear, lap time, sector, crossover, pit lane or cold-tyre figure from it; a practice data run takes no figure from it either), no car's samples go to the map (a lap in progress then is dropped), and no driving call is made: no lap time, gap, traffic, "Clear.", box countdown or tyre call (held calls wait). What the garage needs before the car goes out goes on: the practice data run's lines and the race brief are said, the pit menu is read, the repeat key answers, and the race plan and the brief are worked out as ever. The lap log marks the lap `"not_driven": "monitor"`. The live state says `session.in_car` false. |
| The AI driving your car | Your car's `mControl` 1 (`extra["player_control"]` `"ai"`) | Its laps are not clean ones and are not drawn on the map, quietly: nothing is said about it. The lap log marks the lap `"not_driven": "ai"`. The pit limiter reminders are off then too (see the Pit limiter row). |

### Classes

The game's class names are mapped to the names the screens have colours for:

| Game says | Shown as |
|---|---|
| hyper, hypercar, lmh, lmdh | Hypercar |
| lmp2, lmp2_elms, lmp2 elms | LMP2 |
| lmp3 | LMP3 |
| gt3, lmgt3 | LMGT3 |
| gte, lmgte | GTE |

Any other name is shown as the game gives it ("Unknown" if it is empty). Only
GT3 has been seen live.

### Slower classes ahead

Driving a faster class (a Hypercar, an LMP2), Bernie says when you are catching
cars of a slower class, once per group: "GT3s ahead, two cars, 3 seconds." In a
race she adds "they're fighting" or "one is their class leader" when it is
true. The idea comes from [CrewChief V4](https://gitlab.com/mr_belowski/CrewChiefV4)
(MIT licence; thanks to its authors: its multi-class warnings call the slower
cars ahead, say when they include their class leader or two of them are
fighting, within 30 m of each other on the same lap, skip cars stopped or in
the pits, and do not warn twice about the same drivers); the rules are the
app's own code, in seconds rather than metres (`traffic.py`). It reads only
what the traffic calls already read from the shared memory: each car's class,
place (`mPlace`, for the class places), laps, lap distance, speed, pit lane
flag and finish status. Never for a car under 11 mph (18 km/h, CrewChief's 5 m/s),
in the pit lane or out of the race. A group is said once, as its nearest car
comes within 3 seconds and you are gaining on it; never under 1.5 seconds; at
most one every 45 seconds (15 with a class leader or a fight in it); said only
with the voice free and after the radio's pause after its last call, and never
while another car is alongside or in a pack.
Not on a race's first lap. The app only reads: nothing is written to the game.
**Not yet seen live:** the call in a real multi-class race.

### A car of your class lapping you

In a race, a car of your own class a lap or more up on you that comes up behind
you to lap you is called once, 4 to 0.6 seconds behind: "Class leader behind,
car #7, 2 seconds. He's lapping you." for P1 in the class, else "Car #7 behind,
a lap up, 2 seconds. He's lapping you." It reads what the traffic calls already
read: each car's class, place (`mPlace`), completed laps (`mTotalLaps`), lap
distance (`mLapDist`), speed and pit lane flag. "A lap up" is from the laps and
how far round the lap each car is, so a car of your class fighting you on your
own lap is never called. At most once per car every 4 minutes; never with
either car in the pit lane, never in practice, qualifying or warm-up, nothing
before the start or after your finish. A faster class closing is still called
first. LMU has no full-course yellow, so a yellow never quietens it.
**Not yet seen live:** the call in a real race.

### Flags

| What | How it is read |
|---|---|
| Full-course yellow | **Le Mans Ultimate has none**: no safety car and no working full-course yellow. The app never reports one from this game (`extra["full_course_yellow"]` is always `None`, and `session.full_course_yellow` in the state is null), so a yellow never makes a pit stop cheap here, never switches the undercut or the cover off, never spoils a lap and never quietens the calls. The game still has a phase for one (6, from rFactor 2): if it ever shows, the app passes it on as all three sectors yellow, "Yellow: sectors 1, 2, 3", and nothing more. Up to 0.7.1 the app took that phase, or a yellow in all three sectors at once, for a full-course yellow: at Barcelona on 18 December 2026 that called stops cheap with every car at racing speed. A league that runs its own full-course yellow by hand is not recognised. iRacing's "pits closed" under its caution and its furled black flag (a slow-down, not a penalty) never apply here: this reader sends neither `pits_open` nor `slow_down`, so Le Mans Ultimate's penalties and box calls are as they were. |
| Local yellows | The only yellows the game has. They do not slow the field: away from the incident every car is still racing. The three sector flags in the scoring info. A value of 1 means yellow. The order is sector 1, 2, 3. All three at once is still three local yellows. This was checked live: a car stopped in sector 2 raised the second flag, and a car crawling through sector 3 raised the third. (The per-car sector number uses a different order; see [Track maps](#track-maps).) Bernie says a yellow ahead (`yellows.py`): when the sector the car is in, or the next one, goes yellow, "Yellow in sector two." once. The idea comes from [CrewChief V4](https://gitlab.com/mr_belowski/CrewChiefV4) (MIT licence; thanks to its authors: its LMU mapper reads the sector flags in the green phase, and its flags event names a sector that goes yellow when it is the one the car is in or the next one); the rules are the app's own code. The sector the car is in is the game's own sector number for the car (`mSector`, 1 in sector 1, 2 in sector 2, 0 in sector 3: the number the sector ends are learnt by, see [Track maps](#track-maps)), sent as `extra["player_sector"]`, the same sectors as the flags; so a lap the game gives no sector times for (`mCurSector1`, `mCurSector2`) still looks ahead from the right sector. Two at once are one call ("Yellow in sectors two and three."), all three lit is "Yellow in all three sectors." (never a full-course yellow). At most once a lap for each sector, never twice within 20 seconds, nothing when it clears, never in the pit lane, at the monitor or with the AI driving, not in the first 15 seconds of a race, not for the sector the car's own stop lit (nearly stopped, under 30 km/h (about 19 mph) on the track: nothing is said then, and the sector it stopped in, lit then or within 10 seconds of getting going again, is not said on that lap), and nothing after the flag. News only: never a reason to pit. **Not yet seen live:** the call. |
| Stopped or slow car ahead | Every car's `mLapDist` (the road distance ahead, round the lap), `mLocalVel` (its speed), `mInPits` and `mInGarageStall`, `mPitState` and `mFinishStatus`, and `mPathLateral` against `mTrackEdge` (where it is across the road) | Read for the stopped or slow car call (`hazards.py`): Bernie says "Stopped car ahead, on the left." (or "Slow car ahead, off track on the right.", "Stopped car ahead, in the middle.") once, about 8 seconds before you reach a car within 400 m ahead that has stopped (under 6 mph) or is crawling (under 55% of the speed you normally do at that spot and at least 31 mph under it, learnt from your own laps). `mPathLateral` is the car's distance from the game's "very approximate" middle of the road, `mTrackEdge` the edge on the same side: beyond the edge is off the track, the sign is the side (positive right, as in rFactor), within 30% of the way to the edge is the middle (`hazards.track_place`, sent as `CarSnap.side` and `off_track`). Never for a car in the pit lane or its garage, or one out of the race (`mFinishStatus` 2 or 3); never slow (a stopped one still is) for a car that has asked for a stop or is entering the pits (`mPitState` 1 or 2) or one just out of the pit lane; never with you in the pits, at the monitor or with the AI driving, never in the first seconds of a race, nothing after the flag. The game has no safety car and no working full-course yellow, so a slowed field is never assumed. The game gives no sign of a lone (private) qualifying session, so the call is made in every session there. News only: never a reason to pit. The rules are the app's own code; it only reads the game. **Not yet seen live:** the call, and the sign of `mPathLateral` (which side is positive). |
| Finish | The game phase for "session over", or your car's finish status. Outside a race, only once the lap you were on as the clock ran out is finished at the line, or you are back in the pits or the garage (see Start and finish above). |

### Your car: fuel, virtual energy, tyres

| What | From the game | Notes |
|---|---|---|
| Fuel | Fuel in litres and tank capacity | If the game gives no capacity, the largest fuel figure seen is used. Telemetry arrives in the garage too, not only on track. |
| Virtual energy | A fraction from 0 to 1, shown as a percentage | Shown only once a value above zero has been seen in the session, so a car without virtual energy shows no energy figure. If a build ever reports a percentage instead, the app copes. |
| Tyre wear | Wear per wheel: front left, front right, rear left, rear right | 1.0 means new; shown as tread left in %, as the game shows it. Every tyre figure the app shows or says is % left, a new tyre 100% (the Race Day Brief's plans, Main, the Pit page, Bernie's brief and the tyre warning: "down to 27 percent left, the limit is 25."); the plans work in % worn inside and turn it at the last moment, so "9%" is never a worn figure. A tyre with under 2% tread left (a puncture or a destroyed tyre) is shown as failed, and the voice says, for example, "The front left tyre has failed. Box this lap." |
| Punctures | `mWheel[].mFlat` (the game's flat flag) and `mWheel[].mPressure` (kPa), FL FR RL RR | Read for the puncture watch (`punctures.py`), sent as `extra["tyre_flat"]` and `extra["tyre_pressure_kpa"]` (None for a figure that is not a number). The idea, and the 30 kPa line, come from [CrewChief V4](https://gitlab.com/mr_belowski/CrewChiefV4) (MIT licence; thanks to its authors: its LMU mapper reads a flagged wheel as 0 kPa, and its damage reports take a tyre under 30 kPa as a puncture); the rules are the app's own code. A tyre is punctured when the game marks it flat (at once), when it reads under 30 kPa while another tyre reads 60 or more, or when it has lost 30 kPa more from its own highest since the pit exit than any other tyre has from theirs and reads the lowest of the four; the pressure rules must hold for 2 seconds. Four pressures all the same, or none at 60 kPa or more, are not read. Tyres warming up all rise; a slow lap or rain cools all four together; a lock-up heats one tyre a little and it falls back; two tyres drifting down together are not one tyre losing air: none is a puncture. Never in the pit lane or the garage, and the highest pressures start again at the pit exit (new tyres go on cold). Bernie says it once, at once, as the box call ("Puncture, front left. Box this lap." with what the car takes); the stop is planned for this lap with new tyres on that tyre's axle at least ("Front Mediums. Keep Rears."; tyres down on both axles: all four), and Main and the Pit screen show the tyre. The puncture clears once the tyre is changed: in the pits its tread goes up, or it is no longer flat and its pressure is 20 kPa or more over its lowest; anywhere, its tread back up 5 points. **Not yet seen live:** how `mFlat` and `mPressure` move on a puncture, and what `mWear` does to the punctured tyre. |
| Lost wheel and bodywork | `mWheel[].mDetached` (a wheel off the car), FL FR RL RR, and the car's own `mDetached` (a part of the car off it) | Read for the lost-part watch (`lostparts.py`), sent as `extra["wheel_detached"]` and `extra["part_detached"]`. The idea comes from [CrewChief V4](https://gitlab.com/mr_belowski/CrewChiefV4) (MIT licence; thanks to its authors: its LMU mapper takes a detached part as major damage, a part and a wheel as the car destroyed, and a detached wheel as damage to that corner); the rules are the app's own code. Either flag is major damage at once (`state["damage"]["major"]`, with `lost_wheels` and `lost_bodywork`), whatever the dent total says. Bernie says it once, at once, before any other call: "You've lost the front left wheel. Box." or "Bodywork off: heavy damage. Box this lap."; with the box call for the lap still to say it is that call too, with what the car takes and "Repair the damage.". The stop is planned for this lap with the repair in it; with no repair figure above 0 from the game, a lost part is at least 4 dent points of repair (about 44 s at 11 s a point, or what your repaired stops in that class took). Main marks the wheel "WHEEL LOST", the damage line says what is off, and the stop box adds "Repair"; the Pit screen shows "BOX THIS LAP" with "Front left wheel lost." or "Bodywork off: heavy damage.". It is found only out on the track with the car driven live by you: never in the pit lane or the garage, at the monitor, with the AI driving or in a replay (a part still off when you are back in the car is found then). It clears with the repair: the flag read off in the pits. Out on the track a flag that has read off for 10 s is let go too, quietly (a reading that was never real). A puncture or a failed tyre on a wheel that is off is not called as well. **Not yet seen live:** how `mDetached` moves when a wheel or a part comes off, and when the repair puts it back. |
| Pit limiter | `mSpeedLimiter` (switched on), `mSpeedLimiterAvailable` (the car has one), and the session's `mInRealtime` with the player's `mControl` (the driver in the car and driving it: not at the monitor, not the AI) | Read for the limiter reminders (`limiter.py`), sent as `extra["limiter"]` (`available`, `on`, `live`). The idea comes from [CrewChief V4](https://gitlab.com/mr_belowski/CrewChiefV4) (MIT licence; thanks to its authors: its pit stop event reminds the driver to engage the limiter at the pit entry and to disengage it after the pit exit, no more than once every 30 seconds, and its LMU mapper takes the limiter as not there at the monitor); the rules are the app's own code. Bernie says "Limiter." at once as the car comes into the pit lane with the limiter off and moving (not a car put back in the garage), and "Limiter off." 2 seconds after the pit exit if it is still on (switched off in time, or back into the pit lane: nothing). Each at most once every 30 seconds, never when the car is not being driven live, never for a car without a limiter, and nothing after the flag. Main shows a small "Limiter on" (green) or "LIMITER OFF" (red) chip beside the flag while the car is in the pit lane. The app only reads: it never touches the limiter or the pit menu. **Not yet seen live:** the three fields in a real session. |
| Brake temperature | `mWheel[].mBrakeTemp` (kelvin), FL FR RL RR | Read for the brake warning (`brakes.py`), sent as `extra["brake_temps_c"]` in C (273.15 taken off, as [CrewChief V4](https://gitlab.com/mr_belowski/CrewChiefV4) reads it: its LMU mapper notes the field is "reported in Kelvin"; MIT licence, thanks to its authors; the idea and the kind of figures are CrewChief's, the code is the app's own). None unless all four are given. Each lap is judged whole (from the line, out of the pit lane, driven live) against CrewChief's brake lines for the class: LMGT3 and an unknown class as iron brakes (stone cold under 150 C, cooking from 1000 C), GTE, LMP2, LMP3 and Hypercar as ceramic (150 and 1200), the types its `carClassData.json` gives these classes. Cooking: at or over the line for a second or more of the lap; stone cold: the peak under 150 C all lap with the car above 75 mph for 30 s of it. Bernie says "Front brakes very hot, peak 1050, 1080." at the line, from the third lap of the session, once a lap at most, never in the pit lane, not again for the same brakes until all are back in the window. Main's tyre panel shows the four brakes. **Not yet seen live:** the figures in a real session, and whether the lines suit the game's cars. |
| Tyre temperature | `mWheel[].mTireInnerLayerTemperature[3]` and `mTireCarcassTemperature` (kelvin), else the surface `mTemperature[3]`; `mOptimalTemp` kept as data | Read and judged the way [CrewChief V4](https://gitlab.com/mr_belowski/CrewChiefV4) does it (MIT licence; thanks to its authors, who get Le Mans Ultimate's tyre temperatures right; the app follows their approach in its own code). At each of the three points the inner layer averaged with the carcass; where either is not given (0, NaN or infinite) that point's surface; the tyre's figure is the mean of its points. That figure is THE tyre temperature: every call, the main page and the Pit page use it (`tyre_temps_from` says `inner_carcass`, `surface` or `mixed`). Cold or hot is judged on each tyre's peak over the lap (started again at each line and at the pit exit; over the first half of a lap the lap before's peak still counts, so a report at the line judges a whole lap), never on `mOptimalTemp`: for GT3, GTE, LMP2 and Hypercar cold under 55 C, in the window from 55, hot from 95, very hot from 140 (another class the same on dry tyres; on wets 40, 80, 105; on inters 60, 95, 110). The figure said is the temperature now. The tyre temperature warning comes from the third lap of the session, never in the pit lane, once a lap at most. **Seen live** at Interlagos on 22 December 2026 (McLaren 720S LMGT3 Evo, race pace, laps of 1:37.6): the game's Tyres screen showed 84.3, 88.9, 72.7 and 75.6 C, all green, with an optimal of 92; the inner layer read 73 to 77, the carcass 75 to 77, and the surface only 50 to 70 (the rears 50 to 55 all session). On the surface every tyre was called cold; on the inner layer and carcass, and on the screen's own figures, all four are "All in the window." with no warning. Every layer is kept (`tyre_inner_c`, `tyre_carcass_c`, `tyre_surface_c`), and the lap log keeps the figure used and what it was made from. |
| Tyre compound | Front and rear compound names | Shown as one name, or "front / rear" when they differ. The kind (slicks, inters, wets) is worked out from the name ("Wet" is wets; Soft, Medium and Hard are slicks). |
| Damage | `mDentSeverity` (added up over the car's eight parts, 0 to 16), `mLastImpactET` and `mLastImpactMagnitude` | A rise in the damage level starts a hit of your own (a spin, contact or tyre hit), and a fall means the damage was repaired. With no repair time above 0 from the web API, the repair is reckoned at about 11 seconds a damage point, or what your repaired stops in that class took. The last impact marks contact in the pit lane in the pit log, and tells damage with nothing hit from contact: when the damage level rises and the last impact shows none, of any size, in the 5 seconds before or since, with no tread lost, the app says "Body damage, 1 point." and not "Contact." (at Barcelona on 18 December 2026 the level went 0 to 1 just after a pit stop with nothing touched; how big a real hit reads in `mLastImpactMagnitude` has not been measured, and the game keeps only the last impact, so the size is not used: only `mLastImpactET`). **The damage level was seen live** at Barcelona on 16 December 2026 (LMGT3): 0 to 1 in a spin, 1 to 2 and 2 to 3 in contact, and down at the stop that repaired it (see [Damage and the repair](#damage-and-the-repair)). The last impact has not been seen live. |

Rates per lap (fuel, energy, wear) are worked out by the app from these
figures, lap by lap. The rules for which laps count are in
[STRATEGY.md](STRATEGY.md).

Because Le Mans Ultimate measures every tyre's tread on track, the app can see
a spin or a crash take a lump of tread off the tyres, and how much off each
corner. That lump is kept out of the wear rate, and the wear is measured again
from the laps after it (see
[STRATEGY.md](STRATEGY.md#your-own-spin-contact-or-tyre-hit)).

### Track limits

**Not yet seen live.** Le Mans Ultimate publishes your track limits points in
its shared memory, as three small whole numbers:

| Field | Where | What the SDK says |
|---|---|---|
| `mTrackLimitsSteps` | Your car's telemetry | Your points, in steps: "Normalized track limits points (TrackLimitPoints * TrackLimitStepsPerPoint)" |
| `mTrackLimitsStepsPerPoint` | The session's scoring | How many steps make one point |
| `mTrackLimitsStepsPerPenalty` | The session's scoring | How many steps bring the penalty |

The app shows points = steps / steps a point, against the penalty at steps a
penalty / steps a point ("Track limits 2.5 / 4"), on the pit screen, in the
main page's top bar, on the radio when the points go up, and on the Shift+8
key (see the [user manual](USER-MANUAL.md#track-limits) and
[API.md](API.md#track_limits)). It is "not known" (hidden, never said) when
steps a point is 0 (zeros, which a session with track limits off is expected to
give) or the penalty is under a point. The game's own event settings call
the penalty a drive-through for "exceeding" the points allowed; the SDK
counts "steps per penalty". Which of the two the penalty comes at (on reaching
the figure, or one step past it) is not yet known: the app treats reaching it
as the penalty.

**After the next Le Mans Ultimate session, check them:**

1. The radio log of that session (`logs\<track>\<stamp>-radio.jsonl`) has a
   `"event": "limits"` line each time one of the three figures changed, with
   the points and limit the app made of them. The radio log opens at its first
   call, so the first `limits` line has the figures as they were then (changes
   before it, in the menus, are not written). List them with:

   ```powershell
   python tools/radio_log.py logs\<track>\<stamp>-radio.jsonl
   ```

   The "Track limits" part lists each change: "lap 7 at 612.4 s: steps 2, a
   point 2, a penalty 8 -> 1 of 4" (or "not known").
2. Or, during the session, run the [diagnostic printout](#diagnostic-printout):
   its "track limits (raw)" line shows the three figures once a second.
3. Compare with the game: the points shown in its own on-screen display, the
   setting the event was run with ("Track Limits Points Allowed", 5 by
   default), and the lap the penalty came on. If the figures stay 0, or the
   points do not match, the reading is wrong: say so before trusting the
   gauge or the call.
4. Look for gaps: a `limits` line whose figures are all 0 between two lines
   with the same real figures means the game dropped them for a moment. The
   radio keeps the count from before such a gap (a moment with no figures at
   all makes no line), so the next rise is still said; check that it was.

**The web API:** the game's menus (read from its own files, December 2026)
only ask the web API for the event's settings: "Track Limits Rules" (Off,
Default, Strict or Relaxed) and "Track Limits Points Allowed". Nothing in them
asks for a driver's live points, so the app uses shared memory only.

### Pit state and car numbers

- A car counts as in the pits when the game says it is in the pit lane or in its
  garage stall. The number of stops comes from the game's per-car count.
- Shared memory has no car number field. The app takes the number from the
  entry name, which looks like `Team Name 2025 #51:LM`, because that is the
  number painted on the car. For a custom team the web API gives a different
  number (77 for the car named #397), so the web API's number is only used when
  the name has no number. If neither has one, the game's slot ID is shown.
  The web API's numbers arrive a few seconds after the app starts, so until
  then such a car shows its slot ID. After an app restart mid-race, its stops
  in the resumed stops file wait for its real number rather than being lost.

### Every car's stops

What each car's stop was for (see
[STRATEGY.md](STRATEGY.md#every-cars-stops)) is judged from these, read for
every car on every poll:

| What | From the game | Notes |
|---|---|---|
| Fuel | `mFuelFraction`, 0 to 255 (the SDK says "fuel or battery") | Taken as shown once any other car's reading moves; when none moves for 3 minutes it is taken as hidden on that server and each fill is estimated from the laps. |
| Pit state | `mPitState`: 0 none, 1 request, 2 entering, 3 stopped, 4 exiting | When the game fills 3 for other cars, its span times the stand; otherwise the time the car stood still. |
| Garage | `mInGarageStall` | A garage visit says nothing about the tyres. |
| Penalties | `mNumPenalties` | A fall during the visit is a penalty served. |
| Who drives it | `mControl`: player, AI or online | Tags the pit lane samples kept in the track file. |
| Driver change | `mDriverName` | Turned at once into a short salted code held in memory only; the name is never kept or written. A change starts that car's pace laps again (`rivallaps.py`). |
| Tyre wear | The car's telemetry slot, `mWheel[].mWear` (1 = new) | A wheel rising by more than 0.005 was changed. |
| Dents | The car's telemetry slot, `mDentSeverity` | A rise since the last stop is damage; a fall over the stop is a repair seen. |
| Compound and model | The car's telemetry slot (`mFrontTireCompoundName`, `mRearTireCompoundName`, `mVehicleModel`) | A new compound at the stop is a tyre change. |
| Contact, damage, penalties | The message stream in scoring (`scoringStream`) | Read by slot number in brackets ("(12)"); names are dropped as the lines are read. |
| Standings field names | The web API's `/rest/watch/standings` | Only the field names are kept (no values), written into the stops file to learn which ones the game gives. Not used yet. |

An empty telemetry slot gives no wear and no dents (not known), never zero.

A lap in which a car was in the pit lane (`mInPits`), or its `mNumPitstops`
went up, has no closing rate to it for the gaps on the radio, Main and Claude:
a stop is not pace (see [STRATEGY.md](STRATEGY.md#gaps-and-rivals)). Le Mans
Ultimate has no safety car and no working full-course yellow, so a yellow
never takes a lap out of a car's pace there.

A car standing still in its box in the update it is first seen in the pit lane
did not drive in then. A saved race resumed, a tow or a reset to the pits does
this: the game says "not in the pits" for one update with the car at 0 mph,
then "in the pits". Such a visit is not timed, is not one of the car's stops
and is not written to the stops file; the car's stint ends there and its tyres
count as not known. For your own car the rejoin place is worked out from the
time left to stand and the pit lane after the box only (see
[STRATEGY.md](STRATEGY.md#where-you-come-out-after-a-stop)). Both came from
Barcelona on 18 December 2026, where the app was started with the car in its
box: it said "Out P26" for a car that came out P9, and wrote the visit down as
a stop with a 13 s pit lane.

### The game's results files

After each session the game writes an XML results file into
`<game folder>\UserData\Log\Results`, named by date and time and session, for
example `2026_12_16_20_15_38-41R1.xml` (`R1` the race, `P1` practice, `Q1`
qualifying). The app reads race files only, after the race, and never writes
there (results_xml.py; see
[the user manual](USER-MANUAL.md#checked-against-the-games-results)).

**Finding the folder.** The setting `lmu_results_dir` in `settings.json` (the
start window's **LMU results folder** box or the Setup page; the game's folder
or the Results folder itself), else the running `Le Mans Ultimate.exe`'s own
path, else Steam's libraries (`HKCU\Software\Valve\Steam` `SteamPath`, read
only, and `steamapps\libraryfolders.vdf`). When two libraries both hold the
game, the one whose Results folder holds race files wins.

**What the file holds**, as seen in 119 real race files (the owner's, read only,
counted not copied):

| What | Where | Notes |
|---|---|---|
| The race's start | `RaceResults/Race/DateTime` (epoch seconds) | Matches the session start the app logs; the file is written at the session's end. |
| Online | `ServerName` | Present only for an online race. Online every car says `isPlayer` 1 and `PlayerControl`, so the app takes your car from your lap times, never from `isPlayer` (offline `isPlayer` is right). |
| Fuel shown for other cars | `ClientFuelVisible` | 3 (all shown) or absent offline; 2 on servers that hide it: the `fuel`, `fuelUsed`, `ve`, `veUsed` and `tw*` attributes are then missing. |
| Each lap | `Driver/Lap`: `num`, `p`, `et` (the lap's **start** time), the lap time as text, `pit="1"` (the in-lap), `fuel`, `fuelUsed`, `ve`, `veUsed`, `twfl` to `twrr` (1 = new), `fcompound`/`rcompound` ("0,Medium") | Fuel and wear are read at the **end** of the lap. A lap time or `et` can be `--.----`: a missing lap time is worked out from the next lap's `et` (on every lap that has both, the two agree within 0.02 s), and never used to match your laps. Wear of 0.000 on all four wheels means not recorded (whole files, the first stints, or one car), not four worn-out tyres. A first lap flagged `pit="1"` with no time is a pit-lane start, not a stop, unless a penalty was served before the end of lap 2 (a lap-1 drive-through). |
| Driver swaps | `Driver/Swap startLap endLap` | The name is the element's text. A swap at the stop on lap `startLap - 1`. |
| Driver changes | `Stream/DriverChange` | `Slot=N Vehicle="... #num:LM" Old=".." New=".."` |
| Penalties | `Stream/Penalty` | Newer files give the penalty received as attributes (`Driver`, `ID`, `Penalty`, `Time`, `Laps`, `Reason`); a served line has only `et` and a name in its text. |
| Contact | `Stream/Incident` | `Name(slot) reported contact (force) with another vehicle Name(slot)`. |
| No yellow marker | | The file says nothing of a yellow, and the game has no full-course yellow of its own. The app looks for the whole field slowing down (a pile-up everyone slowed for, or a league's own full-course yellow run by hand) and keeps stops made then out of the pit lane figures (none was found in the 119 files). |

Every real file starts with `<!DOCTYPE rF [<!ENTITY rFEnt "rFactor Entity">]>`,
so the app allows exactly that line and refuses any other DOCTYPE or ENTITY.
One file had junk after `</rFactorXML>` (a trailing ","), which is cut off. The
chat lines, `Score`, `TrackLimits` and `Sector` are dropped as the file is read;
driver and team names are used only while reading, to tie the stream's lines to
cars, and never kept. Parsing and checking all 119 files took about 3 s.

**What the app learns from them.** Every clean stop in a race file is a sample
for the pit times learnt (pitbook.py, `logs\stand-book.json`): what a whole
fill, four tyres, two tyres, a driver swap and the pit lane take, per class,
with a track's own figures once it has 5 stops that fit. The fill is virtual
energy where the class has it, else fuel; the tyres changed come from the
wear rising (or a new compound), never from a guess. Stops made while the
whole field was slow, second visits, garage visits, a car's last stop and
stops with a penalty are left out, and a file from a server that hides fuel
(`ClientFuelVisible` 2) gives only stint lengths and drive-through lanes. AI
crews and online crews are kept apart once a class has 5 online stops (an AI
crew changes four tyres in about 10 s in those files, an online crew in about
18 s). **Learn from past races** on the Setup page reads the files already on
this PC, with no game running. How the figures are worked out, how sure they
must be before they are used, and their limits, are in
[STRATEGY.md](STRATEGY.md#pit-times-learnt).

When the app found the folder itself, the start window's and the Setup page's
**LMU results folder** box shows a grey hint, "Found automatically, nothing to
set". It is only a hint, never saved as a folder.

### When the app starts fresh

The app starts new fuel, tyre and lap records when the track, the session, or
your car changes, and when the session clock jumps back by more than 5 seconds
(a restart).

### Weather and every car's tyres

The weather comes from the scoring info in shared memory, on every poll:

| What | From the game | What the app does with it |
|---|---|---|
| Rain | `mRaining`, 0 to 1 | Raining from 5% held 20 s; stopped under 2% held 45 s. Shown in percent, in words ("Drizzle", "Light rain", "Rain", "Heavy rain"). |
| Track wetness | `mAvgPathWetness`, with `mMinPathWetness` and `mMaxPathWetness` (the driest and wettest parts of the racing line), 0 to 1 | The trend (getting wetter, drying), a drying track, a dry line (the driest part under 10% while the wettest is 30 points wetter), iRacing's wetness words, the wetness band for matching earlier sessions, and when other cars are taken to have gone to wets. |
| Track and air temperature | `mTrackTemp`, `mAmbientTemp`, °C | Shown; dry laps of earlier sessions are matched within 10°C of the track now. |
| Wind | The size of the `mWind` vector, taken as m/s | Shown in mph. **The unit is not confirmed.** |
| Cloud | `mDarkCloud`, 0 to 1 | Sent to the pages; not shown. |

Rain, wetness and cloud are clamped to 0 to 1, and a value that is not a number
is left out. Every car's compound is
read from its telemetry slot (the front and rear compound names). Your own car
always has them; **whether the game fills them for other cars, offline or
online, has not been seen.** Where it does, those cars' tyres are shown as the
game gives them; otherwise the app works them out from when they pit and how
wet the track is, and checks that against their lap times (see
[STRATEGY.md](STRATEGY.md#which-kind-of-tyre-each-car-is-on)).

**The game's forecast: a chance, marked as the game's.** The web API's
forecast (see [The weather forecast](#the-weather-forecast)) gives a chance of
rain at five points through each session. The app uses it only to mark the
stints of a plan that may need wets and to give Bernie's race brief one line
("Rain 40 percent forecast at half distance."). Every call still reacts to
what is happening: the rain, the track's wetness and the lap times.

**Not seen in rain yet.** How `mRaining` and the path wetness move in a real
shower, how fast the track dries, the wind's unit, and the pit menu with wets
set are all unchecked. The whole weather side, and the crossover calls built on
it, has been checked only against the simulator's rain and a stand-in for the
game's memory.

## Track maps

The game does not provide a track outline. The app records one from the cars'
positions over whole clean laps:

- Only whole clean laps are drawn. A car's lap counts once it has crossed the
  line at both ends of it with the app watching all the way: never in the pit
  lane or the garage, never stopped (under about 12 mph), and no jump (going
  back, a gap in the readings, a reset to somewhere else). The pit exit and
  entry roads are off the racing line, but the game counts a car on them as out
  of the pits, so a lap that began less than 20 seconds after the car was in the
  pits is not drawn either, and a finished lap waits 20 seconds before it is
  drawn and is dropped if the car goes into the pits meanwhile. So the lap you
  leave the pits on (the out-lap) and the lap you come in on (the in-lap) are
  never drawn. (Up to 0.7.5 every position out of the pits was drawn, so the
  pit exit and entry roads got into the map, and later laps looked to be off
  the track.)
- The lap is split into short stretches (about one per 12 metres, between 120
  and 900 in all). The first point of a clean lap in each stretch is kept; a
  point from one of your own clean laps replaces one from another car. Points
  slower than about 37 mph are left out.
- With a full grid the map appears after about two laps. Alone it appears
  after your first clean lap: the lap after your out-lap.
- The map is drawn with the game's x against z (z up). At Watkins Glen this came
  out clockwise, as it is driven, so it is not mirrored.
- When nearly all stretches are filled (98.5%), the map is saved in the
  `tracks/` folder and reused next time, marked `"outline_v": 2` (drawn from
  clean laps). The file is named after the track, in lower case with dashes,
  for example `watkins-glen-international.json`. A saved map is only reused if
  the track length matches within 1%.
- A map saved without that mark (by 0.7.5 or earlier, or the Watkins Glen map
  that comes with the app) is shown meanwhile, and drawn again from clean laps.
  The new map takes its place once it is complete; the pit lane measured from
  your stops stays in the same file.

Real sector boundaries are learned the same way. Each car reports which sector
it is in (1 in sector 1, 2 in sector 2, 0 in sector 3), and the app notes the
earliest point on the lap where a car changes sector. The boundaries are saved
with the map and refined in later sessions. Until they are known, the app uses
thirds of the lap.

Where the `tracks/` folder is: from source, it is relative to the folder you
start the app in, so run it from the project folder. In the packaged build it
is next to `RaceEngineer.exe`. `--tracks <folder>` uses another folder. To
record a map again, delete its file while the app is not running (a running app
can write it again). The repository includes the map for Watkins Glen
International, and the packaged build copies it in.

## The game's local web API

A few extras are not in shared memory. The app asks the game's local web API
for them:

- Address: `http://127.0.0.1:6397` (this PC only).
- **GET requests only.** The app never sends anything that changes the game.
- It runs in the background, so a slow answer never holds up the screens. Each
  request gives up after 2.5 seconds.
- It starts the first time the shared memory is found, and starts over (forgets
  everything and asks again) when the session changes.
- It goes round its list about every 5 seconds.

| Endpoint | How often | Kept for | Used for |
|---|---|---|---|
| `/rest/strategy/pitstop-estimate` | Every round (about every 5 s) | 20 s | How long the stop set in the game's pit menu would take, in seconds, its driver swap time (see [Team races](#team-races)), and what the damage repair adds to it (its `damage` part; see [Damage and the repair](#damage-and-the-repair)). |
| `/rest/garage/PitMenu/receivePitMenu` | Every round (about every 5 s) | 1 minute | What the pit menu is set to now: the fuel ratio, the energy target, whether there is a fuel item at all (see [The fuel ratio](#the-fuel-ratio)), what a car without virtual energy has its `FUEL:` item set to (see [The fuel item](#the-fuel-item)), the DRIVER item (see [Team races](#team-races)), the tyres for the next stop (the `TIRES:` item, else the four per-wheel items: "No Change", "New Medium", "New Wet", or mixed), and whether the `DAMAGE:` item is set to repair. Read only; the app never changes the menu. |
| `/rest/watch/standings` | Every 6th round (about every 30 s) | The session | Car numbers, only for entries whose name has no number. |
| `/rest/garage/UIScreen/TireManagement` | Every 6th round (about every 30 s) | 2 minutes | New tyres left in the allocation (the app divides by four to get sets left), the car's compounds (`optimalCompoundConditions`: `Medium` and `Wet` for the GT3) and which are offered as new sets (`tireInvGarageOptions`). The game counts new tyres only in all, not per compound. |
| `/rest/garage/UIScreen/RepairAndRefuel` | Every round until the pit timing answers, then every other round (about every 10 s) | The session (pit timing), 30 s (condition) | The game's pit timing: refuelling rate, virtual energy rate, four-tyre change time, and the game's fixed fuel insert and remove times (taken from the first answer); and the car's condition, its `wearables` (aero, and suspension and brakes per corner; the scale not known: see [Damage and the repair](#damage-and-the-repair)). The screen is large, so it is not asked every round. |
| `/rest/sessions/?` | Every round until it answers, then not again in that session | The session | The session's rules: the fuel use and tyre wear multipliers, the formation laps, the race length and the tyre rules (see [The session's rules](#the-sessions-rules)). |
| `/rest/sessions/weather` | Every 12th round (about once a minute), and at once in a new session | 3 minutes | The weather forecast: a chance of rain at five points through each session (see [The weather forecast](#the-weather-forecast)). |

Each endpoint is asked once a round, even when the app takes several things from
its answer (the pit menu gives the fuel ratio, the FUEL item, the DRIVER item, the tyres and the
DAMAGE item; the estimate gives the stop time, the swap time and the repair
time; tyre management gives the new tyres and the compounds; Repair and Refuel
gives the pit timing and the car's condition), so they all come
from the same answer.

The tyres are used for the crossover calls: a change to wets is called only if
the car has them and new sets of them are offered (a used-up allocation of
slicks does not block it), and when the pit menu is not set to the tyres called
for, both screens say "Pit menu: set New Wet" and the voice "Set wets in the pit
menu." The app never sets them. The calls back to the dry tyres name the car's
dry compound from the same list, never "slicks": a GT3 has Mediums and Wets
only, so "Box for Mediums. Mediums 3 seconds a lap quicker.", "Mediums at the
next stop.", "No Mediums after all." and "BOX FOR MEDIUMS" on the screens
("slicks" only if the game gave no compound names at all).

When the tyres on the car will not reach the plan's next stop for tyres, or the
flag, inside the wear limit at the wear the set has measured (wets kept on a
drying track wear fast), Bernie boxes for the Mediums at once when that pays
against the stop the tyres need anyway ("Box for Mediums."), and otherwise
changes the plan so they do ("Plan changed. Box lap 31."). Le Mans Ultimate
has no safety car and no working full-course yellow, so none of this waits for
a cheap stop.

The two garage screens are asked for rarely on purpose: they are the game's own
menu pages, they are large, and what the app wants from them only changes at a
pit stop.

How the pit timing is used: fuel and virtual energy go in at the same time, and
a tyre change is added on top. The game marks fuel and energy as happening
together and tyres as not. Whether the game really adds the tyre time on top
has not been seen in a real stop. (iRacing is planned the other way: there the
tyres go on while the fuel goes in, and a stop takes the longer of the two.)
The time lost driving through the pit lane is
not given by the game: the app measures it from your own stops, learns it from
the game's results files, or takes it from the other cars' stops this session,
and assumes 32 s until then (see
[STRATEGY.md](STRATEGY.md#the-pit-stop-time-estimate)). The race plan and the
practice data run use these same pit timing figures while the session is live
(`/api/plan/figures` marks them "game").

### The session's rules

The idea comes from [CrewChief V4](https://gitlab.com/mr_belowski/CrewChiefV4)
(MIT licence; thanks to its authors: its LMU web API reader asks `rest/sessions`
once a session for the fuel multiplier, and its fuel event keeps each lap's fuel
divided by that multiplier and multiplies it back when the figures are used).
The rules below are the app's own code. The app only reads: one GET a session,
with the same 2.5 s timeout as every other web API read, and it never writes
the game's settings or the pit menu.

| Setting (`SESSSET_...`) | What the app takes from its words | Used for |
|---|---|---|
| `Fuel_Usage` | The fuel use multiplier: "2x" (or "x2") is 2 | The practice burn (fuel and energy) kept at 1x; the race's fuel multiplier |
| `Tire_Wear` | The tyre wear multiplier: "3x" is 3 | The practice wear (each corner) kept at 1x; the race's wear multiplier |
| `formation` | The formation laps: "1 lap", "2 formation laps", "Formation lap" (1), "No formation" (0) | The Race Day Brief's formation laps |
| `Finish_Criteria`, `Race_Laps`, `race_time` | The race length: laps ("25 laps") when the race is to laps, minutes ("45 minutes", "1h 30m") when it is to time | The Race Day Brief's race length for an offline / private race (a calendar race keeps the calendar's) |
| `limited_tire_rules`, `tire_warmers` | On or off | The Race Day Brief: limited tyre rules off is no limit on tyre sets; both are said in its notes |

Each setting has a `currentValue` and a `stringValue` (CrewChief's classes show
both). CrewChief takes the fuel multiplier from `currentValue`, but the settings
are lists of steps (`numStepsTotal`), so `currentValue` may be the step's place
in the list, not the multiplier. The app reads only `stringValue`, the words
the game shows, and only a value that reads plainly: "Normal", a bare "2", "0x"
(fuel off) or "Laps & Time" (which comes first is not known) is not used, and
the Race Day Brief says so ("The game's tyre wear setting reads "Normal": not
used, set it yourself."). Nothing is guessed.

What the app does with them:

- **The car book keeps the practice at 1x.** A practice data run keeps the
  multipliers the session was driven at, and the car book keeps its burn (fuel
  and energy a lap) divided by the fuel multiplier and its wear (the worst tyre
  and each corner) divided by the wear multiplier, each with the multiplier it
  was driven at. The fuel ratio, the lap time and the tank are not scaled. A
  run with no multiplier read (no web API, a setting that does not read), and
  every entry from before this version, is taken as 1x.
- **Scaled back up for the session.** The engineer, the data run's own load and
  the plan page (`/api/plan/figures` for the live session's car) use the book's
  figures at the session's multipliers. When the session's are not known (no
  web API, iRacing) each figure is used as it was driven, as before.
- **The Race Day Brief** (start window) fills the race's multipliers, formation
  laps, length and tyre rules from the game when Le Mans Ultimate is running at
  that race's track in its class: it looks at the shared memory first (no game:
  nothing more is asked, and the brief works as before), then asks
  `/rest/sessions/?` once. Each rule says "the game's session" and stays the
  driver's to change. A calendar race keeps the calendar's length (a game
  session set to another length is said in the notes: it may not be that
  race's session), and an answer that comes late never changes rules the
  driver typed, ticked or went on from. With no game the multipliers are the
  ones the practice was driven at, else 1x.

**Not yet seen live:** the answer itself (its keys and words are taken from
CrewChief's classes), and whether an online server's settings show there or
only the PC's own single-player settings. Check the brief's rules against the
race's own info, as ever.

### The fuel ratio

In a car with virtual energy (the GT3 at Watkins Glen, 11 December 2026) the pit
menu has no `FUEL:` item. It has `VIRTUAL ENERGY:` (settings `0% 0 laps` to
`100% 33 laps`) and `FUEL RATIO:` (settings `0.01` to `1.20`). A stop fills the
tank to the energy target times the ratio, in litres, never above the tank: that
race started on 100% energy at ratio 0.96 with 96 L in a 120 L tank. Each item
has a list of settings and `currentSetting`, the index of the one chosen; the app
reads the chosen setting's text (`0.96`, `100% 33 laps`) and never works the value
out from the index. The top of the ratio menu is the text of its last setting
(`1.20` in the GT3); until it is read, 1.20 is assumed. A car without virtual
energy has a `FUEL:` item instead (not yet seen live); it is planned in litres
as before, and its setting is read and checked (see [The fuel item](#the-fuel-item)).
A car whose menu has a `FUEL:` item beside `VIRTUAL ENERGY:` is
given an energy target and litres, never a ratio (as is a car whose menu has
not been read). For a race plan's stop to its next planned stop, and for the
data run's loads, those litres last 0.15 of a lap longer than the energy, as
a ratio would give. In a race plan, a stop's litres for such a car (and for a
car without virtual energy) are planned as you set them, to 0.1 L; the radio
says them as whole litres.

The game's stop estimate gives the fuel and energy times separately (5.68 s and
6.15 s in that race) and a total of 6.15 s: the longer of the two, as the app's
own sum has it.

What the app does with it is in [STRATEGY.md](STRATEGY.md#the-fuel-ratio). Without
the web API (or `--no-web-api`) the app does not know the menu, and plans such a
car in litres.

### The fuel item

A car without virtual energy (LMP2, LMP3 and the like: no `VIRTUAL ENERGY:`
item, and no energy figure in the telemetry) sets its fuel with the pit menu's
`FUEL:` item. Its settings read `5L/0 laps` to `63L/6 laps` (CrewChief's capture
of such a car): the litres the tank is filled to at the stop, and the laps the
game says they last. With the game's relative fuel strategy a setting starts with
"+" (`+30L/3 laps`: the litres to add). The game may show gallons, in tenths
(`12.0gal/4 laps`). The app reads the chosen setting's text, never the index
(`lmu_source.parse_pit_fuel`, `parse_menu_fuel`), and sends it as
`extra["pit_menu_fuel"]`: `set_l` (litres, gallons turned into litres), `text`
(the setting as the menu shows it), `shown`, `unit` (`L` or `gal`), `laps`, `add`
(a "+" setting), `top_l` (the most the menu offers) and `steps` (every setting
of the same kind, as `[litres, shown, laps]`). A text that is not a fuel amount
gives `set_l` null. With no unit, a figure in tenths is gallons and a whole
figure litres, as rFactor 2 writes them. The forms, and that
a setting without "+" is the level the tank is filled to, come from
[CrewChief V4](https://gitlab.com/mr_belowski/CrewChiefV4) (MIT licence; thanks
to its authors: its LMU pit-menu controller reads `VIRTUAL ENERGY:` first and
otherwise the `FUEL:` item, its rFactor 2 parser reads `62L/6 laps`,
`62.0gal/6 laps` and `+99`, and a "+" setting marks the relative fuel strategy,
where it takes the fuel in the tank off the level it wants). The code is the
app's own. CrewChief sets the menu; this app never does: GET only.

The app checks the setting against the next stop (`menufuel.py`, the player's
`menu_fuel_*` fields): the main screen shows "Pit menu fuel: set 45L/4 laps ·
needs 51L/5 laps", the pit screen warns "Pit menu fuel too low: set 51L/5 laps",
and the voice says "Pit menu fuel too low. Set 51 litres, 5 laps." once a stint
from three laps out. The sums are in
[STRATEGY.md](STRATEGY.md#the-pit-menus-fuel-item). A car with virtual energy is
left to the fuel ratio, even with a `FUEL:` item beside it. **Not yet seen
live:** the `FUEL:` item in a car of ours, the "+" and gallon forms in this game,
and whether the game fills to the setting at the stop.

#### What the game shows of the fuel

Seen on the owner's screen on 20 December 2026, in a GT3. The app only reads the
game: every one of these is a figure the driver sets by hand, or one the game
works out from what was set.

| Where | What it shows |
|---|---|
| Garage, Car Setup > Powertrain > Engine | `Virtual Energy 88% (29.7 laps)` and `Fuel Ratio 0.84`, and under them `73.9L Fuel Carried`. The driver sets the energy and the ratio; the game shows the laps and the litres (litres = energy % x ratio). |
| In the car, the Pitstop menu | `Virtual energy 88% 29 laps`, `Fuel ratio 0.84`, `Tyres:` and one line for each wheel (`No Change`, `New Soft`). No litres line. |
| In the car, by the speedo | Fuel `73.8L (28.5 laps)` and `NRG 88.0% (28.9 laps)`. When the two lap figures match, the ratio is right; fuel laps below energy laps means the fuel runs out first. |
| The game's Fuel page | `Push 28.4 laps 49 mins 3.10%`, `Estimate 28.9 laps 50 mins 2.96%`, and `Last`. |

**The game never works the ratio out for the driver.** Each car is different,
and the ratio the game starts a car on is always cautious: more fuel than the
energy needs. Finding the real figure for each car is what the practice data
run is for (see the [user manual](USER-MANUAL.md#practice-data-run)).

So every fuel instruction the app gives, spoken or shown, is in the game's own
order: **virtual energy %, its laps, fuel ratio, litres carried**. The race
brief says a start load "Race start: virtual energy 100 percent, 19 laps. Fuel
ratio 0.92. You should see 92 litres.", and Main's RACE BRIEF card shows
"Energy 100% · 19 laps", "Ratio 0.92 · 92 L", so it can be read against the
garage screen; the
data run says "Virtual energy 100 percent, 33 laps. Fuel ratio 0.99. You
should see 99 litres." (the laps once the energy a lap is known) when a data
run before measured the car's ratio. With only the pit menu's ratio it never
says that ratio, or litres from it, as what is in the car: "I will read the
fuel ratio from the car and measure it." Out of the pits it reads the tank
(`mFuel`) and the energy (`mVirtualEnergy`) once the car is moving, and again
on the out-lap when the fuel rises by more than a litre (the game's load can
come in late, as CrewChief allows for), and says what it reads: "The car
reads virtual energy 100 percent. Fuel ratio 0.85. 85 litres. Not the 0.60 in
the pit menu: the run follows the car." The ratio is the litres over the
energy %; the run plans on that, not on the menu. A stop is
given as the pit menu takes it: "Lap 29: energy to 100% (29 laps), ratio 0.84,
4 new tyres" (the energy laps a whole number, as the menu shows them); the box
call says "Energy to 85 percent. Fuel ratio 0.84." A car without virtual energy
gets litres and laps only.

The car book keeps the measured ratio per car **model**: the model text the game
gives for the player's car (`mVehicleModel` in its telemetry), never the entry
name (entry names hold team names).
The app also reads the tank size and, from the pit menu, the top of the fuel
ratio menu; both go in the lap log's header (`capacity_l`, `fuel_ratio_max`)
beside the car (`car`).

### Damage and the repair

After a spin or a crash the next stop may have to repair the car. Two things
are read for it, both from answers the app already asks for every round (no
extra requests):

- **The repair time**: the `damage` part of the stop estimate, in seconds, as
  the pit menu is set now. It is passed on whenever the estimate gives it, 0
  included: 0 means nothing to repair (or the menu says not to), so once a stop
  has fixed the damage the old figure clears. An estimate with a total and no
  `damage` part (or a null one) reads as 0 too: the estimate captured with no
  damage on the car leaves the part out (`fuel`, `tires`, `total`, `ve`), so a
  repair figure that drops out after the stop clears at once instead of staying
  for the 20 s the app keeps a value. An answer with no total either counts as
  unknown. A figure below 0, of 3600 s or more, or one that is not a number, is
  ignored.
- **Whether the menu repairs**: the pit menu's `DAMAGE:` item. In the GT3 pit
  menu captured on 11 December 2026 its settings are "Do Not Repair" and
  "Repair Body". A setting with the word "not" in it reads as not repairing;
  one with "repair" as repairing; anything else, or no such item, as not known.

What the app does with them: the repair time goes on the first stop of every
plan, on the stop counted down to and on the time to stand in the box, and so
into where you rejoin and the undercut and cover sums (see
[STRATEGY.md](STRATEGY.md#your-own-spin-contact-or-tyre-hit)). The repair is the
game's figure when it is above 0 (the estimate's `damage` part, else the
seconds in the DAMAGE text, "Repair Body (30s)"). When the game's estimate
holds no repair in its total, the app adds it; a total that already holds
it is not given it twice (with no repair seconds from the game, a total a
second or more above its refuel, tyres and swap parts, with dents on the car,
is taken to hold that much repair). With dents on the car and the game saying 0 or
nothing, or the menu read as "Do Not Repair", the 0 is not trusted: the app
counts about 11 seconds a damage point, or what your repaired stops in that
class took, and says "about". If a hit took 2% or more off a tyre, the car has
a damage level and the menu is set not to repair, a new set is planned at the higher wear measured since
the hit, as the car stays damaged. A repair time of 0 is taken as "the damage
is fixed" only once the menu has been read as set to repair, because the
estimate also reads 0 when the menu is set not to repair.

A wheel or the bodywork off the car (the game's `mDetached` flags; the idea from
CrewChief V4, see the Lost wheel and bodywork row in the table above) is major
damage whatever the dent total says: Bernie calls it once, at once ("You've
lost the front left wheel. Box.", "Bodywork off: heavy damage. Box this lap."),
the stop is planned for this lap and says "Repair the damage.", and with no
repair figure above 0 from the game the repair is reckoned at 4 dent points at
least. Set the pit menu's DAMAGE item to repair: the app only reads it.

**Repair or carry on.** After the damage level goes up out on the track, the
app measures what the damage costs a lap: the next 2 clean laps against the
median of your last clean laps with no damage on these tyres. In a race it then
weighs the repair against the laps after the next stop, and Bernie says once
"Damage costs 0.8 a lap. 20 laps after the stop: repair at the stop." or "...
not worth repairing." The plans follow it: not worth it, and the next stop has
no repair in its time and its box calls end "No repair."; worth it, and they end
"Repair the damage." Set the DAMAGE item to match: the app only reads it. A
wheel or the bodywork off is always repaired. See
[STRATEGY.md](STRATEGY.md#repair-or-carry-on). Not yet seen live.

**The car's condition.** The `RepairAndRefuel` screen also gives `wearables`:
`body.aero` (one figure) and `suspension` and `brakes` (one figure a corner,
FL FR RL RR, as a list of four or an object with those keys). The app reads them
every 10 seconds (every other round, with the pit timing from the same answer)
and the Pit screen shows them as they come. Their scale, and which way is worse,
**is not known**: other tools that read the same screen say so too, and no
capture with a damaged car has been made yet. So they are never turned into a
percentage, a verdict or a call. A part the game does not give, or gives as
something that is not a number (or below 0), is left out. Not yet captured from
the game.

**Seen live once, at Barcelona on 16 December 2026** (LMGT3, from the app's lap
log): the damage level went 0 to 1 in a spin on lap 1 (1.6% of tread off the
rear right), 1 to 2 in contact on lap 3 and 2 to 3 in contact on lap 6. The
stop on lap 15 repaired it: 76.8 s in the pit lane, 51.0 s stood still, 36.4 L
and 45.6% energy added, no tyres. The stop estimate the app read at the pit
entry was 18.2 s and held no repair; the car stood 51.0 s, 33 s longer. The
driver's screen showed "Repair Body (30s)" and a total of 48.2 s, but whether
the pit menu was set to repair at the moment the app read it is not known: the
log does not record the menu's setting or the estimate's parts. The app's plan then had no repair in it (50 s
for the whole stop: its assumed 32 s pit lane and 18 s of refuel), and the
pit lane cost about 29.7 s. That stop is about 10.9 seconds a damage point.

**Not yet seen live:** the estimate's `damage` part with damage on the car, the
DAMAGE item's setting as read by the app with damage on the car (its settings
come from a GT3 pit menu captured on 11 December 2026), whether the kinds the
app gave (spin, contact) match what happened, and a crash in another class.

### Team races

The pit menu has a `DRIVER:` item whose settings are the team's drivers (one
setting, the driver's own name, in a solo race). With two or more, the app takes
them as the team, in the menu's order; with one, it uses `--drivers` if given,
else plans a solo race. The chosen setting (`currentSetting`) is taken as the
driver who gets in at the next stop: the app checks it against the plan's swap
within 3 laps of the stop and says "Set DRIVER to Test Driver 2 in the pit
menu." when they differ. It never changes the menu.

Who is driving now comes from the shared memory (the player car's driver name).

The stop estimate has a `driverSwap` time (0 when no swap is set). When it is
above 0 the app uses it instead of its own 20 s. If the estimate's total equals
the longest of fuel and energy (plus tyres), the swap runs alongside the
refuelling; if it is that plus the swap, on top; otherwise the app keeps its
assumption (alongside).

**Not seen in a team race yet.** The DRIVER item has been seen only in a solo
race, with the driver's own name. What `currentSetting` means with a team, the
`driverSwap` figure, and whether the game gives the car a new session id at a
swap (which would start the driving times again) are all unchecked.

If the web API does not answer, or answers with something unexpected, the app
carries on without it:

- tyre sets left are counted from tyre changes against `--tyre-sets` (4 by
  default, 0 for unlimited);
- the fuel ratio is not known, so stops are given in litres;
- pit times fall back to the app's assumed figures;
- the damage repair is reckoned at about 11 seconds a damage point, or what
  your repaired stops in that class took, and whether the pit menu repairs is
  not known;
- car numbers come from the entry name, or the slot ID.

`--no-web-api` switches the web API off completely: shared memory only.

The API's own description page (its swagger page) was not available, so the
answers above were learned by reading what the game sent. A game update could
change them without warning. The app checks each answer and ignores one it does
not understand.

### The weather forecast

The forecast comes from `GET /rest/sessions/weather`, about once a minute, with
the same 2.5 s timeout and the same handling as every other web API read: an
answer that does not come, is not JSON or has changed shape is ignored, and the
app goes on without a forecast. The app reads it for practice, qualifying and
the race (`PRACTICE`, `QUALIFY`, `RACE`). Each has five points named for where
they fall in the session: `START`, `NODE_25`, `NODE_50`, `NODE_75` and `FINISH`,
so the start, a quarter, half and three-quarter distance and the finish. Each
point has `WNV_RAIN_CHANCE` (a percentage), `WNV_SKY` (a number for the kind of
sky) and `WNV_TEMPERATURE`, each with a `currentValue` as the session settings
have. A point whose chance of rain does not read is left out, and so is a
session with no such point.

How it is used:

- **Only the race's forecast, by laps of the race.** A point at half distance
  is half the race's laps in. So a race to laps has it as well as a race to
  time. In practice and qualifying the points are placed from the race's own
  start, never from the clock of the session under way.
- **A chance holds to the next point.** From now until the next point the last
  point's chance is the one in force, so there is never a gap with no forecast.
- **A stint is marked** when its highest chance is 20% or more: "Forecast rain
  40% from lap 18" over that stop's "if wet" fill (on the Race Day Brief's
  lines, Main's RACE BRIEF card and in the race on Main's plan cards). Every
  fill, stop and tyre is the same as with no forecast.
- **Said as a chance, as the game's.** Bernie's race brief says it in one line,
  "Rain 40 percent forecast at half distance.", and the cards say "Game's
  forecast". A chance is never turned into how wet the track will be, and never
  into a tyre call: wets are called from the rain, the wetness and the lap
  times as ever, and those always win over the forecast.
- **Given to Claude with its age.** With the Claude link, the race picture the
  plan picker, Ask Bernie and the rain check read has the race's forecast (its
  points, the race lap each falls on in a race) and how many seconds ago it was
  read (the reader keeps the time of each read: `extra["forecast_age_s"]`), and
  they are told it is a chance, never on its own a reason for wets. With none
  they are told there is none. The Race Day Brief's check is not given it.
- **Quiet with no forecast.** No game, no answer, iRacing (it has none) or an
  answer that does not read: nothing is marked and nothing is said. A forecast
  with no rain in it marks nothing and adds nothing to the spoken brief.

**These fields still need checking on a live game.** The layout above is other
tools' reading of the game; nobody has checked it against a running Le Mans
Ultimate. Still to check: the key names and that the chance is 0 to 100; what
the sky numbers mean (the app keeps them but does not use them); the
temperature's unit (taken as Celsius); whether the points run on the session's
clock or on the game's time of day when the race's time scale is not 1x; whether
the race's clock counts the formation lap; and whether a point's chance of rain
really turns into rain.

## The Race Day Brief and the race calendar

The start window's Race Day Brief plans a race before the race engineer
starts. Its plans come from the car book (what the 60 and 90-minute practice
sessions measured in the game, read only) and the race rules the driver checks;
with Le Mans Ultimate running in that race's own session it also reads the
game's session rules and forecast (one GET each). See the
[user manual](USER-MANUAL.md#race-day-brief) and
[STRATEGY.md](STRATEGY.md#the-race-day-briefs-plans).

- **The calendar is not the game's.** Le Mans Ultimate gives no race calendar
  to tools, so the races come from lmuportal.com's public schedule
  (`https://lmuportal.com/api/public-schedule/schedule`), fetched only when the
  driver presses Refresh and never while Le Mans Ultimate or iRacing is running
  (the same check as updates). The copy is kept in `logs\schedule-cache.json`.
  Its track and class names are matched to the game's own (accents taken off;
  "LMP2 (ELMS)" and "LMP2_ELMS" are LMP2), checked against saved copies of the
  schedule only.
- **No tyre rules in it.** The schedule has no tyre, multiplier, warmer,
  formation-lap or weather field. The tyre sets come from the start window's
  Tyre sets box, the dry tyre and wets from the practice data (the compounds
  the car had in the pit menu; an LMGT3 from before the names were kept is
  Medium), and the multipliers are the ones the practice was driven at (else
  1x) and the formation laps a default, to check. With Le Mans Ultimate running
  at that race's track in its class, the game's own session settings fill the
  multipliers, the formation laps, the length and the tyre rules where they
  read plainly (see [The session's rules](#the-sessions-rules)). Each
  race's **Race info** link opens its lmuschedule.com page in the driver's
  browser for the tyre details; the app never fetches that site.
- **On race day the game wins.** In a session LMU's own count of new tyres
  (from the web API) is used over the typed tyre sets, as before, and the fills
  are worked out live from the game's pit menu and the laps.
- **Tyre names.** A plan only names a compound the car has: an LMGT3 has
  Medium and Wet only, so its calls are "All New Mediums", "Front Mediums. Keep
  Rears." or "All New Wets", never Inters, Softs or Hards.
- **No tyre down to the limit at a stop.** Every stop is planned with 2 laps of
  room on every tyre, as the flag is with the race 2 laps longer, and a stop
  that changes tyres goes where the old and new sets do even stints ("Lap 13:
  both front sets do 13 to 14 laps"), not on the last lap the fuel allows. The
  25% left limit is the app's own assumed figure.
- **No cheap stops.** LMU has no safety car and no working full-course yellow,
  only local yellows that slow nobody: no plan counts on a stop under a
  yellow, and Bernie's checks (with the Claude link) refuse an answer that
  does.
- **The brief says "before qualifying ends".** Whether LMU still lets the
  fuel be changed once qualifying has ended has not been checked, so the brief
  says "Load your race set-up and set race fuel before qualifying ends." ("before
  the race starts" in warm-up), and the reminders come with 5 and 2 minutes left
  in practice and qualifying.
- **The "if wet" fill is mostly an estimate.** Each stop shows what to set for
  All New Wets there (energy %, laps, fuel ratio, litres). Practice data runs
  are usually on Mediums, so without a wet practice in that car at that track
  it is worked on the dry burn with the lap 10% slower and marked
  "(estimate)". In the race the wets stop's own call gives the real fill from
  the game's pit menu and the laps.
- **The game's forecast marks the stints that may need wets.** With Le Mans
  Ultimate running in that race's own session, the stops whose stint has a
  forecast chance of rain read "Forecast rain 40% from lap 18. If wet: ..."
  in place of the same "if wet" for every stop, and the notes say it is the
  game's forecast (see [The weather forecast](#the-weather-forecast)).

## What has been checked in the real game

### Solo practice (11 December 2026)

Watkins Glen, in a GT3, about five laps. Checked:

- the memory layout, track name and length, session time left, driver, class;
- fuel, virtual energy (a 0..1 fraction) and tyre wear (1.0 = new), in the
  garage and on track; burn measured at about 2.8 L and 3.0% energy per lap;
- lap and sector times, lap counting at the line, the out-lap being ignored;
- the recorded map (complete after one lap alone, not mirrored) and the sector
  boundaries;
- local yellows: the three sector flags are in the order sector 1, 2, 3;
- stopped-car detection, including which sector it reports.

### A real race (11 December 2026)

A 45-minute race at Watkins Glen: rolling start, 30 GT3 cars, 24 laps, nobody
pitted. The driver started 30th and won. Checked against the game's own results
file and log:

- lap times (to 0.001 s), position at every lap line, fuel, energy and tyre
  tread lap by lap, laps completed and the finish: all exact;
- "no stop needed" from lap 2 to the flag was right (9 laps of fuel in hand);
- the new-tyre count (2) matched the game, and the web API answered all race;
- the game ran cleanly with the app attached: no pause, no device event, normal
  exit.

The raw data was right. The figures the app works out from it had faults:

| Fault seen in the race | Now |
|---|---|
| The opening lap (formation running plus a crash) was counted in fuel and wear rates. For six laps the range read up to 5.6 laps short, and rear-right wear read 7.7% a lap against a real 0.55%. | The opening lap, laps under a full-course yellow (iRacing: Le Mans Ultimate has none) and laps with pit time never count. A single freak lap cannot move a rate. Tyre wear needs two whole laps. |
| Race length was 4 laps short on lap 2, and flipped between 24 and 25 laps four times in the last minute. | It uses a time-true lap shape, the class's best lap before your own, and the leader's position, and it holds its answer. |
| Gaps were worked out from distance and your own lap time, up to 10 s out. The cars named ahead and behind updated once a lap. The gap to the leader read 0.0 on lap 1. | Gaps use each car's own pace and the lap shape. The cars ahead and behind are live. An unknown gap shows as a dash. |
| After the flag it showed "lap 25" and then a full tank. | It freezes at the line and shows "Finished: 24 laps". |
| Your own spin was listed as an incident. | It no longer is. |

All of these are fixed and covered by `tests/test_race_replay.py`, which replays
that race from `tests/data/watkins_glen_race.json`. **The fixes have not yet been
seen in a second real race.**

### Not yet seen live

These are still assumptions:

- for other cars, offline and online: whether `mFuelFraction` moves (or is
  hidden on some servers), whether their telemetry slots fill the wear, dents
  and compound, whether `mPitState` 1 (request) and 3 (stopped) are set, and the
  exact wording of the message stream's contact, damage and penalty lines (a
  line the app cannot read is left out and never stops the game being read).
  Each race's stops file says in its first line what the game gave, so the
  first real races will show it. After each race the game's results file now
  checks the verdicts too;
- the whole field slow in a results file (the game has no full-course yellow
  of its own; a pile-up or a league's own would show this way): the app's
  detector (within any span
  one median lap long, at least 3 of the field's laps, with their median over
  1.15 x each car's own median) has not yet seen a real one;
- whether a car's slot id is handed to another car online after a driver
  leaves: the app starts that slot afresh when its car number or class changes;
- a lap-limited race, a standing start, finishing behind the leader or a lap
  down (and the chequered flag video on Main and Pit at your own line, not the
  leader's);
- the track limits points (`mTrackLimitsSteps`, `mTrackLimitsStepsPerPoint`,
  `mTrackLimitsStepsPerPenalty`): whether they come through, what a session
  with track limits off gives, and whether the penalty comes on reaching the
  figure or past it (see [Track limits](#track-limits));
- the game's phase 6 (rFactor 2's full-course yellow; the game has no safety
  car and no working full-course yellow, so it should show only as "Yellow:
  sectors 1, 2, 3");
- the yellow ahead call: whether "Yellow in sector two." comes as the
  sector goes yellow, looking ahead from the car's own sector number (see
  the Local yellows row above);
- the stopped or slow car ahead call: whether "Stopped car ahead, on the
  left." says the right side (the sign of `mPathLateral` against
  `mTrackEdge`), and whether 8 seconds is early enough (see the Stopped or
  slow car ahead row above);
- the slower classes ahead call ("GT3s ahead, two cars, 3 seconds."): how
  often it comes in a real multi-class race from a Hypercar or an LMP2, and
  whether 3 seconds is early enough (see [Slower classes ahead](#slower-classes-ahead));
- the pit limiter: whether `mSpeedLimiter`, `mSpeedLimiterAvailable` and
  `mInRealtime` move as the app assumes (see the Pit limiter row above);
- the brake temperatures: whether `mBrakeTemp` reads in kelvin as CrewChief
  has it, and what the brakes run at against the class lines (see the Brake
  temperature row above; the diagnostic printout's "brakes" line);
- a replay, the monitor and the AI: what `mControl` and `mInRealtime` read
  while one of the game's replays plays, at the monitor and in the garage
  screen (see [Replays, the monitor and the AI](#replays-the-monitor-and-the-ai);
  the diagnostic printout shows them);
- the game's own gaps: how often `mTimeBehindNext` and `mTimeBehindLeader`
  refresh in a race, and how far they agree with the app's own figure (the lap
  log's `game_gaps`; see [Gaps between cars](#session-and-timing));
- a puncture: how the flat flag (`mFlat`) and the pressure (`mPressure`) move
  when a tyre goes down, slowly or at once, and what the tread (`mWear`) of the
  punctured tyre does (see the Punctures row above);
- a lost wheel or lost bodywork: how the wheel's and the car's `mDetached` move
  when a part comes off and when the repair puts it back, and the 4 dent points
  of repair a lost part is reckoned at when the game gives no figure (see the
  Lost wheel and bodywork row above);
- how big a real hit reads in the last-impact size (`mLastImpactMagnitude`): 50
  or more counts as an impact, which is a guess, and it decides between
  "Contact." and "Body damage, 1 point.";
- the rejoin place for a stop first seen in the box, as fixed after 18
  December 2026: tested on made-up figures only;
- class names for Hypercar, LMP2, LMP3 and GTE (unknown names are shown as the
  game gives them), and gaps in a multi-class race;
- a tyre change at a stop, and the spoken box calls for a stop (a stop with
  refuelling and a repair was seen at Barcelona on 16 December 2026: the fuel
  and energy added were read, and the pit lane cost about 29.7 s against the
  32 s assumed; see [Damage and the repair](#damage-and-the-repair));
- the new-tyre count changing when a set is fitted, and whether the game adds
  the tyre-change time on top of refuelling as the app assumes;
- a car without virtual energy (it should show no energy figure), its `FUEL:`
  setting read and checked against the next stop (`45L/4 laps`, "+" and gallon
  settings: see [The fuel item](#the-fuel-item)), and a car with a `FUEL:` item
  beside its virtual energy;
- a practice data run and a race plan followed through a race (both checked
  only in the simulator), and the game filling to energy x ratio at a stop;
- the Race Day Brief before a real race: a calendar race at a real track, the
  brief and the 5 and 2-minute reminders in a real practice and qualifying,
  whether the fuel can still be changed after qualifying, and the rain calls
  with a race plan ("Wets at the next stop.", "No wets after all.", "You're
  still on Mediums.", "Mediums at the next stop.", "Box for Mediums.", and the
  plan changed for tyres that will not last) and Bernie's re-check in the rain;
- a team race: the DRIVER item with more than one driver, the swap time in the
  stop estimate, and the driver name changing at a swap;
- the sectors of the lap in progress (`mCurSector1`, `mCurSector2`): when the
  game clears them for a new lap (the diagnostic printout shows "this lap");
- the lap-invalid flag (`mLapInvalidated`): when it goes up, and when it clears
  at the line;
- the count-lap flag (`mCountLapFlag`): whether it drops below 2 on a lap with
  track limits or a cut, for your car and the other cars, and which lap it
  describes at the line (see [Session and timing](#session-and-timing));
- rain: how `mRaining` and the path wetness move, how fast the track dries, the
  unit of `mWind`, whether other cars' compound names are filled in (offline and
  online), the pit menu's tyres with wets set, and every weather and crossover
  call built on them;
- the weather forecast (`/rest/sessions/weather`): its key names, the scale of
  the chance of rain, the sky numbers and the temperature's unit, whether its
  points run on the session's clock or the game's time of day, and whether a
  forecast chance turns into rain (see [The weather forecast](#the-weather-forecast));
- damage: the stop estimate's `damage` part and the pit menu's DAMAGE item as
  the app reads them with damage on the car. (How the damage level moves in a
  spin and in contact, and a stop that repaired it, were seen at Barcelona on
  16 December 2026: see [Damage and the repair](#damage-and-the-repair). The
  stop estimate the app read at the pit entry there held no repair; whether the
  menu was set to repair then is not known.)

## Diagnostic printout

This prints, once a second, the raw values from the game next to what the app
makes of them, so you can compare them with the game's own screens:

```powershell
python -m race_engineer.lmu_source
```

Run it from the project folder. It needs Python, so the packaged build cannot
run it. It does not open a web port and does not save track maps, so it can run
alongside the app. Like the app, it also asks the game's web API for its
extras. Press Ctrl+C to stop it.

It shows:

- the layout size the app expects (and the size of each structure);
- the size the game published, the game version, track, session, game phase,
  number of cars and the raw class names;
- the session clock, the end time, the time left and the lap limit;
- the game phase, raw sector flags, and the flag and yellow sectors the app
  makes of them, plus the learned sector boundaries;
- your car: number, driver, class, position, lap, speed in mph, pit state, last
  and best lap, sector times, the sectors of the lap in progress ("this lap"),
  the lap-invalid flag, and whether the game counts the lap in progress and
  counted the last lap ("counts", "last lap counts": from `mCountLapFlag`);
- the track limits figures as the game gives them: your steps, the steps a
  point and the steps a penalty ("track limits (raw)");
- raw fuel, capacity, virtual energy, tyre wear and compound, then the same as
  the app sees them, and how far the map recording has got;
- what the web API has given: new tyres left, pit timing, and the stop as set
  in the pit menu;
- the team: the drivers in the DRIVER item, who is driving, the driver chosen in
  the menu, and the swap time from the stop estimate;
- the damage: the damage level and the raw `mDentSeverity` values, the last
  impact's time and size, what the repair adds to the stop (from the estimate),
  and whether the DAMAGE item is set to repair;
- the car's condition from the RepairAndRefuel screen's `wearables` (aero,
  suspension and brakes per corner, as the game gives them), or "not read";
- the raw weather: `mRaining`, the driest, average and wettest path wetness,
  track and air temperature, dark cloud, cloud coverage, and the wind vector
  with its size ("m/s?": the unit is not confirmed);
- the driving: whether the driver is in the car (`mInRealtime`) and who has
  your car (`mControl`: you, the AI or a remote driver);
- the compounds: how many cars name one (and the first few), the car's compound
  list, those offered as new sets, and the pit menu's tyres (with its options and
  whether they are mixed).

While there is no data it prints the waiting message instead, once each time it
changes. For a replay it also prints what the replay rule was read from: the
session's `mInRealtime`, your car's `mControl` and every `mControl` seen.

## Troubleshooting

### Waiting messages

While the app has nothing to show, the main screen and the pit screen show one
of these messages. The start-up window also prints it once if the app is
waiting when it starts.

| Message | What it means | What to do |
|---|---|---|
| Waiting for Le Mans Ultimate. Start the game (with "Enable external plugins" on in its settings). | The shared memory is not there: the game is not running, or the setting is off. | Start the game. Check [the setting](#the-game-setting-it-needs). |
| Waiting for Le Mans Ultimate. The game has been closed. | The memory is still there but the game's window is gone. Another program is keeping the memory open. | Start the game again, or close the other program. |
| Could not read Le Mans Ultimate's shared memory (Windows error ...). | The memory is there, but Windows refused to let the app read it. | Note the error number and report it. Restarting the app is worth one try. |
| Le Mans Ultimate's shared memory is ... bytes but this reader expects .... | The game's layout is smaller than the app expects, probably after a game update. | See [After a game update](#after-a-game-update). The app will not read until it is fixed. |
| Le Mans Ultimate is running. Waiting for a session to load. | The game is in its menus. | Load a session. |
| Session found. Waiting for your car to join it. | A session is loaded but you have no car in it yet. | Join the session with a car. |
| Replay playing. Paused until you are back in the live session. | You are watching a replay. Nothing from it is counted or said. | Nothing: the app goes on when you leave the replay. See [Replays, the monitor and the AI](#replays-the-monitor-and-the-ai). |
| Session found. Waiting for telemetry from your car: it starts when you are in the car. | No telemetry for your car yet. | Get in the car (the garage is enough). |
| The Le Mans Ultimate reader only works on Windows, on the PC running the game. | The app was started on another system. | Run it on the PC that runs the game. |
| Waiting for your car's data | A reading came without your car in it. Once the app has shown your car, the last picture stays on screen with this message. | Usually nothing: it clears with the next good reading. If it stays, check you are still in the session. |

With `--source auto` (the packaged default), the first message is instead
"Waiting for Le Mans Ultimate or iRacing. Start one, then join a session." until
one of the games is found.

If the screens say **"Data stopped: "** and an error, the app hit an error while
working out the state. The last picture stays on screen but no longer moves,
the app keeps trying, and the black window prints the error once. The details
are also saved to `errors.log` in the `logs` folder. Report that file, or the
error text, and roughly when it happened. `app.log` (what the black window
said) and the `error-data` file named in `errors.log` (the game's figures just
before the error, with no driver, team or car named) are worth sending too.

### Nothing on another PC or tablet

- Start with `--lan` (the packaged build has it on by default). Without it the
  start-up window says other PCs are not allowed.
- Use the address the start-up window prints under "From another PC", for
  example `http://192.168.1.50:8765`. The main screen shows it too.
- Both devices must be on the same home network.
- Allow Python (or `RaceEngineer.exe` in the packaged build) through Windows
  Firewall for private networks. If the network is set as public in Windows,
  the firewall may still block it.

### Port already in use

If something already uses port 8765, the app stops with:

```text
Cannot open port 8765: ...
Is the race engineer already running? Close it, or start this one with --port 8767.
```

A second copy of the app cannot take over the same port, so this usually means
the app is already running. Close the other copy, or start this one with
another port, for example `--port 8767`, and use that port in the address.

### No voice

- The calls play on the PC running the app, through its default sound device,
  not on the tablet.
- The voice is on by default with the live game. `--voice off` switches it off,
  and the pit screen has its own switch.
- Use "Test voice" on the pit screen. It says "Race engineer voice check. Box
  this lap." even when the voice is switched off.
- The voice is Piper's British voice, run by a separate voice program, or
  Windows' own speech in a hidden PowerShell window: the one picked, and never
  the other. Both work on Windows only. The Setup page's Voice panel (`/setup`) says which one
  is in use and why (see the
  [user manual](USER-MANUAL.md#a-robot-voice-instead-of-the-british-one)).
- Check which device is the Windows default; a headset that is not the default
  will not get the calls.

## Open problem: the game's window froze twice

**The game's window froze twice on the owner's sim PC on 11 December 2026**, at
14:04:53 and 15:23:36. The cause is not established. An investigation of the
logs, the PC and the reader code found the following. Each point was re-checked
independently.

- Both times the game's window stopped responding while its simulation kept
  running and kept publishing data. Windows logged no crash or hang for it.
- Freeze 1 coincides to the second with the motion platform's two USB
  controllers starting up. They appear for about 1.6 s as a bootloader device,
  "ForceBoot" (`VID_0483&PID_A10F`), while the game was trying to add that
  device. The game has survived the same event four other times, two of them on
  the current game build.
- Freeze 2 came 3 s after the game window regained focus, straight after a pause
  and a return to the garage. No device arrived or left. The front-left tyre had
  just been destroyed.
- The game's log is written in chunks, so where exactly it stopped is not known
  for either freeze.
- The reader only opens the game's memory for reading. It never writes, never
  takes the game's lock or events, and never opens the game process. No way was
  found for that to stall the game.
- **But the reader is not cleared.** Of 28 game logs kept since August, the only
  two that end in a freeze are the two runs with this app attached, on the first
  day it was used. The only garage return in those runs that completed normally
  happened with no reader attached. The game's web API was also called by hand
  (including the garage tyre and refuel screens) three to four minutes before
  freeze 2.
- Other things changed at the same time. The game itself was updated to v1.5 on
  the evening of 10 December (reworked wheel and force-feedback code). AMD
  chipset drivers and ASUS lighting software were installed that morning. The
  PC has a history of blue screens going back months.

**Later the same afternoon**, the 45-minute race ran to a normal exit with
the app attached and polling the web API, including the return to the garage
after the flag. That is one clean run, not proof either way. The reader is still
not cleared.

### How to settle it: an A/B test

Change one thing at a time.

1. Use the same track and car each time. Close other tools, and do no editing
   while the test runs.
2. **A, app stopped:** drive at least one lap, then press Escape to go to the
   garage. Repeat about 20 times.
3. **B, shared memory only:** start the app with the web API off, then repeat
   the same about 20 times:

   ```powershell
   python run.py --source lmu --no-web-api
   ```

   In the packaged build, open PowerShell in the unzipped folder and run:

   ```powershell
   .\RaceEngineer.exe --no-web-api
   ```

4. Note the time of each garage return and of any freeze, and keep the game's
   logs.
5. If A and B are both clean, run a third set with the web API on (the
   default). That is the one difference left.

### If the game freezes again: take a memory dump

Before closing the game:

1. Open Task Manager and go to **Details**.
2. Right-click `Le Mans Ultimate.exe` and choose **Create memory dump file**.
3. Task Manager shows where it saved the file (normally under
   `%LOCALAPPDATA%\Temp`). Keep that file and note the time of the freeze.

The stuck thread in that dump shows what the game was waiting for. That is the
most direct way to tell whether the app had anything to do with it.

Testers using the packaged build are asked to do the same and send the path
Task Manager shows.
