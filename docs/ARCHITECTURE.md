# Architecture

How the race engineer is put together: where the data comes from, what works it
out, and how it reaches the screens and the speakers.

It is one Python process using the standard library only. It reads telemetry
from a source (live Le Mans Ultimate, live iRacing, whichever of the two is
running, or the built-in simulator), turns each reading into
one "state" for the screens, and serves that state and three web pages over HTTP.
The engineer's Piper voice runs in a second process of its own, the voice
helper, which the app talks to through a pipe; the app never loads the speech
engine itself.

See also:

- [API.md](API.md): every HTTP endpoint and the `/api/state` JSON.
- [DEVELOPMENT.md](DEVELOPMENT.md): running from source, the project layout, tests, adding a game.
- [STRATEGY.md](STRATEGY.md): the rules behind the rates, race length, plans and calls.
- [LE-MANS-ULTIMATE.md](LE-MANS-ULTIMATE.md): how the Le Mans Ultimate reader works and what has been checked live.
- [IRACING.md](IRACING.md): how the iRacing reader works (not yet checked live) and `--source auto`.
- [USER-MANUAL.md](USER-MANUAL.md): using the app, for drivers.
- [../README.md](../README.md): the project overview, status and setup.

## The big picture

```mermaid
flowchart LR
    subgraph sources["Telemetry source (one of)"]
        LMU["LmuSource<br/>shared memory LMU_Data<br/>+ web API thread (GET only)"]
        IR["IracingSource<br/>shared memory IRSDKMemMapFileName<br/>(not yet checked live)"]
        AUTO["AutoSource<br/>--source auto: one of the two"]
        SIM["Simulator<br/>made-up race"]
    end

    AUTO -. "wraps" .-> LMU
    AUTO -. "wraps" .-> IR
    LMU -- "poll()" --> SNAP["model.Snapshot"]
    IR -- "poll()" --> SNAP
    SIM -- "poll()" --> SNAP
    SNAP --> ENG["Engineer.update()"]
    ENG --> WX["WeatherTracker, CompoundBook,<br/>Crossover (weather, tyres)"]
    WX --> ENG
    ENG --> STATE["state dict"]
    ENG -- "summary + plans" --> STRAT["Strategist<br/>(optional Claude link)"]
    STRAT -- "call" --> ENG
    ENG -- "orders, next stop" --> SIM
    ENG -- "one line per lap" --> LOGS[("logs/(track)/*.jsonl")]

    STATE --> CALLS["PitCalls.update()"]
    CALLS -- "calls, urgent or info" --> SPEAK["Speaker (voice.py)<br/>wording, queue, fallback"]
    SPEAK -- "JSON lines on a pipe" --> PIPER["Piper voice helper<br/>(voice_helper.py, own process)"]
    SPEAK -- "fallback, or chosen" --> WIN["Windows voice<br/>hidden PowerShell process"]

    STATE --> APP["App<br/>(pre-encoded JSON)"]
    APP --> HTTP["HTTP server :8765"]
    LOGS --> HIST["history.py"]
    HIST --> HTTP
    HIST -- "earlier sessions in<br/>matching conditions" --> ENG
    NET["netinfo.py<br/>LAN addresses"] --> HTTP

    HTTP --> MAIN["/ full screen"]
    HTTP --> PIT["/pit driving screen"]
    HTTP --> REV["/review past laps"]
    PIT -- "POST /api/select, /api/voice" --> HTTP
    MAIN -- "POST /api/select, /api/voice" --> HTTP
```

In words:

1. A **source** produces a `Snapshot` on every `poll()`: the session, every car
   (with its tyre compound where the game names it), the player's fuel, energy
   and tyres, and the weather.
2. The **Engineer** turns snapshots into everything the screens show: burn rates,
   tyre wear (per condition), race length, gaps, rivals, incidents, the weather
   and its trend, every car's kind of tyre, the lap-time crossover, Plan A/B/C
   (with any change of tyre kind), the locked-plan countdown and the next stop.
3. **PitCalls** decides which pit calls are worth saying out loud (and, after
   them, the once-a-lap gaps, new best sectors and weather changes), marking
   each one urgent (a pit call, the tyre calls included) or not (a gap, sector
   or weather line). The **Speaker** words the figures
   for speech and says them in the Piper voice, through its helper process, or
   in Windows' own voice, which also takes any line the helper cannot say.
4. **App** keeps the latest state as ready-made JSON; the **HTTP server** hands
   it to the pages, which ask for it four times a second.
5. Each completed lap is written to a **lap log**, with its conditions;
   **history.py** reads the logs back for the review page and, matched by
   conditions, for a starting lap time, fuel, energy and tyre wear at a known
   track, and for the crossover's comparison with earlier sessions.

## One update, step by step

`App.run_forever` (in `server.py`) runs this about ten times a second
(`hz=10.0`):

1. `snap = source.poll()`.
2. If the source's `session_id` has changed, start a new Engineer and a new
   PitCalls (see [Session changes](#session-changes)).
3. If the source's `outline_rev` has changed, rebuild the `/api/track` answer
   from `source.track_outline()` (and `source.track_extra()` if there is one).
4. `state = engineer.update(snap)`.
5. If the source has a `follow()` method (only the simulator does), give it the
   Engineer's `orders`, so the simulated driver obeys the locked plan. If it has
   `advise()` (the simulator again), give it the state's `next_stop` and
   `crossover`, so a simulated team car with nothing locked stops and swaps as
   the recommended plan says, and with `--follow-calls` the simulated driver
   boxes when the crossover calls a change of tyres.
6. Add `session.track_rev` and `server_time` to the state.
7. `PitCalls.update(state)` returns the lines to speak, as `Call` strings with
   an `urgent` flag; each goes to `Speaker.say(words, urgent=...)`, which only
   queues it. Then add the speaker's status to the state as `voice`.
8. Under the app lock, store the state, the summary and the lap log as encoded
   JSON bytes. For the live state, HTTP threads only ever copy those bytes.
9. In the simulator only: 20 seconds (wall clock) after the race finishes, start
   a fresh simulated race.

## Modules

| Module | Owns | Main names |
|---|---|---|
| `run.py` | Command line, packaged-build defaults, choosing the source | `main()`, `run_packaged()` |
| `model.py` | What every source must produce | `Snapshot`, `CarSnap`, `SourceNotReady` |
| `lmu_source.py` | Reading Le Mans Ultimate | `LmuSource`, `read_raw()`, `_WebApi`, `_Outline` |
| `iracing_source.py` | Reading iRacing (not yet checked live) | `IracingSource`, `IrsdkMemory`, `parse_session_info()`, `_Outline`, `_LapRecorder` |
| `auto_source.py` | `--source auto`: whichever game is running | `AutoSource`, `make_auto()` |
| `simulator.py` | A made-up multiclass race | `Simulator` |
| `track.py` | The simulator's made-up circuit | `Track` |
| `engineer.py` | Turning snapshots into the state | `Engineer` |
| `fuel.py` | Per-lap usage and the fuel-to-finish sums | `UsageTracker`, `plan()` |
| `tyres.py` | Tyre wear (per condition), laps left on the set, sets used | `TyreTracker` |
| `weather.py` | The weather reading, rain starting and stopping, the trend, drying, each lap's conditions | `Weather`, `WeatherTracker`, `compound_category()`, `band()` |
| `compounds.py` | Every car's kind of tyre and where it comes from; the car's compounds and the pit menu | `CompoundBook` |
| `crossover.py` | The lap-time crossover: when to box for wets, inters or slicks | `Crossover` |
| `lapprofile.py` | How lap time is spread round the lap | `LapProfile` |
| `racelength.py` | How many laps the race will run | `RaceLength`, `Runner` |
| `plans.py` | Plan A/B/C arithmetic and following a locked plan | `Assumptions`, `build_plans()`, `follow_plan()` |
| `rejoin.py` | Where the car comes out after a stop | `Field`, `Rival`, `pit_lane_car()` |
| `undercut.py` | Tyre fade, rivals' next stops, the undercut sums | `fit_fade()`, `fuel_effect()`, `Stints`, `due_lap()`, `project_gap()`, `undercut_gain()` |
| `team.py` | Team races: who is driving, driving time, which stops are driver swaps | `Rules`, `Crew`, `Tracker`, `assign()`, `table()` |
| `strategist.py` | Picking a plan: by arithmetic, or by Claude if linked | `Strategist`, `pick()`, `fallback_call()`, `resolve_credentials()`, `request_params()` |
| `claude_key.py` | The Claude key: kept in the Windows user's environment, checked before saving | `RegistryStore`, `check_key()`, `valid_format()` |
| `sectors.py` | The player's best sector times this session, and when one is beaten | `SectorBests` |
| `pitcalls.py` | The next stop, and which calls to say, urgent or not | `next_stop()`, `PitCalls`, `Call`, `gap_words()`, `sector_words()`, `plans_words()`, `plan_stage()` |
| `keys.py` | The plan keys (Shift+A/B/C, Stream Deck): watched, never taken, only while the game is in front; punctuation keys are looked up on the keyboard layout in use (`VkKeyScanW`) | `KeyWatcher`, `parse_combo()`, `load()`, `problems()` |
| `voice.py` | Saying the calls: the wording, the order, both voices, the saved choice | `Speaker`, `Announcer`, `PiperVoice`, `WindowsPlayer`, `spoken()`, `find_piper()`, `saved_voice()`, `save_voice()` |
| `voice_helper.py` | The Piper voice, run as its own process (never imported by the app) | `Synth`, `SoundPlayer`, `DryRunPlayer`, `serve()`, `main()` |
| `incidents.py` | Cars stopped on track, hot spots | `IncidentDetector` |
| `history.py` | Reading lap logs back, matched by conditions | `overview()`, `session()`, `reference_lap()`, `seed()`, `conditions_laps()` |
| `netinfo.py` | This PC's LAN addresses and the start-up message | `lan_addresses()`, `startup_lines()` |
| `server.py` | The polling loop and the HTTP server | `App`, `make_handler()`, `serve()` |
| `web/*.html` | The three pages (plain HTML and script, no build step) | `index.html`, `pit.html`, `review.html` |

### run.py

Parses the options (`python run.py --help` lists them), picks the source, builds
an `App` and calls `serve()`. It knows whether it is running from source or as
the packaged `RaceEngineer.exe` (`sys.frozen`):

| | From source | Packaged build |
|---|---|---|
| `--source` default | `sim` | `auto` (whichever game is running) |
| `--lan` default | off | on (`--no-lan` turns it off) |
| `logs/` and `tracks/` | relative to the current folder | next to the exe |
| On an error | normal traceback | the window waits for Enter, so a tester can read it |

Spoken calls default to on for `lmu`, `iracing` and `auto`, and off in the
simulator (`--voice on|off` overrides). `voice_choice()` settles the voice: an
option given on the command line (`--voice-engine`, `--voice-speaker`,
`--voice-speed`) wins, then the choice saved from the main page in
`settings.json` (next to the logs folder: `HOME`), then the defaults (`auto`,
`p254`, `0.85`). `voice.find_piper()` finds the helper (packaged:
`voice\RaceEngineerVoice.exe`; from source: `.venv-voice\Scripts\python.exe`
running `race_engineer\voice_helper.py`, with `voices\en_GB-vctk-medium`). A
saved choice that no longer fits (`piper` with no Piper voice, a speaker the
voice does not have) falls back quietly, with the reason in the state. On the
command line, `--voice-engine piper` with no Piper voice, a `--voice-speaker`
that is not `p` and three figures or not in the voice, or a `--voice-speed`
outside 0.6 to 1.3 stops with an error. `--gap-calls on|off` and
`--sector-calls on|off` (both on by default) go through `App` to `PitCalls` as
`gap_calls` and `sector_calls`. The team-race options (`--drivers`,
`--max-stint-min`, `--min-drive-min`, `--share`) are checked at start-up (a bad
`--share`, or a maximum or minimum of 0 or less, stops with an error) and go to
`App` as a `team.Rules`; in the simulator, two or more `--drivers` make the
player's car a team car. `--weather` (parsed by `simulator.parse_weather()`; a
bad part stops with a message naming it) and `--follow-calls` /
`--no-follow-calls` (on with `--weather`) are for the simulator only and stop
with an error for a live game. Only the simulator starts a new race after the finish. `--tyre-sets 0` means unlimited. Each game's reader is imported
only in its own branch, so one game's code is never loaded for another.

### model.py

The contract between sources and the rest of the app: `Snapshot` (one reading of
the session), `CarSnap` (one car in it) and `SourceNotReady` (raised by `poll()`
while there is nothing to show; its message goes on screen). The full field list,
with units, is in [DEVELOPMENT.md](DEVELOPMENT.md#the-snapshot-a-source-returns).

### lmu_source.py

`LmuSource` reads the game's shared memory (`LMU_Data`) read-only, using
structures copied from the SDK headers the game ships. It never takes the game's
lock: it copies a block again (a few tries at most) until two copies in a row
agree. On top of the raw data it:

- records the track map from where cars have been, and the sector boundaries
  from where cars' sector numbers change, and saves both in `tracks/`;
- reads a few extras from the game's local web API on port 6397 in a background
  thread (GET only): new tyres left, the game's pit timing, the pit-menu stop time,
  what the pit menu is set to (fuel ratio, energy target, whether there is a fuel
  item, the DRIVER item's team and chosen driver, the tyres: No Change, New
  Medium, New Wet or mixed), the car's compounds and which are offered as new
  sets (tyre management), the pit estimate's driver swap time, and car numbers.
  Each path is fetched at most once a round, and every value read from that path
  comes from the same answer;
- reads the weather from scoring (`mRaining`, the minimum, average and maximum
  path wetness, `mTrackTemp`, `mAmbientTemp`, `mDarkCloud`, the size of `mWind`)
  into `Snapshot.weather`, and each car's compound names from its telemetry slot
  where the game fills them (not yet seen whether it does for other cars);
- passes on the game's own sector times for every car: the last lap's
  (`last_sectors`) and sectors 1 and 2 of the lap in progress (`cur_sectors`,
  left out while they still equal the last lap's; only the player's are used),
  plus the player's lap-invalid flag from telemetry (`extra["lap_invalid"]`);
- sets `session_id`, which changes when the track, the session number, the track
  length or the player's car changes, or when the session clock goes back by more
  than 5 s (a restart).

`python -m race_engineer.lmu_source` prints the raw values next to what the app
makes of them. The game-side detail is in [LE-MANS-ULTIMATE.md](LE-MANS-ULTIMATE.md).

### iracing_source.py

`IracingSource` reads iRacing's shared memory (`Local\IRSDKMemMapFileName`)
read-only, from the public SDK layout. **Not yet checked in the real sim.**
`IrsdkMemory` checks the layout (SDK version, every offset inside the mapping,
the variables it needs), looks variables up by name, copies the newest whole
telemetry row, and reads the session text (YAML) again only when its counter
changes, with the tolerant `parse_session_info()`. On top of that it:

- places cars by live order in a race (iRacing's own position before the green
  and in practice and qualifying), and in finishing order after the flag;
- times the player's sectors itself (each crossing placed between two readings
  by `SessionTime`; sectors 1 and 2 sent as `cur_sectors` as each is done, all
  three as `last_sectors` at the line), and works out other cars' speed from
  their lap distance, because iRacing gives neither;
- records the map from one clean lap of the player's own car (`_LapRecorder`:
  Lat/Lon if published, else dead reckoning from `LapDist` and `YawNorth`) and
  saves it as `tracks/iracing-<track>.json`; every car is drawn on it by lap
  fraction;
- reads the weather (`TrackWetness`, `Precipitation`, `WeatherDeclaredWet`,
  `Skies`, `TrackTempCrew`, `AirTemp`, `WindVel`), every car's compound
  (`CarIdxTireCompound` through `DriverTires`: `game` for cars of the player's
  model, `mapped` for other models in the player's class) and the pit menu's
  tyres (`PitSvTireCompound` with `PitSvFlags`);
- sets `session_id` from iRacing's session ids, the session number, the track,
  the car and a restart counter (the clock going back by more than 5 s).

iRacing has no virtual energy and measures tyre wear only in the pits, so
`energy_pct` is always None and the Engineer never gets a wear rate. There is no
web-API thread. `python -m race_engineer.iracing_source` prints the raw values.
The detail is in [IRACING.md](IRACING.md).

### auto_source.py

`AutoSource` (made by `make_auto()`) is what `--source auto` uses. Each poll it
checks, read-only, which game's shared memory is there (iRacing's must also say
it is connected), and passes the poll to that game's reader. It prefers Le Mans
Ultimate when both are there, keeps the game in use, and switches when that game
has gone or has nothing to show while the other has. Each reader is made once and
kept. Its `session_id` is `(game, the reader's session_id)`, so a switch starts a
new session; its `outline_rev` is a plain number that goes up whenever the game
or the reader's own `outline_rev` changes.

### simulator.py and track.py

`Simulator` runs a made-up race (7 Hypercars, 5 LMP2, 8 LMGT3 on a made-up
5.4 km circuit) with fuel, virtual energy, tyre wear, pit stops and cars that
stop on track. `poll()` advances it by wall-clock time times `speed`; tests call
`step(dt)` and `snapshot()` instead, so a seeded race is the same every time.
`follow(orders)` makes the simulated player pit when the locked plan says, take
what it says and save fuel to its target. `Simulator(fuel_ratio=0.45)` (off by
default) makes the player's car fill to energy x fuel ratio at a stop, as Le Mans
Ultimate's GT3 does, and report the pit menu as the game's web API would; the
simulated driver sets the ratio a locked plan asks for unless `follow_ratio=False`.
The other cars stop when their own fuel or energy runs low; `rival_stops={car id:
[laps]}` (off by default) sends cars in at the end of those laps as well.
`exact_pits=True` (off by default) makes every stop take exactly what the app's own
sums say (the player stands for what it takes, timed as `plans.py` times it; other
cars stand 30 s) and reports the time the simulated pit lane costs as `pit_times`,
so the predicted rejoin place can be checked against the real one.
`exact_rival_pits=True` makes the other cars stand for what they take as well (a
full tank, and new tyres when worn), timed the same way. `tyre_fade_s=0.3` makes
every car's lap slower by about that much for each lap on its tyres (each car's
own figure is 0.85 to 1.15 times it, from a separate random stream, so the race
is otherwise the same); `cold_tyre_s` adds that much to the first lap on new
tyres; `fuel_s_per_l` adds that much to the lap for each litre on board;
`tyre_wear=2.0` makes the tyres wear that many times faster.
`team=("Test Driver", "Test Driver 2", "Test Driver 3")` makes the player's car a
team car: the snapshot lists the team and names the driver in the car, and the
driver changes at a stop whose take has `swap_to` (`follow_swaps=False` keeps the
same driver in). Every car's sector times go out as `last_sectors` at the line
and, for the lap in progress, as `cur_sectors` as each sector is done (this
draws no random numbers, so seeded races are unchanged). With nothing locked,
the team car stops and swaps where the
screens' recommended plan says (`Simulator.advise()`, called by the server after
`follow()`), as a team would. With `exact_pits` the swap takes `driver_swap_s`, alongside the
refuelling as `plans.py` assumes. All are off by default, so existing seeds run
the same race.
`weather=parse_weather("rain-at:20,dry-at:45")` (off by default; `--weather`)
adds rain: the track wets and dries over minutes, unevenly by sector; slicks
and wets each lose lap time with the wetness and cross near 29%; every car runs
`Medium` or `Wet` and reports it, and each rival changes to wets and back at its
own random wetness. `follow_calls=True` (on with `--weather`) makes the player
box when `advise(..., crossover=)` says box, and make the recommended stop
while a change is called. Without `weather` the race is unchanged.
`Track` is the made-up circuit: outline,
speed profile and the three slowest corners where incidents cluster.

One difference from the live reader: the simulator sets `flag` to `"yellow"`
whenever any car is stopped (a local yellow). The Engineer only treats it as a
full-course yellow when all three sectors are yellow at once.

### engineer.py

`Engineer` holds everything for one session and builds the state in `update()`.
Its parts:

- **The representative-lap rule** (`_mark_lap`): a lap sets no lap time, burn
  rate, wear rate or lap shape if it is the first lap the app sees, the opening
  lap of a session, a lap with any time in the pits, or a lap with any of it
  under a full-course yellow. This is the fix for the first real race, where the
  formation lap and a crash on lap 1 skewed every rate.
- **Fuel and energy** (`fuel.UsageTracker` twice) and **tyres** (`TyreTracker`,
  fed the condition of each lap: the kind of tyre and whether the track is wet).
  Until the session has its own, burn and wear come from earlier sessions in
  the same conditions (`_history_seed`, `history.seed`, looked up once per
  condition; `player.burn_from`, `tyres.wear_from`).
- **The weather and the tyres** (`weather.WeatherTracker`,
  `compounds.CompoundBook`): the weather now, its trend and episodes, every
  car's kind of tyre (state `weather`, `compounds`, each car's `compound`). Each
  lap's conditions go in the lap log.
- **The crossover** (`_crossover`, with `crossover.Crossover`): every class
  car's sectors and laps are noted with the kind of tyre they were run on; the
  crossover is weighed against the plans as they stand, and when it says change
  (now, or at the next stop) the plans are built again with the `change`, and
  the stop this lap is named "Box for wets" (`_name_plans`). The `change` carries
  what the laps after it are run on: `laps_factor` (the reference lap over the
  lap expected on the new kind, `Crossover.expected_lap`; only in a race the
  clock ends, `RaceLength.clock_binds`, with `laps_max` the most laps a lap
  limit as well leaves) and the new kind's fuel and energy per lap
  (`_new_kind_burn`). The same `change` (the `size` callback, worked out before
  the crossover is weighed) sizes the stops `Crossover.assess` weighs, with no
  gain in it, so the call and the plans agree. What was expected
  is kept (`_expected`) for just after the change. A box call with a
  locked plan that stops later becomes news (`call` None, `locked_stop_lap`)
  and the Box for wets plan is offered as `guide.alt`. `menu_warning` comes
  from the pit menu's tyres.
- **The reference lap** the rest of the race is planned on: the middle of the
  player's last five representative laps on the kind of tyre fitted (just after
  a change of kind, with none on it yet: the lap expected at the change, else
  saved logs on it, else the old kind's laps); else a lap time from saved logs for
  this track and class in the same conditions (wetness band and kind of tyre);
  else the class's best lap so far if it beats the player's own; else the
  player's own. The state says which (`avg_lap_from`).
- **Race length** (`RaceLength`), fed with the player and the leader as
  `Runner`s timed with the lap profile.
- **Gaps and rivals**: a gap in seconds is how long the car behind needs to reach
  where the car ahead is now, at its own pace and through the lap profile. An
  unknown gap is `None`, never 0.0. The class cars ahead and behind are worked
  out on every update, with the whole laps between them (`laps_apart`); the
  closing rate needs two crossings of the line against the same car. The
  spoken gap call uses these same figures.
- **Best sectors** (`sectors.SectorBests`): fed the player's `cur_sectors` and
  `last_sectors` on every update, with whether the sector was spoiled (pit
  lane, full-course yellow, no racing yet, the game's lap-invalid flag). Keeps
  the best valid time per sector (`player.best_sectors`) and the latest best
  beaten (`fastest_sector`), which PitCalls speaks. A new Engineer per session,
  so the bests start again with each session.
- **The finish freeze**: once the player's own race is over, fuel, energy, tyres
  and lap count stay as they were at the line; plans, guide and calls stop.
- **Bad readings**: a lap position that is not a number (NaN or infinite)
  becomes that car's last good one, else 0.0, before anything uses it. A lap
  count that goes down within a session is held at the count already seen. A
  reading with no player car raises `SourceNotReady("Waiting for your car's
  data")` before the first good state, and after that returns the last good
  state with `waiting` set.
- **The headline** (`call.headline`): after the plans, in the pit screen's
  order, so the main page and the pit screen say the same thing (finished, the
  flag, in the pits, a failed tyre, then "BOX NOW", then "BOX FOR WETS").
- **The locked plan** (`select_plan`, `_guide`): re-worked on every update with
  `plans.follow_plan`; produces the countdown and the `orders`.
- **Where the car comes out** (`_add_rejoins`, with `rejoin.py`): on every update,
  each stop of every plan and of the locked plan gets `rejoin`, the place and
  class place after that stop and the cars just ahead and behind. The Engineer
  notes when and where each car went into the pit lane (`_note_pit_lane`), so a
  car stopping now is counted with its stop.
- **Tyre fade and the undercut** (`_note_player_lap`, `_cold_lap`, `_undercut`,
  with `undercut.py`): the player's clean laps are kept per set with tyre age and
  fuel on board; every car's stops and clean laps are kept in `uc.Stints`. After
  the next stop is known, the undercut on the class car ahead and the risk from
  the class car behind are worked out with `follow_plan` forced to the earlier
  lap. They go in `state["undercut"]`, and their plans (U, D) can be locked with
  `select_plan` but are never in `plans`, so the recommendation never sees them.
  About 0.4 ms an update.
- **The team** (`_note_team`, `_team_state`, with `team.py`): a `team.Tracker`
  follows who is in the car and each driver's time; its `Crew` goes to
  `build_plans` and `follow_plan`, which mark the swap stops. The swap for the
  stop a lap away or less is held as shown (`Crew.hold`). The driver table goes
  in `state["team"]`; it is null with one driver, and then nothing else changes.
- **Lap logging**: one JSON line per completed lap in `logs/<track-slug>/`,
  with the lap's conditions (mean rain and wetness, the driest and wettest,
  temperatures, the kind of tyre); the file's header line gives the game and
  whether it gave weather.
- `summary(state)`: the compact race picture sent to Claude, with the weather,
  every class car's kind of tyre, the crossover and earlier sessions in short.
  Rain starting or stopping, the track drying, a class rival changing tyres and
  a new crossover call are triggers to ask again.

### fuel.py

`UsageTracker` measures per-lap use of one resource (litres, energy %, or tread %
for one wheel). A lap is a sample only if it was followed from near the line to
near the end with no pit time or refill; the rate is the median of the last five
samples. Before the first whole lap, fuel and energy give a provisional figure
from the lap in progress (`burn_provisional` in the state). `plan()` turns fuel,
energy, rates and the laps still to run into laps left, margin, status and
advice text.

### tyres.py

`TyreTracker` keeps four `UsageTracker`s with no provisional figure. A wheel has
a wear rate only after two sample laps (the lower of the two; the median from
three). It counts tyre changes itself (tread jumping up by more than 5 points) and
uses the game's own new-tyre count when the source gives one. A tread under 2% is
reported as failed at once. The wear limit is 25%. Wear samples are kept per
condition (`"dry-dry"`, `"wet-wet"`, ...); `rates_for(key)` gives this
session's rate in that condition, else earlier sessions' (`seed()`), else this
session's on the same tyres on the other track state. `sets_left_for(cat)`
gives the new sets of one kind.

### weather.py, compounds.py and crossover.py

`Weather` is one reading (rain, wetness and its driest and wettest parts, the
game's wetness words, temperatures, wind, cloud, iRacing's declared-wet flag).
`WeatherTracker` keeps ten minutes of it and works out raining (with holds), the
trend, drying, a dry line, the episodes, each lap's time-weighted conditions,
and the page state. `compound_category()` turns a compound name into `dry`,
`inter` or `wet`. `CompoundBook` keeps every car's kind of tyre with where it
comes from (`game`, `mapped`, `inferred` at the pit exit, `assumed`), checks a
worked-out kind against lap times, and holds the car's compounds and the pit
menu's tyres. `Crossover` keeps 15 minutes of every class car's sector and lap
times with their kind of tyre, compares the kinds like for like, falls back to
the player's own laps (thin), and decides `none`, `watch`, `next_stop`, `box` or
`no_sets` with the plans' own sums. Every threshold is a named constant, a
reasoned guess to be tuned from logs. The rules are in
[STRATEGY.md](STRATEGY.md#weather-tyres-and-the-crossover).

### lapprofile.py

`LapProfile` learns what share of the lap time has been used at each point round
the lap, from the player's own representative laps. Until it has one it uses the
sector split, and before that distance as time. Laps with the car standing still,
or well off the pace, teach it nothing. Used for time to the line and for gaps.

### racelength.py

`RaceLength` answers "how many laps will the player's race be?" by the game's
rule: a timed race ends when the leader first crosses the line after the clock
runs out, and everyone else finishes at their next crossing. Near a lap boundary
it goes up at once and comes down only when the extra lap is clearly ruled out
and has stayed so for 5 seconds, so the number does not flick between two
answers. Once the leader has the flag the count is a fact and is held.

### plans.py

`build_plans()` walks the rest of the race for up to three plans and returns them
labelled A, B, C, each with its stops (lap, fuel to add, energy target, new tyres
or not, estimated time lost) and a rough time cost used only to rank them.
A stop takes new tyres when the worst tyre would go past the wear limit before
the next stop, and when, kept, the wheel that goes below `TYRE_CHANGE_PCT` (45%)
first (`TyreTracker.worst(45)`, passed as `tyre_change_tread`/`_rate`) would go
below it before the next stop (the laps the fill reaches) or the finish, with
`CHANGE_MIN_LAPS` (5) or more laps to it and a set to spare: `sets - 1` still
covers the changes the wear limit needs for the rest of the race. Looking ahead,
not at the tread at the stop: else a stop made just before 45% would dodge the
change and rank cheaper. No stop is added for 45% alone. A stop wanting a set
when none is left keeps any earlier `tyre_risk`. The next stop is placed as the
walk will place it (`RESERVE_LAPS`, a driver's longest stint), and after a change
the 45% wheel wears at the faster of the two rates. The rule is a preference
only: where sets are counted and a plan with it runs a set past the wear limit
that the same plan without it (`_walk(..., worn_rule=False)`) does not, the one
without it is kept (`walk_race`).
Plan A is always "Run long" (or "Run to the finish" when no stop is needed). The
others, when they differ from A, are "Pit now" and one of "Stop for tyres", "Save
to cut a stop" or "Fresh tyres early". When no stop is needed, only "Stop for
tyres" can be added. A stop is placed so the car reaches it with 0.15 of a lap of
fuel and energy still in hand (`RESERVE_LAPS`); if Run long cannot do that,
there are no plans and `next_stop` says "Box now". Pit timing comes from `Assumptions` (32 s pit-lane loss,
8 s hose time, 2.2 L/s, 2.5 %/s energy, 18 s for four tyres), replaced by the
game's own figures when the source provides them. Le Mans Ultimate gives no
pit-lane figure, so the 32 s stays an assumption; iRacing gives no pit timing
at all, so with iRacing every figure is assumed. `follow_plan()` re-works one
committed plan from live numbers. For a Le Mans Ultimate car whose pit menu has
no fuel item, each stop also gives the fuel ratio for its stint
(`stint_ratio()`), and the tank is filled to energy target x ratio. In a team
race (`crew=`), no stint is planned longer than the maximum stint, and
`team.assign()` marks each stop's `swap_to`; a swap adds to the stop only what is
not hidden under the refuelling (`Assumptions.driver_swap_s`, 20 s, and
`swap_with_fuel`, both assumed until the game's estimate says otherwise). With
`change=` (the crossover says change tyre kind) the first stop fits new tyres
of that kind, later wear uses that kind's rate, the laps still run on the old
kind cost the gain a lap (`compound_cost_s`), and a box call always offers a
stop this lap.

### team.py

`Tracker` follows who is in the car (the game's name for the driver, else the
plan's swap at pit exit, else the first driver) and adds up each driver's time
while the race is on. The team is the game's (Le Mans Ultimate's DRIVER item)
when it lists two or more, else `--drivers`. `assign()` picks a plan's swap
stops: no stint over the maximum, every driver at least the minimum, the driving
shared as asked, swaps where they are hidden and at full fills, and as few as
possible. It tries every driver at each of the first 20 stops, with a simple rule
for the rest, on times rounded to 30 s (stints rounded up to 10 s), and keeps the
answer. About 2 ms for a 6-hour race, 4 ms for 24 hours with four drivers, and
next to nothing when the rounded figures have not changed. The rules are in
[STRATEGY.md](STRATEGY.md#driver-swaps-team-races).

### rejoin.py

`Field` holds the other cars for one update: where each is in laps of time
(whole laps plus the share of the lap's time, from the lap profile) and its pace
(the middle of its last five ordinary laps, else its class's). `Field.rejoin()`
moves them all on to the moment the player is back where it would have been at
the stop's line without the stop, and counts the cars further on. A car in the
pit lane now is counted with its own stop (`pit_lane_car()`: the pit lane loss
plus 30 s standing, from when it went in, and any time it stood past that). A car
due in before then (`undercut.next_stop_lap()`, from its stints) is taken to stop
at the end of that lap (`Rival.stop_at_s`). The other cars are taken to stay out.
About 0.5 ms an update for 60 cars and 55 stops. The rules are in
[STRATEGY.md](STRATEGY.md#where-you-come-out-after-a-stop).

### undercut.py

Plain sums, no state but `Stints`. `fit_fade()` fits a Theil-Sen line to clean
laps against tyre age, with the fuel on board taken out, and gives its standard
error; it needs 5 laps. `fuel_effect()` measures the lap time per litre when a
stop added fuel without new tyres, else the 0.02 s default stands. `Stints`
records each car's stop laps and its clean laps since its last stop; `due_lap()`
gives its next stop from those, else from the player's stint. `project_gap()` and
`undercut_gain()` are the two sides of the offer rule. The rules are in
[STRATEGY.md](STRATEGY.md#tyre-fade-and-the-undercut).

### strategist.py

Chooses which plan to recommend.

- **Without the Claude link (the normal case):** `pick()` takes the cheapest plan
  on estimate, treats plans within 10 s as a tie and gives the tie to the plan
  that stops latest. "Pit now" is left out while waiting a lap would cost less
  than 10 s (never with a change of tyre kind in it), and a plan that runs a set
  of tyres down to 5% tread is not recommended while another is on offer. When
  the crossover says box for other tyres, the "Box for wets" plan
  (`crossover_box`) is the pick. The screen labels this "Calculated".
- **With the Claude link:** if the `anthropic` package is installed and finds API
  credentials, `Strategist` sends the race summary and the plans to Claude on a
  background thread (only with at least two plans to choose from, at most one
  request at a time, at least 20 s apart, and only when the plans changed or
  something happened: a lap completed, a flag change, a pit stop in the player's
  class, a class rival changing tyres, rain starting or stopping, the track
  drying, a new crossover call). Claude is told there is no forecast and that a
  change of tyres is already in the plans. Claude may only choose between the
  calculated plans and explain why; it never changes the numbers. Its answer is
  shown only while the plans' stop laps are unchanged, else the calculated pick
  is shown.
- **The request** (`request_params()`) suits `claude-opus-5-5`: no `thinking`
  field (thinking is always on there; disabling it or giving a budget is
  refused), no sampling settings, no `tool_choice`, no prefilled answer.
  `output_config.effort` is always sent (`low`; the model's default is `medium`),
  the answer's shape comes from structured outputs (`json_schema`), and
  `max_tokens` (4000) leaves room for the thinking. It goes through
  `client.beta.messages.create` with server-side refusal fallbacks
  (`fallbacks: "default"`, beta `server-side-fallback-2026-07-01`). A
  `stop_reason` of `"refusal"` that still comes back clears Claude's last answer
  and shows the calculated pick, with "Claude declined to answer" as the reason.
- **Credentials**, in this order: `ANTHROPIC_API_KEY` in the app's own
  environment (the package reads it; it counts as the "saved key" when it is the
  same one); else the key saved for the Windows user, read from the registry by
  `claude_key.py` and passed as `api_key`; else the package's own search, which
  also finds an `ant auth login` sign-in (only known to work once a call has).
  `credential` says which, never the key. They are looked up at start-up, on
  a save or remove from the page, and every `WATCH_S` (10 s) by a watcher
  thread (`refresh()`): a key saved, changed or removed by
  `tools/setup_claude.py` / `Set up Claude link.bat`, or the package installed,
  while the app runs is picked up with no restart. A key in the app's own
  environment still wins, so then only a newly installed package counts. `save_key()` checks a new key
  (`claude_key.check_key()`), saves it and rebuilds the client at once
  (`apply_key()`), clearing any "no key" or "stop trying" state. It also drops
  the app's inherited environment copy of the key it replaced, so removing the
  new key cannot bring the old one back. `remove_key()` deletes it and stops
  using it. A 402 `billing_error` reads "No credit on the Claude Console
  account" and is asked again as usual. A `TypeError` from `create()` is either
  no credentials (it names authentication) or a package too old for the request
  (no `fallbacks`, say); both stop the calls, the second with "Claude's package
  is too old". Every new client bumps a generation number, so
  a late answer for an old client is dropped. `state` (`off`, `not_included`,
  `not_installed`, `no_key`, `ready`, `failed`), `last_error`, `text()` and
  `startup_text()` give the plain words for the page and the console.

### claude_key.py

Where the Claude key is kept and how a new one is checked. `RegistryStore`
reads, saves and deletes `ANTHROPIC_API_KEY` under
`HKEY_CURRENT_USER\Environment` with `winreg`, keeping the kind (`REG_SZ` or
`REG_EXPAND_SZ`) a value made by hand has, then broadcasts `WM_SETTINGCHANGE`
"Environment" (`SendMessageTimeoutW`, 0.5 s a window, hung windows skipped,
failures ignored) so programs started later see it. Its `winreg` and broadcast
are arguments, so the tests use a fake registry. `UnsupportedStore` (anything
but Windows) refuses to save. `valid_format()` is the key's shape (one line, 20
to 300 printable characters, no spaces). `check_key()` asks
`client.models.retrieve(model)`, which uses no tokens: not accepted (401, 403),
unreachable, or any other answer all mean "do not save" (a 402 says there is no
credit). It cannot show whether the account has credit. `package_too_old()`
reads the arguments of `client.beta.messages.create` (`inspect.signature`, a
client made with a placeholder, nothing sent) and says whether the installed
package can send the app's request; `claude_setup.py` uses it to update the
package (from source) and `--check` to report it, and the build
(`packaging\claude_packages.py check`) refuses a package too old for the
request. `setup_hint()` is how the start-up line says to add a key: the
double-click file in the download, the script from source. `scrub()` takes any key out of text
before it is shown. Nothing here prints or returns the key.

**Nobody needs a Claude API key to use the app.** Every number, plan,
countdown, pit call and recommendation works without it. Since 0.5.0 the
packaged build has the link built in (`anthropic` and what it uses, pinned in
`packaging\claude_packages.py`); with no key it reads "no key" and the plans are
calculated as before. `not_included` ("Claude link not included in this build")
is only for a packaged build made without the package (`strategist.FROZEN` and
no `anthropic`). `--no-claude` switches the link off.

### launcher.py

The start window (`Start race engineer.bat` / `Race Engineer.pyw`), tkinter
only. The pure parts are separate from the window, so the tests use them without
a screen: `load()`/`save()` keep its settings in `settings.json` under
`"launcher"` (the voice stays the `"voice"` entry the main page saves, through
`voice.save_voice()`, so the two agree); `check()` gives plain-words problems;
`arguments()` builds `run.py`'s options. `Engine` runs `run.py` as a process
with no console window (`python.exe -u`, even when the window runs under
`pythonw.exe`), reads what it prints on a thread, and stops it with
`taskkill /T`, so the Piper voice helper it started stops too. The window
checks `/api/health` every 2 seconds for its status line, refuses to start on a
port already in use, and says "press Restart" when the settings differ from
those it started with.

### claude_setup.py

The Claude link's key set-up, one implementation for `tools/setup_claude.py`
(from source) and `RaceEngineer.exe --setup-claude` (the download's
`Set up Claude link.bat`; `run.py` hands over to it before parsing its own
options, and the packaged app does not add its own "Press Enter" pause, since
the `.bat` pauses). `main(argv, frozen=...)`: with no option it makes sure the
package is there, says where to get a key and what it costs, asks for the key
(`getpass`, hidden), checks it (`claude_key.check_key()`) and saves it
(`RegistryStore`). From source a missing or too old package is installed or
updated with pip; with `frozen` it never runs pip, and says the package is
built in (or, in a build without it, where to get the full zip). `--check`
reports the package and where the key comes from, never the key; `--remove`
deletes the saved key. Every Windows and Anthropic part is an argument, so the
tests use fakes.

### traffic.py

`Traffic.update(snap, state, profile)` runs after the pit calls each update. It
works out which classes are faster (`faster_classes`: iRacing's
`CarClassRelSpeed`, this session's best laps, the games' estimated class laps,
then class names), the road gap in seconds to each faster car behind (the
player's lap profile at that car's lap time) and how fast it is closing, and
makes the 5 / 3 / 1 s calls and "Blue flag." (LMU `mFlag` 6, iRacing
`SessionFlags` 0x0020). Its calls are `TrafficCall`s, said at the voice's
traffic level (voice.py: between urgent and info), each with a stale limit and a
tag so a newer step replaces a waiting one. `phrases()` lets Piper make the
calls beforehand (`Speaker.precache`).

### radio.py

`Radio.update(snap, state, lap_log)` runs every update before the pit calls
(`note_laps(snap)` first, which keeps every car's recent clean laps and sectors
from their `last_lap_s` and `last_sectors`). It gives `state["radio"]` and its
calls, `RadioCall`s with a level, a stale limit and a tag like traffic.py's:

- Close quarters first: the road gap to each car near the player, in metres from
  the lap fractions and the track length. A car within `CLOSE_S` (0.6 s at the
  player's speed) makes the radio busy, and 2 s after; so do `PACK_CARS` (2)
  cars within `PACK_S` (1.5 s). A car that was alongside (under 10 m) and has
  moved to the other side and beyond 16 m is a pass: "Clear." (traffic level),
  not for the player's own pass of a slower class, and nothing on a race's first
  two laps or with another car still within 1.5 s. A car of the class followed
  within 1.5 s for 15 s and then passed, in a race, opens an overtake: when the
  place improves on the place as the move began within 5 s, "Clear. Nice move,
  that's P5." -- at most every 30 s and not the same place twice within 2
  minutes (else "Clear.").
- When to talk: the information calls wait in `_held` (words, made, how long they
  may wait, tag) and go one at a time in `HELD_ORDER`, each `SPACING_S` (6 s)
  after the last one ended (`speech_s`: 2.6 words a second; `spoke()` is also
  called by `App` for `PitCalls`' info lines). `Straights` learns the long
  straights from the player's own laps: the lap in 200 pieces, each with the car's
  last x, y and its speed; a piece is straight when the heading turns less than
  6 degrees over 120 m around it at 60% of the top speed or more (without
  positions: 90% of the top speed); runs of 350 m or more, learnt again at each
  line. Once known, a call starts only with `min(its length, 6 s, 60% of the
  longest straight)` of straight left (a track whose straights all take under
  6 s still gets its calls). Not with a car close; not in a pack, except a tyre call (kept 300 s)
  that has waited 90 s. The lap time itself (tag `"lap_time"`) is never held: `_crossed` says it at the line, and holds only the detail (`lap_detail`, tag `"lap"`), which goes on a straight or with no car within `CLEAR_ROAD_S` (3 s). `state["radio"]["traffic"]` is a car within `TRAFFIC_S` (1.5 s): `PitCalls` says a new best sector as it ends, regardless of straights, and skips it in traffic. `state["radio"]["busy"]` is true while any of this holds
  the info calls back, and `PitCalls` skips its information keys on it (its gap
  call may wait up to 45 s after the line, a new best sector 40 s) and says at
  most one information call an update.
- Tyres: the game's tyre temperatures (`extra["tyre_temps_c"]`: LMU the mean of
  `mTemperature`, the surface; iRacing the carcass `LFtempCL/CM/CR`...; the
  simulator's warm-up) against a window (`mOptimalTemp` plus or minus 12 C, else
  by the kind of tyre). Cold out of the pits, then "in the window" with the
  tread and temperatures (or the report after 2 laps still cold); a report
  every 12 laps and on the `tyres` key (`report()`). At the line (`_wear`): the
  tread of each tyre below each step of `WEAR_STEPS` (80, 70, 60, 50, 45, 40 ...;
  below 45 the call ends with `change_words()`, what the next stop does about
  it) (`_wear_said` holds (tyre, step); a step at a line where the 12-lap
  report is held goes with the report, `_report_steps`, unless it is the 45
  one or a slide; the tyres that went under a step at one line make one call, most worn
  first, a figure under a step never rounded up to it), and a lap that took 3% or more from
  one tyre, twice the median of the four and twice that tyre's own median over
  its last 6 laps (from 3 laps), between two laps back to back and neither
  through the pits. A step counts as said only when its call is said
  (`_wear_pending`), so one dropped unsaid is made again at the next line; the
  12-lap report stays due (`_report_due`) until it is said. A call made again
  like this keeps its age (`_hold(..., again=True)`), so its patience in a pack
  still runs out. New tyres (some or all) start the steps of each tyre changed
  again from its tread now (the others keep theirs); they, and the pit exit, drop the waiting wear call and
  report about the old set.
- Temperatures: the track and air when first seen and when last said; the track
  moving more than 5 C is said. The `temps` key reports them against the start.
- Retirements, in a race: `CarSnap.out` (LMU `mFinishStatus` 2 or 3, iRacing
  `ResultsPositions` `ReasonOutId`), or a car missing 15 s after the first
  minute. Own class said, others listed.
- Over the line (each new lap log entry): the lap call, one of `LAP_VARIANTS`
  in turn ("delta": against the lap before; "gaps"; "average"; one with nothing
  to add gives way to the next; "best lap" from the clean laps before it with
  any), the 12-lap tyre report
  and every 5 laps of a stint the pace call (`pace_words`: medians over up to 6
  clean laps, mine against the class car ahead's, and the sector whose spread is
  over 0.2 s and 0.8%).

`App` passes `radio_calls` (`--lap-calls`... `--close-calls`); with the lap call
on, `PitCalls` gets `gap_calls=False`, as the lap call carries the gaps.

### pitlog.py

`PitStopTracker` runs from pit lane entry to exit: the time in the lane and
stood still (under 3 km/h), fuel, energy and tread before and after (a tyre whose
tread rose 10 points was changed), the driver's name either side, penalties
served meanwhile, and Le Mans Ultimate's `mLastImpactET` / `mDentSeverity`
(contact in the lane, damage repaired). The expected stop is the next stop as
shown before the car reached the lane. A car first seen in the pits (the garage)
is not a stop. Finished stops go into the next lap row (`stops`).
`session_stops(laps)` reads a saved session back: the pitted laps in pairs, time
lost against the median clean lap, a recorded stop if there is one, otherwise
what went in from the laps either side; reasons compare a stop with one that
did as much or more, and the out-lap's first sector with the other stops'.

### penalties.py

`PenaltyTracker` follows `extra["penalties"]` (the count still to serve) from
the sources: Le Mans Ultimate's `mNumPenalties`, with the kind and reason from
the scoring stream's `<Penalty ID=.. Penalty="Drive Thru" Reason="Speeding">`
lines matched by car id (`lmu_source.parse_penalties`; the stream is now copied
as well as the scoring block); iRacing's black flag in `CarIdxSessionFlags`
(`iracing_source.black_flag`). A rise is a new penalty; a fall is served when
the car was in the pit lane in the last 45 s, else cleared. `state()` feeds the
pages and `PitCalls` (the call when it comes, a reminder each lap, "Penalty
served."); `lap_fields()` goes into each lap row.

### The pit window (plans.py)

`build_plans()` gives the run-long plan a `window`: `to` is its first stop, the
latest the car allows; `from` is found by a binary search over the lap of the
first stop (`walk_race(first_stop_after=k)`), the smallest that still needs no
more stops than running long (fewer stops the later the first, so the search
holds). None with no stop. The engineer copies it
to `state["pit_window"]`; `PitCalls` says it when it opens, once per stop, and in
the plans read-out (`window_words()`).

### keys.py

The plan keys. `KeyWatcher` puts a low-level keyboard hook (`WH_KEYBOARD_LL`,
ctypes) on its own thread with a message loop, and passes every key on
(`CallNextHookEx`), so nothing is taken from the game or other programs, unlike
`RegisterHotKey`. `key_down()` matches the key and the modifiers held to an
action, counts a held key once, and with `game_only` checks that the window in
front is the game (`foreground_program()`: `Le Mans Ultimate.exe`,
`iRacingSim64DX11.exe`). The action runs on a worker thread, so the hook
returns at once. `App.key_action()` (server.py) does it: lock a plan through
`Engineer.select_plan()` and say so, unlock, read the plans out, repeat the last
call, voice on or off. `POST /api/key` calls the same, from this PC only.
Settings: `settings.json` `"keys"`, read by `run.py` (`key_choice`) and written
by the start window.

### pitcalls.py

- `next_stop(state)`: one answer to "when is the next stop and what does the car
  take": the locked plan's if one is locked, else the recommended plan's. With
  nothing locked and no plans because the car cannot reach the pits again, it
  is "Box now" with the reason.
- `PitCalls`: turns the state into calls, each said once, and only after it has
  stayed true for 2.5 s of session time (so a flickering plan says nothing). The
  calls use "box" wording: "Box in 3 laps.", "Box next lap.", "Box this lap." with
  what to take and where the car comes out ("Rejoin P14.", or "Rejoin P5 in
  class." with more than one class; "Driver change." straight after "Box this
  lap." when the stop is a driver swap), "Box, box. Box this lap." three-quarters of the way round the
  in-lap, "Box now." when the car cannot do another lap (with a plan locked or
  not), plus a failed-tyre
  call and a tyre-wear warning. Nothing is said in the pits or after the finish.
  After the pit calls, and never ahead of one (they wait while a pit call is
  settling), two calls not about the stop: in a race, once a lap a few seconds
  after the line, the gaps to the class cars ahead and behind when over 1.0 s
  (`gap_words()`; not on lap 1, the lap before a stop, the in-lap, the out-lap,
  "Box now" or a failed tyre), and in any session a new best sector from the
  state's `fastest_sector`, said at once (`sector_words()`). `gap_calls=False` or
  `sector_calls=False` (from `--gap-calls off`, `--sector-calls off`) stops them.
  The weather's episodes give "Rain starting.", "Rain stopping." and "Track
  drying.", once each, at once, after any pit call. The crossover gives the tyre
  calls: "Box for wets." with the evidence (`cross_evidence_words()`; one call
  with the box call when the stop is this lap), "Wets at the next stop.", "Set
  wets in the pit menu.", the locked-plan news "Wets quicker. Locked plan stops
  lap 13.", a short "Box for slicks." when the tyres change after "Box this
  lap." was said, and a reminder that names the tyres ("Box, box. New slicks.";
  never in the same moment as the box call). `take_words()` says "New wets."
  for a stop that changes the kind.
- `Call`: a `str` with an `urgent` flag, so every existing string comparison
  still works. Urgent: every pit call (the box countdown, "Box, box", box now,
  the fuel ratio warning, the tyre warning, a failed tyre, the crossover's tyre
  calls, with any driver change). Not urgent ("info"): the gap, fastest-sector
  and weather calls. `Speaker` is
  still importable from here (it lives in `voice.py`).

### voice.py

Standard library only. Everything about saying a call:

- `spoken(text)`: the British wording for speech, used for both voices at the
  moment of speaking ("Fuel ratio 0.95." is said "Fuel ratio nought point nine
  five.", "P14" "P fourteen", "#93" "car ninety-three"; trailing noughts are
  not said). The screens, `voice.last` and the API keep the text as written.
  `plain(text)` first strips everything but plain words and figures.
- `Announcer`: one line at a time through a player, with the rules: an urgent
  line cuts off an info line being said and drops the info lines waiting; it
  never cuts off another urgent line (it queues); an info line more than 8 s old
  (`STALE_S`) when its turn comes is dropped. An optional `gate` holds the next
  line while the other voice is talking. Used by the helper and by the Windows
  voice, so both follow the same rules. `thread=False` and `pump()` let tests
  step it with a fake clock.
- `WindowsPlayer`: Windows' own voice in one hidden PowerShell process
  (System.Speech `SpeakAsync`, cut off with `SpeakAsyncCancelAll`), started the
  first time it is needed. It prints `done <id>` when a line ends. Its Rate
  follows the speed (`windows_rate()`: Rate 1 at 0.85, as before; 0 at 0.75; 2
  at 1.0).
- `PiperVoice`: the app's side of the helper. It starts the helper, sends it
  lines and reads its answers. A watch thread checks it every 0.5 s: not ready
  within 10 s, a line not taken within 3 s, or nothing started or ended for 5 s
  after the current line should have ended, and the helper is stopped (killed)
  and every line it still had is handed back (`on_lost`). It is started again at
  most once a minute.
- `Speaker`: the one the app uses. With the Piper voice chosen, each line goes
  to the helper when it is ready; otherwise (missing, loading, failed) to the
  Windows voice at once, with the reason in `fallback`. `status()` clears
  `fallback` once the helper is ready and the Windows voice is idle. While the Windows voice
  still has lines, new lines join its queue, and the Windows voice waits while
  the helper still has lines (its `gate`), so only one voice talks at a time and
  the order is kept. An urgent line given to the Windows voice tells the helper
  to drop its info line (`{"drop_info": true}`). `status()` is the state's
  `voice` ([API.md](API.md#voice)). It remembers the last line even when
  switched off.
- `find_piper()`, `speaker_ids()`: where the helper and the voice are, and the
  voice's speakers (from its `onnx.json`). `saved_voice()`, `save_voice()`:
  `settings.json`, read with only valid values kept, and written atomically
  with only the fields picked on the page.
- `RACE_ENGINEER_VOICE_DRYRUN=<folder>`: nothing is played; each voice writes
  every line to that folder as a WAV file instead (the Windows voice as
  `windows-<id>.wav`).

### voice_helper.py

The Piper voice, in a process of its own: `.venv-voice\Scripts\python.exe -I
race_engineer\voice_helper.py --voice-dir voices\en_GB-vctk-medium` from source,
`voice\RaceEngineerVoice.exe --voice-dir voice\en_GB-vctk-medium` packaged. Only
this process imports `sherpa_onnx` (1.13.8, which runs the Piper VITS model on
the CPU with espeak-ng for the phonemes). It loads the voice once (under 1 s),
keeps it loaded, makes each line with 2 CPU threads into a temporary WAV file,
and plays it with the standard library's `winsound` (`SND_FILENAME |
SND_ASYNC`; cut off with `PlaySound(None, 0)`). It knows when a line ends from
the WAV's length. It keeps its own queue with the same `Announcer` rules. The
noise settings come from the voice's `onnx.json` (0.333 and 0.5); the speed is
passed to sherpa-onnx, so 0.85 is Piper's length scale 1/0.85.

The pipe, one JSON object a line, UTF-8:

| Direction | Message |
|---|---|
| to the helper | `{"id": 7, "say": "Box this lap.", "speaker": "p254", "speed": 0.85, "urgent": true}` (words already worded by `spoken()`) |
| to the helper | `{"drop_info": true}`: an urgent call is being said by the other voice; stop the info line |
| to the helper | `{"quit": true}`, or close stdin: it finishes what it still has to say (for up to 15 s) and exits, so it never outlives the app |
| from the helper | `{"ready": true, "voice": "en_GB-vctk-medium", "engine": "sherpa-onnx 1.13.8", "load_s": ..., ...}` once the voice is loaded |
| from the helper | `{"id": 7, "status": "queued"}`, then `"playing"` (with `audio_s`, the line's length), `"done"`, `"interrupted"`, `"dropped"` or `"error"` (with `error`) |
| from the helper | `{"error": "...", "fatal": true}`: the voice cannot be loaded; it then exits |

In dry-run each line is written to the folder as `0001-urgent-7.wav` and so on,
with `lines.txt` listing them, and "plays" for as long as the WAV lasts (times
`RACE_ENGINEER_VOICE_DRYRUN_TIMESCALE`, so tests can make it quicker).

The voice files come from `tools/setup_voice.py` (from source) or `build.ps1`
(packaged): `en_GB-vctk-medium.onnx` converted for sherpa-onnx by
`tools/voice_convert.py`, its `onnx.json`, `tokens.txt`, `MODEL_CARD`,
`SOURCE.txt` and the English part of `espeak-ng-data`. The conversion adds
sherpa-onnx's metadata and a small step in front of the model that joins the
two halves of a diphthong ("aɪ", "aʊ", "eɪ", "oʊ", "ɔɪ") into the one symbol
this Piper 1.5 voice was trained with; sherpa-onnx 1.13.8 sends them as two.

### incidents.py

`IncidentDetector` logs a car that stays below 25 km/h (about 16 mph) for 3 s,
not in the pits, as an incident at the place it first slowed, and closes it when
the car is back above 60 km/h (about 37 mph) or goes into the pits. The code
works in km/h because the sources do. The player's own car is never an incident.
Nothing is logged in the first 20 s of a session, after the flag, while the
source says there is no racing, or while more than half the cars on track (and
at least three) are below 60 km/h at once (a start, a full-course yellow,
iRacing's pace car).
`hot_spots()` groups incidents into 5% stretches of the lap.

### history.py

Reads the lap logs for the review page (`overview()`, `session()`, with each
session's conditions: dry, wet or mixed), and matches earlier sessions by
conditions (the wetness band and the kind of tyre of each lap; logs without
them count as dry laps on slicks). `reference_lap()` gives a starting lap time
for a track and class: the average clean lap, in the same conditions, of the
newest earlier session in that class with at least three such laps. `seed()`
gives fuel, energy, tyre wear and a lap time from up to five recent sessions in
the same conditions (dry laps within 10°C of the track now, the same game).
`conditions_laps()` gives the clean laps on one kind of tyre in one band, with
each session's dry pace, for the crossover. File and folder names are
checked against strict patterns before anything is opened.

### netinfo.py

Finds the addresses another device could use (the default-route address first,
found with a UDP connect that sends no packet; then the host's other IPv4
addresses, private ones first; no loopback or 169.254.x) and writes the start-up
lines, for example:

```text
Race engineer is running.
  On this PC:       http://localhost:8765
  From another PC:  http://192.168.1.50:8765
  Pit screen there: http://192.168.1.50:8765/pit
```

The same addresses are served at `/api/info` and shown on the main page.

### server.py

`App` owns the source, the Engineer, PitCalls, the Strategist and the Speaker,
and runs the polling loop. `App.set_voice()` checks and applies a
`POST /api/voice` body (all of it or none of it) and saves the voice chosen in
`settings.json`. `App.claude_info()` and `App.claude_post()` are
`GET`/`POST /api/claude`: the post is taken only from a loopback address, as
JSON, with no `Origin` or the app's own, at most 4 KB, with a key of the right
shape, and the key never goes into an answer or the console; the strategist does
the checking and saving. The state carries the same Claude status as `claude`.
`make_handler()` builds the request handler (the
endpoints are listed in [API.md](API.md)). `serve()` binds the port, prints the
start-up lines (with "Voice: Piper p254 (Surrey male), speed 0.85" or "Voice:
Windows voice, ...") and serves forever. On Windows the port is taken with
`SO_EXCLUSIVEADDRUSE`, so a second copy on the same port fails with a plain
message ("Cannot open port 8765 ... Is the race engineer already running?")
instead of silently sharing the port.

### web/

Three static pages, each with its own small script and no build step:

- `index.html` (`/`): map with cars and incidents, fuel and energy (with the
  fuel-ratio line for a fuel-ratio car), tyres, the Drivers panel in a team
  race, plan cards you tap to lock (each with where its next stop comes out,
  "out P14 (P5 in class) est.", and its swaps), the undercut and cover cards
  (U, D) with the undercut reason and tyre-fade line, the locked-plan banner,
  timing, incidents, the address for other PCs, and the Voice panel (on or
  off, the helper's state, the voice and speed pickers and "Test voice", which
  `POST /api/voice`; the pickers are not redrawn while in use or for about
  1.5 s after a choice, so an older state cannot flick them back), and under it
  the Claude link panel (the status in plain words; on the PC running the app
  only, "Add key" with a password box that is emptied as the key is sent,
  "Remove saved key" and a link to get a key; server text goes in with
  `textContent`; hidden with `off` and `not_included`, where nothing can be
  set up, so it takes no room from the Drivers panel under it). With weather:
  the header's weather chip, the Weather panel (rain, track wetness and trend,
  temperatures and wind in mph, the ten-minute sparkline, the class's cars per
  kind of tyre, the car's compounds and pit menu), the kind of tyre in the
  Tyres header, the crossover line and its sum in the Strategy panel, and the
  Tyre column (S, I, W; worked-out kinds in grey italics) in the timing table.
- `pit.html` (`/pit`): one big instruction for driving (with "DRIVER CHANGE",
  "BOX FOR WETS" with the evidence, what to take ("NEW WETS") and "Out P14" for
  the stop, shrunk to fit the box), one short weather chip in the top bar, a
  warning row (every warning, "Pit menu: set New Wet", and the undercut offer or
  risk), laps left on fuel, energy and tyres, big lock buttons (U and D too
  while offered), and the voice switch and "Test voice" button.
- `review.html` (`/review`): logged laps per track and session, with a tread
  chart, each session's conditions, and per lap the rain, wetness, track
  temperature and tyre (wet laps tinted).

The main and pit pages poll `/api/state` every 250 ms and draw only when the
answer has a `session` key. Speeds arrive in km/h and are shown in mph.

## Threads and processes

| Thread or process | Started by | What it does |
|---|---|---|
| Main thread | `serve()` | Runs the HTTP server (`ThreadingHTTPServer`). |
| One thread per HTTP request | the server (daemon threads) | Copies the pre-encoded JSON under `App.lock`, reads history files, or takes a POST. |
| Polling loop | `App.start()` (daemon) | Polls the source and runs the update above, about ten times a second. |
| `lmu-web-api` | `LmuSource.poll()`, the first time the game is found | Wakes every 5 s and GETs from the game's web API with a 2.5 s timeout: the pit-menu stop estimate and the pit menu's settings (tyres included) every time, car numbers, new tyres and the car's compounds every sixth time (about 30 s), the pit timing until it has an answer. Keeps the latest values. Not started with `--no-web-api`. |
| Claude request | `Strategist.maybe_ask()` (daemon) | One at a time, only with the Claude link. |
| Piper voice helper (process) | `App.start()` when the voice is on and Piper is chosen, `POST /api/voice` choosing Piper or switching the voice on, or the first line said while it is not running (at most once a minute after a failure) | `voice_helper.py` (packaged: `voice\RaceEngineerVoice.exe`), no window. Loads the voice once and says lines sent as JSON on its stdin; answers on its stdout. Inside it: a reader of stdin, and the `Announcer` thread that makes and plays each line. Exits when its stdin closes. |
| `piper-out`, `piper-err`, `piper-watch` | `PiperVoice.start()` (daemon) | Read the helper's answers and its error output; check its timeouts every 0.5 s. |
| Windows voice (process) | the first line the Windows voice says (chosen, or a fallback) | A hidden `powershell.exe` process using System.Speech `SpeakAsync`; reads `say`, `stop` and `rate` commands on its stdin and prints `done <id>`. |
| `announcer`, `windows-voice` | the first line for the Windows voice (daemon) | Step the Windows voice's queue; read its `done` lines. |

After start-up (the first `poll()` runs on the main thread inside `App`'s
constructor), only the polling thread touches the source and the Engineer's
working data. Other
threads talk to it through small hand-offs: a plan tap sets a pending choice that
the next update picks up (`Engineer.select_plan`), the voice switch sets
`Speaker.on`, a voice choice goes through `Speaker.configure()` (under the
Speaker's own lock), a Claude key goes through `Strategist.save_key()` (one at a
time; the new client is swapped in under the Strategist's lock), and the
published state is immutable bytes.

## Session changes

A new `Engineer` (fresh fuel, tyre, lap, race-length, incident and best-sector
records) and a new `PitCalls` (with the same `--gap-calls` and `--sector-calls`
settings) are made:

- at start-up;
- whenever the source's `session_id` differs from the one seen when the current
  Engineer was made. `LmuSource` changes it for a new track, session type, car or
  a restart; `IracingSource` for a new iRacing session id, session number,
  track, car or a restart; `AutoSource` also when it switches games. A source
  without `session_id` never triggers this;
- in the simulator, 20 s after a race finishes, when a whole new simulated race
  (new source too) is started.

The Strategist and the Speaker live for the whole run. At a session change the
Speaker's last line ("Last call:" on the pit screen) is cleared, and its on/off
setting, the voice chosen and the Piper helper are kept. After a session change the track answer is rebuilt on the next
update.

## Errors in the loop

- `SourceNotReady` from `poll()`, or from `Engineer.update()` when a reading has
  no player car and there is no good state yet: the published state becomes
  just `{"waiting": "<message>", "server_time": ..., "voice": ..., "claude": ...}`. The pages keep the last
  picture they drew and show the message.
- Any other exception (`App._show_error`): the error is kept as `App.error`
  (visible at `/api/health`), the **last good state stays published** with an
  `error` key added (`{"error": ...}` alone if nothing was published yet), and
  the loop carries on at the next tick. Both pages then show "Data stopped: "
  and the error over the last picture, and `server_time` stops moving. The
  traceback is printed to the console once for each different error, so the
  window is not flooded. The error clears on the next good update.
- The first `poll()`, inside `App`'s constructor, is handled the same way: an
  error there is shown and the app still starts its web server and keeps
  trying.
- Problems reaching the game's web API are swallowed in its own thread; the app
  carries on with shared memory alone and assumed pit timing.
- Claude errors set the strategist status text (and `claude.last_error`, shown
  on the main page as "Last call failed: ...") and the calculated pick is shown.
  A key Anthropic stops accepting, or no credentials at all, stops the calls
  until a key is added on the main page or the app restarts.

## Design rules

- **Standard library only.** The tablet needs a browser and nothing else; the
  sim PC needs Python or the packaged build. The one optional extra, the
  `anthropic` package for the Claude link, is imported inside a `try` and the app
  works fully without it. The Piper voice's engine (`sherpa_onnx`) is imported
  only by `voice_helper.py`, which runs as its own process with its own Python
  environment; no module of the app imports the helper (a test scans for this).
- **A box call is never lost.** Anything the Piper helper cannot say goes to
  Windows' own voice, and a pit call cuts in over a gap or sector line.
- **Read-only on the game.** Shared memory is opened for reading only and the
  game's lock is never taken; the web API is only ever sent GET requests. Nothing
  is installed into the game.
- **Everything testable with the simulator.** All the working-out lives behind
  `Snapshot`, so the same code runs on simulated and real races, and the tests
  drive it with the simulator, made-up cars, a stand-in for the game's memory, or
  a replay of a real race. Tests never touch a running game, never bind the app's
  port and never make a sound (fake players, or the dry-run switch
  `RACE_ENGINEER_VOICE_DRYRUN`, which writes WAV files instead).
- **Never a made-up number.** Unknown is `None` and shows as a dash or
  "measuring", not 0.0. The numbers in the plans are arithmetic; Claude, when
  linked, only chooses.
- **Plain words for a driver.** Short sentences, "box" wording for pit calls,
  speeds in mph, figures said the British way ("nought point nine five").
