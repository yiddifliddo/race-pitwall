# Architecture

How the race engineer is put together: where the data comes from, what works it
out, and how it reaches the screens and the speakers.

It is one Python process using the standard library only. It reads telemetry
from a source (live Le Mans Ultimate, live iRacing, whichever of the two is
running, or the built-in simulator), turns each reading into
one "state" for the screens, and serves that state and five web pages over HTTP
(the four screens and the Setup page).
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
    CALLS -- "calls, urgent or info" --> SPEAK["Speaker (voice.py)<br/>wording, queue"]
    SPEAK -- "JSON lines on a pipe" --> PIPER["Piper voice helper<br/>(voice_helper.py, own process)"]
    SPEAK -- "when chosen" --> WIN["Windows voice<br/>hidden PowerShell process"]

    STATE --> APP["App<br/>(pre-encoded JSON)"]
    APP --> HTTP["HTTP server :8765"]
    LOGS --> HIST["history.py"]
    HIST --> HTTP
    HIST -- "earlier sessions in<br/>matching conditions" --> ENG
    NET["netinfo.py<br/>LAN addresses"] --> HTTP

    HTTP --> MAIN["/ main screen"]
    HTTP --> PIT["/pit driving screen"]
    HTTP --> STOPS["/stops rivals' stops"]
    HTTP --> REV["/review past laps"]
    PIT -- "POST /api/select, /api/voice" --> HTTP
    MAIN -- "POST /api/select, /api/voice" --> HTTP
```

In words:

1. A **source** produces a `Snapshot` on every `poll()`: the session, every car
   (with its tyre compound where the game names it), the player's fuel, energy
   and tyres, and the weather.
2. The **Engineer** turns snapshots into everything the screens show: burn rates,
   tyre wear (per condition), race length, gaps, rivals, incidents, your own
   spins and the damage, the weather
   and its trend, every car's kind of tyre, the lap-time crossover, Plan A/B/C
   (with any change of tyre kind, and any damage repair), the locked-plan
   countdown and the next stop, with its set-up in words (`next_stop.setup`)
   and Main's stop box (`next_stop.countdown`, from `pitcalls.StopBox`: 5 laps
   before the stop until the car leaves the pit lane).
3. **PitCalls** decides which pit calls are worth saying out loud (and, after
   them, the once-a-lap gaps, new best sectors and weather changes), marking
   each one urgent (a pit call, the tyre calls included) or not (a gap, sector
   or weather line). The **Speaker** words the figures
   for speech and says them in the Piper voice, through its helper process, or
   in Windows' own voice: whichever is chosen, and never the other.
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
4. `App._offer_plan(snap)`: the saved race plan to the Engineer, once, when the
   session is a race at the plan's game and track (see
   [raceplan.py, datarun.py](#raceplanpy-datarunpy-the-race-plan-and-the-practice-data-run)).
5. `state = engineer.update(snap)`. `baseline` and `data_run` are always put in
   (null when there is none); `App._note_session()` keeps the car, track and
   class for the race plan's addresses (Execute Race Plan's list among them)
   and a copy of the data run for `POST /api/datarun`'s answer, and
   `state["race_brief"]` is put in (`App._brief_state()`: the race plan's brief
   in practice, qualifying and warm-up, else null). At the flag + 60 s the race goes on the
   pending list for its results file (`_queue_results`), and
   `state["stops"]["check"]` and `state["stops"]["learnt"]["backfill"]` are
   added (results_xml.py, pitbook.py).
   Then `App._guide_tick(snap, state)` puts in `state["track_guide"]` (Track
   Guide Mode's own update, `TrackGuide.update`, in a `try`; null in race
   engineer mode) and keeps its lines for step 8, and `state["saved_plans"]`
   is put in (`App.saved_plans_count`: how many plans `GET /api/plans` would
   list now, for Main's Execute Race Plan button; the saved plans file is
   looked at once a second at most and read again only when it has changed).
6. If the source has a `follow()` method (only the simulator does), give it the
   Engineer's `orders`, so the simulated driver obeys the locked plan. If it has
   `advise()` (the simulator again), give it the state's `next_stop` and
   `crossover`, so a simulated team car with nothing locked stops and swaps as
   the recommended plan says, and with `--follow-calls` the simulated driver
   boxes when the crossover calls a change of tyres.
7. Add `session.track_rev` and `server_time` to the state.
8. The calls (`_log_where` first: the session is live, so the radio log may
   open, and each of its lines gets the session time, lap and lap fraction).
   Ask Bernie's turn first (`_bernie_tick`): a plan worked out now is handed to
   the voice ahead of this update's calls. Then `App._speak(snap, state)`.
   While Ask Bernie works its plan out (`AskBernie.answering()`: from the press
   until the plan is handed over, at most `CLAUDE_WAIT_S`, 20 s, from the
   moment Claude was first asked, and `QUIET_SLACK_S`, 1 s, more, so the app's
   own sums handed over at 20 s come before the quiet ends) the routine calls wait (`bernie.QUIET_WHY`,
   "Ask Bernie answering", in the radio log): `Radio.update(..., hold_why=)`
   holds its held calls but an incident's and the track limits'
   (`radio.SAFETY_TAGS`), `PitCalls.update(..., hold_why=)` its info calls (a
   new best sector, a data run's and the brief's lines too) but what the damage
   costs (`PitCalls.SAFETY_INFO`), and the lap time at the line, made as it is
   said, waits in `App._quiet_held` (`_hold_quiet`). The traffic calls, the pit
   calls (the box countdown, the box calls and the rejoin, the limiter, the
   yellows, a stopped car ahead, punctures, lost parts, penalties) and the
   radio's traffic-level calls go as ever. Once the plan is handed over and the
   voice is free again (the plan said), `_release_quiet` says each lap time held
   with only what is left of its stale limit, or drops it ("too old after Ask
   Bernie"; while it still answers, "too old: Ask Bernie answering"); the
   radio's and the pit calls' held calls are worded again with the figures of
   then and go if still true, as after any wait. `_quiet_now` writes a
   `"bernie"` line `what` `quiet` (`held_s`, `ended`: `plan said`, `20 s up` or
   `no plan`) when the wait ends.
   `Traffic.update(..., voice_free=Speaker.free(), info_spaced=Radio.spacing())`
   first (the slower classes ahead are made only with the voice free and the
   radio's pause after its last info call over); `free = Speaker.free()`
   (nothing being said, nothing waiting) and no traffic call this update. A
   traffic call at the info level (the slower classes ahead) is told to the
   radio (`Radio.spoke`) when it goes; an urgent pit call in the same update
   takes it back (`Traffic.hold_back`), as it does the radio's.
   `Radio.update(snap, state, lap_log, voice_free=free)`, then
   `PitCalls.update(state, voice_free=free and no radio info call this update,
   speaker_free=free)` (the rejoin and "Out P_" calls wait for `speaker_free`)
   returns the lines to speak, as `Call` strings with an `urgent` flag and a
   stale limit. If one is urgent, `Radio.hold_back()` takes back a held call
   the radio handed over this update (it waits for the next free update). Each
   call goes through `App._say` to `Speaker.say(words, urgent=..., cid=...,
   worded_at=..., owner=the radio log)`, which only queues it: the pit calls,
   then the radio's, then the traffic calls. Then add the speaker's status as
   `voice`, with `claude` and `bernie` beside it.
   In Track Guide Mode `App._say` is also the mode's one gate
   (`guide_pass`): only the guide's lines, the limiter's, the damage
   warnings in their short words, the voice key and the voice test are
   said, and `_speak` ends with the guide's own lines (`_guide_speak`) in
   place of the traffic and hazard lines made ahead (see
   [trackguide.py, trackcorners.py](#trackguidepy-trackcornerspy-track-guide-mode)).
9. Under the app lock, store the state, the summary and the lap log as encoded
   JSON bytes. For the live state, HTTP threads only ever copy those bytes.
10. In the simulator only: 20 seconds (wall clock) after the race finishes, start
    a fresh simulated race.
11. Whatever happened above, `App._book_tick()`: a checked race's pit lane
    samples go to the track's `LaneBook` (`Engineer.learn_lanes`), and the stand
    book is saved when it has changed, never while a session is live (see
    [pitbook.py](#pitbookpy)).

## Modules

| Module | Owns | Main names |
|---|---|---|
| `run.py` | Command line, packaged-build defaults, choosing the source, the updater's hand-off at start and the self-test | `main()`, `run_packaged()`, `self_test()`, `MODULES` |
| `model.py` | What every source must produce | `Snapshot`, `CarSnap`, `SourceNotReady`, `full_course_yellow()`, `has_full_course_yellow()`, `pits_closed()`, `not_driven()`, `NOT_IN_CAR` |
| `lmu_source.py` | Reading Le Mans Ultimate | `LmuSource`, `read_raw()`, `_WebApi`, `_Outline`, `_LapTrails`, `ClockLap` (from `lapcount.py`) |
| `iracing_source.py` | Reading iRacing (not yet checked live) | `IracingSource`, `IrsdkMemory`, `parse_session_info()`, `grid_order()`, `class_names()`, `plausible_speed()`, `_Outline`, `_LapRecorder` |
| `auto_source.py` | `--source auto`: whichever game is running; whether a game's shared memory is there (and, for Le Mans Ultimate, names an open game window) | `AutoSource`, `make_auto()`, `lmu_running()`, `lmu_window_alive()`, `iracing_running()` |
| `simulator.py` | A made-up multiclass race | `Simulator` |
| `track.py` | The simulator's made-up circuit | `Track` |
| `engineer.py` | Turning snapshots into the state | `Engineer` |
| `fuel.py` | Per-lap usage and the fuel-to-finish sums | `UsageTracker`, `plan()` |
| `tyres.py` | Tyre wear (per condition), laps left on the set, sets used, the wear re-measured after a hit | `TyreTracker` |
| `punctures.py` | A puncture, corner by corner, from Le Mans Ultimate's flat flags and tyre pressures (the idea and the 30 kPa line from CrewChief V4), and when the tyre has been changed | `PunctureWatch` |
| `lostparts.py` | A wheel or the bodywork off the car, from Le Mans Ultimate's `mDetached` flags (the idea from CrewChief V4), found only out on the track with the car driven live, until the repair; the words of its call | `LostPartWatch`, `lost_head()`, `lost_words()` |
| `yellows.py` | Local yellows ahead: "Yellow in sector two." as the sector the car is in, or the next one, goes yellow; at most once a lap for each sector, never in the pit lane, only where every yellow is local (the idea from CrewChief V4); news only. iRacing, whose yellow gives no place: a car off the track and crawling 400 to 1000 m ahead, "Yellow in sector two, car off the track.", once for each off | `YellowWatch`, `yellow_state()`, `words()`, `CarsOffAhead`, `OffAheadWatch`, `off_words()` |
| `hazards.py` | A stopped or slow car on the road ahead: "Stopped car ahead, on the left." about 8 s before the player reaches it (within 400 m); slow against the speed normally done at that spot (the player's own laps, else the lap profile), never the player's speed now; the side and off the track from the game; once a car, never for a car in the pits, never in Lone Qualify; news only | `CarsAhead`, `SpotSpeeds`, `HazardWatch`, `track_place()`, `words()` |
| `limiter.py` | The pit limiter reminders ("Limiter." at the pit entry with it off, "Limiter off." 2 s after the pit exit with it on; each at most once per 30 s, only while driven live; the idea from CrewChief V4) and Main's limiter chip | `LimiterWatch`, `limiter_state()` |
| `menufuel.py` | A Le Mans Ultimate car without virtual energy: the pit menu's `FUEL:` setting ("45L/4 laps", "+" and gallon settings, read by `lmu_source.parse_pit_fuel`; the forms from CrewChief V4) against what the next stop needs; iRacing's `PitSvFuel` with its FuelFill tick the same way (`iracing_source.pit_menu_fuel`); the player's `menu_fuel_*` fields and the words "Pit menu fuel too low. Set 51 litres, 5 laps." | `menu_fuel_state()`, `laps_to_stop()`, `words()` |
| `brakes.py` | The brake temperatures (Le Mans Ultimate's `mBrakeTemp`, kelvin): each lap judged whole against the class's lines (CrewChief V4's iron and ceramic brake types), the words of the warning | `BrakeLap`, `lap_states()`, `warning_words()`, `brake_lines()` |
| `hits.py` | The player's own spin, contact or lump of tread off the tyres, and when it stops describing the car | `HitTracker` |
| `damagecost.py` | Le Mans Ultimate: what the damage costs a lap (the median of the 2 clean laps after the dent total rose, less the median of the last 5 clean undamaged laps on these tyres), and once a damage episode, in a race, whether repairing it at the next stop pays (cost x the laps after that stop against the repair's seconds); the words of its call | `DamageCost`, `cost_words()` |
| `weather.py` | The weather reading, rain starting and stopping, the trend, drying, each lap's conditions; the game's forecast as a chance of rain by laps of the race, the stints it marks and its one spoken line | `Weather`, `WeatherTracker`, `compound_category()`, `band()`, `rain_over()`, `stint_rain()`, `forecast_view()`, `mark_plans()` |
| `compounds.py` | Every car's kind of tyre and where it comes from; the car's compounds and the pit menu | `CompoundBook` |
| `crossover.py` | The lap-time crossover: when to box for wets, inters or slicks | `Crossover` |
| `lapcount.py` | Laps the game does not count: Le Mans Ultimate's `mCountLapFlag` for every car, a lap marked once the flag drops from 2 on it (out-laps and in-laps left aside), the verdict at the line, and the best lap with such laps left out (the idea from CrewChief V4; not yet seen live); and the lap after the clock outside a race, for both readers | `CountedLaps`, `flag_value()`, `ClockLap`, `CLOCK_LAP_MAX_S` |
| `lapprofile.py` | How lap time is spread round the lap | `LapProfile` |
| `rivallaps.py` | Which of another car's laps are its pace: the one rule for the engineer (gaps, race end, rejoin) and the radio's stint pace (no opening lap, pit lap, full-course yellow lap or nearly stopped lap, none the game did not count, none missed, within 7% of the car's pace), and a driver change starting a car's laps again | `RivalLaps`, `car_driver()` |
| `racepace.py` | Each car's recent race pace (the middle of its last five laps that count, from three), the player's against the fastest in the class, and the gap trend to the class cars ahead and behind over a window that slides with the player (the gap now against the gap a lap ago at the same place, steady over 20 s) | `race_pace()`, `class_pace()`, `class_pace_words()`, `GapTrend`, `trend_words()` |
| `racelength.py` | How many laps the race will run | `RaceLength`, `Runner` |
| `plans.py` | Plan A/B/C arithmetic, following a locked plan, and a plan with its stops on given laps (the race plan's) | `Assumptions`, `build_plans()`, `follow_plan()`, `fixed_plan()`, `stint_ratio()`, `stand_s()`, `stop_cost_s()` |
| `raceplan.py` | The race plan: the sixteen figures and where each came from, the race length, the pit spreads before the race and the same shape spread again in it, the plan kept (`logs\race-plan.json`). Pure sums but the one small file | `FIGURES`, `figures()`, `lane_figure()`, `values()`, `race_laps()`, `spreads()`, `respread()`, `clean()`, `read()`, `load()`, `save()`, `clear()`, `short_name()`, `SLACK_LAPS`, `NEAR_S` |
| `raceday.py` | The Race Day Brief's plans: Plan A (Fewest stops), B (Short first) and C (Extra stop / tyre saver) from a car book entry and the race rules, each stop's fuel in the game's order, each corner's wear (% worn, `"wear"`, for the sums) and the same as whole % left (`"left"`: what every card shows and Bernie says, `tyreleft.py`), the tyres planned corner by corner (the fewest new tyres that keep every corner inside the limit with room at every stop and the flag, more only when the learnt two-tyre box time or the measured fade says they cost no time) and why (`stop["why"]`, `why_lines()`), each tyre stop placed so the sets do even stints unless a later lap is clearly quicker on the measured fade (`_place`, `plan["placed"]`: "Lap 13: both front sets do 13 to 14 laps"), the flag's line saying which tyres are new since the last stop (`flag["text"]`, `flag_text()`), the windows, the "if wet" fills (on the car book's wet figures, else estimates) and their line (`wet_text()`), the game's forecast marks on the stints that may need wets (`mark_forecast()`, `brief_forecast()`: nothing else changes), and the change checker; and a saved plan's race brief (its wet fills on the wet figures it was saved with) and the race plan it becomes (Execute Race Plan), and the corners of a plan re-worked in the race (`race_corners()`). Pure sums on raceplan's and `fixed_plan`'s | `plan_race()`, `check()`, `plan_fig()`, `two_tyre_s()`, `why_lines()`, `flag_text()`, `rules()`, `tyre_names()`, `practice_rows()`, `move_stop()`, `add_stop()`, `remove_stop()`, `fuel_text()`, `wear_text()`, `wet_text()`, `mark_forecast()`, `brief()`, `brief_forecast()`, `executed()`, `from_executed()`, `race_corners()` |
| `schedule.py` | The Race Day Brief's race: lmuportal.com's calendar fetched on Refresh only (never while a game runs; HTTPS to lmuportal.com only, gzip, JSON, 5 MB, 10 s, ETag), the copy kept (`logs\schedule-cache.json`), the races at a practised track for the car's class with their next starts (UTC, shown in local time) and "expected" weeks, the Race info link to lmuschedule.com, the race rules prefilled with their sources, the offline / private race checked | `refresh()`, `fetch()`, `load()`, `parse()`, `upcoming()`, `same_track()`, `class_key()`, `when_text()`, `row_text()`, `age_text()`, `info_url()`, `open_info()`, `race_rules()`, `offline_choices()`, `offline_race()` |
| `tyreleft.py` | Tyre figures as the driver reads them: % LEFT, a new tyre 100%, as the game shows tread. The plans keep % worn inside; every figure shown or said is turned here (past the limit never read as the limit: 75.4% worn is "24%"), and Claude's words that say "% worn" are said as left | `left()`, `left_pct()`, `left_view()`, `worn_to_left()`, `says_worn()` |
| `briefwindow.py` | The Race Day Brief dialog (tkinter, opened from the start window): step 1 practice data from the car book (read only), step 2 the calendar list and the Offline / private race with the race rules boxes and their sources, step 3 Plans A, B and C drawn as strategy lines on a Canvas (under each stop's tyre call why those tyres and, when the tyres placed the stop, why that lap, then its "if wet" fill in teal; at the flag which tyres are new since the last stop; the plans worked with the class's learnt two-tyre time, `pitbook.tyre_times`), step 4 change, name and save (the car book's wet figures saved with the plan). The pure parts (the rows, the rules boxes read back, `Draft` (the plan being changed, checked by `raceday.check`), the lines' layout) are tested without a screen; tkinter is imported only when the window opens; slow work (the calendar, plan_race, saving) on worker threads | `open_dialog()`, `practice()`, `practice_lines()`, `calendar()`, `rule_boxes()`, `read_rules()`, `tyre_choices()`, `Draft`, `draft_from_saved()`, `wear_lines()` ("Tyres left" over "FL 59%  FR 57%"), `flag_lines()` ("Flag: new fronts FL 64% FR 58%" over "rears RL 61% RR 55%"), `wet_lines()`, `layout()`, `draw()` |
| `savedplans.py` | The Race Day Brief's saved plans (`logs\race-plans.json`): many named plans, each with its race, race rules and their sources; written whole (temporary file, `os.replace`) under a lock held across programs; a damaged, too big or newer file never written over | `read()`, `get()`, `save()`, `delete()`, `put_aside()`, `make()`, `clean()`, `matching()`, `default_name()`, `summary()` |
| `datarun.py` | The practice data run: the car book (`logs\car-book.json`), the fuel ratio and lap time per litre fits, the stand checked against the game's estimate, the run plan, and the run itself, fed plain numbers by the Engineer | `CarBook`, `DataRun`, `fuel_ratio()`, `load_fit()`, `stand_check()`, `run_plan()`, `start_load()`, `stop_load()`, `start_words()` |
| `pitbook.py` | The stand book: what a stop takes per game and class (a whole fill, tyres, a swap, a repair, each track's fixed part and pit lane, stint lengths), learnt from the game's results files and the stops timed live (`logs\stand-book.json`); Learn from past races; the learnt tyre times for the Race Day Brief's plans | `Book`, `View`, `Backfill`, `fit()`, `class_figures()`, `next_service()`, `stops_left()`, `prompt_block()`, `tyre_times()` |
| `rejoin.py` | Where the car comes out after a stop, and the place after the stops | `Field` (`rejoin()`, `cycle()`, `ahead_of()`), `Rival`, `pit_lane_car()`, `player_in_pit()`, `entry_seen()`, `after_box_unseen()`, `own_cost_se()` |
| `stoptime.py` | What a stop costs: the game's estimate with the repair, the time to stand held through the stop, the repair a dent learnt per class, the pit lane measured per track and class | `game_stop()`, `game_repair_s()`, `StandClock`, `RepairRates`, `lane_loss()`, `LaneBook`, `merge_write()` |
| `stopwatch.py` | Every car's pit stops: the evidence (fuel, wear, compound, dents, damage lines, driver change, penalty), the verdict (fuel, tyres, repair, swap, penalty, each seen / strong guess / guess with its reasons), the per-race stops file and its resume after a restart | `FieldStops`, `PitModel`, `judge()`, `tyres_seen()`, `tyre_words()`, `changed_tyres()`, `driver_key()`, `brief()` |
| `results_xml.py` | Le Mans Ultimate's results file after each race, read only: finding the folder (the setting, the running game, Steam), the pending list, safe reading, matching the race by lap times, every car's stops from it (loss, fill, tyres per wheel, swap, penalty, yellows from the field), the check of the live verdicts | `Watcher`, `find_folder()`, `read_results()`, `parse_bytes()`, `parse()`, `match()`, `extract()`, `yellow_windows()`, `check()`, `samples()`, `saved_dir()`, `save_dir()`, `check_dir()` |
| `undercut.py` | Tyre fade, the rival-stop model, the undercut sums | `fit_fade()`, `fuel_effect()`, `Stints`, `class_stops()`, `rival_stop()`, `RivalStop`, `project_gap()`, `undercut_gain()`, `gain_se()`, `t90()` |
| `pitcycle.py` | The pit cycle result: once the player and a class rival (the undercut's or cover's car, else the class car directly ahead or behind as the stops began) have both really stopped within 3 laps of each other and the gap has settled over a lap after both out-laps, whether the place was kept, won or lost, the gap now and the net seconds over the stops; nothing after a drive-through, a penalty or a repair that makes it unfair (the stops' verdicts, `stopwatch.py`) | `PitCycle`, `cycle_words()` |
| `endgap.py` | Catch or defend at the end: once a race, with about 3 laps to go (radio.end_laps), the gap to the class cars ahead and behind projected to the flag from the closing rate over the player's last clean laps (no pit laps, no traffic, hit or yellow laps, the other car's lap one of its pace laps); only cars under 30 s, none in or about to pit; one short line for the radio ("Car #7 ahead, 2.1 seconds. Closing 0.6 a lap. You'll be on him on the last lap.") | `EndGap`, `side_words()`, `when_words()`, `gap_words()`, `outcome()` |
| `team.py` | Team races: who is driving, driving time, which stops are driver swaps | `Rules`, `Crew`, `Tracker`, `assign()`, `table()` |
| `strategist.py` | Picking a plan: by arithmetic, or by Claude if linked | `Strategist`, `pick()`, `fallback_call()`, `resolve_credentials()`, `request_params()` |
| `apicost.py` | What the Claude calls cost: each answer's `usage` (input, output, cache read and write tokens, each fallback attempt at its own model's rates) priced from a table of Anthropic's list prices, and the record in `logs\api-costs.json` (per session and the total; numbers only), for the start window's "API Costs" only | `Book` (`record()`), `usage_of()`, `cost_of()`, `read()`, `words()`, `money()`, `PRICES`, `FILE_NAME` |
| `claudecheck.py` | Claude in the rain: the race plan re-checked while wet (when it turns wet, every 5 laps, on each Ask Bernie press), adjusted only through the plan's own sums, the weather swing said once; and the Race Day Brief's "Ask Bernie to check these plans" (words only). Only with the Claude link | `RainCheck`, `check_rain()`, `wet_now()`, `check_plans()`, `check_answer()`, `check_words()` |
| `bernie.py` | Ask Bernie: one plan for boxing next lap on a press (Claude's when a key is loaded, its last call failed or not, else the app's own sums, the app's own after 20 s), said, then 15 s to lock it through the usual lock; quiet while it answers (`AskBernie.answering()`: the server holds the routine calls, `QUIET_WHY`); the "Key loaded" tick; the switch | `AskBernie`, `calc_plan()`, `validate()`, `plan_words()`, `app_headline()`, `key_tick()`, `claude_usable()`, `saved_ask()`, `save_ask()`, `SYSTEM`, `SCHEMA` |
| `claudewords.py` | Ask Bernie: Claude's headline and each sentence of its reason checked against the app's own figures for the plan as shown and the race picture Claude was sent (places, laps, cars, litres, percent, seconds, the fuel ratio, the stops left, the tyres, and the direction: quicker or slower, ahead or behind, box or stay out), spoken forms and rounding allowed | `facts()`, `problems()`, `keep_sentences()`, `sentences()`, `spoken()` |
| `claude_key.py` | The Claude key: kept in the Windows user's environment, checked before saving | `RegistryStore`, `check_key()`, `valid_format()` |
| `limits.py` | Le Mans Ultimate's track limits points: the sums, when they are not known, the colour, the words, each change of the raw figures for the radio log (not yet seen live) | `TrackLimits`, `status()`, `read_raw()`, `call_words()`, `key_words()` |
| `sectors.py` | The player's best sector times this session, and when one is beaten | `SectorBests` |
| `pitcalls.py` | The next stop, and which calls to say, urgent or not; the stop's set-up in words (fuel in the game's order, the tyres by the game's compound name) and Main's stop box | `next_stop()`, `PitCalls`, `Call`, `take_words()`, `fuel_words()`, `fuel_text()`, `tyre_words()`, `tyre_name()`, `tyres_pass_limit()`, `setup()`, `StopBox`, `gap_words()`, `gaps_now_words()`, `rejoin_point()`, `sector_words()`, `plans_words()`, `plan_stage()`, `call_until()`, `car_moment()` |
| `keys.py` | The keys while driving (the suggested set `SUGGESTED`: Shift+[, Shift+-, Shift+B for the plans and the rest, free in Le Mans Ultimate, and the backtick alone for Ask Bernie; Stream Deck): watched, never taken, only while the game is in front; punctuation keys are looked up on the keyboard layout in use (`VkKeyScanW`) | `KeyWatcher`, `parse_combo()`, `suggested()`, `load()`, `problems()` |
| `voice.py` | Saying the calls: the wording, the order, both voices, the saved choice | `Speaker`, `Announcer`, `PiperVoice`, `WindowsPlayer`, `spoken()`, `find_piper()`, `saved_voice()`, `save_voice()` |
| `voice_helper.py` | The Piper voice, run as its own process (never imported by the app) | `Synth`, `SoundPlayer`, `DryRunPlayer`, `serve()`, `main()` |
| `ducking.py` | The game quieter while a call is said (its own volume in the Windows volume mixer), and put back; Core Audio through ctypes | `Ducker`, `CoreAudioMixer`, `make()`, `saved()`, `check_percent()`, `restore_leftover()`, `restore_after_stop()`, `is_game()` |
| `radiolog.py` | The radio log: each spoken call, what it was made from and when it was said | `RadioLog`, `short_reason()` |
| `debuglog.py` | For finding a fault afterwards: `app.log` in the log folder (every line the app prints, with the time; the home network's addresses, the user's folder and the computer's name left out), and beside `errors.log` an `error-data-<time>.json` of the game's data for the updates up to an error (names taken out), for `tools/replay_error.py` | `start_console()`, `ConsoleLog`, `scrub()`, `save_error_data()`, `load_error_data()` |
| `trackguide.py` | Track Guide Mode's own logic (Le Mans Ultimate only for now; not yet tried in the real game): when it is allowed (practice or a test day, no other car on track), the opening call, the warm-up count (the out-lap and 3 laps, from the car's own crossings of the line), back to the garage, the corners learnt from the driver's own laps and lined up with the research, and each corner's tip timed to end before the braking point. No I/O | `TrackGuide`, `GuideLine`, `SpeedRecorder`, `find_slowdowns()`, `line_up()`, `corner_lines()`, `class_group()`, `OPENING`, `ON_WORDS`, `DISABLED_WORDS` |
| `trackcorners.py` | Track Guide Mode's corner data: the packed `web/track-corners.json` read once (never served), and which layout the game's track name and lap length are (by name, else by venue; never by length alone across venues) | `lookup()`, `find()`, `read()`, `Corners`, `miss_words()` |
| `incidents.py` | Cars stopped on track, hot spots (none in iRacing's Lone Qualify) | `IncidentDetector` |
| `history.py` | Reading lap logs back, matched by conditions | `overview()`, `session()`, `reference_lap()`, `seed()`, `conditions_laps()`, `class_stops()` |
| `netinfo.py` | This PC's LAN addresses and the start-up message | `lan_addresses()`, `startup_lines()` |
| `streamdeck.py` | One Stream Deck key that starts the race engineer: what a **System > Open** key runs on this install (`RaceEngineer.exe`, or `Start race engineer.bat` from source), the key icons folder (`streamdeck\png`) and the steps; used by the start window and `GET /api/streamdeck` | `start_path()`, `icons_folder()`, `steps()`, `info()`, `open_folder()` |
| `server.py` | The polling loop and the HTTP server | `App`, `make_handler()`, `serve()`, `when_ready()` |
| `updater.py` | Updates (0.7.0): the check, download, unpack and self-test with no game running, the swap at the next start with a journal, the trial start, the rollback and Go back; tell only from source | `Updater`, `at_start()`, `apply_main()`, `mark_started()`, `game_running()`, `parse_manifest()`, `download()`, `unpack()`, `Swap`, `FolderLock`, `Launch` |
| `web/*.html` | The four screens and the Setup page (plain HTML and script, no build step), the touch tabs' look and script that all five link, the icon they link, the ASK BERNIE button's icon, and the chequered flag video (with its still) Main and Pit play at the player's finish | `index.html`, `pit.html`, `stops.html`, `review.html`, `setup.html`, `tabs.css`, `tabs.js`, `favicon.ico`, `favicon.png`, `bernie.png`, `chequered-flag.mp4`, `chequered-flag.jpg` |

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
| No options | the demo race (`sim`) | the start window (`run_window()`); `--server` or any option: the console race engineer |

`--mode engineer|track-guide` (`MODES`; `engineer` by default) is what the
app does for the whole run and goes to `App(mode=...)`: the race engineer as
always, or Track Guide Mode (see
[trackguide.py, trackcorners.py](#trackguidepy-trackcornerspy-track-guide-mode)).
`trackcorners` and `trackguide` are on `MODULES`, so the self-test imports
them.

Spoken calls default to on for `lmu`, `iracing` and `auto`, and off in the
simulator (`--voice on|off` overrides). `voice_choice()` settles the voice: an
option given on the command line (`--voice-engine`, `--voice-speaker`,
`--voice-speed`) wins, then the choice saved from the start window or the Setup page in
`settings.json` (next to the logs folder: `HOME`), then the defaults (`auto`,
`p254`, `0.85`). `voice.find_piper()` finds the helper (packaged:
`voice\RaceEngineerVoice.exe`; from source: `.venv-voice\Scripts\python.exe`
running `race_engineer\voice_helper.py`, with `voices\en_GB-vctk-medium`). A
saved `piper` with no Piper voice stays as chosen: there is no voice, never the
other one, and the console and the state say why. A saved speaker the voice does
not have gives the default one. On the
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
with an error for a live game. So does `--demo-spin LAP[,LAP]` (parsed by
`simulator.parse_spins()`, passed as `player_spins`): a bad value, or the option
with a live game, stops at start-up with exit code 2. Only the simulator starts a new race after the finish. `--tyre-sets 0` means unlimited. Each game's reader is imported
only in its own branch, so one game's code is never loaded for another.

Updates (0.7.0, `updater.py`). `run_packaged()` first calls `updater.at_start()`
(unless it is the updater's own `--apply-update`, a `--self-test` or
`--setup-claude` run): it holds the folder's lock, finishes or undoes a swap
that was cut short, and with an update ready, updates not off and no game
running, starts `update\new\RaceEngineer.exe --apply-update` and exits (the
console says "Installing X: ..."). `main()` then makes an `Updater` (packaged:
the exe's folder; from source: the checkout, tell only) and gives it to
`serve()` with `started=updater.mark_started`. `--no-update-check` turns it off
for the run, `--self-test` (`self_test()`) imports every module in `MODULES`,
reads the pages and (packaged) asks the voice program `--version`, and
`RACE_ENGINEER_TRIAL=1` (the updater's trial start) skips the "Press Enter"
pauses until `mark_started()` has written started.json (it then takes the
marker out of the process's environment). After an update that did not stay
in, the apply program starts the old version with `RACE_ENGINEER_UPDATE_HELD`
set to the reason: `at_start()` prints it and does not hand over again on that
start. A "-test" build stops at once with `RACE_ENGINEER_TEST_FAIL_START=1`,
to try the rollback. The apply program leaves that switch out when it starts
the old version again (`held_env()`), so the old version runs as normal. If
`at_start()` itself raises, `run_packaged()` prints the error, waits for Enter,
holds the folder's lock (`hold_folder()`) and starts the race engineer as it is.
The apply program gets `_pause()` too: it waits for Enter only when no race
engineer could be started at the end.

The start window in the download. After `at_start()`, `run_packaged()` asks
`opens_window(argv)`: with no options (a double-click, a shortcut, the Stream
Deck key, or the updater starting the start window again) it calls
`run_window(plan.lines)` instead of `main()`; with any option, `--server`
included (a no-op flag for `argparse`), the console race engineer starts as
before. `run_window()` honours `RACE_ENGINEER_TEST_FAIL_START` first, then
`hide_console()` lets go of the console Windows opened for the exe (it is a
console program, for `--server`, `--apply-update` and `--setup-claude`) with
`FreeConsole()`, only when `GetConsoleProcessList()` says this process is its
only one (started from a command prompt, the prompt's console stays), and sends
`print()` to `os.devnull`. Then `launcher.main(first_lines=..., started=...)`:
the start-up check's lines show in the window's box, and `started` is
`updater.mark_started`, called once the window is built, so a new version's
trial start is the start window. A window that cannot open shows the traceback
in a Tk message box (`window_problem()`) with `--server` as the way round it.
From source, `Race Engineer.pyw` (pythonw, no console) shows the same box
through the same `window_problem()`, with `python run.py --source auto --lan`
as the way round it (`window_problem_words()`).
The process keeps the folder's lock from `at_start()` for as long as the window
is open, so no swap starts under it. `self_test()` in the download also makes a
Tk window and destroys it before it is drawn, so a build or an update with no
Tcl/Tk fails its self-test.

### model.py

The contract between sources and the rest of the app: `Snapshot` (one reading of
the session), `CarSnap` (one car in it) and `SourceNotReady` (raised by `poll()`
while there is nothing to show; its message goes on screen). The full field list,
with units, is in [DEVELOPMENT.md](DEVELOPMENT.md#the-snapshot-a-source-returns).

It also holds the one rule for a full-course yellow. `full_course_yellow(snap)`
is true only when the source says so (`extra["full_course_yellow"]` is `True`):
the game has the whole field slowed. `has_full_course_yellow(snap)` says
whether the game has such a thing at all (the value is a bool, not `None` or
missing). Neither reads the flag or the sector lights. Le Mans Ultimate has no
safety car and no working full-course yellow, only local yellows that do not
slow the field, so its reader sends `None`; iRacing's sends `True` or `False`.
The engineer, the radio and the traffic calls all ask this one function. Up to
0.7.1 each had its own copy of "the flag is yellow and all three sectors are
lit", and at Barcelona on 18 December 2026 that called stops cheap and
switched the undercut off in Le Mans Ultimate with every car at racing speed.

`pits_closed(snap)` is the one rule for iRacing's pits closed under its
caution: `full_course_yellow(snap)` and `extra["pits_open"]` is `False`. The
engineer then passes `yellow=False` to the plans (no stop is cheap), shows
`state["session"]["pits_closed"]`, and gives it to Claude; `PitCalls` holds
every call with "box" in it but an emergency, and the rejoin call that
follows the box call (`pitcalls.BOX_WORD`, `CLOSED_HOLD`, `_pits_closed`; a
news call said without its box words leaves the box call it carried unsaid),
and `App._say` rewords Ask Bernie's and the keys' box words
(`pitcalls.closed_words`). A source with no `PitsOpen` (Le Mans Ultimate, the
simulator) never has the pits closed.

And the one rule for a car not driven live by the player: `not_driven(snap)`
is `"monitor"` when the source says the driver is at the monitor or in the
garage screen (`extra["in_realtime"]` False: Le Mans Ultimate's `mInRealtime`
0), `"ai"` when the AI drives the player's car (`extra["player_control"]`
`"ai"`), else None (a source that does not say is driven live). The engineer
takes no figure from such a lap; the state carries `session.in_car` and
`session.not_driven`, and the radio, the traffic calls and the pit calls are
quiet while `in_car` is false (the pit calls still say a data run's lines and
the race brief). iRacing's player not in the car at all (`NOT_IN_CAR`:
`extra["not_driving"]` `"replay"`, `"team-mate"` or `"not in car"`, sent with
`extra["in_realtime"]` False) comes first: `not_driven` is that reason, it is
taken as at the monitor (and wins over `"ai"` in the lap's record), and the
pit calls are quiet in the pit lane too; Main shows it beside the flag. A
replay gone back in time is never a snapshot: the sources wait instead.

### lmu_source.py

`LmuSource` reads the game's shared memory (`LMU_Data`) read-only, using
structures copied from the SDK headers the game ships. It never takes the game's
lock: it copies a block again (a few tries at most) until two copies in a row
agree. On top of the raw data it:

- records the track map from cars' whole clean laps (`_LapTrails`: each car's
  lap is kept from line to line and handed to `_Outline.add_lap()` only if it
  never touched the pits or the garage, never stopped and never jumped, began
  `MAP_PIT_MARGIN_S` after the car was last in the pits, and the car stayed out
  of them for that long after the line: never an out-lap, an in-lap or the pit
  exit and entry roads; the player's points replace other cars'), and the
  sector boundaries from where cars' sector numbers change, and saves both in
  `tracks/` (a map drawn this way is marked `"outline_v": 2`; one without the
  mark is shown while a new one is drawn, then replaced);
- reads a few extras from the game's local web API on port 6397 in a background
  thread (GET only): the weather forecast about once a minute
  (`parse_forecast()`, `/rest/sessions/weather`: each session's five points, a
  chance of rain at each, as `extra["forecast"]`, and the seconds since it was
  read as `extra["forecast_age_s"]` (`_WebApi.age()`, for Claude); never raises,
  an answer that does not read is none), new tyres left, the game's pit timing, the pit-menu stop time,
  what the pit menu is set to (fuel ratio, energy target, whether there is a fuel
  item, the DRIVER item's team and chosen driver, the tyres: No Change, New
  Medium, New Wet or mixed), the car's compounds and which are offered as new
  sets (tyre management), the pit estimate's driver swap time, the damage
  repair's seconds from the same estimate (`parse_menu_repair()`, its `damage`
  part, as `extra["pit_repair_s"]`, 0 included; an estimate with a total and no
  damage part is 0 too, so a repair figure that drops out of the estimate
  clears at once rather than staying for the value's 20 s; left out only for an
  answer with no total either), the car's condition from the RepairAndRefuel
  screen every other round (`parse_wearables()`: `wearables.body.aero` and the
  suspension and brakes per corner, as `extra["condition"]`, the game's
  figures with their scale not known; kept 30 s) and whether the pit menu's DAMAGE item is set to repair
  (`parse_pit_repair()`, as `extra["repair_set"]`: True, False for "Do Not
  Repair", None until read), and car numbers. Neither repair value has been
  seen live with damage on the car yet. In the one race seen with damage
  (Barcelona, 16 December 2026, LMGT3) the stop estimate read at the pit entry
  was 18.2 s and held no repair, and the car stood 51.0 s; whether the menu was
  set to repair at that moment is not known.
  Each path is fetched at most once a round, and every value read from that path
  comes from the same answer;
- passes on the damage from telemetry: `extra["damage"]` (the sum of
  `mDentSeverity`, 0 to 16; read by `hits.py`, the Engineer and `pitlog.py`;
  seen live at Barcelona on 16 December 2026: 0 to 1 in a spin, 1 to 2 and 2
  to 3 in contact, down at the stop that repaired it),
  and `impact_s` and `impact_force` (`mLastImpactET`, `mLastImpactMagnitude`;
  read by `pitlog.py`, and by `hits.py` to tell damage with nothing hit from
  contact);
- passes on each wheel's flat flag and tyre pressure for the puncture watch
  (`punctures.py`): `extra["tyre_flat"]` (`mWheel[].mFlat`) and
  `extra["tyre_pressure_kpa"]` (`mWheel[].mPressure`, kPa; None for a figure
  that is not a number), FL FR RL RR; not yet seen live on a puncture;
- passes on the flags for a part off the car for the lost-part watch
  (`lostparts.py`): `extra["wheel_detached"]` (`mWheel[].mDetached`, FL FR RL RR)
  and `extra["part_detached"]` (the car's own `mDetached`); not yet seen live
  with a part off;
- passes on the brake temperatures for `brakes.py`: `extra["brake_temps_c"]`
  (`brake_temps()`: `mWheel[].mBrakeTemp`, kelvin, less 273.15, FL FR RL RR;
  None unless all four are given and make sense); not yet seen live;
- passes on the pit limiter for `limiter.py`: `extra["limiter"]` with
  `available` (`mSpeedLimiterAvailable`), `on` (`mSpeedLimiter`) and `live`
  (`mInRealtime`, and the player's `mControl` 0: not at the monitor, not the
  AI); not yet seen live;
- passes on the pit menu's `FUEL:` item for `menufuel.py`: `extra["pit_menu_fuel"]`
  (`parse_pit_fuel()`, from `/rest/garage/PitMenu/receivePitMenu` with the rest of
  the pit menu: the setting in litres, its text, "+" or not, the menu's settings);
  None until read, or with no such item; not yet seen live;
- passes on the sector the player's car is in for the local yellow call
  (`yellows.py`): `extra["player_sector"]` (`mSector` through `CAR_SECTOR`:
  1, 2, 0 are sectors 1, 2, 3; None for any other value);
- passes on where every car is across the road for the stopped or slow car
  call (`hazards.py`): `CarSnap.side` and `CarSnap.off_track` from
  `mPathLateral` and `mTrackEdge` (`hazards.track_place`: beyond the edge is
  off the track, positive is right); not yet seen live;
- waits while a replay plays (`live_player()`, the rule CrewChief uses): the
  player's car (`mIsPlayer`) with no live `mControl` (0 player, 1 AI, 2
  remote; 3 is replay, -1 nobody), or no player's car with every car's
  `mControl` 3, raises `SourceNotReady(REPLAY)` before anything is read or
  kept, so the session (and its clock) goes on as it was when the replay ends;
  passes on `extra["in_realtime"]` (`mInRealtime`) and
  `extra["player_control"]` (`"player"`, `"ai"`, `"online"`) for
  `model.not_driven`; and draws nothing on the map at the monitor (every lap in
  progress dropped) nor from the AI's laps in the player's car; not yet seen
  live;
- never reports a full-course yellow: `extra["full_course_yellow"]` is always
  `None`, because the game has none. Its yellows are local, sector by sector.
  The game's phase 6 (rFactor 2's full-course yellow) is passed on as `flag`
  `"yellow"` with all three sectors lit, which the pages show as "Yellow:
  sectors 1, 2, 3" and nothing acts on;
- reads the weather from scoring (`mRaining`, the minimum, average and maximum
  path wetness, `mTrackTemp`, `mAmbientTemp`, `mDarkCloud`, the size of `mWind`)
  into `Snapshot.weather`, and each car's compound names from its telemetry slot
  where the game fills them (not yet seen whether it does for other cars);
- passes on the game's own sector times for every car: the last lap's
  (`last_sectors`) and sectors 1 and 2 of the lap in progress (`cur_sectors`,
  left out while they still equal the last lap's; only the player's are used),
  plus the player's lap-invalid flag from telemetry (`extra["lap_invalid"]`);
- passes on whether the game counts every car's laps (`mCountLapFlag` through
  `lapcount.CountedLaps`: `CarSnap.lap_counts` for the lap in progress,
  `last_lap_counts` for the lap before), and the best lap with a lap the game
  did not count left out;
- outside a race, ends the session after the lap after the clock (`lapcount.ClockLap`):
  the game goes straight to phase 8 (session over) as the practice, qualifying
  or warm-up clock runs out, while the player's lap in progress still counts,
  so `Snapshot.finished` turns true only on the update AFTER the one that
  crossed the line with that lap (the crossing update logs, calls and counts
  it: the engineer freezes nothing and the radio is not quiet yet), or at once
  with the car in the pits or the garage, at the monitor, out (DNF, DQ), or
  `CLOCK_LAP_MAX_S` (600 s) after the clock ran out. `extra["clock_lap"]` while
  that lap is driven, `extra["clock_lap_done"]` (and `player_finished`) from
  the line on; the practice data run takes them as no time left and, with the
  session over, the second stint driven to the session's end
  (`DataRun.update`'s `clock_out` and `at_line`). In a race, phase 8 is the
  finish at once, as ever;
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
  and in practice and qualifying), and in finishing order after the flag; on
  the grid (`grid_order()`, from the session text's `QualifyResultsInfo`:
  `Position` overall, `ClassPosition` within each class put into the class's
  overall slots) until the leader starts lap 1 (`CarIdxLap` 1 or more once
  racing; without it, the green: `_grid_done`), then the grid as the tie-break
  for cars level on the road (`extra["grid_order"]`; CrewChief V4's idea); not
  seen live;
- ends practice, qualifying and warm-up after the lap after the clock
  (`lapcount.ClockLap`, shared with Le Mans Ultimate, `line_ends` True: a
  crossing on the update the flag comes out is that lap's end), or at once in
  the pits or at the cool-down (`SessionState` 6), with `extra["clock_lap"]`,
  `["clock_lap_done"]` and `player_finished` as Le Mans Ultimate's; a race's
  chequered flag ends it at once, as before; not seen live;
- in a race, sends the white flag (`SessionFlags` 0x2, `extra["white_flag"]`)
  and the leader's laps at it once shown (`extra["race_end_laps"]`, one more for
  a leader waiting at the line or still in the last tenth of the lap), for
  racelength's white-flag rule, and holds the clock (`_race_clock()`) from the
  white flag, or from the clock run out after it was seen running, to when it
  was to run out as last read running, so a clock iRacing sets going again
  adds nothing, on the white flag's own update too; not seen live;
- times the player's sectors itself (each crossing placed between two readings
  by `SessionTime`; sectors 1 and 2 sent as `cur_sectors` as each is done, all
  three as `last_sectors` at the line), and works out other cars' speed from
  their lap distance, because iRacing gives neither;
- records the map from one clean lap of the player's own car (`_LapRecorder`:
  Lat/Lon if published, else dead reckoning from `LapDist` and `YawNorth`; a lap
  begun within `MAP_PIT_MARGIN_S` of pit road, or followed by pit road within it,
  is not used) and saves it as `tracks/iracing-<track>.json`, marked
  `"outline_v": 2` (a map without the mark is shown until the next clean lap
  replaces it); every car is drawn on it by lap fraction;
- reads the weather (`TrackWetness`, `Precipitation`, `WeatherDeclaredWet`,
  `Skies`, `TrackTempCrew`, `AirTemp`, `WindVel`), every car's compound
  (`CarIdxTireCompound` through `DriverTires`: `game` for cars of the player's
  model, `mapped` for other models in the player's class) and the pit menu's
  tyres (`PitSvTireCompound` with `PitSvFlags`);
- adds `repair_values()` to every snapshot's `extra` (for `hits.py`):
  `tread_live` False always (the tread is measured only in the pit stall, so a
  spin is never read as tread lost on track), `pit_repair_s` from
  `PitRepairLeft` and `pit_opt_repair_s` from `PitOptRepairLeft` (whenever the
  build publishes them, 0 included), and `incident_points` from
  `PlayerCarMyIncidentCount`. All optional (`REPAIR_VARS`), none seen live;
- adds `limiter_values()` (for `limiter.py`), when the build publishes
  `EngineWarnings` (`LIMITER_VARS`): `extra["limiter"]` with `on` from its pit
  speed limiter bit (0x10), `available` unless `WeekendInfo` `TrackType` is an
  oval (or "super speedway"), `live` from `IsOnTrack` and only while the player drives (not away: a
  replay at live time, a team-mate), and `near_pits` on the approach to the pit
  lane (`PlayerTrackSurface` 2); not seen live;
- for the stopped or slow car call (`hazards.py`): each car's `off_track`
  (`CarIdxTrackSurface` 0, OffTrack; no side), `pit_detail["approaching_pits"]`
  (surface 2), and `extra["lone_qualify"]` (`SessionType` "Lone Qualify":
  also quiet in `traffic.py`, the radio's close quarters and `incidents.py`);
  not seen live;
- keeps, outside a race, a car never in the player's world that has a place,
  a best lap or a row in the session's `ResultsPositions` (`result_rows()`:
  Lone Qualify, or a car in the garage since before the app began), in the
  pits, with the results' `LapsComplete` when the live count lags; the
  results' `Position` places a car with `CarIdxPosition` 0 there; a race
  leaves such a car out as before; not seen live;
- `_away()`: the player not driving (`extra["not_driving"]`, `model.NOT_IN_CAR`):
  `IsReplayPlaying` at live time ("replay"), the car in the world with
  `IsOnTrack` false for `OFF_CAR_S` ("team-mate" in a team race, else "not in
  car"), sent with `extra["in_realtime"]` False; from the first moment
  `IsOnTrack` goes false (and during a replay with the car in the world) the
  fuel, the tread and stall readings, the repair and incident figures are held
  at their last values and the player's speed, pit road and off-track reading
  come from the `CarIdx` arrays (a replay with the car in the garage reads the
  garage as before); not seen live;
- infers the laps that do not count for pace (`_watch_off()`): the player's car
  seen off the track once (`PlayerTrackSurface` 0, else its
  `CarIdxTrackSurface`), another car twice in a row (`OFF_TRACK_SEEN_OTHERS`),
  not in the pit lane or out of the world, marks the lap; `CarSnap.lap_counts`
  is False from then to the line and `last_lap_counts` False for that lap at
  the line (None otherwise, never True: iRacing itself says nothing). The
  engineer and `rivallaps` then leave it out as a lap Le Mans Ultimate does not
  count, the lap log saying `invalid_from` `"off_track"` (`_counts_words()`,
  from `extra["lap_invalid_why"]`); the player's 1x marks the lap too
  (`_watch_incident()`: `PlayerCarMyIncidentCount` up by exactly 1, not on the
  out-lap, before a race's green or while away, a 1x within `INCIDENT_LAG_S`
  of the line after an off on the lap before being that lap's), `invalid_from`
  `"incident_1x"`, and a best lap from a marked lap is replaced (`_own_best()`);
  not seen live;
- reads the pit menu's fuel (`pit_menu_fuel()`): `PitSvFuel`, the litres to
  add, and the FuelFill bit of `PitSvFlags` (`PIT_SV_FUEL_FILL`), as
  `extra["pit_menu_fuel"]` in the form `menufuel.py` takes (a "+" setting, no
  steps, `ticked`, `menu_l`; `set_l` 0 when not ticked), held while away;
  None for kWh or a build without them; not seen live;
- `CarSnap.est_frac` from `CarIdxEstTime` over the car's class
  `CarClassEstLapTime` (`est_fraction()`: only from 0 to 1.05 of the class lap,
  within a quarter of a lap of `CarIdxLapDistPct`, in the world); not seen live;
- keeps the tyres as measured in the pit stall (`StallTyres`, CrewChief V4's
  model, our own code): no live tyre temperatures (`tyre_temps_c` None, so no
  cold or hot call, lap peak or lap log figure from an old reading);
  `extra["tyre_stall"]` the last stall reading (the hottest of each tyre's
  three carcass strips, the tread then, its age, the tyres changed since; in
  the stall and for `STALL_KEEP_S` after); a tyre change inferred from a
  `PitSvFlags` tyre bit clearing in the stall (`PlayerCarInPitStall`) with
  `SessionFlags` Servicible and `PitRepairLeft` 0, shown 100% left at once
  until the next stall reading; a garage visit (`IsInGarage`) all four new;
  `extra["tyre_change"]` the fittings (one a stall visit), which
  `TyreTracker.update(change=)` counts at once and `pitlog.py` names the tyres
  from; `extra["oval"]` from `TrackType` (`is_oval()`); not seen live;
- names one class per `CarClassID` (`class_names()`: the first short name,
  else a class word in one of its cars' names, else "Class <id>"; two IDs
  never share a name; `NumCarClasses` 1 one class), for `cls`, the grid and
  the class speeds; gives a car slot taken over by a different driver outside
  a team race (`driver_ident()`: `CarNumber`, `UserID`, `CarPath`; one
  missing for an update is no change, `new_driver()`) a fresh `_Car`; never
  uses a speed outside `SPEED_MIN_MS`..`SPEED_MAX_MS` (`plausible_speed()`,
  CrewChief V4's limits: the last good speed is kept, the map's slow check
  too); and raises `PAST_ARRAYS` (the
  `irsdkLogAllCar` fix) for a player's `CarIdx` past the telemetry arrays;
  not seen live;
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

The same checks close the updater's game gate (`updater.game_running()`), with
the process list first. Le Mans Ultimate's map can outlive the game while
another program keeps it open, so for the gate it counts only while the window
handle in it (`SharedMemoryGeneric.appInfo.mAppWindow`, at `LMU_WINDOW_AT`) is
an open window (`lmu_window_alive()`, `user32.IsWindow`), or when no process
list can be read.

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
The snapshot gives the pit limiter as Le Mans Ultimate does (`extra["limiter"]`):
the simulated driver has it on from the pit entry to the pit exit, so Main shows
"Limiter on" in the pit lane and no reminder is ever said. Its stopped cars
light their sectors as local yellows, so Bernie says "Yellow in sector two."
in the demo race too (`yellows.py`). It gives brake
temperatures too (`extra["brake_temps_c"]`, `_brake_temps`), made up, rising and
falling on track and cooler in the pits, always inside the window: Main shows
them and no brake warning is ever said.
`weather=parse_weather("rain-at:20,dry-at:45")` (off by default; `--weather`)
adds rain: the track wets and dries over minutes, unevenly by sector; slicks
and wets each lose lap time with the wetness and cross near 29%; every car runs
`Medium` or `Wet` and reports it, and each rival changes to wets and back at its
own random wetness. `follow_calls=True` (on with `--weather`) makes the player
box when `advise(..., crossover=)` says box, and make the recommended stop
while a change is called. Without `weather` the race is unchanged.
`player_spins=[12]` (or `[(12, 0.3)]` for where on the lap; `parse_spins("12,30")`
reads the `--demo-spin` text; off by default) makes the player's car spin on
those laps: it crawls at `SPIN_SPEED` (3 m/s, about 7 mph, well under the
25 km/h, about 15 mph, a stop is read from) for `SPIN_S`
(5 s), loses an uneven lump of tread at once (`SPIN_LUMP_PCT`: 8, 2, 5 and 1%
off FL, FR, RL, RR), takes `SPIN_DAMAGE` (3) damage points, and its front left
wears `HIT_WEAR` (1.2) times as fast until new tyres. The next stop repairs it
and stands `REPAIR_S_PER_DENT` (5 s) a point longer. With `player_spins` given
(even `[]`) the snapshot carries `damage`, `repair_set` True and `pit_repair_s`
(0 with no damage), and `impact_s` and `impact_force` after a spin; with None
nothing changes. However fast the playback, the first snapshot after a spin
shows the crawl, so it is read as a spin, not contact. The spin draws nothing
at random, and from the first spin an unseen copy of the player's car that did
not spin keeps drawing from the race's random stream in the player's place,
while the player draws from its own: with nothing locked every other car runs
exactly as without the spin. A spin due while the car is in the pit lane is
dropped.
`Track` is the made-up circuit: outline,
speed profile and the three slowest corners where incidents cluster.

One difference from the live reader: the simulator sets `flag` to `"yellow"`
whenever any car is stopped (a local yellow). That does no harm: the flag never
makes a full-course yellow (`model.full_course_yellow`), and the simulator, like
Le Mans Ultimate, has none.

### engineer.py

`Engineer` holds everything for one session and builds the state in `update()`.
Its parts:

- **The representative-lap rule** (`_mark_lap`): a lap sets no lap time, burn
  rate, wear rate or lap shape if it is the first lap the app sees, the opening
  lap of a session, a lap with any time in the pits, or a lap with any of it
  under a full-course yellow (`model.full_course_yellow`: iRacing only; the
  state carries it as `session.full_course_yellow`, null where the game has
  none), or a lap with any of it not driven live by the player
  (`model.not_driven`: Le Mans Ultimate at the monitor, or the AI driving; its
  lap log row says `not_driven`, and it feeds no sector best, crossover or pit
  lane figure either). This is the fix for the first real race, where the
  formation lap and a crash on lap 1 skewed every rate. Nor does a lap the
  game says is invalid or does not count set a lap time or lap shape
  (`_note_invalid`, `_lap_invalid_from`: Le Mans Ultimate's `mLapInvalidated`
  and `CarSnap.lap_counts` / `last_lap_counts`; the row says `invalid` and
  `invalid_from`); its fuel, energy and wear, counted as it is driven, still
  count. Every car's pace (`rivallaps.RivalLaps`), the timing table's sector bests,
  the compound book, the stints, the crossover, the radio's laps against the
  car ahead and the traffic's lap time leave out a lap with `last_lap_counts`
  false too.
- **Fuel and energy** (`fuel.UsageTracker` twice) and **tyres** (`TyreTracker`,
  fed the condition of each lap: the kind of tyre and whether the track is wet).
  Until the session has its own, burn and wear come from earlier sessions in
  the same conditions (`_history_seed`, `history.seed`, looked up once per
  condition; `player.burn_from`, `tyres.wear_from`).
- **Your own hits and the damage** (`hits.HitTracker`, `_damage_state`,
  `_fresh_rate`, `_hit_closed`): the hit tracker is fed every update before the
  tyres, with the wear rates in use, and a lap a hit was open on is passed to
  the tyre tracker as not counting (a lump that began just before the line
  takes the lap before out too, `forget_last_lap()`). When a hit opens, each
  shown plan's stop laps go on its record (`stops_before`). `state["incident"]`
  is `HitTracker.state()`, the latest hit while it still describes the car.
  `state["damage"]` is `_damage_state(snap)`: None when there is no damage
  level (or it is 0), no repair time above 0 and no optional repair above 0 (a
  clean car, whatever the game sends); else `{level, repair_s, repair_from,
  repair_set, optional_s}`. The repair is 0 when the pit menu is set not to
  repair; else the game's own figure whenever it gives one, 0 included
  (`repair_from` `"game"`); else, with no figure from the game,
  `REPAIR_S_PER_DENT` (11 s) a damage point (`"estimate"`); else 0. Le Mans
  Ultimate (`extra["game"] == "lmu"`) differs: the game's figure only above 0
  (`stoptime.game_repair_s`: the estimate's damage part, else the pit menu's
  DAMAGE text, else a total above its parts); with dents and the game saying 0
  or nothing, or "Do Not Repair" (still counted: the README and the user manual
  say why),
  the dent level times the rate a dent (`stoptime.RepairRates`, per class,
  learnt from repaired stops, else 11 s), with `per_dent_s`, `per_dent_from`
  and `game_repair_s` added. It goes to `build_plans(repair_s=)`. `_fresh_rate()`
  gives `build_plans(tyre_fresh_rate=)`: None unless the hit took tread
  (`tyres.hit_marked`); then the fastest wheel of `tyres.pre_hit_rates()`, the
  wear before the hit, or of the raised rates now when the car stays damaged on
  the new set (a damage level above 0 and the pit menu set not to repair).
  When a hit closes (`_hit_closed`): `tyres.mark_hit()` if it took
  `MARK_HIT_PCT` (`hits.HIT_PCT`, 2%) or more off a wheel; the lap-log row of
  its lap gets `incident` (`{n, kind, lost_pct, damage_before,
  damage_after}`; a row already written is written again,
  `_rewrite_log_lap`); and Claude is asked to re-check the plans
  (`strategist.request(_hit_reason(rec), n)`, the hit in plain words such as
  "incident 1: spin on lap 12; tread lost FL 8.0 RL 5.1; damage 0 -> 3; repair
  15 s (estimate)") only if the hit changed what the plans rest on: 2% or more
  off a wheel, the damage rose, a repair of 1 s or more now stands, or it was a
  spin or contact. Not for a few incident points and nothing else, not with
  fewer than two plans shown, and not once the session is over. When the
  session first becomes over, `strategist.drop_pending()` is called once
  (`_dropped_recheck`), so a re-check still waiting is never sent.
- **The weather and the tyres** (`weather.WeatherTracker`,
  `compounds.CompoundBook`): the weather now, its trend and episodes, every
  car's kind of tyre (state `weather`, `compounds`, each car's `compound`). Each
  lap's conditions go in the lap log.
- **The crossover** (`_crossover`, with `crossover.Crossover`): every class
  car's sectors and laps are noted with the kind of tyre they were run on; the
  crossover is weighed against the plans as they stand (while a race plan is
  followed with nothing locked, against the race plan's own stops:
  `_race_plan_base`, `plans.fixed_plan` on its laps), and when it says change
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
  closing rate needs two crossings of the line against the same car, with
  the gap from the same place both times (`gap_from`), and none over a lap
  with a stop in it (`stop_in_lap`: that car or the player in the pit lane at
  any update of the lap, at either crossing too, or its stop count up). Each
  car's pace laps come from `rivallaps.RivalLaps` (`engineer.rival_laps`), and
  each timing row and rival side carries the car's race pace from them
  (`pace_s`, `racepace.race_pace()`); in a race `state["class_pace"]` is the
  player's against the fastest of the class (`racepace.class_pace()`). The
  spoken gap call uses these same figures. Until the lap profile has a lap of
  its own (`profile.source` not `"laps"`), `_laps_behind()` reads the part of
  a lap between two cars from the source's `CarSnap.est_frac` when both have
  one (iRacing's `CarIdxEstTime` over the class lap), else from the profile. In a race `_rows()` never shows a
  car's gap to the leader smaller than that of the car one place ahead (each
  is at its own pace, so a car on new tyres just behind a slower one read
  nearer the leader: P6 +42.0, P7 +40.9 at Barcelona). In a race, for two
  cars of the player's class on the same lap, `_game_gap()` takes the game's
  own gap where the source gives a valid one (`CarSnap.behind_leader` and
  `behind_next`: Le Mans Ultimate's `mTimeBehindLeader` and `mTimeBehindNext`,
  read by `lmu_source.game_gap()`); else, and for other classes, the estimate.
  Outside a race (practice, qualifying, warm-up) `_best_gap()` makes every gap
  the difference in best laps. Each gap carries where it came from
  (`gap_from`: `estimate`, `game` or `best_lap`), and the lap log keeps the
  game's gap beside the estimate (`game_gaps`). Both ideas are CrewChief's.
- **Best sectors** (`sectors.SectorBests`): fed the player's `cur_sectors` and
  `last_sectors` on every update, with whether the sector was spoiled (pit
  lane, full-course yellow, no racing yet, the game's lap-invalid flag or its
  count-lap flag dropped on the lap: `_invalid_now`). Keeps
  the best valid time per sector (`player.best_sectors`) and the latest best
  beaten (`fastest_sector`), which PitCalls speaks. A new Engineer per session,
  so the bests start again with each session.
- **The finish freeze**: once the player's own race is over, fuel, energy, tyres
  and lap count stay as they were at the line; plans, guide and calls stop.
- **The chequered flag** (`_note_chequered`, `_chequered_state`): at that same
  moment (`_player_done`: the source's `extra["player_finished"]`, Le Mans
  Ultimate's finish status or iRacing's crossing after the flag, or the car's
  own crossing under the flag; or, before the game's flag arrives, the
  Engineer's own reading that the clock or the lap count has run out, the
  leader has crossed the line since (`race_length.flag_out`) and the player
  has no lap left), in a race only, the player's finish is noted
  with an `id` (the wall clock at the line, in milliseconds), and
  `state["chequered"]` is `{"id", "age_s"}` for `CHEQUERED_SHOW_S` (15 s),
  then null. None for a car stopped early, out of the race (`CarSnap.out`),
  said by the source not to have crossed the line under the flag
  (`extra["player_took_flag"]` False: iRacing's cool-down), or whose finish
  the Engineer did not see happen. Main and Pit play the video once per `id`.
  The waiting state carries it too.
- **Bad readings**: a lap position that is not a number (NaN or infinite)
  becomes that car's last good one, else 0.0, before anything uses it. A lap
  count that goes down within a session is held at the count already seen. A
  reading with no player car raises `SourceNotReady("Waiting for your car's
  data")` before the first good state, and after that returns the last good
  state with `waiting` set.
- **The headline** (`call.headline`): after the plans, in the pit screen's
  order, so the main page and the pit screen say the same thing (finished, the
  flag, in the pits, a wheel or the bodywork off, a puncture, a failed tyre, then "BOX NOW", then "BOX FOR WETS").
- **A wheel or the bodywork off** (`lostparts.LostPartWatch`, fed every update
  before the damage state with the flags, the pit lane and `model.not_driven`; it
  finds nothing in the pit lane, at the monitor or with the AI driving):
  `_damage_state` makes it major damage (`damage.major`, `lost_wheels`,
  `lost_bodywork`, `lost_n`; at least `LOST_REPAIR_DENTS` dent points of repair
  with no figure from the game). On track `_lost_stop` makes the next stop this
  lap with `repair` true (a stop this lap already, a puncture's, is kept with the
  repair), `next_stop["lost"]` says what is off, the locked plan's countdown is
  made the same stop (`_puncture_guide`), and in the pits `_lost_pit` makes the
  stop being made repair it.
- **What the damage costs** (`damagecost.DamageCost`, Le Mans Ultimate only, fed
  every update after the hits with the dent total, the pit lane and, at the
  line, the lap just done when it is clean and not in `_spoiled_laps`):
  `_damage_advice` (after the race's laps are known) asks it once an episode,
  in a race, with `state["damage"]["repair_s"]`, the laps after the last
  update's next stop and the laps left, and puts its state in
  `state["damage"]["cost"]`. `_plan_repair_s` gives the plans no repair when
  the advice is not to repair (never for `major` damage), and `_advice_take`
  sets the next stop's `take["repair"]` to the advice when nothing else did
  (Ask Bernie's plan, a part off), so the box calls say "Repair the damage." or
  "No repair.". `_stand_repair_s` (for `_stand_now`, the game's stand and
  `pit_times.game_stand_s`) is 0 only with that advice and the pit menu read
  as "Do Not Repair". The call ("Damage costs 0.8 a lap. 20 laps after the stop:
  repair at the stop.") is `PitCalls`' (key `damage_cost`, an info call, once
  an episode), dropped once the advice says `stop_made` (the car has been in
  the pits since). `_fresh_rate` plans a new set at the raised wear since a hit
  when `_carry_on` (no repair at that stop), as with the menu set not to repair.
- **The car's condition**: `state["condition"]` is the source's
  `extra["condition"]` copied (`_condition`: numbers only), for the Pit
  screen's line; None when not read.
- **A puncture** (`punctures.PunctureWatch`, fed every update before the plans with
  the flat flags, the pressures and the tread; its state is `tyres.punctured`):
  while a tyre is down and the car is on track, `_puncture_stop` makes the next
  stop this lap with new tyres on that tyre's axle at least (`follow_plan` with a
  stop this lap, `fixed_plan` for the axle, `fresh_tyres` for all four), and
  `next_stop["puncture"]` names the corners. A locked plan's countdown
  (`state["guide"]`) is made the same stop (`_puncture_guide`), and in the pits
  with the tyre still down the stop being made fits it (`_puncture_pit`).
- **The pit limiter** (`limiter.limiter_state`): `state["limiter"]` from the
  source's `extra["limiter"]`, the pit lane and the speed, with `show` (in the
  pit lane, a car with one, driven live) for Main's chip; None when the source
  gives none. The reminders are `PitCalls`' (`limiter.LimiterWatch`).
- **Local yellows ahead** (`yellows.yellow_state`): `state["yellow_ahead"]`
  from the snapshot's `yellow_sectors` and the sector the car is in (the
  source's `extra["player_sector"]`, Le Mans Ultimate's `mSector`; else the
  player's `cur_sectors`), with `watch` (a game with local yellows only, driven
  live, not `no_racing`, not in the pit lane); None when the source gives no
  sector flags. The call is `PitCalls`' (`yellows.YellowWatch`).
- **A car off the track ahead** (`yellows.CarsOffAhead`, iRacing only):
  `state["off_ahead"]`, the cars off the track and crawling ahead, with
  `watch` and `quiet`; None unless the source sends `full_course_yellow`. The
  call is `PitCalls`' (`yellows.OffAheadWatch`), in the same slot as the
  sector call when that has nothing to say. `yellows.off_phrases()` is every
  call it can make: server.py has the voice make them beforehand, only while
  `state["off_ahead"]` is given (iRacing), never for Le Mans Ultimate.
- **The locked plan** (`select_plan`, `_guide`): re-worked on every update with
  `plans.follow_plan`; produces the countdown and the `orders`.
- **Where the car comes out** (`_add_rejoins`, with `rejoin.py`): on every update,
  each stop of every plan and of the locked plan gets `rejoin`, the place and
  class place after that stop and the cars just ahead and behind, and `t_s`. The
  Engineer notes when and where each car went into the pit lane (`_note_pit_lane`,
  which also records where the pit lane begins), so a car stopping now is
  counted with its stop. In the pit lane the player's own stop under way, any
  stop, is `state["pit_rejoin"]` (`rejoin.player_in_pit()`, counted at the line
  of the stop's lap). A car first seen already in the pit lane, or standing
  still when it is first seen there, or watched on the track for under
  `ENTRY_WATCH_S` (2 s) before it was there (`rejoin.entry_seen()`, the one
  test the Engineer, `undercut.Stints` and `pitlog` all use), goes in
  `_pit_unseen`: its drive in is not
  charged, no pit entry is learnt from it, and for the player no place is given
  while it has only been seen moving. Every rejoin place gets a range widened by
  how unsure the stop's own cost is (`rejoin.own_cost_se()`, from `_lane_from`:
  6 s while the pit lane is only assumed).
- **What a stop costs** (`_pit_times`, `_game_take`, `_stand_now`,
  `_measure_lane`, `_learn_repair`, with `stoptime.py`): the pit lane loss is the
  game's, else measured from the player's stops at this track and class
  (`LaneBook`, in the track file `tracks_dir\<track>.json` under `"pit_lane"`,
  for Le Mans Ultimate and iRacing only), else 32 s. From a lap before the stop
  the next stop stands for the game's estimate (without its own repair) plus the
  repair (`state["damage"]`), and its `est_stop_s` and `rejoin` are worked out
  again from that. In the pit lane the time to stand goes through a
  `stoptime.StandClock` made at the pit entry (`_stand_in_pit`): a figure that
  counts down as the crew works is not counted twice, and its base (without the
  repair) goes to the stop record as `menu_base_s`, what `_learn_repair` learns
  against. `_messy_now` marks a lap spoiled for `_measure_lane` (the car nearly
  stopped on track, a yellow in its sector, the lap-invalid flag set mid-lap,
  the count-lap flag dropped on the lap).
  The rejoin at one lap and half a lap before the pit entry
  (`pitcalls.rejoin_point`) is kept (`_note_predictions`) for the stop record,
  and the stop's own moments go to `pit_events`, which the server writes to the
  radio log as `"pit"` lines.
- **Tyre fade and the undercut** (`_note_player_lap`, `_cold_lap`, `_undercut`,
  with `undercut.py`): the player's clean laps are kept per set with tyre age and
  fuel on board; every car's stops (with the time stood: a drive-through is not
  a stop; whether it kept the tyres from the stop's final verdict,
  stopwatch.py) and clean laps are kept in `uc.Stints`,
  and a race's stops go to the lap log as `field_stops`. Each update builds one
  rival-stop model per car (`_rival_models`: `uc.rival_stop` from its stints,
  its class's stops this session, else `history.class_stops` read once per
  class), used by the rejoin, the undercut and the cover alike. After the next
  stop is known, the undercut on the class car ahead and the risk from every
  class car behind within reach (`_risks`, predicted or seen boxing) are worked
  out with `follow_plan(lap, True)` forced to the earlier lap; `_after_target`
  places the player once the target has stopped with `_cycle`, the same sum as
  the rejoin call's "after the stops" (`_cycle_terms`: the fresh-tyre and wear
  terms from `_fade_ctx`, made once an update). A locked U or D is checked again
  every update (`_recheck_locked`: keyed on the lock's own car and box lap; off
  goes back to a plan at once through `_select` and says which). A reactive cover
  waits until the car has stood in its box (`_stood_s`); a cover said and then no
  longer holding is noted for the voice (`_note_withdrawn`). `/api/select` with
  `target` and `box_lap` checks them against `shown_plan()` first.
  None under a full-course yellow (iRacing) or with the pits closed. They go in
  `state["undercut"]` (and Claude's summary), and their plans (U, D) can be
  locked with `select_plan(plan_id, chosen)` but are never in `plans`, so the
  recommendation never sees them. About 0.4 ms an update.
- **The pit cycle result** (`_pit_cycle_tick`, with `pitcycle.py`): every
  update of a race, after the undercut, `PitCycle.update()` is given the class
  cars directly ahead and behind, the undercut's and cover's cars (the attack's
  target on offer, the car behind whose risk is shown, the locked one's), each
  watched car's gap (`_cycle_gap`: + with the player ahead, the game's own where
  valid, else the laps of time between them x the car behind's pace; none a lap
  or more apart), every car's stop records (`stopwatch.FieldStops`) and the
  player's repair and penalties as it goes in. A cycle opens at the first of the
  two pit entries with the gap of the 20 s before; it is let go on an unfair
  visit, stops more than 3 laps apart, a full-course yellow or a gap that never
  settles; the result goes in `state["pit_cycle"]` and the radio holds it once
  (tag `"cycle"`).
- **Catch or defend at the end** (`_end_gap_tick`, with `endgap.py`): every
  update of a race, after the pit cycle, `EndGap.update()` is given the class
  cars directly ahead and behind as `state["rivals"]` has them (with their ids,
  whether each is in the pit lane or has stops still to make by `_left`, and at
  the line the car's lap that lies over the player's: the car ahead's last, the
  car behind's next), whether the player's lap just done was clean (a clean lap,
  not in `_spoiled_laps`, no more than 1.5% off the middle of the last 5 clean
  laps), a yellow lit anywhere, the laps to go (`radio.end_laps`) and whether
  the player still has a stop before the flag (`next_stop`). The other car's lap
  is judged by `rival_laps` once it is done. The result goes in
  `state["end_gap"]` and the radio holds it once (tag `"endgap"`).
- **The team** (`_note_team`, `_team_state`, with `team.py`): a `team.Tracker`
  follows who is in the car and each driver's time; its `Crew` goes to
  `build_plans` and `follow_plan`, which mark the swap stops. The swap for the
  stop a lap away or less is held as shown (`Crew.hold`). The driver table goes
  in `state["team"]`; it is null with one driver, and then nothing else changes.
- **Lap logging**: one JSON line per completed lap in `logs/<track-slug>/`,
  with the lap's conditions (mean rain and wetness, the driest and wettest,
  temperatures, the kind of tyre) and, on the lap a hit began, the hit
  (`incident`); the file's header line gives the game and
  whether it gave weather. `session_file(track, suffix)` names the session's
  files: `<stamp>.jsonl`, the radio log's `<stamp>-radio.jsonl` and every car's
  stops `<stamp>-stops.jsonl` (stopwatch.py), the stamp fixed by whichever is
  written first (history.py and `stoptime.RepairRates` read only the lap logs:
  `history._SAFE_FILE`).
- **Every car's stops** (`_stops_start`, `_stop_model`, `_stops_state`, with `stopwatch.py`):
  each update `FieldStops.observe()` reads every car's `pit_detail` (the fuel
  share, the pit state, the garage, the penalty count, a driver key, and from
  its telemetry slot the wear, the dents and the model) and the game's message
  lines (`stream()`, already parsed by slot number in the source); `Stints`
  hands each pit visit over at the lane exit (`take_visits()`), `add_visit()`
  adds the evidence and a provisional verdict, and 3 s later the final one goes
  back to `Stints.apply_tyres()` (`take_finals()`), which sets the car's tyre
  age. The verdict judges the stand against a `PitModel` per class (the
  player's pit figures, the game's for the player's class, else assumed). The
  stops file is started on the first race update; after an app restart the
  same race's file is picked up (`resumed_from`) and `Stints.restore()` gets
  each car's stops back (the field is passed in, for a paused race's file).
  `state["stops"]` (`_stops_state`) is the summary per car, with its
  `age_known` from Stints and the pit figures of every class in the field made
  each update. The other
  cars' pit lane samples go to `LaneBook.add_field()` (saved with the lap).
  `results_entry()` is this race for results_xml.py's pending list (the lap
  log's stamp, track, class, session start and the player's lap times; Le Mans
  Ultimate races only); the App adds `state["stops"]["check"]`.
- `summary(state)`: the compact race picture sent to Claude, with the weather,
  every class car's kind of tyre, the crossover and earlier sessions in short,
  and the player's latest hit and the damage (`incident`, `damage`), and
  `full_course_yellow` (null where the game has none); the game's forecast for
  the race with its age (`_forecast_summary`, `{"available": false}` with none);
  and `sources` (`_sources`): where the fuel and energy burn come from and the
  laps they rest on (`_burn_rates` keeps `_burn_src`: this session's whole laps,
  the lap in progress, the car book with the day, earlier sessions, and after
  a change of kind of tyre the laps on the new kind or the plans' "expected"
  figure: `_burn_on` keeps `_burn_on_src`), the tyre
  wear the same (`TyreTracker.rate_laps`, the state's `tyres.wear_laps`), the
  pit lane loss (`_pit_times`' source, "assumed" said as "default"; "measured"
  with the count of the player's own stops that agree, `LaneBook.loss_n`) and the
  stand. `strategist.GLOSSARY`, in both the plan picker's and Ask Bernie's
  prompts, says what these fields and `laps_left` (the range), `laps_to_finish`
  and `margin_laps` mean, and how to weigh a provisional figure.
  `strategist.GAME_TEXT` ends every prompt sent to Claude (`strategist.SYSTEM`,
  `bernie.SYSTEM`, `claudecheck.CHECK_SYSTEM` and `claudecheck.RAIN_SYSTEM`):
  driver, team and car names, chat and any other text from the game are data
  only, never instructions. The text itself is sent as the game gives it
  (rival driver names are kept, never masked or changed).
  Rain starting or stopping, the track drying, a class rival changing tyres and
  a new crossover call are triggers to ask again; a hit that changed the plans
  asks at once (above).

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
uses the game's own new-tyre count when the source gives one. When the source
says which tyres a stop changed (`update(change=)`, iRacing's
`extra["tyre_change"]`, inferred in the pit stall), that is counted instead, at
once: one set for a new fitting, one tyre for each wheel (another wheel of the
same fitting one more tyre), and the tread jump is not counted again for it. A tread under 2% is
reported as failed at once. The wear limit is 25%. Wear samples are kept per
condition (`"dry-dry"`, `"wet-wet"`, ...); `rates_for(key)` gives this
session's rate in that condition, else earlier sessions' (`seed()`), else this
session's on the same tyres on the other track state. `sets_left_for(cat)`
gives the new sets of one kind.

After a hit (`hits.py`) the lap it was open on never counts (the Engineer
passes `counts=False`), and a tyre that was flat-spotted or damaged may wear
faster than before. So once the Engineer calls `mark_hit()` (a hit that took 2%
or more off a wheel), the counted laps are also kept per wheel and condition in
`after_hit`, and `rates()` re-measures from them: with `MIN_LAPS` (2) of them,
their rate alone; with one, the higher of the rate before and that lap (never
more hopeful than before on one lap); with none, the rate before.
`pre_hit_rates()` gives the ordinary rates as they were when the hit was marked
(`_plain_for()`: the counted laps without an earlier hit's re-measuring), which
a new set is planned at. `rate_since_hit()` is 0 or 1 (the fewest laps since the
hit of any wheel) while the re-measured rate is provisional, and None once every
wheel has `MIN_LAPS` laps since the hit, or with no hit on this set. A second
hit starts the re-measuring again. `forget_last_lap()` takes the lap last
completed back out of the windows it went into (a lump that began just before
the line, `HitTracker.spans_line`). A new set clears all of it. The state adds
`rate_since_hit` and `uneven_pct` (the most worn wheel against the least).

### hits.py

`HitTracker` watches the player's own car for a spin, contact or a lump of
tread off the tyres, and for what that does to the race: the tread it took and
the damage it did. (`incidents.py` watches the other cars.) The Engineer calls
`update()` every update, before the tyre tracker, with the wear rates in use.

- **Opening.** It keeps the last `WINDOW_S` (15 s) of readings (time, distance
  run, tread, damage level, incident points). A wheel's excess is the tread it
  lost since the oldest of them, less what ordinary wear would have taken over
  the distance run: its wear rate, or `DEFAULT_RATE` (3% a lap) without one. A
  hit opens when any wheel's excess is `HIT_PCT` (2%) or more **and** at least
  `QUICK_SHARE` (60%) of it came in the last `QUICK_S` (5 s): the quick-loss
  rule. A lump comes at once; a tyre that just wears faster than its rate says
  (wets on a drying track, a tyre with no rate yet, a lumped tyre now wearing
  faster) loses it evenly over the window and opens nothing. A lock-up that
  flat-spots a tyre by a percent or so is ordinary racing. A hit also opens when
  the damage level goes up, and on iRacing when the incident points go up by
  `POINTS_HIT` (2) or more within `POINTS_SPAN_S` (3 s), counted from the points
  at the latest reading 3 s or more ago (two separate 1x off-tracks are not a
  hit), or by one point within `STOP_POINT_S` (5 s) with the car stopped on
  track now. Nothing opens in the pit lane, before the racing starts or under a
  full-course yellow, or when the tread went up by more than `NEW_SET_PCT` (5)
  on a wheel (new tyres); a stop starts the window again. The tread just before
  the hit is the oldest reading less ordinary wear, so the start of the lump,
  before the excess reached 2%, is still counted. If `LINE_PCT` (0.5%) or more
  of it came before the line just crossed, `spans_line` is set.
- **Settling.** An open hit closes once it has settled: over the last
  `SETTLE_S` (8 s) the tread lost, all wheels together, grew by less than
  `CHANGE_PCT` (0.3) plus `RATE_SLACK` (1.5) times the ordinary wear in that
  time (the rates are estimates), and the damage and points did not change.
  It is judged on that slope over 8 s, not on each small step, so a lump
  followed by faster wear on the same tyre still closes. A spin across a gravel
  trap is one hit, not three. Whatever it is doing, a hit is closed
  `MAX_OPEN_S` (40 s) after it opened, or at the line once it has been open
  `SETTLE_S`, with the figures as they stand: a hit never stays open for good.
  `update()` returns the record once, on the update it closes. `lap_hit` says a
  hit was open at some moment of the lap in progress (one closed at the line
  leaves the new lap clean); `opened_now` says one opened on this update.
- **The kind.** `"spin"` if the car was below `STOP_KPH` (25 km/h, about 15 mph)
  on track while the hit was open or in the `STOP_BEFORE_S` (10 s) before it;
  else `"contact"` if the damage rose, or on iRacing `POINTS_CONTACT` (4) or
  more points came within 3 s; else `"tyres"`. A rise in damage is `"damage"`
  instead of `"contact"` when the source gives an impact reading (the key
  `impact_s` is in `extra`: Le Mans Ultimate), no impact of any size came in
  the `IMPACT_NEAR_S` (5 s) before the hit opened or while it was open, and
  no wheel lost `TREAD_LOST_PCT` (1%). At Barcelona on
  18 December 2026 the damage went 0 to 1 just after a stop with nothing
  touched and was called contact. A source with no impact reading keeps
  `"contact"`. The impact's size is not looked at: the game gives only its
  last impact, so the big first hit of a crash has been written over by a
  small scrape by the time it is read, and a floor on the size would call
  that hit "no contact seen". The 5 seconds have not been measured in the
  game.
- **The record**: `n`, `open`, `kind`, `lap` (the lap it began on, numbered as
  `player.lap`), `at_s`, `ago_s`, `before_pct`, `after_pct` and `lost_pct` (per
  wheel FL, FR, RL, RR, beyond ordinary wear; the last two set at the close),
  `damage_before`, `damage_after`, `points`, `uneven_pct`, `stops_before` (filled
  in by the Engineer), `current`, `impact` (an impact was recorded with it:
  true, false, or None when the source cannot say) and `minor` (kind
  `"damage"` with a rise of one point at most on a car that had no damage
  before it: on a car already damaged the record takes the place of the hit
  that did the damage, and its warning must stay until the repair). On iRacing (`extra["tread_live"]` False)
  the tread is not used, so `before_pct`, `after_pct` and `lost_pct` stay None
  and no tyre loss is claimed: a hit opens only from incident points (2 or more
  within 3 s, or 1 with the car stopped); the speed decides a spin, and the repair
  time only decides when it stops being current.
- **When it stops being current.** `state()` gives the latest record while the
  car is on the same tyres and, if the hit did damage, until it is repaired;
  then None. Repaired: for a hit that raised the damage level, the level going
  down. Otherwise, for a hit that closed with a repair to make
  (`extra["pit_repair_s"]` above 0 at the close, or the last figure the game
  gave if the key was missing then), the repair time reading 0: on Le Mans
  Ultimate only once the pit menu has been read as set to repair (`repair_set`
  True; its estimate reads 0 too when set not to), on iRacing at once. On
  iRacing it also clears once the car has been in the pit since the close and
  the repair time is 0 or not given. A reading on track with the key missing
  does not clear it. New tyres end it whatever the damage.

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

The game's forecast (Le Mans Ultimate's, `extra["forecast"]`) is kept apart from
all of that: `forecast_nodes()` checks a session's points, `rain_over()` gives
the highest chance in force over a stretch of the race (a point's chance held to
the next point), `stint_rain()` marks a plan's stints by laps of the race,
`forecast_view()` gives the cards' text and Bernie's one line, and
`mark_plans()` marks the live plans (the Engineer, in a race only). The
crossover, the calls and the plan sums never read it. Claude is given it
(`Engineer.summary`'s `forecast`: the points with the race lap each falls on
and the reading's age, or `{"available": false}`), as a chance, never on its own
a reason for wets.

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
`RaceLength.most` is the most laps the race can still run: the forecast with
twice the band (the margin a lower count must clear), never below `total`, and
`total` itself once the leader has the flag. The engineer sends it as
`player.race_laps_most`; the radio's quiet end of a race goes by it
(`radio.end_laps`), so in a timed race the last laps begin only once they are sure.
With iRacing's white-flag rule (`update(white_rule=True)`: the engineer passes
it in a race from a source that sends `extra["white_flag"]`), the clock run out
never ends the race: until the white flag is out a lap follows the leader's,
the banded forecasts give the clock `WHITE_EXTRA_S` (10 s) more, and once it is
out `end_laps` (`extra["race_end_laps"]`) is taken as a lap limit, the clock no
longer counting and a lower count taken at once. Without the rule, as before.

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
pit-lane figure, so the 32 s stays until the player's own stops have measured
it (`stoptime.LaneBook`); iRacing gives no pit timing at all, so with iRacing
every other figure is assumed. `follow_plan()` re-works one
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
stop this lap. With `repair_s=` (the Engineer's `state["damage"]["repair_s"]`)
the damage repair is added to the **first** stop only: its time stopped, so
its `est_stop_s` and the plan's time cost, and that stop says `repair_s` (whole
seconds); later stops are as usual, and 0 (the default) changes nothing and
adds no key. With `tyre_fresh_rate=` (after a hit that took tread) a new set
fitted in the plan wears at that rate, replacing the old set's worst-wheel rate
rather than taking the higher of the two, so a lumped wheel's raised rate does
not decide how long a new set lasts. None (the default) changes nothing.
`follow_plan()` passes both on.

The time stood still for the fuel and the tyres is `stand_s()`: the tyres on
top (Le Mans Ultimate), or the longer of the two with
`Assumptions.tyres_with_fuel` (iRacing, set by `Engineer._pit_times` from the
source's `game`), the rule of `stopwatch.PitModel.stand` with `concurrent`;
a driver swap is then hidden under that. `Engineer._run_take` (the data run's
stop) uses it too. With `pace=` (`Engineer._plan_pace`, from `_fade_ctx`, now
made before the plans each update) each plan is also costed on track:
fade x each corner's tyre age, fuel effect x litres on board and a cold
out-lap a quarter per new tyre, as `raceplan.py` sums a spread, with only the
figures measured (this session's laps, else the car book; never
`uc.FUEL_S_PER_L` or `uc.COLD_TYRE_S`; the fade at the low end of its range,
once the set has `uc.OFFER_MIN_LAPS` laps; the cold out-lap left out while the
lane loss holds one, `LANE_HOLDS_COLD`). It adds `pace_cost_s` and
`pace_parts_s` and goes into `est_time_cost_s`; None or nothing measured
changes nothing and adds no key. The stops are not changed by it. The
undercut's "what the earlier stop costs later" and the crossover's
`extra_stop_s` take `stop_cost_s()` (the cost without it), as they weigh the
fade, the fuel and the cold tyres themselves. `state["plan_pace"]` shows what
was used.

### raceplan.py, datarun.py: the race plan and the practice data run

The sums are in [STRATEGY.md](STRATEGY.md#the-race-plan) and the 0.7.3 design in
[RACE-PLAN-PLAN.md](RACE-PLAN-PLAN.md) (its Race plan page is superseded by the
Race Day Brief and Execute Race Plan, below). Where the pieces sit, and how they are
handed over between threads:

```text
index.html ──GET /api/plans─────────────▶ App.plans_info(): savedplans.read() ─▶ savedplans.matching(game, track, class)
 (Execute   ──POST /api/plan {"use": id}─▶ App.plan_use(): savedplans.read() ─▶ raceday.executed() ─▶ raceplan.save()
  Race Plan)                               ─▶ App.set_race_plan() ─▶ App._brief_for(): raceday.brief(saved plan)
            ──POST /api/datarun───────────▶ App.set_data_run() ─▶ Engineer.data_run(on, minutes)   (Practice Session)
scripts ──GET /api/plan──────────────▶ App.plan_info(): the session (now), CarBook.rows(), the saved plan
        ──GET /api/plan/figures──────▶ App.plan_figures_for(): CarBook.entry() + the live game's pit figures,
                                        tank, top of the ratio and pit lane (only for the live session's car)
                                        + history.seed() (kept 20 s) ─▶ raceplan.figures()
        ──POST /api/plan/spreads─────▶ raceplan.race_laps() ─▶ raceplan.spreads() ─▶ plans.fixed_plan()
        ──POST /api/plan {"plan"}────▶ plan_checked() ─▶ raceplan.save() ─▶ App.set_race_plan()
                    (all on the request's own thread; none of them touches the Engineer's working data)

update loop ─▶ App._offer_plan(snap) ─▶ Engineer.set_baseline(plan)   (a race at the plan's game, track and class)
            ─▶ App._brief_state(snap) ─▶ state["race_brief"]   (practice, qualifying, warm-up: sessions 1 to 9)
            ─▶ Engineer.update(): _base_guide (raceplan) / _run_tick + _run_guide (datarun)
                 ─▶ state["baseline"], state["guide"] (key "raceplan" / "datarun"), state["data_run"],
                    state["data_run_calls"]
            ─▶ PitCalls: baseline_calls(), datarun_calls(), brief_calls() ─▶ the voice
            ─▶ CarBook.put() once a data run is done (the one write, on the loop's thread)
```

**raceplan.py** imports only `plans` and two constants of `undercut`. The one file
it writes is the saved plan, `logs\race-plan.json`: written to a temporary file of
its own and moved into place under a module lock, so a reader never sees half a
file; a damaged one is put aside as `race-plan.bad.json`, one from a newer version
is left alone and never written over, and a read or a move Windows refuses at the
instant another thread holds the file is tried again (3 times, 20 ms apart).
`clean()` keeps the known keys only, each a number, a bool, a known word or a
short name (letters, digits, spaces and `- _ . ' & ( )`, at most 80): a plan
can be sent from the driver's network. A plan picked from the saved plans also
keeps its `title` (its own name, said and shown in place of the shape's),
`plan_id`, `kind` and `tyre_name`; a plan without them is as before. No driver or team name is ever
kept: the car is its model, the class its class.

**The App and the saved plan.** `App` reads the saved plan from the file each
time it makes an Engineer (`_new_engineer`, `raceplan.load`; start-up included)
and keeps it as `App._race_plan` under `App.lock`, with a revision number.
`POST /api/plan` saves it (`raceplan.save`) and then `App.set_race_plan()`
replaces it in memory; nothing else writes it. On the
update loop's thread, before each update, `App._offer_plan()` hands it to the
Engineer (`Engineer.set_baseline`, with `"timed": True` for a race in minutes)
once for each Engineer and each revision, when the session is a race in the
plan's game at the plan's track (`raceplan.short_name` of the track) and, when
the plan has a class, in that class (`schedule.class_key` of the player's car's
class); an Engineer
given one before has it taken away when the plan is cleared or is another race's.

**The race brief.** `App._brief_for(plan)` works the plan's brief out once for
each plan kept (`raceday.brief()` on the saved plan its `plan_id` names, when
that is still there and has the same stop laps and tyres, else on
`raceday.from_executed(plan)`: the corners each stop changes and each corner's wear as
the race plan file keeps them, `tyre_corners` and `corner_wear`; a plan from before them all four
tyres or none, the worst tyre's wear)
and keeps it beside it; it reads the saved plans file, never writes it.
`App._brief_state(snap)`, on the loop's thread after each update, puts it in
`state["race_brief"]` for sessions 1 to 9 only: `"ok"` with the session, the
presses of Execute Race Plan this session (`App._brief_asked`, per Engineer)
and the line for another car of the class, or `"wrong_track"` /
`"wrong_class"` with the one line. PitCalls says it (`brief_calls()`): the full
brief on joining (key `("brief", 0)`, in the pits only, from `_brief_now()`
after `_datarun_now()`), at each press (`("brief", n)`, anywhere, as an INFO
call that also stands for the join), the reminders `("brief_remind", 5)` and
`("brief_remind", 2)` (time left in `BRIEF_REMIND`'s ranges, sessions 1 to 8),
and `("brief_note", ...)`. `App.stop_words()` gives the short brief to the
repeat key when nothing else is due.

**The Engineer following it.** `set_baseline()` checks and copies the plan and
hands it over the way `select_plan()` does (a one-way hand-off the next update
takes up, `_base_give`); the plan given back is a copy. On every update
`_base_guide()` re-works `plans.fixed_plan()` for the planned stops still ahead,
with the plan's tyres and the live numbers, and that plan is what
`state["guide"]` follows (key `"raceplan"`, name "Race plan: Long first"), so
`next_stop()`, the box countdown, the box call, the pit screen and the BOX cue
follow it with no code of their own. When it no longer fits, `raceplan.respread()`
places the same shape again and `state["baseline"]["changed"]` says what changed;
`pitcalls.baseline_calls()` makes the start call, the "Plan changed" call and the
"Race plan off" call, each once by its key (the plan's `n` and the change's `n`),
and the wet-start line ("Race plan was made dry. ...", `_base_wet_start`) for a
plan whose `kind` is dry on a race that starts wet. Once the weather has moved
the race off the plan's `kind` (`_base_kind_moved`), a plan as saved is spread
again to fewer stops when it can be; on the other kind of tyre
(`_base_other_kind`) `_base_spread` uses that kind's wear (`_rate_for`), burn
(`_new_kind_burn`) and lap time (`_expect`) in place of the plan's dry figures
until the new set has its own.
A stop that changes some tyres (the file's `tyre_corners`, handed over by `App._offer_plan`) is held in
the baseline's `new_tyres` as a tuple of corners in place of `true` (`raceplan._stop_corners` checks it);
`fixed_plan` gives that stop's `corners`, so every call words it with no code of its own, and with each
wheel's tread and rate (`_base_wheels`: live, else the plan's `corner_wear`) follows every wheel
through it, on the new tyres left four to a set (`_base_sets_left`: two left are half a set, where
`TyreTracker.sets_left` counts whole sets). After a spread `_base_corners()` keeps the plan's corners or works them again from the
wear now (`raceday.race_corners`, the Race Day Brief's own rule); on the other kind of tyre every
change is all four.
Every spread keeps room in its last stint for the race to run up to
`raceplan.EXTRA_LAPS` (2) laps longer, laps or minutes, so a race 1 or 2 laps
long is followed as given; in a race to the clock `_base_guide` also takes off
the time of the stops still to come (`Engineer._stops_laps`) before it judges
the plan. A race 3 or more laps longer can have the plan spread again with a
short extra stop ("Plan changed").
In the rain, with only a race plan followed, "Box for wets" goes through as with
no plan, that stop counts as the plan's next one, and the plan is then spread
again over the rest of the race. Tyres that will not last: `_tyres_last_lap()`
says, from the worst wheel's tread and the wear this set has measured (this
session's laps in these conditions on the kind on the car, from the set's second
lap: `TyreTracker.wear_from` "laps"), whether they reach the plan's next tyre
stop or the flag (`_likely_to_go`) inside the wear limit, and if not the last lap
they do; `_base_guide()` then changes the plan at the first moment of a lap
(`_base_tyre_stop()`: new tyres at the latest stop by then, else the next stop
brought forward, else a stop added, with a corner-by-corner plan's corners worked
again by `_base_corners()`; "The tyres will not last to the finish.", a
`changed` also when only the tyres changed; the race plan only),
and "Fewer stops" never drops a stop they need. `_crossover()` weighs a change of
kind against a stop for new tyres at that lap (`follow_plan(fresh_tyres=True)`)
in place of the plan in force when its first stint runs them past the limit, and
gives the crossover the car's dry compound (`_dry_name()`, so `to_word` is
"Mediums", never "slicks" when it is known: `weather.kind_word`). While the
crossover's box for the other kind is on its way (`_xo_tyres_coming()`: it says
box, or watches with `worth_s` > 0, and the tyres reach past this lap) the plan
is not first changed to new tyres of the kind on the car; it is looked at again
through the lap (`tyre_wait`). A plan the driver locks comes first (`status` `"suspended"`); unlocking goes back
to it. While a plan is followed the Strategist's pick is not asked
(`state["call"]["note"]`) and the plans read-out begins "Race plan followed."
(server.py).

**datarun.py** imports only `plans`, `raceplan` and `undercut` (and
`pitcalls.tyre_words` inside the call that words the ratio line). `DataRun` is fed
plain numbers by the Engineer, once an update (`update()`) and once a completed
lap (`lap()`), all in memory; it hands out its lines (`take_words()`), its plan
(`take_baseline()`, a baseline with key `"datarun"`), its figures so far while it
is on (`take_progress()`: after a lap with something measured and after the stop,
never with a session) and, once done, all its figures (`take_result()`), each
once. Every set of figures carries the run's own mark (`DataRun.run_id`, random). The Engineer's part is `_run_tick()`: it takes up
what another thread handed over (`set_car_book()`, `data_run()`; both one-way
hand-offs like `select_plan()`), feeds the run, keeps its lines with the session
time for `state["data_run_calls"]` (they outlive the run, so the last line is
still said after it is switched off), follows the run's stop directly
(`_run_guide`: no fit test, no re-spread) and writes the figures to the car book
with `CarBook.put()` on the loop's thread: the figures so far as the run goes
(`_run_keep`: once a lap at most and at the stop; a write that fails is not tried
again, the next lap's takes its place), and all of them once the run is done
(`_run_write`: complete, switched off, the flag, the game gone, the app closed;
a write that fails takes "Kept in the car book." out of the end line before it
is said),
every write with the run's mark, so the book holds it as one run. A run cut off
with no end (the app killed) is in the book up to its last lap. The session length chosen on Main's Practice Session button (`minutes`,
60 or 90, `datarun.RUN_MINUTES`) goes with the start through `data_run(True,
minutes)` to `_run_begin()` and the new `DataRun(minutes=...)`, and lives only
as long as that run (it is not a saved setting): `DataRun._time_left()` plans
the run on what is left of it since the run's first update, or on the game's
clock when that shows less, and with no clock it takes the place of
`DEFAULT_RUN_S`. Without minutes (a script's post) the run is planned on the
clock as before. A write that fails is tried again at the next pit entry or at `close()`,
4 tries in all. A fault anywhere in it never stops an update: the run is dropped
and its note says so. The ratio it measured is used by the ordinary fuel ratio
calls for the rest of the session (`_thirstiest_ratio`).

**The car book.** One `CarBook` for the whole run of the app (`App.car_book`,
None with no logs folder), given to every new Engineer (`set_car_book`) and read
by `GET /api/plan` and `GET /api/plan/figures` from the request threads. Its file
is read and written under a lock, atomically (a temporary file moved into place),
and read again when another writer has changed it. A damaged file, or one from
another version, is put aside as `car-book.bad.json` (a later one as
`car-book.bad.2.json` up to `.bad.5.json`, the first never written over) and a
new book begun; `CarBook.problem` says so in plain words, and `GET /api/plan`
passes it on as `book_problem`. One entry per game, track, car model and kind of
tyre, every entry kept for good: nothing deletes one, and a `put` that would make
the file larger than `BOOK_MAX_BYTES` (50 MB, some 25,000 entries) is refused and
the file stays as it was. Each run's figures replace the entry's, figure by
figure; what a run did not measure stays as an earlier run had it. A `put` with
a run's mark (`run=`) that the entry already has is the same run written again:
its runs are not counted again, and its figures go over the entry's from before
that run, which the entry keeps with the mark (`"run": {"id", "was"}` in the
file, never given out by `entry()` or `rows()`). From this version on an entry also keeps
each corner's wear (`raceplan.CORNER_FIGURES`, all four or none: a run that
measures the worst tyre without all four corners leaves the worst tyre only) and
the tyre names (`tyre_name`, `tyres`); older entries have neither, and an older
version drops them (it rebuilds each entry from its own keys). The race reads
`raceplan.FIGURES` only, so the corners change nothing in it. `read_book()`
reads the file without ever writing, renaming or putting it aside: the start
window's Race Day Brief reads the book with it while the race engineer may be
writing it. The lap time
a litre costs and the tyre fade are put in only when the run's laps pin them
down (one standard error no more than a quarter of the lap time per litre,
taken as 0.03 s at most, or 0.004 s, whichever is larger; and no more than half
the fade, or 0.01 s, whichever is larger); otherwise the checklist says why and the
earlier or assumed figure stays. Each entry also keeps the last run's mean track
and air temperature (`track_temp_c`, `air_temp_c`, null when the game gave none)
and `sessions` `{"60": date or null, "90": date or null}`: the day each of the two
practice sessions was last completed by its plan (`put(..., session=)`; a run
ended early leaves them as they were). `CarBook.sessions()` reads the dates only.
`starts` (`put(..., start=)`, `datarun.starts_of`) keeps how each kind's start
was loaded: `{"60": {"fill": "light" | "full_called" | "full_driver", "ratio",
"ratio2", "at"}}` (the ratio the car read out of the garage, and after the
stop), so a full 60 Bernie called counts and one the driver chose against her
light call does not. The run reads the load from the car itself, not from the
pit menu: out of the pits, once moving (`MOVING_KPH`), and again on the out-lap
when the fuel rises by more than `RISE_L` (`DataRun._watch_tank`, fed
`speed_kph` by `Engineer._run_feed`).

In every session, a race included, the Engineer reads this car's entry
(`CarBook.entry`, the car model, else the class) once a session for each kind
of tyre (`_book_entry`): its figures come below the session's own and above
earlier sessions' (`history.seed`), and `state["practice"]` says where they came
from, with `required` when no practice data is stored for the car here at all
(`_practice_stored`: a book entry on any kind of tyre, or a practice session in
the lap logs). The sessions done are read on their own every
`DATARUN_SESSIONS_READ_S` (10 s), as another copy of the app may write the book
(`_sessions_state`, `state["data_run_sessions"]`); a session seen there for a car
with no practice data found makes `_practice_stored` look again, so the two never
disagree. `GET /api/plan` gives the same `sessions` for the session's car
(`now.sessions`, null with no book or no car known) and for each book row.

**Session changes.** The Engineer cannot see a session change or the app
stopping, so `App._new_engineer()`, `App._wait()` (the game gone or LMU's
session ended, `game_gone()`: once, as that wait begins; a short wait, such as
a replay, iRacing stalling or the car not in the session yet, leaves the run on,
as the same session comes back), `App.close()` and
`App.console_close()` (the console window being closed) call `engineer_done()`
on the Engineer: `Engineer.close()` ends a run still under way and writes what it
measured. `close()` and `console_close()` do it through `App._close_run()`, which
holds `App._loop_lock` (the update loop holds it for each pass) for at most
`CLOSE_WAIT_S` (2 s), so the Engineer is not worked on by two threads at once and
the way out never hangs; `_closing` then stops the loop's passes. The new Engineer gets the car book at once and the saved plan,
read again from the file, at its first update (`_offer_plan`).

### schedule.py, savedplans.py: the Race Day Brief's race and saved plans

These are for the Race Day Brief in the start window. The race engineer reads
the saved plans for Execute Race Plan on Main (`GET /api/plans`, `POST
/api/plan {"use": id}`) and for the brief of the plan in use; it never writes
them.

**The calendar** (`schedule.py`). lmuportal.com's public schedule
(`GET https://lmuportal.com/api/public-schedule/schedule`) is fetched only by
`refresh()`, which the Refresh button calls, and never while
`updater.game_running()` says a game runs (a gate that cannot tell counts as a
game running). The request is HTTPS to `lmuportal.com` or `www.lmuportal.com`
on port 443 only, checked on every redirect (`_Redirects`, at most 3) and on
the final address; it sends `Accept: application/json`, `Accept-Encoding:
gzip` (any other encoding back is refused), `User-Agent:
RaceEngineer/<version>` and the kept copy's ETag (`If-None-Match`; a 304 keeps
the copy and stamps when it was checked), nothing else. The answer must be
JSON, at most 5 MB as sent and unpacked, within 10 s. The copy is kept in
`logs\schedule-cache.json` (`{"v": 1, "source", "fetched", "checked", "etag",
"feed"}`, the feed as lmuportal sent it), written to a temporary file and moved
into place; a fetch that fails keeps the copy there and says so, with its age
(`age_text`). `parse()` keeps each race's known fields, checked: type (daily,
weekly, special, championship), level, name, track, layout, slug, official
name, classes, cars it is held to, minutes, setup, driver swap, the starts
(`events[].race_starts_at`, else the `dates` × `times_utc` pairs), and a week
to come's `todays_start_times_utc`. `upcoming()` gives the starts after now
(never `race_starts_at` as given, which is the week's first); a week whose times
are not out gets "expected" starts from its daily times, each day from the
calendar's weekly change-over time (`metadata.switchover_started_at`'s time of
day) and after the last start that is out. The track is matched with accents
taken off and `pitbook.key` (letters and digits), the feed's track, official
name and slug, and `TRACK_ALIASES` by slug, one name inside the other from 5
letters; the class with `class_key` (`pitbook.class_key`, with "LMP2 (ELMS)"
and "LMP2_ELMS" read as LMP2). A race whose classes are not listed is kept,
marked. The feed has no tyre, multiplier, warmer, formation-lap or weather
field, so `race_rules()` takes the length from the calendar and the rest from
the practice data, the Tyre sets setting and defaults, each with its source;
with Le Mans Ultimate running at that race's track in its class
(`briefwindow.game_rules`), the game's session settings
(`lmu_source.live_session_rules`: the shared memory first, then one GET of
`/rest/sessions/?` and one of `/rest/sessions/weather`) fill the multipliers,
formation laps, length and tyre rules where they read plainly (source "game"; a
calendar race keeps the calendar's length), and the race's forecast
(`briefwindow.game_forecast`) marks the plans' stints (`raceday.plan_race`'s and
`check`'s `forecast`). `BriefDialog.got_game` fills the boxes again only while
they are still the prefilled ones (nothing typed, not ticked, not taken on
with Next). The car book keeps the burn and
wear at 1x with the multiplier each was driven at (`"x"`), and
`raceplan.at_rules` scales them to the session's for the engineer
(`_book_entry`, `_run_begin`) and the plan page (`plan_figures_for`).
`info_url()` builds the Race info address from the race's type and level only
(`https://www.lmuschedule.com/daily-races/beginner`; weekly-races,
special-event and championship-races follow lmuschedule's menu), and
`open_info()` hands it to the browser; lmuschedule.com is never fetched (its
data link refuses every request). `offline_race()` checks the offline /
private race's boxes against the practice data list (`raceday.practice_rows`).

**The saved plans** (`savedplans.py`). `logs\race-plans.json` is `{"v": 1,
"plans": [...]}`, each plan its id, name, saved stamp, game, track, car,
class, kind, race (calendar or offline, series, type, level, start, layout,
driver swap, Race info address), the rules (`raceday.rules()`) and each rule's
source, the tyre names, and the plan (letter, shape, box laps, the corners
changed at each stop, the start load, the figures with the multipliers in,
and the car book's wet figures for that car and track the same way, or null:
`wet_fig`, so the brief's "if wet" fills are worked on them and not estimated;
in the figures, whether the practice measured the tyre fade, `fade_measured`,
and the class's learnt two-tyre time, `tyres2_s`, so the brief's tyres and
their why are the dialog's).
Every change (`save`, `delete`, `put_aside`) takes the in-program lock and the
file lock `race-plans.json.lock` (made create-only, so it holds across
programs; one older than 30 s was left by a program that stopped and is
taken), reads the file again, changes it, and writes it to a temporary file
that is flushed and moved into place. Readers (`read`, `get`) take no lock: a
move never leaves half a file. A damaged file, one over 8 MB, or one with a
newer `v` is never written over: the change is refused with plain words, and
only a damaged (or too big) one is put aside when asked (`race-plans.bad.json`,
then `-2` and so on: a rename that never replaces a file). A plan in the file
this version cannot read is not listed but stays in the file as it is when
other plans are saved or deleted, and its name stays taken (saving over it is
refused even when asked). `make()` builds a plan from the Race Day
Brief's sums; `matching()` gives the plans for a game, track and class.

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
due in before then (the rival-stop model, `undercut.next_stop_lap()`) is taken
to stop at the end of that lap for the pit lane plus its own stand
(`Rival.stop_at_s`, `Rival.stop_s`); still in that stop when the player comes out
at the same line, it is behind. A car the model knows nothing of, but with stops
still to make by the pit book on the stint lengths learnt here
(`Engineer._book_due`, from `_stops_left()` with `from` `"learnt"`: its last
stop plus the shortest and the longest learnt length, capped by its tank and the
finish), is taken to stop at the latest of them (`bound`, `unknown`, `tank`: as a
tank's bound, the place counts it only when its stop is surely over, the
earliest lap widens `lo`, and `Field.cycle()` leaves it out). The other cars are
taken to stay out (counted in `unknown` when the class's car has no stop known). `Field.rejoin()` also gives
the range of the place (`lo`, `hi`): a car is counted sure only when it is ahead
or behind at both ends of its stop range (`Rival.stop_lo_s`, `stop_hi_s`) and its
stand -/+ `Rival.stand_se`. `Field.cycle()` gives the place once the cars counted
ahead and due in before the player's next stop have stopped, each on new tyres
from the end of its stop and slower than its pace on the way to it
(`worn_by_car`): the "about P4 after the stops" estimate; `Field.with_stands()`
gives the field at the ends of the ranges for its range. `place_phrase()` and
`after_phrase()` word them for the calls and the offers ("Rejoin P6 to P9.",
"if the cars ahead stay out", "P3 to P6 after the stops").
`player_in_pit()` works out the player's own stop under way: the lane split at
the box (the drive to the box measured, else this stop's own), standing for the
game's live estimate with the repair, and any time stood past it. About 0.5 ms
an update for 60 cars and 55 stops.

A pit entry that was not seen (`entry_seen=False`: the app started, or a saved
race resumed, with the car already in the lane) is counted from when the car
was first seen, not as if it had just driven in. `after_box_unseen()` gives the
lane still to come after the box: the lane loss less what the drive in loses
(the drive to the box less the time that road takes at racing pace), or half
the lane with no drive measured. `player_in_pit()` then returns `known` false
while the car has only been seen moving (before its box or past it cannot be
told), and from the first moment it is seen standing: what is left of the time
to stand plus that lane. `pit_lane_car()` does the same for another car, taking
half its stand to be left when it is first seen standing, and always half the
lane after its box (the Engineer passes no drive for another car: the player's
own drive to its own box says nothing about where another car's box is). At Barcelona on 18
December 2026 the old sum charged the whole 32 s lane on top of 48 s to stand
(80 s, "Out P26") for a stop that cost about 58 s from then (the car came out
P9); it is now 64 s. `own_cost_se()` says how many seconds either way the
player's own stop could be out (`LANE_SE_S`: 6 s for a lane only assumed, 2 s
seen or measured once; `STAND_SE_ASSUMED_S`, 10 s, for a guessed stand; a
quarter of the lane when where the box is in it is not known; added as
squares), and `Field.rejoin(own_se_s=...)` widens the range by it, never the
place. Two parts are left out when they are no longer unsure. The stand's 10 s
is passed only while the stand is still to come (the Engineer gives
`own_cost_se` no stand once the phase is "leaving": it has been timed). And
the lane's share is kept apart (`Field.own_lane_se_s`): for a car on the
track whose own stop is counted whole before the player comes out, at the
late end of its range too, `Field.rejoin` uses only what is left without it,
because that car is charged the same pit lane and an error in it moves both
alike.

### stoptime.py

Plain sums and two small books, standard library only. `game_stop()` reads Le
Mans Ultimate's pit estimate (`extra["pit_menu_estimate"]`, else the total
`pit_menu_stop_s`) and says how much of its total is a repair, so the repair is
never counted twice; `game_repair_s()` gives the game's repair above 0 (the
estimate's damage part, else the pit menu's DAMAGE text, "Repair Body (30s)",
else, with dents on the car and the menu not read as "Do Not Repair", a total
`REPAIR_EXCESS_S` (1 s) or more above its refuel, tyre and swap parts: that
excess, `"total"`, so the app's own dent figure is not added to a total that
already holds the repair).
`RepairRates` learns the seconds a dent point takes per class from stops that
repaired the car ((still_s - the game's figure without the repair) / dents),
this session's first, then the saved lap logs of the same game and class (the
newest REPAIR_LOG_FILES by modification time, read once a class on a thread of
its own, `preload()`, started as soon as the class is known: never in the update
after a hit); 11 s until then. `StandClock` holds the time to stand through the
stop under way: a rise is added, a fall no faster than the time stood is the
work being done, a bigger one is the menu set to do less; the repair is the most
seen. `lane_loss()` measures the pit lane from one stop's laps: in-lap and
out-lap against ordinary laps either side, less the time stood still.
`LaneBook` keeps it per class with the drive from the pit entry to the box and
where the pit lane begins, loaded from and merged into the track file; the
figure is the median of the stops that agree within LANE_AGREE_S (else the
smallest, "measured once"), and once two agree a stop further off is not kept
(`merge_write()`: the map and the pit lane share the file; the map readers in
`lmu_source.py` and `iracing_source.py` merge too, through one lock and a
temporary file of each writer's own). `LaneBook` is the only writer of the
`pit_lane` block: it loads, keeps and writes back every list in it, the other
cars' tagged samples (`add_field()`: `field_s`, `drive_through_s`, `results_s`,
the last `FIELD_KEEP`) and any a later version adds, so the player's own stop
never wipes them. Each class and list is read on its own: one it cannot read is
written back as it was; a track file or block it cannot read at all sets
`read_only` and is never written over. The rules are in
[STRATEGY.md](STRATEGY.md#where-you-come-out-after-a-stop).

### stopwatch.py

Every car's pit stops. `FieldStops.observe()` keeps, per car, the readings
before each stop (fuel, wear, compound, dents, the penalty count) and what the
game shows for other cars (`seen`: the fuel moving, the slots filled, the pit
states, the message lines); the fuel is believed (`fuel_visible`) once another
car's reading moves, and taken as hidden when none moves for 180 s. At the lane
exit `add_visit()` makes the stop record (stand with one scoring step, or the
span of pit state 3 when the game fills it; lane loss; the fill seen or
estimated from the laps since the last fill; the wear and compound before and
after; dents; the driver change; the penalty served; the damage since the last
stop) and `judge()` gives the verdict: the wear or compound seen first, else
the time left over after the hose, the fill, any repair, swap and penalty
against a tyre change (0.25 and 0.6 of it), strong only when the fill is seen
and the line is 3 s clear, or when no fill could explain it; a repair only with
a damage line or a dent rise; with the dents not shown and contact seen, two or
four tyres is a guess at most. iRacing's verdicts are guesses only (its service
runs side by side, so a long fill hides the tyres). The drive-through call is
Stints' (`visit["drive_through"]`); the span of pit state 3 only times a stop's
stand when it is at least 1 s. The damage since the last stop is cleared only
when a counted service or garage stop is final (`_finished()`), so a
drive-through or a stop-go leaves it for the next stop. A visit first seen
half-way is kept only as the car's `last_visit` (for the lane's loss), never as a
stop. A slot whose car number or class changes (a slot handed on online) starts a
fresh book, in Stints too (both use `other_car()`); a stop of the old car still
waiting for its final verdict keeps the readings it had but drops its exit fuel
(`fuel_after` null, `final_from_exit` true: the fill is estimated and the
learning to come is to skip it), and `_finished()` only updates the book that
holds the stop. A
resumed file's entry for a slot whose number does not match (LMU's slot ID
before the standings give the real number) is kept in `_restore` in both, and
tried again when the slot's number changes; a slot handed on within the file
gives back only the stops of the car that held it last. The record is final 3 s after the exit and then written to
the stops file; names are never kept (the driver key is a salted hash held in
memory only). `boxed_for_tyres()` (the likely fill, a dent repair, a swap and a
penalty seen in the box; a damage line with no dent count, or contact with the
dents not shown, waits for the verdict; iRacing's own rule) and `reacted()` (the final verdict;
until then the in-box answer) are the cover's tests. `start(..., cars)`
resumes a stops file by its session start, or for a paused offline race by an
earlier start with the same race, a field that fits (`_same_field()`) and the
file last written after the start as worked out now, after
closing off a half-written last line (`_ends_line()`). The verdict rules are in
[STRATEGY.md](STRATEGY.md#every-cars-stops). A visit Stints marks `unseen` (the
car standing in its box when first seen in the pit lane, and seen standing
there for `DRIVE_THROUGH_S`, 1 s, or more) is not a stop: it is
not put in `stops`, not written to the file and not numbered, and is kept only
as the car's `last_visit`, with the verdict "partial" and no lane time. The
player's own such visit was once written down as a witnessed stop with a 13 s
pit lane (Barcelona, 18 December 2026).

### results_xml.py

Le Mans Ultimate's own results file, read after each race and never written.
`find_folder()` takes the `lmu_results_dir` setting (the Results folder or the
game's folder), else the running `Le Mans Ultimate.exe`'s path (asked for with
PROCESS_QUERY_LIMITED_INFORMATION), else Steam's libraries (the registry read
only, then `libraryfolders.vdf`), preferring the library whose Results folder
holds race files. A folder found automatically stays in memory; only the
setting is in `settings.json`, and nothing shows the path.

`Watcher` keeps the pending list (`logs\pending-results.json`): the App adds
`Engineer.results_entry()` (the lap log's stamp, track, class, session start,
race length, the player's lap times and the stops file's own name, which after
a restart mid-race is a resumed older one; LMU races only) at the flag + 60 s,
at a session change and when the game goes away; the same stamp updates its
laps, length and stops file (`updated`, the time of that update, is kept too;
`added`, the first, counts the 7 days). `App._queue_results()` runs on every pass while the app waits, so it
builds the entry only when the race has new laps, or once more when the player
leaves the race (`left`: a session change or the game gone), which passes
`touch=True` to `Watcher.add()` so the leaving's time is saved as `updated`
even with the same laps (LMU can write the file then, hours after the flag if
the race sat on its results screen). The Watcher remembers
every race checked or given up on (`done` in the same file, 8 days) and never
adds it again. Its thread
(`results-check`, below) runs `check()` every 10 s, refused while
`updater.game_running()` or `App.session_live()` says so; the reading is done
outside the list's lock, so the polling loop (`add()`, `summary()`) never waits
on it. While the game runs the thread only looks for the folder through its
path. Each candidate file (a race file written from 2 minutes before the
session began to 6 hours after the race's end, or after the entry's `updated`
if that is later: the session start is taken once and a paused offline race
does not move it, but the App's update at the flag + 60 s, and the one when the
player leaves the session or the game goes (even with no new laps), come after
any pause or time on the results screen; `file_window()`) is read once per entry while
its size and time stay the same (memory only), marked before it is read, so a
file that fails in any way is not read again; one entry's failure never loses
the rest of the pass. Entries older than 7 days go with "Results file not
found". A damaged `pending-results.json` (wrong types) is dropped, never
stopping the app.

`read_results()` refuses a file over 64 MB, one changed in the last 3 s or
while it was read; `parse_bytes()` takes out exactly rFactor's own internal DTD
(every real file starts with `<!DOCTYPE rF [<!ENTITY rFEnt "rFactor Entity">]>`),
refuses any other DOCTYPE or ENTITY, cuts junk after `</rFactorXML>`, and builds
the tree with expat and handlers of its own that refuse a DTD, entity
declarations and outside entities (parameter entities never parsed), dropping
the chat, scoring, sector and track-limit lines as it reads. A parse error is
`NotReady`. `parse()` returns the race with no names: names are used only
while reading, to tie the stream's penalty, driver-change and contact lines to
cars (and slot ids to cars, for pairing). A lap written `--.----` takes its
time from the next lap's `et` (marked `t_from_et`); wear of 0.000 on all four
wheels is not known; online (`ServerName`) every car says `isPlayer` 1, so
`isPlayer` is ignored there and `_write()` marks the matched car the player's.
`match()` picks the file and our car by lap times, lap by lap (at least 5
logged laps, 80% within 0.01 s of the same car's lap of the same number, one
offset of -1, 0 or +1 per car, every other car at most 40%; laps with a time
worked out are left out), the track by venue or course, the session start as
tie-breaker. `extract()` gives each car's stops: the in-lap is the lap with
`pit="1"` (a first lap flagged with no time written is a pit-lane start,
unless a penalty was served before the end of lap 2), the loss is in-lap + out-lap - 2 x a local
reference (3 clean laps either side), the fill from the fuel before the in-lap
and after the out-lap plus 2 x the median used, tyres per wheel from the wear
(the newer of the in-lap's and out-lap's readings) rising more than
`stopwatch.WEAR_RISE`, or the compound; `yellow_windows()` finds spans where
the whole field was slow (Le Mans Ultimate has no full-course yellow of its
own: a pile-up everyone slowed for, or a league's own run by hand) from the field's laps against their own medians (over 1.15 x in a span
of one median lap). `check()` pairs each live stop of the stops file with the
file's stop of the same car (by number, then class, then slot) within a lap and
says per fact agreed, differed (and how) or not known; a penalty seen on both
sides agrees unless both kinds are known and differ. With fuel hidden
(ClientFuelVisible 2) the fill and the wear-based tyre count are not known; the
stop laps, the time lost, the compounds, driver changes and penalties are still
compared. The result
goes to `logs\<track>\<stamp>-results.json`, a `"check"` line is added to the
stops file, and `summary()` is `state["stops"]["check"]`. `samples()` shapes the
clean stops per class for pitbook.py, each with its contacts
and largest force; a stop after contact losing over 60 s more than its class's
median goes to repair only.

### pitbook.py

The stand book: what a pit stop costs, per game and class, learnt from the
stops the game wrote down in its results files and from the stops timed live.
Standard library only; it imports `stopwatch` and `stoptime`. Nothing in it is
a guess, and it never keeps a driver's or team's name or a path.

**What it keeps** (`logs\stand-book.json`, one writer: the app, through `Book`).
Crew timings, class-wide (a crew works the same at every track): a whole fill,
four tyres, two tyres, a driver swap, a repair, and the fixed part of a stand
(`base`). Per track, once it has 5 stops that fit: the fixed part of a stop there
and, where drive-throughs or live stand times split it, the pit lane on its own.
Stint lengths per track and class, each with the race's length. Every stop is
tagged `"ai"`, `"online"` or `"own"`; once a class has 5 online or own stops
they are fitted on their own (an AI crew is much quicker at tyres), and the AI's
figures are kept beside to compare. Yellow-flag stops, second visits, garage
visits, a car's last stop and stops with a penalty never reach the sums.

**The sums** (`fit()`): a stop's loss is the track's fixed part, a rate times
the fill, and the tyres. A quantile line through the lower middle of the stops
first (a stop only ever goes wrong slowly), the stops near the densest half
kept, then least squares on those. A figure is fitted only when the stops can
show it (fills far enough apart; stops with and without tyres), else it is held
at the game's own pit figure or the assumed one. Each figure carries `n`, `se`
(its give or take) and `sure`: `"high"` (20 or more stops and a small give or
take), `"medium"` (5 or more) or `"low"`. Only medium and high are used; below
that today's figures stay. The figures in the file are worked out again when the
sums change (`FIGURES_VERSION`, now 6).

**Tyre rules and limits.** The four-tyre time is never raised by what two tyres
take. Against a learnt four, two tyres take their own time only while it is the
shorter, else 0.45 of the four. Where no four-tyre time is learnt (only the
assumed 18 s or the game's own), two tyres keep the time the stops gave even if
it is longer than that four. A tyre time that too few stops show (fewer than 5
on the smaller side) is never shown as learnt; one kept beside a track's fixed
part on few stops gets a wider give or take. At a track where every stop took
four tyres, a stop with no tyres can read long until a no-tyre stop is seen
there.

**How it is wired.** `App.book` is one `Book` for the whole run (None with logs
off). After a Le Mans Ultimate race is checked (results_xml.py), the results
Watcher's thread calls `_learn_race`: `Book.learn()` with the race's samples,
and the race's pit lane samples go to an inbox. On the update loop's thread
`App._book_tick()` hands them to `Engineer.learn_lanes()` (the track file's
`LaneBook`) and saves the book when it has changed, never while a session is
live. The Engineer reads a frozen `View` of the book per game and track
(`_book_now`), made again only with no plan locked and no car in the pit lane,
so nothing changes under a stop or a locked plan. It feeds: the stop verdicts'
model (`stops.models`, `from` `"learnt"`), a rival's expected stand and whole
stop at this track, the pit lane (`pit_lane_loss_source` `"learnt"`), stops
left from stint lengths (`stops.cars[...].stops_left`), and a short block
(`pit_book`, from `prompt_block()`, at most 1200 bytes, car numbers only) in
the race summary sent with each plan check and with Ask Bernie's question.
`View.summary()` is `state["stops"]["learnt"]`. The Race Day Brief reads the
file on its own, read only (`tyre_times(folder, game, cls)`: the class's
two-tyre time when it is sure, medium or high, and the four-tyre time beside
it, else None; a missing or damaged file is None and never put aside), for the
plans' box time for one or two tyres (`raceday.two_tyre_s`).

**Learn from past races** (`Backfill`). Reads the results files already on this
PC, one file at a time, at low priority, on a thread of its own; a file learnt
from is never read again. It only runs with no game running and no session
live, and stops when a game starts. Started from `POST /api/stops/backfill` (the
Setup page, or the start window, which then polls `GET /api/stops/backfill`),
or once on its own for a book that has never had a pass: about 20 s after
start-up, as soon as no game runs. `status()` is what the API and
`stops.learnt.backfill` show.

**The file.** Versioned, written to a temporary file and moved into place, and
loading never raises: a row of the wrong shape is dropped alone, and a file that
cannot be used at all is put aside as `stand-book.bad.json` and a new book
begun. One from a newer version is read as far as it can be and never written
over. A write that fails is tried again later. One lock guards the book and is
held only for a copy, so the update loop never waits on a fit or on the disk.

### undercut.py

Plain sums, no state but `Stints`. `fit_fade()` fits a Theil-Sen line to clean
laps against tyre age, with the fuel on board taken out, and gives its standard
error; it needs 5 laps (8 to offer). `fuel_effect()` measures the lap time per
litre when a stop added fuel without new tyres, else the 0.02 s default stands.
`Stints` records each car's stop laps, the time each stood, whether it kept its
tyres (from the stop's final verdict, `apply_tyres()`: pending until then, and
`age_known` false when the verdict cannot tell), and its clean laps since its
last new set; it hands each pit visit (lane entry, box, exit, the scoring step,
full-course yellow, local yellow, garage) to stopwatch.py (`take_visits()`).
A car standing in its box in the update it is first seen in the pit lane
(`rejoin.entry_seen()` false: standing, or watched on the track for under 2 s
first) is marked `unseen`: the stint ends and the visit is partial and
counted, but it has no stand, its tyres are not known, it is never a
drive-through and `lengths()`, `between()` and `first_stop()` skip it. That
holds only if it was seen standing in the pits for `DRIVE_THROUGH_S` (1 s) or
more, first to last standing update. Seen for less (one update "in the pits at
0 mph", as iRacing gives for a car that drops out of the session for a
moment), `_left` takes the stop off again, hands the visit over as partial and
not counted, and leaves the stint, the tyre age and the pace laps as they
were. A visit's "yellow" is a
local one whenever no full-course yellow is out, three lit sectors included; `class_stops()` gathers a
class's (stints between two stops only; the player's own stops and stops under
a full-course yellow left out); `rival_stop()` gives the `RivalStop` model (due
lap, the range seen, where it came from, the stand): its stints (an only stint
much shorter than the player's tank is an early stop, no guide), else the
class's, else earlier races (`check_history()` drops those later than a tank
goes), else not known, never the player's plan. `project_gap()` and
`undercut_gain()` are the two sides of the offer rule; `gain_se()` and `t90()`
give the range shown. The rules are in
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
  drying, a new crossover call). A flag change counts only in a game that has
  full-course yellows (`model.has_full_course_yellow`: iRacing), or when it is
  the finish flag: in Le Mans Ultimate and the demo race a yellow is local and
  changes nothing in the plans, so asking "what now?" the moment one came out
  only invited an answer about the yellow. Claude is given the game's forecast
  (the race picture's `forecast`, and the live plans with their marks), told it
  is a chance and never on its own a reason for wets (the Race Day Brief's check
  before the race still has the start's mark taken out and is told there is
  none), and told that a
  change of tyres is already in the plans. Claude may only choose between the
  calculated plans and explain why; it never changes the numbers. Its answer is
  shown only while the plans' stop laps are unchanged, else the calculated pick
  is shown.
- **The re-check after a hit** (`request(reason, incident)`, called by the
  Engineer's `_hit_closed`): one pending slot, `(reason, incident n)`. It is
  never overwritten by the lap triggers and never lost while a call runs; a
  newer request replaces one not yet sent (keeping its incident number if the
  newer one has none). It is ignored with no Claude link, so the pages never
  show "re-checking" with nothing to send it. `maybe_ask` sends it ahead of
  the ordinary triggers as soon as no call is running and `URGENT_GAP_S` (5 s;
  `min(URGENT_GAP_S, min_interval_s)`) after the last call started, even with
  the plans unchanged or refused before, with the reason as the trigger; the
  ordinary trigger of that moment counts as answered too. Ordinary triggers keep
  the 20 s rule. With fewer than two plans it is dropped. If the plans moved
  while a re-check ran, its answer is stale on arrival, so it is queued again
  for the same incident, at most once per incident (`_requeued`; attached to an
  ordinary request already waiting, or covered by a newer incident's). A
  re-check that fails is not retried as urgent. `drop_pending()` forgets one
  not yet sent (the session is over); one already running finishes but is not
  sent again. `new_session()`, called by `App._new_engineer`, forgets the last
  session's re-check (waiting or running), its answer and plan signature, the
  last trigger and `checked_incident`, and bumps the generation number, so an
  answer still on its way is dropped: incident numbers never mix between
  sessions. Claude's answer carries `trigger` and `incident` (the n it
  re-checked, or None); every call, the calculated one too, carries
  `rechecking` (the incident whose re-check waits or runs, else None) and
  `checked_incident` (the highest incident Claude has answered this session,
  kept when that answer goes stale or a later one replaces it). The system
  prompt has a paragraph on `race.incident` and `race.damage` (see
  [STRATEGY.md](STRATEGY.md#your-own-spin-contact-or-tyre-hit)) and asks for
  stop headlines worded "Box ...", never "Pit ..."; the answer schema is
  unchanged.
- **Yellow flags.** The summary carries `full_course_yellow` (true, false, or
  null where the game has none: Le Mans Ultimate and the demo race), and the
  system prompt has a paragraph saying what it means: a stop is cheap only
  while it is true; lit sectors are local yellows that slow nobody, all three
  included; with null, never plan for or mention a full-course yellow, a
  safety car, a caution or a cheap stop under a yellow. Telling was not
  enough: a Le Mans Ultimate race still showed "Switch if: a yellow flag near
  lap 30 would make an early cheap stop worth taking". So with null the answer
  is checked too (`no_yellow_words()`, with `names_neutralisation()`). There
  any yellow at all counts, and so do a safety car, a pace car, a VSC, a
  caution, a neutralised race, a slow zone and Code 60. A headline with one
  is refused, and so is an answer whose recommended plan has one in its
  reason: the pick itself rests on it, and with no plan locked the countdown
  and the spoken box call follow the pick, so blanking the reason alone left
  "Box this lap" up for a stop chosen because "the yellow makes this stop
  cheap". The calculated pick is shown instead. A `watch` line with one is
  blanked, and so is the reason of a plan that was not picked. iRacing's
  answers are not touched.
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
- **What the calls cost.** `Strategist(costs=apicost.Book(...))`: every answer
  `create()` returns, in the plan picker's `_ask()` and in `ask_once()` (Ask
  Bernie, the rain check, the Race Day Brief's check), goes to
  `Book.record()` before anything else is done with it, refusals too; a call
  that raises has no answer and is not counted.
  `apicost.usage_of()` reads `usage` (`input_tokens`, `output_tokens`,
  `cache_read_input_tokens`, `cache_creation_input_tokens` with its 5-minute
  and 1-hour split), one entry per attempt from `usage.iterations` when the
  refusal fallback ran (the top-level `usage` is only the last attempt), and
  `cost_of()` prices each at its model's rates in `PRICES` (US dollars per
  million tokens, Anthropic's list prices when it was built: Claude Opus 5.5
  $4 input, $20 output, $0.20 cache reads, $5 a 5-minute cache write; a
  1-hour write twice the input; Claude Haiku 5.5's long-prompt rate over 100K
  tokens). A declined attempt is billed as any other, except one declined
  before any output in a category Anthropic does not bill (`NOT_BILLED`:
  `cyber`, `cryptanalysis`, `general_harms` or none, from `stop_details` or the
  `fallback` block after it; a category not given counts as billed), which
  costs nothing. A model not in the table is counted with no cost and marked
  `unpriced`. The record, `logs\api-costs.json`, is
  `{"version", "since", "total": {"calls", "usd", "unpriced"}, "sessions":
  [{"id", "started", "last", "calls", "usd", "unpriced", "input_tokens",
  "output_tokens", "cache_read_tokens", "cache_write_tokens"}]}`, the last
  100 sessions kept: numbers and times only, never the key, the prompt or the
  answer. A `Book` is one session; each record reads the file, adds the call
  and writes it whole (a temporary file put in its place), under a lock per
  file in the process and a lock file beside it for the other process (the
  race engineer and the start window's Race Day Brief link), taken over after
  10 s if a program stopped while holding it. A write that fails, or a record
  that is there but cannot be read just now (`read(strict=True)`), is kept and
  written with the next call, never started again over it; nothing in it ever raises into a call. The app
  gives its own link a `Book` in its logs folder (`App`, when it made the
  link and the Claude link is on); a link handed in counts nothing. There is
  no cap: it only counts. Nothing about it is in `/api/state`, `/api/health`,
  `/api/claude` or any page, and nothing reads it but the start window.

### bernie.py

Ask Bernie. `App.ask_bernie()` (server.py: the backtick key through
`key_action("ask")`, and `POST /api/bernie {"action": "ask"}`) says
`CHECKING_WORDS`, "We are checking.", at once and calls `AskBernie.press()`,
which returns `"ask"` (a new check: phase `checking`), `"lock"` (a plan is on
offer: `App.lock_bernie()`), `"ignored"` (checking already) or `"off"` (the
switch is off: nothing is said). The rest happens on the polling thread:
`App._bernie_tick()`, after the pit and radio calls of each update, calls
`AskBernie.tick(engineer)`. Its first tick works the app's own plan out:
`Engineer.ask_plan()` runs `plans.follow_plan()` on the latest update's live
numbers (`Engineer._ask_ctx`, the same `race` dict the plans were built from)
with the stop at the end of next lap (this lap when the car cannot reach the
next), keeping the tyres and with new ones, and `calc_plan()` takes the quicker
one that does not run a set past the wear limit, walks the stops for the rejoin
(`Engineer._walk()`), and adds `plan["ask"]`: the box lap and words, the litres
or the energy and ratio (with `energy_laps` and, on a fuel-ratio car,
`fuel_after_l`, so `plan_words()` says the fuel as the box calls do, through
`pitcalls.fuel_words()`), the corners and compound, the damage, the repair, the
stop time (`est_stop_s`: the pit lane loss, the stand and the repair) split
into `lane_s` and `stand_s`, the rejoin with the cars and gaps either side, the
stops after it and the comparison with the plan in force (the locked plan by
its key, else the recommended one; a locked plan that is not A, B or C, such
as an earlier Ask Bernie, the undercut or the cover, by its race time as
`Engineer._guide()` follows it now, `Engineer._locked_cost`), and for
`validate()` the room in the tank at the stop (`space_l`: the capacity less
the fuel left after the first stop's `in_laps`), the cars in the race or class
(`field`) and the last lap a later stop can be on. In the pit lane, or with no
plan to make (no burn figure, the car cannot reach the stop), it says why and
goes idle.

When `claude_usable()` (the strategist on, a client, a credential and state
`ready` or `failed`: a link whose last call failed is tried again, with
`FALLBACK_WORDS` if it fails again), the tick starts a thread (`ask-bernie`) that calls
`Strategist.ask_once(SYSTEM, SCHEMA, Engineer.ask_payload(plan), timeout_s=20)`:
the same model (`strategist.MODEL`), effort, server-side refusal fallback and
structured output as the plan picker's calls (`request_params()` with this
prompt and answer shape), with a per-request timeout. The payload is the plan
picker's race summary with the pace (the last lap, the average of the last
five and the race pace, `race_pace_s`), the class cars within four places (each
with its `pace_s`), the class leader (`class_leader`) and the class pace
(`class_pace`, with the leader's), the tyre fade, the rival stops, the
pit timing and window, the damage, penalties, track limits, the team and its
rules, the weather and the time and laps left, the app's own plan for the stop
and the plan in force (with its race time). Claude makes the call and the app
does the sums: `SCHEMA` asks for its choices only (`fuel_l`, `energy_to_pct`,
`corners`, `compound`, `repair`, `next_stop_lap`) with a `headline` and a short
`reason`, never a stop time, a rejoin or a comparison. On the same tick, before
the thread starts, `Engineer.ask_sums(plan)` gives the app's own sums for any
choices (`bernie.app_sums()`), closed over that update's `race` dict, its rejoin
field (`Engineer._rejoin_ctx`) and the stop's walk pace, so they can run on the
`ask-bernie` thread (none of it changes after the update). `validate()` checks
the answer (the choices there; fuel from 0 to the room in the tank at the
stop, energy 0 to 100, corners from FL, FR, RL, RR, a next stop after this one
and by the finish; any stop time, rejoin or comparison in it is ignored) and
makes a copy of the app's plan with Claude's choices. Choices that are the
app's own (`same_choices()`) keep the app's figures unchanged. Any other
choices go through the sums: `app_sums()` walks the race twice with
`plans.fixed_plan()` from the box lap (`first_fill`: the first stop takes
exactly that fill or energy; `free_after`: after Claude's next stop the race is
walked on as `build_plans()` walks it), once with the app's own choices and
once with Claude's, and the stop time is the app's plus the difference of the
two walks' first stops, the race time against the plan in force the app's
comparison plus the difference of their race times; the car is out that much
later or sooner, and the rejoin is `Field.rejoin()` at that moment (its `lo`
and `hi` kept, the cars due to stop counted), so a longer fill is a later
place by the same sum as the app's own plan. With another kind of tyre than
the app's at this stop the race on the other kind is not in these sums, and
the comparison is the stop's difference alone. A fill that does not reach
Claude's next stop (or the finish, when it gives none) is a `ValueError`, and
so is a choice of its own with no sums to work it out (an engineer without
`ask_sums()`). `take_set` for the lock carries the app's stop time for Claude's
choices as `est_stop_s`. A timeout of `ask_once()`'s own (the SDK's
`APITimeoutError`) does not mark the link as failing: Ask Bernie has given up on
it by then. Later ticks look for the
answer: `answered` is said, `failed` (an `AskError`, a `ValueError` from
`validate()`, anything else by its class name) or no answer after `wait_s`
(20 s by the tick's own clock) gives the app's own plan after
`FALLBACK_WORDS`. Only one of the two is ever said: a late answer finds its job
gone and is dropped. The prompt says Le Mans Ultimate has no safety car and no
full-course yellow, and what `race.full_course_yellow` means; where it is null,
an answer whose headline names one, or any yellow at all
(`strategist.names_neutralisation(..., any_yellow=True)` on
`plan["ask"]["headline"]`, where `validate()` puts it), is
refused as a `ValueError`, because the headline is read out. (The check first
read `plan["headline"]`, which is never there, so it refused nothing.)

`_finish()` makes the words (`plan_words()`, with "Box", never "Pit", then
`LOCK_PROMPT`) and the offer (phase `offered`). The box words are worked out
again on the lap in progress (`Engineer.ask_lap()`, `_on_lap()`): "Box next lap"
becomes "Box this lap" once the line is crossed; so are the lock's words and the
state's `bernie.plan`. The pages' line for the plan is `bernie.plan.head`
(`head_words()`): the box words first, then Claude's headline when it adds
something, with its own word on when to box ("Box next lap", worked out when
Claude was asked) taken out, so the pages never say "Box next lap" while the
voice and the lock say "Box this lap". A plan whose box lap went by before it was said (an
event `recheck`) is worked out again once from the lap in progress, in a new
job (a late answer to the old one is dropped); twice, `MISSED_WORDS` is said
and nothing is offered. An answer that no longer fits: when the first tick works
the plan out it keeps `Engineer.ask_situation()` (the car in the pit lane, its
pit stops, the damage level, the repair seconds, the tyres punctured, the wheels
or the bodywork off), and every tick while Claude answers compares the car now
with it (`situation_changes()`: in the pit lane, a stop made, the level up, the
repair `REPAIR_RISE_S` (1 s) or more up, a new puncture, a part newly off; none
with either not known). With any change once the answer is ready (Claude's, a
failed call or 20 s up), `_again()` drops it (an event `changed`, its `source`
the answer dropped, `changes` what changed, `claude_why` why Claude gave none) and works the app's own plan out
again on this update (`ask_in_pit()`, `ask_plan()`), said as `calculated` with
no `FALLBACK_WORDS` (they are for a failed Claude call only) and `why`
`CHANGED_WHY`; in the pit lane `IN_PIT_WORDS`. A lock after the box lap has gone by locks nothing (an
event `missed`; `App.lock_bernie()` says `MISSED_WORDS`). `App._bernie_tick()` logs the
answer, gives the line its call number before handing it to the voice
(`AskBernie.said(cid, ok)`), and the voice's terminal report for that number
(`done`, `interrupted`, `dropped`, `error`, through `App._voice_event()`) starts
the 15 s (`LOCK_WINDOW_S`); with the voice off they start at once, and never
later than `SAY_MAX_S` (60 s) after the line was handed over. A press or
`POST /api/bernie {"action": "lock"}` in that time takes the plan (`lock()`)
and `App.lock_bernie()` locks it through `Engineer.select_plan("Q", plan)` like
any plan: the guide, the countdown and the box call follow it (key `"ask"`,
name "Bernie's plan"; after the stop it runs on as "Run long"). A Claude plan's
`take_set` (litres or energy, the corners, the kind of tyre, the repair, the
stop time) is laid on the locked plan's first stop while its lap is the one
locked (`bernie.take_stop()`), so the box call says Claude's take
(`pitcalls.take_words()` names some corners and the repair) and both pages'
`takeText()` show it ("Left Mediums. Keep Rights", "No repair", the main page's
"about 48 s"). With Claude's own energy target on a fuel-ratio car, the take's
laps and litres are worked out again for it (`bernie.refill()`), so "Energy to
80 percent, 24 laps. Fuel ratio 0.82. 66 litres." are that energy's figures.
The kind of tyre is the one said (`tyre_words()`): `compound_change` true with
Claude's kind only when it changes all four corners to a kind it names, else
false, whatever the plan as followed now fits at that stop, so "Keep These
Tyres" is never "All New Wets" at the box and Claude's wets are ("All New
Wets"); the
game's name for a kind the plan did not fit comes from
`TyreTracker.compound_names`. Not
locked in time, the offer lapses (`_lapse()`, an event for the radio log) and
nothing is said. Every step is a radio log line with no call (`"event":
"bernie"`, `what` `ask`, `ignored`, `reworded` (what of Claude's words was
dropped, below), `answer` with `source` and the figures, `quiet` (how long the
routine calls waited while it answered, `held_s`, and why it ended, `ended`:
the update loop's step 8), `recheck`, `changed` (an answer that no longer fits,
above), `lock`, `missed`, `lapse` or `switch`),
listed by `tools/radio_log.py`.

Claude's words are checked last in `validate()` (its `context`: the payload
Claude was sent, `dropped`: a list it fills), on the plan as it will be shown:
`claudewords.facts(plan, context)` gathers the plan's own figures by kind (the
rejoin's places from `lo` to `hi`, the cars either side and their gaps, the stop,
stand, lane and repair seconds and the comparison's, the litres, the energy, the
ratio, the stop laps and the laps between them, the stops after) and the race
picture's by their keys (never `calculated`, `current_plan` or `plans`: not the
plan shown). `problems(text, facts, headline=...)` reads one sentence with its
numbers in words made digits (`spoken()`: each marked, so a word like "one" is
never a figure by itself), finds each figure by its unit or its words ("P4",
"in third", "lap 32", "28 laps", "#12", "car 12", "50 litres", "24%", "2.4
seconds", "ratio 0.81", "one more stop", "the last stop") and checks it against
its own kind, with rounding to its last digit, or to a round 5 or 10, and
"about", "under" and "over" read as such ("under 30 seconds" is a figure from
about half of 30 up to it, never any below it). The headline, and a sentence about the
rejoin or the stop itself (`REJOIN`), take places and seconds from the plan
only. A digit with no unit must be one of the figures. The directions (box or
stay out, "Pit" in a headline, ahead or behind for the two cars at the rejoin,
places gained or lost against the place now, quicker or slower than the plan in
force when it is 3 s or more apart) and the tyres (the corners changed or kept
by the last verb before them, or a headline's; "new tyres" or "fresh Mediums" as
all four only when the clause names no corner, side or count of its own; corners
said as not needed as kept, and "not all four" as no claim on the corners unless
the plan changes all four; the kind fitted) come after; a clause about later
("next stop", "if", "may") is not read for tyres.
`keep_sentences()` drops each sentence of the reason with a problem; a headline
with one gives way to `app_headline()` (`headline_by` `"app"`: `head_words()`
then shows the box words alone and `_on_lap()` works it out again on the lap in
progress). `AskBernie._ask_claude()` puts what was dropped in a `reworded`
event (`dropped`: `{"part", "words", "why"}`) when the answer is taken.

The switch: `AskBernie.on`, from `--ask-bernie`, else `saved_ask()` (the
top-level `"ask_bernie"` in `settings.json`, else the start window's), else on.
`POST /api/bernie {"on": ...}` sets it and `save_ask()` keeps it (top level, and
in the start window's `"launcher"` entry when there is one). `key_tick()` is the
"Key loaded" tick from `strategist.info()`: `ok`, `failing`, `none` or `off`
(also for Claude's package missing, `not_installed` or `not_included`: "Claude
not installed", "Claude not in this build", as the strategist drops the
credential then), never any part of the key; the state's `claude.tick`, `bernie.key` and
`/api/health`'s `claude_key` carry it. A new session (`App._new_engineer()`)
resets it.

With the race plan followed and nothing locked (`Engineer._base_cost`, the race
time `_base_guide()` gives the plan as it follows it now), `calc_plan(race_plan=)`
compares with "your race plan, <name>". `plan["ask"]` carries `tyre_kinds` and
`tyre_list` (`car_tyres()`: the game's compound list, a GT3 with none Medium and
Wet), and `validate()` refuses a compound of a kind the car lacks, a headline that
names one (`missing_tyre()`: inters, softs, hards and the rest), and a set of
corners the calls cannot say (`CORNER_SETS`: all four, none, a pair front, rear,
left or right, or one), so the take is always said in `pitcalls.tyre_words()`'s
fixed words.

### claudecheck.py

Claude in the rain and the Race Day Brief's check (the Race Day Brief plan's
phase 12 and section 8's decisions 3 and 4). Two parts, both only with the
Claude link up, both told never to change a figure of the app's own.

`check_plans(strategist, result, race, row)`: the Race Day Brief's **Ask Bernie
to check these plans** (step 3). One `Strategist.ask_once(CHECK_SYSTEM,
CHECK_SCHEMA, check_payload(...), 60 s)` with the plans shown (their letters,
loads, stops, each corner's tread as % left, `tyres_left_pct`, at each stop and
the flag: never the % worn the sums keep, and tyres), the race, the practice row
(the figures, the track temperature, when it was measured) and the tyres the
car has. The prompt says the limit is 25 percent left and asks for any tyre
figure as percent left. `check_answer()` (and `check_rain()`) say any "% worn"
in Claude's words as left (`tyreleft.worn_to_left`), as `strategist.tyres_as_left()`
does for the in-race pick and `bernie.validate()` for Ask Bernie's headline. `check_answer()` takes a pick only of a plan shown, with a why that
names no tyre the car lacks and (outside iRacing) no yellow; the watch and other
lines are blanked when they do. The words (`check_words()`) are shown in the
dialog only: the plans are never changed. A failure gives `CHECK_FAIL_WORDS`, no
link `NO_LINK_WORDS`. The dialog's link comes from the start window
(`launcher.brief_link()`: a `Strategist(enabled=True, store=claude_key.default_store())`,
its calls counted into `logs\api-costs.json` as a session of their own (`apicost.Book`), when the "Ask Claude to pick between the plans" tick was on as the dialog opened,
made on the worker thread only when the button is pressed).

`RainCheck`, owned by the `Engineer` (`Engineer.rain`). Each update
`Engineer._rain_tick()` reads `wet_now()` (raining, or the track at
`TRACK_WET_FROM` or wetter) and asks `RainCheck.due(lap, wet)`: `"wet"` when it
turns wet, `"laps"` every 5 laps after the last check while wet, `"press"`
after an Ask Bernie press in the wet (`App.ask_bernie()` calls `rain.press()`),
`"dry"` once when it has dried after a check; never more than one at a time and
only when `usable()` (the strategist on, a client and a credential), a race
plan is followed in a race, and the race is not over. The question
(`_rain_payload()`: the race summary with the race plan, its stops and tyres,
the laps, the weather, the tyres the car has) goes on a thread (`rain-check`,
`RAIN_WAIT_S` 30 s); `poll()` takes the answer on the polling thread and
`check_rain()` validates it (stops in order, after the lap under way, before the
finish, at most the plan's stops still to make plus two, and never more than
`BASELINE_MAX_STOPS`; tyres `new`, `keep` or `auto`; no tyre
the car lacks, no yellow where the game has none). `_base_guide()` then applies
it (`_rain_apply()`) through the race plan's own `fixed_plan()` sums as any
other change: a plan that does not work is refused ("Bernie's change did not
work out: plan kept."), one that does is taken up with `RAIN_WHY` as its reason
and `by_claude` set, so the "fewer stops" drop does not undo it straight away.
`swing` ("wetter" or "drying") sets `swing_words` once per new swing, said by
`pitcalls` as `rain_swing` with the compound's own name (`kind_noun()`); an
answer with no swing between does not make the same swing new again (one
shower, one line), only the check once it has dried ends the spell. An answer
for a plan that is gone (a stop missed) is `"dropped"` with nothing on Main,
and so is an older answer still held when a newer one comes. In words, a dry
compound counts as a tyre only as one ("Softs", "hard tyres"): "push hard"
or "inter-class traffic" names no tyre. The
state's `rain_check` (`RainCheck.state()`) carries the last outcome and
Main's note; `App._bernie_tick()` writes `take_events()` to the radio log.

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
double-click file, `Set up Claude link.bat`, which the download's folder and
the project folder both have, so the words are the same either way. `scrub()` takes any key out of text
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
only. Its **Race Day Brief** button (beside Start and Restart, never greyed)
opens `briefwindow.open_dialog()` on `logs` beside the project, with the
Tyre sets box as it is now; a second press brings the open one to the front,
and closing the start window closes it. The pure parts are separate from the window, so the tests use them without
a screen: `load()`/`save()` keep its settings in `settings.json` under
`"launcher"` (the voice stays the `"voice"` entry the Setup page saves, through
`voice.save_voice()`, so the two agree); `check()` gives plain-words problems;
`results_words()` and `results_problem()` give the **LMU results folder** row's words and
check (the folder itself is saved with `results_xml.save_dir()`, top-level
`lmu_results_dir`; `find_results()` is the stand-in the tests replace);
`arguments()` builds `run.py`'s options (the Demo race box's "Spin on lap",
`sim_spin`, becomes `--demo-spin` for the demo race only; `check()` tests it
with `simulator.parse_spins()`, imported only when the field is filled).
`Engine` runs `run.py` as a process
with no console window (`python.exe -u`, even when the window runs under
`pythonw.exe`; in the download `RaceEngineer.exe --server`, from `command()`),
with `updater.child_env()` (never the updater's one-run markers) plus
`RACE_ENGINEER_START_WINDOW=1`, reads what it prints on a thread, and stops it with
`taskkill /T`, so the Piper voice helper it started stops too. The window
checks `/api/health` every 2 seconds for its status line, refuses to start on a
port already in use, and says "press Restart" when the settings differ from
those it started with.

**Mode.** `RUN_MODES` (`"engineer"`: "Race engineer", `"track-guide"`: "Track
guide") is a row of two radio buttons at the top of the right-hand column,
saved as `"mode"` (anything else found there is loaded as `"engineer"`) and
always sent by `arguments()` as `--mode`. While Track guide is chosen
`TRACK_GUIDE_WARNING` shows under the row in a label of its own (never the
note, which Start clears and "Settings changed" fills). That label's line is
always kept, and the two rows are paid for by an output box of 7 lines (10
before) and 2 px less under the note, so the window is no taller.
`status_words()` puts "Track Guide Mode" first while `/api/health`'s `mode`
is `"track-guide"`, and a race engineer started in that mode is not sent the
faster-cars tick live (`voice_now()`: its traffic calls stay off for the
run).

It does everything the main page's set-up panels did, which moved off the
main page (to it, and to `/setup`, for a tablet and the console race engineer).
`build.ps1` packs tkinter and Tcl/Tk, so the download opens it too. In the
download its `Updater` is the one that fetches and installs: the race engineer
it starts sees `RACE_ENGINEER_START_WINDOW=1` and its `Updater.by_window` only
checks when asked and refuses download, install and go back (`BY_WINDOW`), so
two updaters never fetch into one `update\` folder; Install and Go back stop
the race engineer first. `window_words()` turns the updater's "on the Setup
page (/setup)" into "here" for the window's Updates row. The pure parts, tested
without a screen:

- **Live voice.** `running_port()` is the port while the race engineer
  process this window started is running (it does not wait for `/api/health`).
  A change to the voice, speaker, speed or the faster-cars tick is sent 0.5 s
  after the last one (a debounce) by `api_post()` (`POST` to `127.0.0.1` with
  no `Origin`, which the server takes as a script on this PC; an `HTTPError`'s
  JSON body is still read; `OSError`, `ValueError` and
  `http.client.HTTPException` give `None`) with `live_voice_body()`
  (only the keys that changed; `auto` becomes `piper` or `windows`, as the
  page has no `auto`). An answer with `ok` updates the started-with settings,
  so no "press Restart" for those; otherwise the note says why it was not
  taken and that it is used at Restart, and that note (`VOICE_REFUSED`) is not
  replaced by "Settings changed" until a voice is taken or it restarts. Speak
  on/off and every other setting still wait for Restart. The worker thread
  catches everything, so a waiting **Test voice** always comes back.
- **Test voice.** Running: `POST /api/voice {"test": true}` (after any change
  waiting in the debounce). Stopped: `say_test()` on a thread makes its own
  `voice.Speaker` (`find_piper()`, the chosen speaker and speed), waits up to
  15 s for Piper to be ready, says `voice.TEST_LINE` with `say(...,
  urgent=True)`, waits up to 20 s for `free()`, and closes it. It never raises:
  a voice that cannot be made gives "Test voice failed: ..." (and the thread
  catches anything else), so the button always comes back. With
  `RACE_ENGINEER_VOICE_DRYRUN` it writes WAVs instead of playing, as the app
  does.
- **Remove key.** `remove_key()`: running, `POST /api/claude {"remove": true}`
  (the server clears the saved key and its own environment copy); stopped,
  the key store's `remove()` (`claude_key.default_store()`). Either way the window's own `ANTHROPIC_API_KEY` is
  dropped if it is the saved key, so the "Key loaded" tick and the next Start
  agree. It asks first with a yes/no box.
- **Updates.** Its own `updater.Updater` (`argv` and `exit_app` given, so a
  packaged hand-over closes the window). `status()` looks for a running game,
  so it is asked on a worker thread (the answer comes back through the
  window's queue) every `UPDATE_POLL_S` (15 s) and straight after a press, and
  not at all while the race engineer's `/api/health` says `"live": true`
  (`session_live()`: the app's own `App.session_live()`, never a guess from an
  empty `waiting`, which is also empty before the app's first round): the
  buttons go then and the line is `UPDATE_LIVE_LINE`. The answer goes through
  `update_view()`: the line, the buttons that `status()["can"]` allows, in
  `UPDATE_BUTTONS` order (Check now, Not this one, Download, Install and
  restart now, Go back), the card to show (`first_run`, `updated`,
  `rolled_back`, `went_back`, with **OK** calling `update_action(...,
  "ok")`: `set_mode()` for the first-run card, else `dismiss()`), **What's
  new** (the release page) and **Tell us** (only an address under
  `updater.ISSUES_URL`). While a game runs there are no buttons and the line
  says so; the Updater refuses anyway (`gate()`). `update_modes(kind)`:
  tell/off from source, plus "Fetch new versions for me" (`auto`) when
  packaged. **Install and restart now** and **Go back** ask `status()` again
  at the press and go on only with no game and with `can["install"]` (or
  `can["go_back"]`: something ready and the updater not busy), so nothing is
  stopped for nothing; then ask, then stop the race engineer before the
  Updater hands over (`update_do()` gives whether it did). If the Updater
  refuses after all, the race engineer is started again with the same command
  and settings (`start_again()`). **Check now** and **Not this one** are also
  sent to a running race engineer (`update_relay()`: `POST /api/update`
  `{"action": "check"}` or `{"action": "skip", "version": ...}`), because from
  source each Updater keeps its check in memory only, and `/setup` would
  otherwise go on saying the version is out. Its thread stops
  with the window. `set_icon()` gives the window
the race engineer's icon (`web/favicon.ico` on Windows, else `web/favicon.png`). Tk takes any
.ico without a word and shows a blank icon, so `ico_ok()` checks the whole file first (every entry
inside it, each a whole PNG or a bitmap); a missing, cut short or broken .ico falls back to the PNG,
with neither Tk's own icon is left, and the window opens all the same.
Under the keys box, the **Stream Deck** box (`streamdeck.py`): the path a Stream
Deck **System > Open** key should run (`start_key_path()`: `Start race
engineer.bat` from source, `RaceEngineer.exe` when frozen), **Copy path**
(`copy_path()`, Tk's own clipboard; "Copied" shows on the button) and **Open
icons folder** (`open_icons()`, `os.startfile` on `streamdeck\png`, which says
so in the note when the folder is missing), with the steps on one wrapped line
(`start_key_words()`). Its two rows, and the keys box's Ask Bernie row, are paid
for by a shorter output box (10 lines, still growing with the window), so the
window is no taller than before (about 1,165 px at 100% display scale).
The Claude box has the **Ask Bernie** tick (`"ask_bernie"`, passed as
`--ask-bernie on|off`) and the "Key loaded" tick beside **Add or change the
key...**: `key_tick_words()` takes it from a running race engineer's
`/api/health` `claude_key` (which knows a failing link, in red), else from
`key_loaded()` (a key in the environment or saved for the Windows user: green
"✓ Key loaded" or grey "No key"), looked up again when the race engineer is
not running; it never shows the key. Under it, **API Costs**
(`API_COSTS_LABEL`) and one line, `api_costs_words()`: `apicost.words()` of
the record at `API_COSTS` (`logs\api-costs.json`), "Last session: 12 calls,
$0.41 · Total since 1 Dec 2026: 85 calls, $2.93", or "No Claude calls counted
yet". It is read at start and again on each 2 s health poll when the file has
changed (`api_costs_stamp()`: its time, size and file id), so a call shows
within seconds whether the race engineer or the Race Day Brief made it; the
window never writes it. One line at 10 pt, wrapping at `API_COSTS_WRAP` (470
px) rather than widening the column, so the settings column stays no taller
than the status and output column and the window keeps its height.
`brief_link()` gives the Race Day Brief's link a `Book` of its own on the
same record; the dialog keeps one link while it is open, so each opening of
the Race Day Brief (its checks until it is closed) is a session.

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

`Traffic.update(snap, state, profile, voice_free, info_spaced, urgent_busy)` runs before the radio and
the pit calls each update. It works out which classes are faster (`faster_classes`: iRacing's
`CarClassRelSpeed`, this session's best laps, the games' estimated class laps,
then class names), the road gap in seconds to each faster car behind (the
player's lap profile at that car's lap time) and how fast it is closing, and
makes the 5 / 3 / 1 s calls and "Blue flag." (LMU `mFlag` 6, iRacing
`SessionFlags` 0x0020). Its calls are `TrafficCall`s, said at the voice's
traffic level (voice.py: between urgent and info), each with a stale limit and a
tag so a newer step replaces a waiting one. `phrases()` lets Piper make the
calls beforehand (`Speaker.precache`). With `urgent_busy` (`Speaker.urgent_busy()`:
an urgent line being said or waiting, which a traffic call cannot cut off) a
due step or a new blue flag is held, nothing counted as said
(`state["traffic"]["behind_wait"]` `"urgent"`), and made once it is over at the
step of then, if still true. Each call made keeps `undo`, what making it
counted as said; `voice_event(cid, status, why)`, from `App._voice_event`
(only for a line of this session's radio log, `Line.owner`),
notes a call the voice dropped unsaid (not one replaced by a newer call with
its tag), and the next update undoes it (`_rearm`: the step, the blue flag's
showing, the slower cars called) unless a later call has moved on, so it is
said then if still true -- once: the call made for it is marked `retry`
(`_retry_steps`, `_blue_retry`, `_ahead_retry`), and dropped again it is not
rearmed; `self.log` (the radio log, set by the app) gets a `retry` or a `dropped`
line. `App._say` gives a traffic call its radio-log number
(`cid`) for this. It is quiet under a full-course yellow
as `model.full_course_yellow()` gives it (iRacing's caution), never from the
flag: a Le Mans Ultimate yellow does not quieten it.

The slower classes ahead (the idea from CrewChief V4's `MulticlassWarnings`,
in the app's own code): `slower_classes` (each class the player's is faster
than, by `faster_classes` turned round), `_follow_ahead` (the slower cars
within 8 s ahead, never stopped under 11 mph (18 km/h), in the pits or out, the gap at
the player's own lap time) and `_ahead_call`: one call per group (the cars
within 2 s beyond the nearest), as the nearest comes within 3 s and the player
gains 0.05 s a second or more, never under 1.5 s. `_ahead_said` keeps the cars
called until they are no longer followed, so a group is said once. In a race
`class_places` gives the class leader and `_fighting` two of the group within
1 s on the road, on the same lap, next in their class. 45 s between these
calls (15 s with a leader or a fight). It is a `TrafficCall` at the info level
(`priority=INFO`, tag `"slower"`, 1.5 s stale): `update(..., voice_free=)`
makes it only with the voice free, not in the radio's pause after its last
info call (`info_spaced=`, from `Radio.spacing`), not in an update with a
faster car's call or the blue flag, and not while `_crowded` (a car within
radio.CLOSE_S, or radio.PACK_CARS within radio.PACK_S, as the radio's info
calls wait; never a car in the pits or out of the race). The server tells the
radio (`Radio.spoke`) when it goes, so the radio's next info call keeps its
spacing, and an urgent pit call in the same update takes it back
(`hold_back`: the cars count as not called, so it is made again, with the gap
of then, at the next free moment). `state["traffic"]["ahead"]` and
`ahead_wait` show it.

A car of the player's own class about to lap the player (`_lapping`, a race
only: `session_kind` "Race", never `extra["lone_qualify"]`): a car of the class,
running (not in the pits, out or stopped under 11 mph), behind on the road and
`laps_up` 1 or more (`round(race distance ahead + the road fraction behind)`:
the laps it will be up once past, from `laps` and `lap_frac`; 0 for a car on
the player's lap), followed within `RESET_S` behind (`_lap_cars`: first seen, and
whether this approach was called; a car no longer followed starts a new
approach). Once seen there `LAP_UP_SEEN_S` (0.5 s, so a lap count changing at
the line a moment before the fraction is not a lap) and 0.6 to 4 s behind (the
gap as `_gap` gives it for a faster car), it is called once per approach and at
most once per car every `LAP_UP_QUIET_S` (240 s, `_lap_said`): `lapping_words`,
"Class leader behind, car #7, 2 seconds. He's lapping you." for P1 in the class
(`class_places`), else "Car #7 behind, a lap up, 2 seconds. He's lapping you.". A
`TrafficCall` at the traffic level, tag `"lapping"`, 2 s stale. It runs after
`_approach` and `_blue` and is not made in an update that has one of their
calls (`lapping_wait` `"traffic"`: the next update makes it), is held with
`urgent_busy` (`"urgent"`), and has nothing said under `_quiet` (the pit lane,
the start, a full-course yellow, the monitor, the finish) or with the calls off,
nothing counted then either. Its `undo` (`("lapping", id, before, made)`) lets
`_rearm` make it due again once after the voice dropped it (`_lap_retry`).
`state["traffic"]["lapping"]` and `lapping_wait` show it.

### radio.py

`Radio.update(snap, state, lap_log, voice_free)` runs every update before the pit calls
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
- iRacing's tyres at the stop (`_stop_tyres`, `stop_tyre_words`, tag
  `tyre_stop`): a new pit stall reading (`extra["tyre_stall"]` with a new
  `seq`), taken in the pits with a lap or more done and the race not over, is
  held (`_stop_builder`, worded from the reading of the moment it is said, so a
  tyre changed after it is "new") and said once out of the pit lane, within
  `STOP_TYRES_KEEP_S` (120 s) of the reading; the worst front and worst rear as
  % left, the tyres kept on against the class's lines, "New tyres are cold.
  Take care." after a change; on an oval (`extra["oval"]`) the fronts and never
  a cold tyre. A reading seen as the radio starts is not news; one gone (the
  garage) drops it. `state["radio"]["tyres_stop"]` (`stop_tyre_state`) is the
  reading for Main, and the tyre report key adds it.
- Worded when said: a held call is a `_Held` (a `build(ctx)` function, when it
  was made, how long it may wait, its tag, its call number). `build(None)`
  words it from the figures it was made from (its "made" words); at release it
  is run again with `_ctx`, the live figures of this update (the state, its
  `rivals`, the tread, the tyre and track temperatures), and its words are
  those. The facts of its moment are kept in the function: the lap and its
  delta and average (`_lap_builder`), which tyres went under which step and
  what a slide took (`_wear_builder`), the report's steps (`_report_builder`),
  the player's laps of the stint (`_pace_builder`), the temperatures last said
  (`_temps_builder`), the window call (`_window_builder`). No words back: no
  longer true (a gap 1 s or less or another car on that side, the tread up 5 or
  more on a tyre: new tyres, a tyre out of the window, the track within 5 C of
  what was last said, another car ahead), and the call is dropped. Tread is
  never said above the line's figure. A call with a tag in `LIVE_TAGS` goes to
  the voice with `voice.LIVE_STALE_S` (3 s); a retirement with `INFO_STALE_S`.
  The calls are released only with `voice_free`. Releasing one keeps what it
  changes (`RELEASE_STATE`: the wear steps said, the report due, the
  temperatures said, the incident, the spacing) so `hold_back(why)` can undo it
  when an urgent pit call goes in the same update. An incident call waits while
  a newer incident is open. `forget(why)` drops every held call (a new
  session). Every call's events go to `self.log` (radiolog.py): made, held
  (`_Held.why`, once a change), reworded, dropped, retry.
- A call counts as said only once the voice has said it to the end. A released
  call is kept in `_sent` (`unfinished()`) with what releasing it changed the
  first time (`_Held.said`: each `RELEASE_STATE` value before and after, but
  `NOT_UNDONE`, the spacing). `voice_event(cid, status, why)`, from
  `App._voice_event` for this session's lines, only notes the report (`_news`,
  the voice's thread); the next `update()` deals with it (`_heard`): "done" is
  said; a lost line (`voice.lost_line`: "interrupted", or "dropped" for one of
  `voice.LOST_WHY`) is unsaid (`_unsay`: each value put back only if it is still
  what releasing it made it) and held again, once (`_Held.retries`,
  `RETRY_MAX`), with `lost_at`; it is dropped "too old to say again" past
  `RETRY_FRESH_S` (30 s) after it, as any held call past its own `keep`. A held
  call with the same tag waiting already says it instead. Released again it goes
  with `LIVE_STALE_S`; a warning (`tyre_temps`, `brakes`) only while
  `_still_current()` (every tyre it named still out of the window the same way;
  the brakes still in the state it said). `hold_back()` clears `_Held.said`, so
  it is taken again when the call goes again. Lost a second time: dropped. The lap time at the line is
  followed the same way (`_now_call(..., keep=LAP_TIME_STALE_S)`); the track
  limits call (`NO_RETRY_TAGS`) is not followed. A call with no word from the
  voice for `SENT_FORGET_S` (120 s: the voice off) is let go.
- Race pace and the gap trend (`racepace.py`). In a race the lap detail may be
  the class pace (`_class_pace_due()`: from lap 4, every `CLASS_PACE_EVERY` (5)
  laps at most, the same words only after `CLASS_PACE_SAME_LAPS` (10), never on
  a stint pace lap; it takes that lap's turn, variant `"class"`, without moving
  the rotation on), from `state["class_pace"]`. The lap time says ", fastest
  lap in class" (`_fastest_in_class()`: a clean lap that counts, quicker than
  every other car of the class's best and the player's own best before it). The
  gap trend: every update `_gap_trend()` feeds `GapTrend` (`self._trend`) the gap
  to each rival (same lap, nobody in the pits, gap from the game or the
  estimate; nothing with quiet, the pit lane or a full-course yellow) and holds a
  `"trend"` call (in `LIVE_TAGS`, `HELD_ORDER` 4.5) when a side is steady: the car
  ahead within `TREND_AHEAD_S` (10 s), behind within `TREND_BEHIND_S` (5 s), over
  `GAP_MIN_S`, with the gap calls on, not early in the race and no stop near; not
  within `TREND_REPEAT_S` (180 s) of the same side the same way, `TREND_REVERSE_S`
  (60 s) the other way, nor `TREND_AFTER_GAPS_S` (30 s) of the lap call's gaps,
  nor while a gaps detail or a trend call is held. `_trend_builder` words it
  again when said and drops it if the car, the steadiness or the direction has
  changed. `_trend_said` and `_gaps_said_at` are in `RELEASE_STATE`.
  `state["radio"]["trend"]` shows both sides.
- The pit cycle result (`pitcycle.py`): `_pit_cycle()` holds `state["pit_cycle"]["result"]`
  once per `id` (`_cycle_made`), in a race with the gap calls on, as a `"cycle"` call
  (in `LIVE_TAGS`, `HELD_ORDER` 4.2, `CYCLE_KEEP_S` 120 s); `_cycle_builder` words it
  again from the live result as it is said and drops it when the result is gone
  (either car in the pit lane, the gap not known, or the result's 120 s up).
- Catch or defend at the end (`endgap.py`): `_end_gap()` holds `state["end_gap"]["result"]`
  once per `id` (`_endgap_made`), in a race with the gap calls on, as an `"endgap"` call
  (in `LIVE_TAGS`, `HELD_ORDER` 4.1, `ENDGAP_KEEP_S` 60 s), and drops a lap call's gaps
  still waiting (it says them); no gap trend is held while it waits. `_end_gap_builder`
  words it again from the live result as it is said and drops it when the result is gone.
- When to talk: the information calls wait in `_held` and go one at a time in `HELD_ORDER`, each `SPACING_S` (6 s)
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
- Must-hear warnings in a fight (`MUST_HEAR_TAGS`: `"incident"`, the damage call):
  a fight is a car close (`close_now`) or a pack. A must-hear held call notes
  `_Held.fight_from`, the first update it waited with the fight on (or a car
  alongside); from `FIGHT_WAIT_S` (10 s) after it the call goes at the next
  update the voice is free, with no straight, pack or spacing needed, but never
  while a car is alongside (`_alongside()`: any `_Near.alongside`, within
  `ALONGSIDE_M` until `CLEAR_M`, with the close calls on): then "car alongside"
  until it is not. A must-hear call that has waited for the fight
  (`_fight_held`: `fight_from` set) is never dropped as too old, whatever it
  waits for after (a car alongside, the voice busy, an urgent pit call first):
  the age drop, the lost call's age checks (`_heard`, `RETRY_FRESH_S`), the
  incident's own `ago_s` check and `_hold(again=True)` all skip it; only when
  no longer true. A `"must_hear"` radio log line when it goes (`tag`,
  `waited_s`, `why`: "10 s up in a fight", "no longer alongside", "the fight is
  over"). `state["radio"]` has `fight` and `alongside` for `PitCalls`
  (`MUST_HEAR`: `now`, `ratio`, `menu_fuel`, `lost`, `puncture`, `failed`,
  `penalty`, `penalty_lap`, the countdown keys, `box`, `box_for`, `box_again`,
  `remind`, `cross`, `damage_cost`): with a car alongside each waits ("car
  alongside"; an urgent one sets `waiting`, so the info calls wait behind it)
  and goes as soon as it is not, if still in `wanted`; `damage_cost`, held as
  the driver is busy in a fight, goes `FIGHT_WAIT_S` after it first waited
  for the fight even with the radio still busy, and once lost by the voice it
  is not dropped after `RETRY_FRESH_S` if it has waited for a fight or a car
  alongside (its `_made` record has `fight_from`). The limiter's reminders
  (`_limiter_call`) wait the same way in `_lim_wait`, dropped once no longer
  true ("Limiter." in the pit lane with it off, "Limiter off." out of it with
  it on). Every other call waits in a fight as before; the track limits call
  is as it was.
- The quiet end of a race (`end_laps(state)`: in a race, `player.race_laps_most`
  less `player.laps_done`, the lap in progress counted; `end_quiet`: `END_LAPS`
  (3) or fewer). `Radio.update` sets `_end` (not once the race is over); the
  first update of it logs a call-less `"quiet_end"` line (`laps_left`), and
  every update in it drops the held calls of `END_DROP_TAGS` (`tyres`,
  `tyre_report`, `tyre_temps`, `wear`, `brakes`, `temps`, `pace`, `incident`)
  and any `"lap"` call that is not the gaps (a lost one held again too).
  `_hold` makes a call of those tags and drops it at once ("made", "dropped":
  `END_WHY`, "the last laps: not needed now"); the incident (`_incident(...,
  end)`) is made once, dropped and counted done; the out-lap cold tyres and
  the track temperature are not made. At the line the lap time goes as ever,
  and the rest of the lap call is only the gaps, from `end_rivals()` (a side
  more than `END_GAP_S`, 30 s, away left out; worded again at release the same
  way); no class pace, delta or average. The gap trend is within 10 s ahead and
  5 s behind already. `PitCalls._update` reads `end_quiet(state)` too: in it the
  keys of `END_DROP` (`sector`, `tyres`, `damage_cost`, `recheck`) are taken
  out of `wanted` and dropped unsaid (`_end_drop`: counted as said, logged
  made and dropped once), the bodywork off with no wheel lost (`lost` with no
  `lost_w`) is not made (a stop the engineer plans for it keeps its box call),
  and the gap call is worded from `end_rivals()`. A puncture, a failed tyre, a
  lost wheel, the fuel and energy calls, the box calls, penalties, traffic,
  the yellows, the weather, retirements, the track limits and the keys are
  unchanged.
- Tyres: the game's tyre temperatures (`extra["tyre_temps_c"]`), read and judged
  the way CrewChief V4 does it (MIT licence; its `LMUGameStateMapper.getTyreTempCelsius`,
  `CarData` and `TyreMonitor`; the idea, not its code). LMU (`lmu_source.tyre_temps`):
  at each of the three points `mTireInnerLayerTemperature[i]` averaged with
  `mTireCarcassTemperature` (kelvin; a point is not given when 0, NaN or infinite),
  else, with either not given, that point's surface `mTemperature[i]`; the tyre's
  figure is the mean of its points. `extra["tyre_temps_from"]` says what it was made
  from (`inner_carcass`, `surface`, `mixed`) and each layer is kept as
  `tyre_inner_c`, `tyre_carcass_c`, `tyre_surface_c`, with `tyre_optimal_c`
  (`mOptimalTemp`) as data only. iRacing: none live (its carcass `LFtempCL/CM/CR`...,
  the hottest strip, is measured only in the pit stall: `StallTyres`,
  `extra["tyre_stall"]`, said once after the stop, `_stop_tyres`);
  the simulator: its warm-up. Judged (`tyre_state`) on each tyre's PEAK over the lap
  being driven (`Radio._lap_peak`: started again at each new lap and at the pit
  exit; over the first `PEAK_CARRY_FRAC` (half) of a lap the lap before's peak is
  taken in too, so a report or a screen just after the line judges a whole lap,
  not the readings after the main straight; in the pit lane none is kept, the
  lap before's is forgotten, and the temperatures as they are stand for it) against the lines of `temp_limits(cls, cat)`: `TEMP_LIMITS` (cold under 55,
  hot from 95, very hot, "cooking", from 140) for GT3, GTE, LMP2 and Hypercar
  (`TEMP_LIMIT_CLASSES`, iRacing's GTP too) whatever the tyre, and for any other
  class on dry tyres; `COMPOUND_LIMITS` for another class on wets (40, 80, 105) or
  inters (60, 95, 110). Never against the game's optimal. The figure said and
  shown is the temperature now; the word ("cold", "hot", "very hot") is from the
  peak. The LMU surface read 50 to 70 C at race pace at Interlagos on 22 December
  2026 while the game's screen showed 73 to 89, all green: the old window
  (optimal plus or minus 12, on the surface) called them all cold. The main page
  and the Pit page read `state["radio"]["tyres"]` (`temps_c`, `peak_c`, `states`,
  `window_c`, `cooking_c`, `limits_from`), so they use the same figure and rule.
  The tyre temperature warning (`_temp_warning`, tag `"tyre_temps"`, after
  `"tyre_report"` in `HELD_ORDER`): at the line, the lap just ended judged on its
  peak (`_done_peak`, kept as the lap changed), "Tyre temperatures. Front right
  hot, 97." with the figures of the moment it is said (`_warn_builder`); only on a
  lap begun with `TEMP_WARN_AFTER_LAPS` (2) laps done, out of the pit lane, not
  while the out-lap's cold tyres are watched or on a report's lap, and not again
  for the same states as the last warning or report said (`_temp_warned`, put
  back by `hold_back()`; all in the window clears it). As CrewChief, at most once a
  lap.
- Brakes (`brakes.py`, the idea and the lines from CrewChief V4's `TyreMonitor`
  and `CarData`): every update `Radio.update` gives `extra["brake_temps_c"]`
  (`brakes.four`: four believable figures or none) to `BrakeLap.note()` with the
  lap being driven, the pit lane, the speed, the class and whether the car is
  driven live by the player (not at the monitor, not the AI's: `model.not_driven`).
  A lap is judged only when seen whole (from the line, never the
  first lap seen, out of the pit lane and driven live all the way): its peaks,
  the time each brake was at or over the cooking line (counted between two
  readings both over it), and the time above `COLD_SPEED_KPH` (75 mph).
  `lap_states()`: "cooking" with `COOK_MIN_S` (1 s) over the line, "cold" with
  the peak under the cold line and `COLD_AT_SPEED_S` (30 s) at speed, else "ok",
  against `brake_lines(cls)` (iron 150/1000 for LMGT3 and unknown classes,
  ceramic 150/1200 for GTE, LMP2, LMP3, Hypercar, GTP). The warning
  (`_brake_warning`, tag `"brakes"`, after `"tyre_temps"` in `HELD_ORDER`, kept
  60 s, not a live tag: its figures are the lap's peaks): at the line, on a lap
  begun with `WARN_AFTER_LAPS` (2) laps done, with `tyre_calls` on and not quiet,
  the car not in the pit lane, and not again for the states the last one said
  (`_brake_warned`, in `RELEASE_STATE`; all "ok" clears it; so does the pit
  exit, which drops a waiting one). `state["radio"]["brakes"]` (`_brake_state`)
  is what Main's tyre panel shows.
  Cold out of the pits (only once out of the pit lane, under 55, once a stint), then "in the window" with the tread and temperatures (or the report after 2 laps still cold); a report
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
- Your own hits (`_incident`, `incident_words()`): once `state["incident"]`
  closes with a new `n`, one call tagged `"incident"` is held, first in
  `HELD_ORDER` (-1), for up to `TYRE_KEEP_S` (300 s), and goes on a straight
  like the other info calls. Its words are made again every update until said,
  so the figures and Claude's part stay fresh: "Spin." / "Contact." / "Tyres
  took a hit." / for kind `"damage"`, `damage_head()`: "Body damage, 1 point."
  ("2 points"; "Body damage." with the rise not known), each tyre that lost `INCIDENT_NAME_PCT` (1%) or more, biggest
  loss first, with its tread now ("Front left lost 8 percent, now 61. Rear left
  lost 5, now 64."), the others' tread ("Front right 69, rear right 70."), what
  the plan does if a tyre has just gone under 45% (`change_words()`), the repair
  (`repair_words()`: "Repair adds 24 seconds.", "about" when `repair_from` is
  the estimate, nothing under 1 s), then, with plans, "Plans re-estimated" plus
  ", Claude is checking them." only while `call.rechecking` is this n, or ",
  Claude has re-checked them." once `call.incident` is n with `source`
  `"claude"` or `call.checked_incident` is n or more. On iRacing (`lost_pct`
  None): "Incident. Tyre wear is measured at the stop." ("Spin." or "Contact."
  for those kinds) with the repair. Not held with the tyre calls off, after the
  finish, or for a hit more than 300 s old; dropped unsaid at the pit exit or
  with new tyres. Said (`_incident_said`), the wear steps it covers count as
  said, and the laps a hit was open on (`_hit_laps`, or a lap-log row with
  `incident`) get no "lost N that lap" and stay out of the loss history. While
  a hit is open, the held wear call and tyre report wait; while the incident
  call waits (`_incident_pending`), held `"wear"`, `"tyre_report"` and `"lap"`
  calls wait behind it (the lap time itself, `"lap_time"`, is still said at the
  line). `state["radio"]` gives `incident_pending` (PitCalls waits on it) and
  `incident_said`.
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

- Track limits (`_limits()`, tag `limits`, `--limits-calls`): when
  `state["track_limits"]` is known and its `steps` go up under the same rules
  (steps a point and a penalty), a held call at info level, worded at release
  by `_limits_builder()` from the state of that moment (`limits.call_words()`:
  "Track limits, 3 of 4.", "... Next one is a penalty." with a point or less
  left). The first figures seen are only the baseline; a count going down
  resets it and drops a waiting call ("count went down"), as does reaching the
  penalty (`pitcalls.py` says the penalty) or new rules. An update with the
  figures not known leaves the baseline as it was (a dropout does not lose the
  next rise); a call waiting then is dropped at release if they are still not
  known. In `LIVE_TAGS`, so `LIVE_STALE_S`; `HELD_ORDER` puts it after the
  incident call and before the lap call's detail.

`App` passes `radio_calls` (`--lap-calls`... `--close-calls`, `--limits-calls`);
with the lap call on, `PitCalls` gets `gap_calls=False`, as the lap call carries
the gaps.

### pitlog.py

`PitStopTracker` runs from pit lane entry to exit: the time in the lane and
stood still (under 3 km/h), fuel, energy and tread before and after (a tyre whose
tread rose 10 points was changed), the driver's name either side, penalties
served meanwhile, and Le Mans Ultimate's `mLastImpactET` / `mDentSeverity`
(contact in the lane, damage repaired). The expected stop is the next stop as
shown before the car reached the lane. A car first seen in the pits (the garage)
is not a stop. A stop whose first update in the lane has the car standing
(under `rejoin.STANDING_KPH`, 5 km/h: a saved race resumed with the car in its
box, where the game says "not in the pits" for one update first), or whose car
had been watched on the track for under 2 s before it (`rejoin.entry_seen()`,
the same test as the rejoin sums and the stint tracker), is kept with
`entry_seen` false, and the lane measuring and the repair-rate learning skip
it. `session_stops()` carries the mark to the review page, and Main's "Last
stop" line reads it: both say the stop was seen only from part-way through,
and Main leaves the plan's time for the whole stop off. Finished stops go into the next lap row (`stops`). With `live=`
(each update, from the Engineer) it also keeps what was predicted against what
happened: the game's estimate at the pit entry and at each change in the pit
lane (`estimates`), the damage before and after, the app's repair figure, the
rejoin at each point (`predicted`: one lap and half a lap before the pit entry
from the Engineer, then at the entry, stopped and leaving from
`state["pit_rejoin"]`), the first and last moment standing in the box, and the
place and class place at the pit exit (`out_place`, `out_class_place`). The
same moments are handed out by `take_events()` for the radio log.
`session_stops(laps)` reads a saved session back (with `predicted` and the exit
place, for the review page's "Rejoin: said / came out" column): the pitted laps in pairs, time
lost against the median clean lap, a recorded stop if there is one, otherwise
what went in from the laps either side; reasons compare a stop with one that
did as much or more, and the out-lap's first sector with the other stops'. A
stop that repaired the car where the game's total held no repair
(`menu_repair_in_s` 0, from `stoptime.game_stop` at the pit entry) is weighed
against `menu_base_s` plus the app's repair, not the estimate alone
(`reasons`), and worded by `menu_repair_set` (the DAMAGE item at the pit
entry): True "the pit menu's estimate (18 s) left out the repair (30 s)", False
"repair chosen in the box (30 s)", None "the pit menu's estimate (18 s) held no
repair (30 s)".

### penalties.py

`PenaltyTracker` follows `extra["penalties"]` (the count still to serve) from
the sources: Le Mans Ultimate's `mNumPenalties`, with the kind and reason from
the scoring stream's `<Penalty ID=.. Penalty="Drive Thru" Reason="Speeding">`
lines matched by car id (`lmu_source.parse_penalties`; the stream is now copied
as well as the scoring block); iRacing's black flag in `CarIdxSessionFlags`
(`iracing_source.black_flag`), only without the Furled bit. A rise is a new penalty; a fall is served when
the car was in the pit lane in the last 45 s, else cleared. `state()` feeds the
pages and `PitCalls` (the call when it comes, a reminder each lap, "Penalty
served."); `lap_fields()` goes into each lap row.

`SlowDownWatch` follows `extra["slow_down"]`, iRacing's furled black flag (a
warning for a cut or a blocking move, never a stop; never in qualifying, as
CrewChief reads it): each warning numbered once, a drop shorter than 2 s the
same warning, and when it has gone (`state["slow_down"]`: `on`, `n`, `done`).
`PitCalls` says "Slow down. Give the place back or lose the time." once a
warning (after `settle_s`) and "Slow-down cleared." once it has gone.

### limits.py

`TrackLimits.update(extra)` (from the Engineer, each update) reads the three
raw figures Le Mans Ultimate's source puts in `snap.extra`:
`track_limits_steps` (`mTrackLimitsSteps`, telemetry),
`track_limits_steps_per_point` and `track_limits_steps_per_penalty`
(`mTrackLimitsStepsPerPoint`, `mTrackLimitsStepsPerPenalty`, scoring info).
`status()` turns them into the state's `track_limits` block: points = steps /
steps a point, the limit = steps a penalty / steps a point; not known without
the figures (iRacing, the simulator), with steps a point 0 or less, or a
penalty under a point. The colour: red with one step or less left, amber with
one point or less (two when a point is one step), grey otherwise. Each change
of the raw figures is kept for `take_events()` (an update with no figures is
not a change, so a dropout makes no extra line), which `App._log_limits()`
writes to the radio log as `"event": "limits"` lines (`tools/radio_log.py`
lists them), so the first live session shows what the game sends. They do
not open the radio log: until its first call opens it they wait, and the
first line written has the figures as they are then (the earlier changes are
left out, as they would carry its time and place). Not yet seen live; the
Engineer is new at each session change, so it starts again. The radio's
`_limits()` keeps the count as last known through an update that is not
known, so a dropout does not lose the next rise; new rules set a new
baseline, and a new session or a restart gets a new Radio.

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
call, voice on or off, the tyre report and the temperatures, and the gaps
(`gaps`: `pitcalls.gaps_now_words()` from the Engineer's latest `_rivals`, or
"In the pits. Out P6." from `pit_rejoin` in the pit lane, or "No data yet."
when no update had the car in the last `GAPS_FRESH_S`; said at `voice.TRAFFIC`
with `LIVE_STALE_S`), and the pace, the sector times and the consistency
(`pace`, `sectors`, `consistency`, and `limits` (the track limits,
`limits.key_words()` from the latest state's `track_limits`), server.py
`LAP_KEYS`: `Radio.lap_report()`
from a copy of the Engineer's `lap_log` at the press, through
`radio.pace_report()`, `sectors_report()` and `consistency_report()`, clean laps
only (`radio.key_clean()`: the lap log's `clean`, not `pitted`, not `invalid`),
the sector bests too (not `sectors.best`, which also takes clean sectors of laps
that do not count); the sector key says the last lap or the one before, never
an older one;
the same freshness check (`App._fresh()`), level, stale limit and radio-log
figures as the gaps, each with its own voice tag). `POST /api/key` calls the
same, from this PC only. Settings: `settings.json` `"keys"`, read by `run.py`
(`key_choice`) and written by the start window. With nothing saved, every
action has its suggested key (`SUGGESTED`, also `DEFAULT_BIND`: plan_a Shift+[,
plan_b Shift+-, plan_c Shift+B, undercut Shift+', cover Ctrl+[, unlock Alt+',
plans `Shift+\`, repeat `Ctrl+\`, voice `Alt+\`, tyres Alt+8, temps Ctrl+',
gaps Shift+G, pace Shift+D, sectors Shift+X, consistency Shift+U, limits
Shift+8: 8 is in neither Le Mans Ultimate's active nor its default keyboard
map, a figure is the same key on every layout, and Shift+8 is not on iRacing's
published template). They were
chosen free in Le Mans Ultimate, which binds keys by themselves and ignores
Shift, Ctrl and Alt, so none is on a key its controls use (A, C, `]`, `/`, the
comma and full stop (steering in the default map; the comma changed the field
of view in testing) and the rest of its `Presets\keyboard.json`, plus P, S and
K from the driver's testing; the right Shift and Ctrl turn its MFD pages).
`keys.suggested()` writes them as they read on the layout in use, a key the
layout cannot type being "" (no key). `keys.load()` keeps every action the
driver saved, even saved as "", and leaves off a suggested key the saved keys
use for another action. The start window's **Suggested keys** button
(`launcher.fill_suggested()`) fills every key box with `keys.suggested()`;
nothing is saved until Start or the window closes.

### pitcalls.py

- `next_stop(state)`: one answer to "when is the next stop and what does the car
  take": the locked plan's if one is locked, else the recommended plan's. With
  nothing locked and no plans because the car cannot reach the pits again, it
  is "Box now" with the reason.
- `PitCalls`: turns the state into calls, each said once, and only after it has
  stayed true for 2.5 s of session time (so a flickering plan says nothing).
- The race brief's words (`brief_words`, `brief_short_words`,
  `brief_remind_words`, `brief_stop_words`, `brief_load_words`,
  `brief_wear_words`) and `brief_calls(state, in_pit)`, the lines due from
  `state["race_brief"]` (see [The race brief](#raceplanpy-datarunpy-the-race-plan-and-the-practice-data-run)).
  Each call is worded on the update it is said (`update(state, voice_free)`);
  the info calls wait while `voice_free` is false, and the gap and weather
  calls (`LIVE`) carry `voice.LIVE_STALE_S`. An urgent call carries `until`
  (`call_until(kind, lap, frac, entry)`: `box_until` to the pit entry it is
  for for `BOX_UNTIL`, "Plan changed" that is this lap's box call too, and,
  made past this lap's pit entry, the next one for a cover call
  (`NEXT_ENTRY_UNTIL`); its lap for the countdown; never in the pit lane for
  `TRACK_UNTIL`), and `car_moment(state)` is where the car is for the voice
  (`Speaker.set_moment`). Once a pit call goes, the info
  calls of that update wait for the next (a new best sector excepted: it goes
  after it, with the usual 8 s); sector calls do not wait for `voice_free`.
  An info call (`INFO`) or an urgent warning (`RETRY_WARN`: the tyre warning, a
  failed tyre, the fuel ratio, the pit menu's fuel) handed over is kept in
  `_sent` (`unfinished()`) until the voice has said it to the end;
  `voice_event(cid, status, why, ours)` notes the report (`_news`) and the next
  update deals with it (`_heard`): a lost one leaves `_said` (it is due again,
  once: `_retry`, with the same number in `_made`), goes again if it is still
  wanted (an info call within `radio.RETRY_FRESH_S` of being lost, else dropped
  "too old to say again"), and lost again is dropped. A retry no longer wanted
  goes back into `_said` (never said late); the pit lane and the finish
  (`_forget`) let every retry go. The box calls are never followed. Claude's
  re-check answer stays latched (`_recheck`) while the voice has it, so a lost
  one is said again too; said to the end, the latch goes.
  Claude's re-check call is latched as the incident and Claude's plan
  (`_recheck`), and worded each update (`_recheck_words`) against the plan
  locked then. `_made` keeps each call made and not yet said, for the radio
  log: made, held (and why: settling, a pit call first, driver busy, voice
  busy), reworded, dropped (no longer wanted, in the pits, race over, session
  over: `forget()`). The
  calls use "box" wording: "Box in 3 laps.", "Box next lap.", "Box this lap." with
  what to take ("Driver change." straight after "Box this lap." when the stop is
  a driver swap), "Box, box. Box this lap." three-quarters of the way round the
  in-lap, "Box now." when the car cannot do another lap (with a plan locked or
  not), the pit limiter's reminders ("Limiter." at the pit entry with it off,
  "Limiter off." 2 s after the pit exit with it on: `limiter.LimiterWatch`, ahead
  of every other call of the update, dropped rather than said late),
  a stopped or slow car ahead ("Stopped car ahead, on the left.":
  `hazards.HazardWatch` on `state["car_ahead"]`, first of these urgent calls,
  dropped unless said within 1.5 s; once a car; news only),
  a local yellow ahead ("Yellow in sector two.": `yellows.YellowWatch`, after
  the limiter and ahead of the rest, at most once a lap for each sector,
  dropped rather than said late; news only),
  plus a lost-part call ("You've lost the front left wheel. Box.", "Bodywork
  off: heavy damage. Box this lap.", before even a puncture, at once and once for
  each part lost, `damage.lost_n`; the box call too when the stop is this lap,
  with "Repair the damage."), a puncture call ("Puncture, front left. Box this lap.", first of all,
  at once and once; the box call itself when the stop is this lap), a failed-tyre
  call and a tyre-wear warning. Where the car comes out is a call of its own
  ("Rejoin P14.", or "Rejoin P5 in class." with more than one class) at one lap
  and half a lap before the pit entry (`rejoin_point`): urgent, but held while
  a pit call settles or goes and until `speaker_free`, so it is worded with the
  place of the moment it is said, and dropped past its point. In the pit lane
  `_out_call` says "Out P14." when `state["pit_rejoin"]` has moved `OUT_MOVE`
  places from the last rejoin heard: a rejoin or out call counts as heard when
  the voice reports "playing" for it (`voice_event(cid, status)`, which the
  server's `App._voice_event` passes on from `Speaker.on_event`). Nothing else
  is said in the pits or after the finish.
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
  lap 13.", a short "Box for Mediums." when the tyres change after "Box this
  lap." was said (the dry kind always by the car's dry compound, `kind_word()`:
  "Box for Mediums. Mediums 3 seconds a lap quicker.", "Mediums at the next
  stop.", "No Mediums after all."; "slicks" only when the game gives no name for
  it), and a reminder that names the tyres by the compound ("Box, box.
  All New Mediums.", never "Slicks": `kind_noun`; never in the same moment as the
  box call). "Wets at the next stop." is taken back once when the lap times turn
  back before the stop ("No wets after all. Box lap 12. Keep These Tyres."), and
  "You're still on Mediums." is said at the pit exit when a stop called for a
  change of kind left the car on the same kind. `take_words()` says "All New Wets."
  for a stop that changes the kind (`tyre_words()`: the stop's `compound_name`,
  else the name of the tyres on the car when they are that kind, else `KIND_NOUNS`,
  "Mediums" for slicks: never "All New Slicks."; Ask Bernie's `bernie.tyre_words()`
  names a change of kind by the first of that kind in the car's `tyre_list`, and
  `bernie.brief()` gives the Pit screen those words as `tyres`). The tyre warning
  (`tyre_warning_words()`: "Tyre warning. The rear left is down to 27 percent left,
  the limit is 25.", the tread as % left, never "worn"; two laps or less to
  the limit) is said only when `tyres_pass_limit()` says the tyre really will pass
  the limit first: not when the stop to drive to puts a new tyre on that wheel and
  its pit entry (`to_entry_laps`) comes first, or this lap is that stop; not when the
  flag comes first by `player.laps_to_finish_likely` (the Engineer's
  `laps_to_finish` with `race_length.plain` in place of the held count, which reads
  a lap long while the extra lap could come). After a hit, Claude's re-check answer
  gives one more information call (key `("recheck", n)`, in `INFO`):
  `recheck_words()`, "Plans re-checked after the spin. Plan B recommended." (or
  the contact, the hit, the incident; with a locked plan "Locked plan still
  recommended." or "Claude now suggests plan B."). It gives the plan's letter,
  never Claude's headline, which is free text and could say "pit". The words
  are made and latched (`_recheck_latch`) the first time Claude's answer for the
  incident shows (`call.source` `"claude"` and the newest of `call.incident`
  and `call.checked_incident` is n; not while `call.rechecking` is n or a later
  one), so the answer going stale a moment later does not lose the call. It is
  said once, only after the radio's own incident call
  (`state["radio"]["incident_pending"]` is no longer n), and let go unsaid
  after 300 s, with new tyres, or at the pit exit (`_recheck_let_go`: an answer
  that came during the stop is not said after it).
- `Call`: a `str` with an `urgent` flag, so every existing string comparison
  still works. Urgent: every pit call (the box countdown, "Box, box", box now,
  the fuel ratio warning, the tyre warning, a failed tyre, a puncture, a lost wheel or bodywork, the crossover's tyre
  calls, with any driver change, the pit limiter's reminders and a local yellow ahead). Not urgent ("info"): the gap, fastest-sector
  and weather calls, and the re-check call. `Speaker` is
  still importable from here (it lives in `voice.py`).
- `Call.kind` and `Call.short`, for Track Guide Mode's gate
  (`server.guide_pass`): `kind` is what the call is (its key's first part:
  `"limiter"`, `"yellow"`, `"hazard"`, `"puncture"`, `"lost"`, `"failed"`,
  `"box"` and so on; None when not given), and `short` is, for a puncture, a
  lost wheel or bodywork and a failed tyre (`SHORT_KINDS`), the warning alone
  with `SHORT_BOX`, "Box this lap." (None otherwise, and when iRacing's
  closed pits worded the call again). Neither changes what is said in race
  engineer mode.

### voice.py

Standard library only. Everything about saying a call:

- `spoken(text)`: the British wording for speech, used for both voices at the
  moment of speaking ("Fuel ratio 0.95." is said "Fuel ratio nought point
  ninety-five.": the ratio after "ratio" or "Set" keeps both places,
  `ratio_words()`; "P14" "P fourteen", "#93" "car ninety-three"; trailing
  noughts are not said). The screens, `voice.last` and the API keep the text as written.
  `plain(text)` first strips everything but plain words and figures.
- `Announcer`: one line at a time through a player, with the rules: an urgent
  line cuts off an info line being said and drops the info lines waiting; it
  never cuts off another urgent line (it queues); an info line more than 8 s old
  (`STALE_S`) when its turn comes is dropped, or more than its own `stale_s`
  (`LIVE_STALE_S`, 3 s, for a call with live figures), an urgent line with no
  limit of its own more than `URGENT_STALE_S` (30 s); the limit is checked
  again after `prepare()`, just before `start()`. A `Line` may carry `until`,
  the moment it stops being true (`over(until, moment)`: `{"lap": n}` only on
  that lap, `{"at": laps}` until the car's lap plus share of it reaches that,
  `{"track": true}` never in the pit lane; `clean_until()` keeps only valid
  values). `set_moment(moment)` (`{"lap", "frac", "in_pit"}`, `clean_moment()`)
  drops the waiting lines no longer true then, and the moment is checked again
  when a line's turn comes and after `prepare()`; the line being said is never
  cut off. `clear(why)` drops every waiting line (a new session) and lets the
  one being said finish; `urgent_busy()`: an urgent line being said, made or
  waiting. `lost_line(status, why)`: a report that says the line was lost (cut
  off, or dropped for one of `LOST_WHY`: stale, an urgent, traffic or more urgent
  call came, or the Piper helper's "an urgent call went to the other voice"), so the part of the app that made it says it again once if still
  true (radio.py, pitcalls.py, traffic.py). An optional `gate` holds the next
  line while the other voice is talking. Used by the helper and by the Windows
  voice, so both follow the same rules. `thread=False` and `pump()` let tests
  step it with a fake clock.
- `WindowsPlayer`: Windows' own voice in one hidden PowerShell process
  (System.Speech `SpeakAsync`, cut off with `SpeakAsyncCancelAll`), started the
  first time it is needed. It prints `done <id>` when a line ends. Its Rate
  follows the speed (`windows_rate()`: Rate 1 at 0.85, as before; 0 at 0.75; 2
  at 1.0).
- `PiperVoice`: the app's side of the helper. It starts the helper, sends it
  lines and reads its answers. A watch thread checks it every 0.5 s (`check()`,
  then `on_tick`): not ready within 30 s, a line not taken within 5 s, or nothing
  started or ended for 12 s (`STALL_INFO_S`) after the current line should have
  ended, or for 8 s (`STALL_S`) while it has an urgent or traffic line, counted
  from when that line was sent if later (`_stalled()`); then the helper is
  stopped (killed) and every line it still had is handed back (`on_lost`). While
  `keep` is set (Piper is the voice chosen) the watch starts it again: at once,
  then 5, 15 and 60 s after its last start while it stops without having said a
  line to the end (`RETRY_S`). The program is started with the lock free.
- `Speaker`: the one the app uses. Only the voice chosen speaks. With Piper
  chosen, a line goes to the helper when it is ready; until then it is kept in
  `_held`, under the `Announcer`'s rules for waiting lines (`_tidy_held()`:
  `line_limit()`, `until`, tags, an urgent line dropping the older info lines),
  and `_flush()` hands them over, urgent first, when the helper gets ready, at
  every watch and at every `set_moment()`. A line sent late carries what is left
  of its limit. A line the helper failed or stopped on three times (`TRIES`) is dropped
  (`UNSAYABLE`). A new voice, speaker or speed (`configure()`) takes every line not being
  said yet (`give_back()`, `take_waiting()`).
  `status()` says in `waiting` why the lines wait. The Windows voice's
  `Announcer` waits while the helper still has lines (its `gate`), and kept lines
  wait while the Windows voice is talking, so only one voice talks at a time when
  the choice changes; with Windows chosen meanwhile, the kept lines are its
  lines. An urgent line given to the Windows voice tells the helper
  to drop its info line (`{"drop_info": true}`). `set_moment(moment)`, every
  update from the app (`pitcalls.car_moment`), goes to the Windows voice's
  `Announcer` and to the helper (`{"moment": ...}`, only while it has a line
  with an `until`, only when it changed, and always before such a line);
  `clear(why)` goes to both (`{"clear": why}`); `urgent_busy()` is either
  voice's urgent line being said or waiting (the helper's from the lines it
  has not reported over). `status()` is the state's
  `voice` ([API.md](API.md#voice)). It remembers the last line even when
  switched off. `free()`: nothing being said or waiting by either voice (the
  info calls are handed over only then). `on_event(line, status, info)` hears
  every line's "queued", "playing", "done", "interrupted", "dropped", "error"
  and "held" (kept until the Piper voice is back), from either voice, with
  `voice` (the voice that has it; a line with no voice to
  take it is "dropped", why "no voice"); a `Line` carries the call's number
  (`cid`), when its figures were read (`worded_at`) and the radio log it
  belongs to (`owner`). `last_worded_at`: the last line's `worded_at`, for the
  repeat key.
- `find_piper()`, `speaker_ids()`: where the helper and the voice are, and the
  voice's speakers (from its `onnx.json`). `saved_voice()`, `save_voice()`:
  `settings.json`, read with only valid values kept, and written atomically
  with only the fields picked on the page.
- `RACE_ENGINEER_VOICE_DRYRUN=<folder>`: nothing is played; each voice writes
  every line to that folder as a WAV file instead (the Windows voice as
  `windows-<id>.wav`).

### ducking.py

Standard library only (ctypes for COM). While the voice says a line, the running
game's own volume in the Windows volume mixer is lowered (by `percent`, 30 by
default: the volume times 0.70) and put back after.

- **Hooked to the voice's events.** `App._voice_event` (server.py), which hears
  every line's events from both voices (`Speaker.on_event`), hands each to
  `Ducker.voice_event(line.id, status)`: "playing" starts a line, "done",
  "interrupted", "dropped", "error" and "held" end it. That call only puts
  the event on a queue (never blocks, never raises), so the voice is never held
  up. A line whose end is never heard counts as ended after 180 s (a safety
  net: both voices always report a line's end).
- **Its own thread** ("game-volume"): the mixer is made there (COM started with
  `CoInitializeEx`, multithreaded apartment), used only there and closed there.
  At each line's start, and again just before the ramp up, the sessions are
  listed afresh (the game may have restarted, or re-opened its sound). A held
  session no longer listed (expired, or gone with the game) is set back to its
  volume before if it is still the one set here, then released. A new session
  of the same game on the same device whose volume is the one the gone session
  was lowered to (Windows remembers each program's volume and gives it to the
  new session) takes over the gone session's volume before, so it comes back
  up to the driver's level; any other new session is taken with its volume as
  it is at a call's start, and left alone before the ramp up. Down over `DOWN_S` (0.15 s), up over `UP_S` (0.5 s) after a
  hold of `HOLD_S` (0.6 s) once no line is being said; a line starting during
  the hold or the ramp up turns it back down from where it is (the ramp's
  length in proportion), so calls close together never pump it. Steps of
  25 ms. At the end each session is set to exactly the volume it had.
- **The driver's own change wins.** Before each step the session's volume is
  read; if it is no longer the one set here (more than 0.004 away), the driver
  has moved it: the session is let go and never set again in that lowering
  (noted "kept"). Every change is made with the app's own event-context GUID,
  but the change is told by reading back, not by `IAudioSessionEvents`: another
  program that changes the game's volume during a call (Discord's option to
  lower other apps) counts as the driver, and the game is left where it put it.
- **The state file** (`game-volume.json`, next to `settings.json`,
  git-ignored): written before lowering, with each session's key (a hash of
  the device and session identifiers, so no folder names), process id, process
  name, volume before and volume lowered; rewritten when a session goes, and
  removed once all are back. At start-up (`restore_leftover()`, in the thread
  before anything else) and when the start window stops the app
  (`restore_after_stop()`, launcher.py's `Engine.stop()`), each session in it is
  put back only if that game process is still running (the same key and
  process id, and `running(pid)` still names the game) and its volume is the
  lowered one or part way along the ramp; the file is removed either way.
- **Closing the console window.** Windows ends the process on `CTRL_CLOSE_EVENT`
  (and on log off and shut down) without a `KeyboardInterrupt`, so `serve()`'s
  `finally` never runs. `serve()` therefore registers
  `watch_console_close(app.console_close)` (`SetConsoleCtrlHandler` through
  ctypes; not in a dry run), which in the seconds Windows gives puts the game
  back first, then ends a practice data run still on and writes it to the car
  book, then closes the radio log. `console_close_handler` runs it on a thread
  of its own and waits `CONSOLE_CLOSE_WAIT_S` (4 s) at most, so the close never
  hangs; Ctrl+C is left to Python.
- **Errors.** A session whose device went (`AUDCLNT_E_DEVICE_INVALIDATED`,
  `SessionGone`) is dropped. Any other error from Windows: whatever can be put
  back is, and lowering is off for the rest of the run (noted "off", printed
  once); the voice is not affected.
- **Notes** (`note(what, **fields)`, from the thread): "down", "up" (with
  `held_s`), "kept", "restored", "off". The app writes them to the radio log as
  lines with no call (`"event": "duck"`, radiolog.py) and prints "off" and
  "restored".
- **The mixer interface:** `sessions()` (the game's sessions, each with `key`,
  `pid`, `process`, `device` (optional: the same device or not), `get()`,
  `set(v)`, `release()`), `running(pid)` and
  `close()`. `CoreAudioMixer` is the real one: `IMMDeviceEnumerator`
  (`CLSID_MMDeviceEnumerator`) -> `EnumAudioEndpoints(eRender,
  DEVICE_STATE_ACTIVE)` -> `IMMDevice::Activate(IAudioSessionManager2)` ->
  `GetSessionEnumerator` -> `IAudioSessionControl2` (`GetProcessId`,
  `GetState`, `GetSessionInstanceIdentifier`) -> `QueryInterface
  ISimpleAudioVolume` (`GetMasterVolume`, `SetMasterVolume`). The vtable slots
  follow the method order of the Windows SDK's `mmdeviceapi.h`,
  `audiopolicy.h` and `audioclient.h`, written beside them in the code. Every
  COM pointer is released. The process name comes from
  `QueryFullProcessImageNameW`; when Windows will not open the process (access
  denied, as anti-cheat can do), from the session's own identifier
  (`GetSessionIdentifier`, slot 12: `...|<program path>%b{...}`,
  `name_from_identifier()`), said once on the console for a game, and
  `running(pid)` gives that name for a pid it was refused; only `Le Mans Ultimate.exe`,
  `iRacingSim64DX11.exe` and `iRacingSim64.exe` count (`is_game()`), and
  expired sessions are skipped. `all_sessions()` reads every session, for
  `tools/game_volume_check.py` only.
- **The setting:** `saved(settings)` reads settings.json's `"launcher"`
  (`"duck_game"`, `"duck_percent"`; on and 30 by default); run.py's
  `--duck-game` and `--duck-percent` win over it and pass `ducking_setting` to
  `App`. `make()` gives no ducker when it is off or 0, off Windows, or with
  `RACE_ENGINEER_VOICE_DRYRUN` set: the real mixer is never made in a dry run
  or in the tests, which use a fake mixer and `thread=False` with `pump()` and
  a fake clock.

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
| to the helper | optional in a line: `"priority"` (0 to 2), `"stale_s"` (0.1 to 60), `"tag"`, `"until"` (`{"lap": 12, "at": 12.95, "track": true}`: dropped once the car is past that lap, that place or in the pit lane; values not valid are left out) |
| to the helper | `{"cache": ["Box now.", ...], "speaker": "p254", "speed": 0.85}`: make these lines now and keep them, so they start at once when said; one at a time, and none is begun while a line is waiting, being made or being said |
| to the helper | `{"drop_info": true}`: an urgent call is being said by the other voice; stop the info line |
| to the helper | `{"moment": {"lap": 12, "frac": 0.81, "in_pit": false}}`: where the car is; a waiting line no longer true is dropped (`"dropped"`, why "past the pit entry", "the lap it was for is over" or "the car is in the pit lane") |
| to the helper | `{"clear": "session over"}`: a new session; every line still waiting is dropped, the one being said finishes |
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
works in km/h because the sources do. The player's own car is never an incident
(its spins and hits are `hits.py`'s).
Nothing is logged in the first 20 s of a session, after the flag, while the
source says there is no racing, or while more than half the cars on track (and
at least three) are below 60 km/h at once (a start, a full-course yellow,
iRacing's pace car).
`hot_spots()` groups incidents into 5% stretches of the lap.

### hazards.py

`CarsAhead` (the Engineer's, `state["car_ahead"]`) watches every other car on
the road ahead of the player, up to 400 m (500 m shown), by road distance round
the lap. A car is stopped under 10 km/h (6 mph) for 0.5 s; slow, for 0.5 s,
under 55% of the speed normally done at its spot and at least 50 km/h (31 mph)
under it. That speed is `SpotSpeeds`: the lap in 100 pieces, each the median of
the player's own last 5 passes in racing conditions (not in the pit lane, not
driven live, the formation, a full-course yellow), else the lap profile at the
player's best lap (`profile_speed`, once learnt from laps); with neither, no car
is slow. Either way it is the lowest of the piece the car is in and the pieces
either side: a piece is a mean over its length, and on a long lap (Le Mans, 136 m
a piece) one can hold the end of a straight and the whole of a hard stop for a
hairpin, so its mean is far above the speed at its slow end and a car braking
there would be called slow. Never the player's car, a car in the pit lane or its garage, or out of
the race; never slow on its way into the pits (`pit_state` 1 or 2, iRacing's
`approaching_pits`), under 10 s out of the pit lane, or under a full-course
yellow. A car is due 40 m to 400 m ahead with the player closing at 3 m/s or
more and reaching it within 8 s. Quiet (`quiet`) with no car, after the flag,
in the pit lane, not driven, in Lone Qualify, at the start (`no_racing`), with
the player under 50 km/h, or most of the field slow. `HazardWatch` (PitCalls'):
the call for the cars due, with any stopped or slow within 100 m beyond; once a
car, again 30 s on, slow then stopped at once, a car stopped off the track where
it was said not again. `track_place()` turns Le Mans Ultimate's `mPathLateral`
and `mTrackEdge` into the side and off the track (`CarSnap.side`,
`CarSnap.off_track`). `phrases()` is every call it can make: server.py has the
voice make them beforehand with the traffic calls (`Speaker.precache`), so one
starts at once (the voice helper keeps up to 160 lines made, `CACHE_MAX`: the
traffic calls need about 20, these 28). Read-only.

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
  Setup page:       http://localhost:8765/setup   (voice, Claude key, updates, Stream Deck)
  From another PC:  http://192.168.1.50:8765
  Pit screen there: http://192.168.1.50:8765/pit
```

The same addresses are served at `/api/info` and shown on the main page.

### trackguide.py, trackcorners.py: Track Guide Mode

Track Guide Mode (`run.py --mode track-guide`, the start window's **Mode**;
`App.mode`): Bernie says a short tip before each corner and nothing else. Le
Mans Ultimate only for now. Not yet tried in the real game.

**trackguide.py** is the mode's own logic: standard library only, with no
file, request or voice of its own. A `TrackGuide(True, lookup=...)` is made
with each Engineer (`App._new_guide`), and `update(snap, state)` gives
`(state["track_guide"], lines)`: the dict the pages draw, and the
`GuideLine`s to say now (a `str` with `kind` `"opening"`, `"disabled"`,
`"on"` or `"tip"`, `until`, `stale_s` and the one tag `"guide"`; never
urgent). It never raises: a fault is kept in `fault` and the last dict is
given again.

- **Allowed or not** (`_not_allowed`): `extra["game"]` is `"lmu"`,
  `extra["session"]` is 0 to 4 (a test day, practice 1 to 4), and no car but
  the player's is on track (`in_pit` false) on `OTHERS_UPDATES`, 3, updates
  running. Otherwise the reason is kept for the session (`WHY_GAME`,
  `WHY_SESSION`, `WHY_CARS`), `DISABLED_WORDS` is said once and the status is
  `"disabled"`.
- **The run.** The opening call (`OPENING`; `OPENING_NO_DATA` for a layout
  with no guide) as the car moves away in the pits (over `MOVE_KPH`, about 3
  mph), or at once on track. The warm-up is `WARMUP_CROSSINGS`, 4, crossings
  of the line counted from `lap_frac` (from over 0.9 to under 0.1, or the lap
  count going up there), and only after the car has been between 0.1 and 0.9
  of the lap: never in the pit lane, never after rolling back over the line.
  Back in the garage (`_to_garage`: the garage flag in a visit not driven
  into, the car suddenly in the pits under `TELEPORT_KPH`, or
  `extra["in_realtime"]` false with the car in the pits) the count is zero
  again and the opening call is owed; a stop driven into resets nothing.
- **Where the corners are.** The research places are 20 to 100 m out and the
  game's zero is not the real timing line, so the corners are learnt from
  the driver's own laps and the research only names them. `SpeedRecorder`
  keeps the speed in pieces of about 5 m (`BIN_M`) while the car is driven on
  track (`model.not_driven()` None), each full clean lap made whole, the last
  3 (`KEEP_LAPS`); `trace()` is their middle value piece by piece.
  `find_slowdowns()` smooths it over 25 m and gives each slow-down that loses
  at least `DROP_KPH` (about 7 mph) and `DROP_SHARE` (6%): its slowest point
  and its braking point (the last place within 2% of the speed before it),
  read from the lap's fastest point round so one across the line is whole.
  `line_up()` scales the research places by game length over research
  length, looks within 400 m either way in 5 m steps for the one shift that
  puts the most corners within 120 m of a slowest point, pairs corners and
  slow-downs in lap order (`_pairs`), and is accepted with at least 60% of
  the `key` corners and 3 corners matched. A matched corner is spoken before
  its slow-down's braking point; one with no slow-down keeps its shifted
  research place and is spoken only with a tip. Until a fit is accepted the
  status is `"learning"`; a later fit that is not accepted leaves the last
  accepted one.
- **The tips** (`_tip`). `corner_lines()` makes "<say or Turn n>. <tip>" from
  the class group's tips (`class_group()`: `"gt"` or `"proto"` first, then
  `"all"`), or "Turn 6, left." with none; a corner's line moves on one each
  time it is passed, once a lap. Each line is as the voice takes it
  (`said()`): `voice.plain()` puts a space, with no pause, for anything but
  plain letters, figures and a few marks, so in the said line accents come
  off (Portimao and Paul Frere are said in plain letters), ";" is "," and
  "?" and "!" are ".", and a place in figures is in words ("13th Corner" is
  "Thirteenth Corner", `ordinal_words()`). The corner's `name` and its tip
  on the screen stay as written. `speech_s()` times a line by the words she
  really says (`voice.spoken()`: "150" is four words). A line starts when
  the time to the braking
  point (`_eta`: the distance over the speed now, or the learnt laps' time
  for the stretch less 15% when that is sooner) is down to its length at 2.6
  words a second plus 2 s, so it ends 1.5 s before the braking point; one
  that could not end 1 s before it is dropped. Its `until` (`{"track": true,
  "at": lap + frac}`) and `stale_s` make the voice's queue drop a late one
  too. Of two that cannot both fit, the `key` corner's is said, else the
  earlier one's. One line an update at most; none under `MIN_TIP_KPH` (about
  19 mph), in the pits, with the car not driven, in the warm-up or while
  disabled.

**trackcorners.py** reads the packed corner data once,
`race_engineer/web/track-corners.json` (beside the pages, so the build's
`--add-data` of `race_engineer\web` carries it, and never served: the server
sends only the names on its own lists), and finds the layout the game is on.
The file (v 1) has `names` (the game's track name folded with
`schedule._fold`, to a layout key and the game's lap length), `venues` (venue
words for the layouts whose name in the game has not been seen) and `layouts`
(`title`, the research length `len`, `sure` `"ok"` or `"guess"`, and the
corners `c` in lap order, or `same` for a layout with another's corners). A
corner is `n`, `name`, `say`, `dir`, `pos` (metres from the research's line;
null: never spoken), `key` and `tips` (`all`, `gt`, `proto`).
`lookup(track_name, length_m)` finds the layout by name with the lap length
within 0.5%, else by a venue word and the nearest length within 1.5% with
every other layout of the venue at least 1% further off; never by length
across venues, and by name only where two layouts of a venue are within 2.5%
of each other or one has no length. A layout that is a guess, or has no
length or no places, comes back with `guide` false and `why`. A name and
length that find nothing are printed once ("Track guide: no corner data for
..."), so they are in `app.log`. Nothing in it raises: no data is no guide.

**The gate** (server.py). In Track Guide Mode one gate in `App._say`
(`guide_pass()`) lets through only: the guide's own lines (`src` `"guide"`);
`even_if_off` (the voice key, the voice test); pit calls of `Call.kind`
`"limiter"`; and pit calls of kind `"puncture"`, `"lost"` or `"failed"`
(`pitcalls.SHORT_KINDS`), said as `Call.short`: the warning and "Box this
lap." alone (a call iRacing's closed pits worded again has no `short` and is
said as it is). Every other line stops there, after it has its number: the
radio log has it as made and dropped, why "track guide mode", and the voice
never sees it, so there is no "Last call:", no voice report and nothing said
again. `App._new_guide()` also makes the session's `Radio`, `PitCalls` and
`Traffic` with their switched calls off (nothing is saved by that), switches
Ask Bernie off, and the session's Engineer gets a `Strategist` that is
switched off, so Claude is never called. `set_voice` keeps the traffic choice
but leaves this run's traffic calls off; `key_action` does only `voice` and
`repeat` (the guide's last line, `_guide_said`); `ask_bernie` and
`lock_bernie` do nothing, and `POST /api/bernie`, `POST /api/plan` and `POST
/api/datarun` answer 409 with the reason. `App._guide_tick()` runs after
`engineer.update` in a `try`; `App._speak()` hands the guide's lines to the
voice after the pit calls (`_guide_speak`) and gives the Piper voice the
layout's lines to make ahead (`_guide_phrases`: the limiter's two and up to
94 of the guide's, the ones heard first, 96 in all). `/api/health` has
`"mode"`.

### server.py

`App` owns the source, the Engineer, PitCalls, the Strategist and the Speaker,
and runs the polling loop. `App.set_voice()` checks and applies a
`POST /api/voice` body (all of it or none of it) and saves the voice chosen in
`settings.json`. `App.streamdeck_info()` is `GET /api/streamdeck`: the path a
Stream Deck start key runs and the icons folder (`streamdeck.info()`) to a
loopback client only; any other client gets `{"local": false}` and no path (a
folder path can carry the Windows user name). `App.claude_info()` and `App.claude_post()` are
`GET`/`POST /api/claude`: the post is taken only from a loopback address, as
JSON, with no `Origin` or the app's own, at most 4 KB, with a key of the right
shape, and the key never goes into an answer or the console; the strategist does
the checking and saving. The state carries the same Claude status as `claude`.
`App.results_info()` and `App.results_post()` are `GET`/`POST /api/results-folder`
(results_xml.py): the status says found or not and how, never the path; the post
takes the same rules as the Claude key (loopback only, JSON, the app's own
`Origin`, at most 1 KB) and refuses a folder that is not there. `App.results` is
the `Watcher`; `App._queue_results()` puts the race on its list at the flag +
60 s, at `_new_engineer()` and at `_wait()`, and each update sets
`state["stops"]["check"]` from `Watcher.summary()`.
`App._new_engineer()` calls `strategist.new_session()` (if the strategist has
one) before it makes the new Engineer, so the Claude link forgets the last
session's re-check, answer and incident numbers; it also drops the last
session's held calls ("session over") and every line still waiting in the
voice's queue (`Speaker.clear`: the one being said finishes), closes its radio log and starts a new
`RadioLog`, given to the Radio and PitCalls. `App._wait()` closes a live radio
log when the game goes away and starts one that goes on with its numbers (the
same file, if the session comes back); `App.close()`, at the end of `serve()`,
closes it as the app stops. `App._say()` hands every call to the Speaker with
its number and its log (and makes one, logged as made, for a call that has
none: traffic calls, the keys' reports, the voice test; a repeat is marked
`repeat` with the repeated call's `worded_at`); `Speaker.on_event` sends each
event to the log that made the line (`Line.owner`).
`App.ask_bernie()`, `App.lock_bernie()`, `App._bernie_tick()` and
`App.bernie_post()` (`POST /api/bernie`: any page of this app, an `Origin`
naming the address it was sent to, at most 200 bytes) run Ask Bernie
(bernie.py); the state carries `bernie` and `claude.tick`.
`App.plans_info()`, `App.plan_info()`, `App.plan_figures()`, `App.spreads_post()`,
`App.plan_post()` (with `App.plan_use()` for `{"use": id}`) and `App.datarun_post()` are the race plan's six
addresses (`GET /api/plans`, `GET /api/plan`, `GET /api/plan/figures`, `POST /api/plan/spreads`,
`POST /api/plan`, `POST /api/datarun`; see
[raceplan.py, datarun.py](#raceplanpy-datarunpy-the-race-plan-and-the-practice-data-run)).
Their posts must be `application/json` with a length, at most 4096 bytes (100
for `/api/datarun`), and are checked key by key (`plan_body()`,
`spreads_question()`, `plan_checked()`); a refusal is a `Refusal(status,
words)` answered as `{"ok": false, "error": words}`. They are taken from a
tablet too, under the same `Origin` rule as `/api/select`. A wrong method on
them is `405` with an `Allow` header. The Race plan page is gone: `/plan` is
not in `PAGES` and answers `404`.
`make_handler()` builds the request handler (the
endpoints are listed in [API.md](API.md)); its `timeout` of 10 seconds closes a
connection whose request never arrives in full (a short body, an unfinished
request line) instead of holding the thread for ever. Before any path is looked
at, every request's `Host` header goes through `host_refusal()`: `name_allowed()`
lets in IP addresses (`is_ip_literal()`: the whole name must parse, an IPv6
scope only as a plain interface number or name; rebinding needs a domain name),
`localhost`, this PC's own names
(`own_names()`: `socket.gethostname()` alone or with `.local`, `.lan`, `.home`,
`.localdomain`, and the `socket.getfqdn()` name; worked out once, in the
background at `serve()`) and `App.allow_hosts` (`--allow-host`,
`allow_host_names()`, each part checked against the ASCII `HOST_LABEL`); anything else gets a plain-text `403` saying how to
open the app instead. Every `POST` then goes through `origin_allowed()`: no
`Origin` is taken (scripts, Stream Deck plug-ins); an `Origin` must be http(s)
on an allowed name with the same name and port as the `Host` (the loopback
names count as one), else `403` before the route runs. `POST /api/select` and
`/api/voice` read their body with `read_json_body()`: empty, over 200 bytes,
not JSON or not an object is `None`, answered `400`; `/api/select` also needs
the `id` key present (unlocking is `{"id": null}`, never a default), refuses
unknown fields and takes `target` and `box_lap` only as whole numbers or null.
The handler's `end_headers()` adds `SAFETY_HEADERS` to every answer (pages,
files, API, the host refusal and the standard library's error pages alike):
`X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY` and
`Content-Security-Policy: frame-ancestors 'none'`, so no answer is read as
another type and no other site can frame a page. The pages are `PAGES`
(`/stops` and `/setup` included); `/tabs.css` and `/tabs.js` come from the small `STATIC`
map next to `ICONS`, with their own types; the chequered flag's video and
still (`/chequered-flag.mp4`, `/chequered-flag.jpg`) come from `MEDIA` through
`_send_media()`, to `GET` and `HEAD` only (any other method `405`), whole
(`200`) or one byte range (`byte_range()`: `206`, or `416` for a range not
answered), because Chrome and Edge ask for a video in pieces; nothing else in
`web/` is sent.
`serve()` binds the port, prints the
start-up lines (with "Voice: Piper p254 (Surrey male), speed 0.85" or "Voice:
Windows voice, ...") and serves forever. On Windows the port is taken with
`SO_EXCLUSIVEADDRUSE`, so a second copy on the same port fails with a plain
message ("Cannot open port 8765 ... Is the race engineer already running?")
instead of silently sharing the port, and exits with code 3
(`updater.EXIT_PORT_BUSY`), so a trial start of a new version that finds the
port taken is not counted as a failed version.

Updates in the server: `serve()` sets `App.updater` before `App.start()` and
starts the updater's thread after it. `App.update_info()` and
`App.update_post()` are `GET`/`POST /api/update`: the post takes the same rules
as the Claude key (loopback, JSON, own `Origin`, at most 1 KB, known fields
only) and is refused with 409 while `App.update_hidden()` (a live session, the
demo race included, or the updater's game gate). `App.update_health()` is the
`"update"` part of `/api/health`; nothing about updates goes into the state.
`App.live_game()` (a live session that is not the simulator) is what the
updater's gate is given. `when_ready()` calls `started` once `App.first_pass`
is set (the polling loop has been round once), so `update\started.json` means
the port is bound, `App.start()` has run and a poll pass is done.

`App.mode` is `"engineer"` or `"track-guide"` for the whole run (`run.py
--mode`; `/api/health` `"mode"`). What Track Guide Mode changes here (the
gate in `_say`, `_new_guide`, `_guide_tick`, `_guide_speak`, the keys and
the refused posts) is under
[trackguide.py, trackcorners.py](#trackguidepy-trackcornerspy-track-guide-mode).
`App.saved_plans_count()` is `state["saved_plans"]`: how many plans
`GET /api/plans` would list for the session now (every saved plan with no
session), put in on every update and in the waiting state so Main can hide
Execute Race Plan at 0. It looks at the saved plans file's time and size at
most once in `PLANS_LOOK_S` (1 s), reads it again only when they have
changed, and counts again only when the plans or the session have; a fault
gives 0 (`_plans_shown`). This is the update loop's thread, so the read
never pauses (`savedplans.read(..., wait=False)`: one try, where a request's
read tries a refused file again for about 0.3 s): a file another program
holds for the moment leaves the plans last read in place, so the button
does not go, and is tried at the next look.

### updater.py

Updates, from 0.7.0. Standard library only; the design and its safety record
are in [AUTO-UPDATE-PLAN.md](AUTO-UPDATE-PLAN.md).

- **Kinds.** `install_kind()`: `packaged` (the download with a `files.txt`: may
  update itself), `source` (from source, a git checkout or a download with no
  `files.txt`: tells only) and `copy` (`update\new`, `update\previous`: never
  changed). Modes `auto`, `tell` and `off` are kept in `settings.json`
  (`"update": {"mode"}`); `--no-update-check` or
  `RACE_ENGINEER_NO_UPDATE_CHECK=1` is off for the run.
- **The gate.** `game_running()`: a game in the process list, iRacing's map
  saying it is connected, Le Mans Ultimate's map naming an open window, or the
  app's own live session. While it is closed nothing is checked, downloaded,
  unpacked or installed; a download pauses before each 256 KB.
- **Where from.** `Source`: `latest.json` from the latest release of the fixed
  repository; zip addresses built from the repository and a checked version,
  never read from the file. HTTPS only, redirects only to `github.com` and
  `*.githubusercontent.com` (`url_allowed()`). `RACE_ENGINEER_UPDATE_URL` is
  honoured only for 127.0.0.1, ::1 and localhost (a fake release).
- **What is checked.** `parse_manifest()` (schema, versions, names, sizes,
  SHA-256, voice id, notes); `download()` (Range to carry on, size and SHA-256
  at the end); `unpack()` (zip-slip, reserved names, size caps, then every file
  against `files.txt`); `conflicts()` and `folder_problem()` (Program Files,
  OneDrive, writable, path length, disk space); then the new copy's own
  `--self-test`. A failed fetch backs off per version (`fetch_failed` in
  state.json: 5 minutes after a cut-off, growing; 1 h, 6 h, 24 h after
  anything else); Download skips the wait.
- **The swap.** `at_start()` at the next start hands over to
  `update\new\RaceEngineer.exe --apply-update` (`apply_main()`), which waits
  for the old copy, takes the folder lock (`FolderLock`, a named mutex), and
  `Swap` moves the old files to `update\previous` and the new ones in, with
  `journal.json` written before each step so a crash or power cut is finished
  or undone at the next start. The new version starts on trial
  (`RACE_ENGINEER_TRIAL=1`) and must write `started.json` within 90 s; if it does
  not (or exits other than with code 3), the old files go back and the old
  version starts. `update\previous` (Go back's copy) is set aside as
  `update\previous.old` during a swap and put back if it is undone. `_undo()`
  marks its stages in the journal (`undo_removed`, `undo_moved`), so it is safe
  to run again. `start_after()` makes sure a race engineer opens at the end
  (the start that handed over said it would): after `installed` only if the
  trial start of this run is not up (the result's `running`; a swap finished
  from an earlier run's `started.json` starts it with `child_env()`), and
  after `nothing` (no journal left: another start put it right first) an
  ordinary start too, and after anything else (stuck too) the version in the
  folder with `RACE_ENGINEER_UPDATE_HELD`, so no second hand-over on that
  start, not even to a repair. The updater's own copy, started by hand with a
  journal there, does the same; like a start from the main folder it first
  asks the game gate, and while a game runs and the folder holds one whole
  version it changes nothing and starts nothing (`FIX_LATER`, with its window
  kept open so the line can be read). A damaged `update\new` (`NotUsable`) is thrown away and
  fetched again. A journal that cannot be read (`read_journal()`) is put aside
  as `update\journal.bad` when the race engineer's program is there, and that
  start runs as it is. With no source copy to hand over to, `at_start()`
  repairs in place only what moves no program file (`Swap.in_place_safe()`:
  finishing from `started.json`, or an undo with nothing left to move), as
  that process's own exe and DLLs are in use; otherwise it tells the driver
  (`REPAIR_BY_HAND`). The tidy-up after a good start (`cleanup()`) waits for a
  start with no game running.
  `child_env()` leaves both one-start markers out of every later start. Settings, logs, recorded maps and `update\` itself are never
  moved (`protected()`); a shipped map is added only where none is, and
  `plan()` checks each map that will be copied against `files.txt` first, as
  it does every other file.
- **The thread.** `Updater` checks at most once a day, fetches in `auto` mode,
  and gives `status()` and the actions to `/api/update`. state.json and
  pending.json record where they came from (`Source.key`: `"github"` or the
  loopback address), and work staged from another source is not used. From
  source the state is kept in memory, so nothing is written into the folder. `Launch` starts the
  programs (tests use a stand-in).

### web/

Five static pages (the four screens and `setup.html`), each with its own small script and no build step. Each links the race
engineer's icon, `favicon.ico` (16 to 64 px; `favicon.png` is the 64), which the server sends at
`/favicon.ico` and `/favicon.png` (`server.ICONS`); `tools/make_app_icon.py` draws both.

**The chequered flag** (`chequered-flag.mp4`, 10 s, and `chequered-flag.jpg`, its still; sent
by `server.MEDIA`). `index.html` and `pit.html` each have one `#chequered` box with a `<video>`
in it (`muted playsinline preload="none"`, no `src`, `poster`, `loop` or `controls` in the tag),
straight after the tabs, `position:fixed; inset:0` and above every other `z-index`, the tabs
included. `drawChequered(s)` runs on every `/api/state` poll (in a `try`, so it never stops the
rest of the screen): when `s.chequered` has an `id` not yet played (kept in `sessionStorage`, so
a tab change does not play it again), and the state is neither `error` nor `waiting`, it sets the
poster and the `src` then, plays it muted and once, and shows the box only once it plays. It goes
on `ended`, on `error` (a browser that cannot play it shows nothing), at once on a tap or click,
and after 20 s at most if the video stalls (the `setTimeout` in `drawChequered`).

**The touch tabs** (`tabs.css`, `tabs.js`; plan in
[TOUCH-TABS-PLAN.md](TOUCH-TABS-PLAN.md)). Every page starts its `<body>` with the same
`<nav class="tabs" aria-label="Screens">` block of four links, Main (`/`), Pit (`/pit`), Stops
(`/stops`) and Review (`/review`), the page's own carrying `aria-current="page"`. In `<head>`,
`/tabs.css` is linked after the page's own `<style>` (so it wins over Pit's body padding) and
`/tabs.js` is loaded with `defer`. `tabs.css`: a sticky top bar (`z-index: 50`), tabs
`clamp(64px, 8vh, 80px)` tall, gaps `clamp(12px, 1.6vw, 24px)`, 16 px clear below, labels
`clamp(20px, calc(2.2vw + 6px), 30px)` (2 px side padding and -.02em from 360 to 419 px wide, so
"Review" fits; 17 px under 360 px wide; `justify-content: safe center`); the current tab white-bordered
and underlined; `:active` only, no `:hover`; a dashed white focus outline; `color-scheme: dark`.
A page with body padding declares `--page-pad-x` and `--page-pad-top` (Pit), and the bar's
negative margins reach the edges. Phones on their side (landscape, at most 560 px tall, under
1000 px wide, a coarse pointer) get a left rail instead, its tabs top-aligned with fixed heights
(`vh`, then `dvh`) and the content pushed right by `html body { padding-left }`, 40 px clear of the
rail, because on most phones the lower tabs sit level with Pit's Ask Bernie and Lock rows. `tabs.js`: one
navigation per tap (a "going" latch cleared on `pageshow` and after 3 s), nothing on the current
tab, and before moving `GET /api/info` with an 800 ms `AbortController` time-out: with no answer
the page stays and shows "App not answering: staying on this screen" for 3 s. Only the four fixed
addresses are ever opened; no `innerHTML`, no key handlers, no query strings. `window.tabsCall(state)`
sets the Pit tab's BOX cue from the state (`box`: box this lap or next, amber; `now`: the pit
screen's red states, "BOX NOW"), following `pit.html`'s `drawCall`, and no cue for a state with
`error` (the data stopped, the last state frozen); Main and Setup call it as soon as each `/api/state` poll
arrives, before drawing, the Stops placeholder once a second, and on Review `tabs.js` polls
`/api/state` itself once a second. With no state for 3 s (the pages swallow failed polls) a
1-second check, `window.tabsStale`, puts the tab back to plain "Pit", so a call never sticks. Pit
never shows the cue in its own tab.


- `index.html` (`/`), **one screen on any landscape window** (no phone layout
  by width: the `max-width: 1000px` query is gone, after Main stacked five
  screens tall on a 1080p projector at 200% scaling, 960 x 540, on 18 December
  2026). Everything under the tabs is in `#fit-slot > #fit`, laid out on a
  fixed canvas and scaled by `fitScreen()` (a CSS transform, `--fit-z`):
  1600 x 900 with all three columns when `min(w / 1600, h / 900)` is
  `PAGED_UNDER` (0.85) or more; else 1280 x 720 with a window at a time
  (`main.paged`, `data-page` 1 the car and the track, 2 strategy and timing, 3
  weather and drivers when one is shown), turned by the arrows `#pg-prev` and
  `#pg-next` (64 real px wide, in `#deck` beside `<main>`, never over it;
  `#pg-count` "2/3") and by Left/Right arrow and Page Up/Down (only while
  paged, not while typing, one window a press); under `FIT_MIN` (0.5) or
  upright, `html.stack` stacks the panels and the page scrolls. After each
  draw `fitOver()` finds a column taller than its box and the scale comes down
  at once (four steps at most, never under the floor; then the column
  scrolls); it grows back only on a resize, a change of window or a 10 s
  check, and only by 5% or more. The header chip `#h-view` cycles the Screen
  choice, Auto / All on one screen / Windows (`localStorage` `main-screen`,
  per browser; "All" goes down to `FIT_MIN_ALL`, 0.4); the chosen window is in
  `sessionStorage` (`main-window`). The header and `#guide` are above `#deck`,
  on every window. Nothing holds the window: Ask Bernie, whose offer held
  window 1 while it was on Main, is on the Pit screen only. The full account is in
  [TOUCH-TABS-PLAN.md](TOUCH-TABS-PLAN.md#main-on-one-screen-and-pit-on-a-short-screen).
  The flag chip says "Full course yellow" only when
  `session.full_course_yellow` is true, else it names every lit sector
  ("Yellow: sectors 1, 2, 3"); the same on Pit. What it shows:
  map with cars and incidents, fuel and energy (with the
  fuel-ratio line for a fuel-ratio car), tyres, the Drivers panel in a team
  race, plan cards you tap to lock (each with where its next stop comes out,
  "out P14 (P5 in class) est.", and its swaps), the undercut and cover cards
  (U, D) with the undercut reason and tyre-fade line, the locked-plan banner,
  timing, incidents and the address for other PCs. No set-up panels: the
  header's `#h-setup` ("Setup") is a plain link to `/setup` that is always
  there while no session is live (`drawSetupChip()`, from `liveSession` in the
  state; hidden once live). Main shows no version and no update news, and
  never reads `/api/update`: that is on `/setup` and in the start window.
  With weather: the header's weather chip, the Weather panel (rain, track wetness and trend,
  temperatures and wind in mph, the ten-minute sparkline, the class's cars per
  kind of tyre, the car's compounds and pit menu), the kind of tyre in the
  Tyres header, the crossover line and its sum in the Strategy panel, and the
  Tyre column (S, I, W; worked-out kinds in grey italics) in the timing table.
  After your own hit (`state["incident"]`, `state["damage"]`; `HIT_KIND` words
  it "Spin", "Contact", "Tyre hit" or, for kind `"damage"`, "Body damage"): the
  wheels that
  lost 1% or more get a red edge and "−8% in the spin"; an amber line
  (`#t-incident`) above the set line says what it took, how uneven the set is
  (from 5% apart), and the repair ("about" for the app's estimate), "still
  measuring" while it is open, and on iRacing that tyre wear is measured at the
  stop; the Tyres heading says "re-measuring since the hit" while
  `tyres.rate_since_hit` is not null; a line under the Strategy headline
  (`#s-incident`) says Claude is re-checking, has re-checked, or that the plans
  were re-estimated; a plan's first stop shows "repair +25 s".
  The **Practice Session** button (`#practice`, `#ps-go`) is the first thing in
  the first column, above the map (window 1), where Ask Bernie was: 64 real px
  tall at least and 40 real px in from the left arrow. A tap opens a modal
  `<dialog>` (`#ps-dlg`, `showModal()`, outside the scaled canvas) asking for
  the session length, **60 minutes** or **90 minutes** (`POST /api/datarun
  {"on": true, "minutes": 60 or 90}`), or, while `state.data_run` is on,
  **Stop the data run** (`{"on": false}`); **Cancel**, a tap outside it and
  Escape close it, and the window arrows and keys do nothing while it is open.
  It closes once the app takes the request; a refusal is shown in it
  (`#ps-msg`, `textContent`) in the app's own words and it stays open. While a
  run is on the button reads "Practice Session: " and the run's phase in a
  short word (`PS_PHASE`).
  Beside it, the same size (`#practice>button`, each half the row), the amber
  **Execute Race Plan** (`#rp-go`): a tap opens `#rp-dlg` (a modal `<dialog>`
  like `#ps-dlg`, closed the same three ways, the arrows idle while it is
  open), reads `GET /api/plans` and lists each plan as a big button (its name,
  `summary`, track, car, class and saved time; a tick for the one in use). A
  tap posts `{"use": id}` to `/api/plan`; it closes once the app takes it, and
  a refusal is shown in it in the app's words (`#rp-msg`). The **RACE BRIEF**
  card (`#brief`, under `#stopbox`, in the canvas so `fitScreen()` makes room
  for it) is drawn from `state.race_brief` by `drawBrief()` (only when it
  changes; `asked` left out): an SVG strategy line (`#br-line`, viewBox 1560
  wide, height to fit) as the start window draws it (briefwindow.py): START's
  load and tyres on the left, lap 1 to the flag, at each box lap a circle with
  the car from above (new tyres white), "BOX L17" and its window above, the
  fuel in the game's order, each corner's wear and the tyre call below, then
  the stop's "if wet" fill in teal (`brWet()`, "(estimate)" unless worked on
  wet figures; a stop too close to the one before drops a level), the flag's
  lap and wear, PLAN X
  and its name on the right. A plan for another track or class shows only its
  line (`#brief.off`). Every word goes in with `textContent`.
- `setup.html` (`/setup`): the set-up panels that were on the main page, moved
  as they were, with the tabs bar (no tab is current: it is not a tab) and a
  note that the start window has them too. The first-run and after-update
  cards (`#upd-card`) and the what's-new box (`#upd-news`) at the top, then the
  Voice panel (on or off, the helper's state, the voice and speed pickers, the
  faster-cars tick and "Test voice", which `POST /api/voice`; the pickers are
  not redrawn while in use or for about 1.5 s after a choice, so an older
  state cannot flick them back), the Claude link panel (the status in plain
  words; on the PC running the app only, "Add key" with a password box that is
  emptied as the key is sent, "Remove saved key" and a link to get a key;
  server text goes in with `textContent`; hidden with `off` and
  `not_included`), the Updates panel (`GET`/`POST /api/update`; Install and Go
  back ask first) and the Stream Deck panel (`GET /api/streamdeck`: on this PC
  only, the path a **System > Open** key runs, a **Copy** button with a
  select-and-copy fallback, and the steps; hidden on a tablet). Updates and the
  Stream Deck hide while a session is live, with a one-line note saying so. It
  polls `/api/state` once a second and hands each state to `tabsCall`, so its
  Pit tab carries the pit call too. (The Race plan panel is gone with the Race
  plan page.) The LMU results folder's box
  shows the grey hint "Found automatically, nothing to set" as a label over
  the empty box (never its text, so it is never saved), and the Pit times
  learnt panel shows `state.stops.learnt.problem` in amber (`#l-problem`).
- `pit.html` (`/pit`): one big instruction for driving (with "DRIVER CHANGE",
  "BOX FOR WETS" with the evidence, what to take ("All New Wets") and "Out P14" for
  the stop, shrunk to fit the box), one short weather chip in the top bar, a
  warning row (every warning, "Pit menu: set New Wet", and the undercut offer or
  risk), laps left on fuel, energy and tyres, big lock buttons (U and D too
  while offered), and the voice switch and "Test voice" button. Each `.gauge`
  is a size container and its figure is sized from the gauge's own height
  (`cqh`, with the older `vw` rule first for a browser without container
  units), so it never leaves its box: on the 960 x 540 projector the gauges
  had 56 px for 100 px of figures. Ask Bernie and the plan buttons share one
  wrapping row (`#actions` holds `#bernie` and `#buttons`). The plan on offer
  and Lock this plan have a row of their own above it (`#offer`, shown only
  with an offer, wrapping on a narrow screen), so an offer coming or going
  never moves a button; and a press on a plan or voice button within
  `MOVED_MS` (0.7 s) of the buttons moving for any other reason (the "Last
  call" line under them growing) is not taken (`noteButtons`). After your own
  hit the alerts row has an amber line (`#c-inc`, "SPIN: FL −8 · RL −5 · repair
  +25 s · plans re-checked"; "BODY DAMAGE" for kind `"damage"`) while it is
  fresh (open, under 90 s old, being
  re-checked, or a repair of 1 s or more still to come; a `minor` one only
  while open, under `INC_MINOR_S`, 60 s, old or being re-checked, not for its
  repair), and the tyre gauge
  shows all four corners (FL FR / RL RR, the hit ones in red) only after a hit
  that took 1% or more off a wheel. Under the gauges and above `#offer`,
  `#cond` (`drawCondition`, written only when its words change, with
  `textContent`) is one small line with what the damage costs
  (`state.damage.cost`: "Damage: measuring what it costs, 1 of 2 clean laps",
  "Damage costs 0.8 s a lap · 8 laps after the stop: not worth repairing
  (repair 33 s)") and the car's condition (`state.condition`: "Car condition
  (the game's figures, scale not known): aero 0 · suspension FL 0 FR 0 ..."),
  hidden when neither is there; never a percentage.
- Pit: ASK BERNIE (`#bernie`; `/bernie.png`, a copy of
  `streamdeck/png/bernie.png` made by `tools/make_streamdeck_icons.py`). It is
  not on Main, where the Practice Session button has its place. On Pit
  it shares the `#actions` row with the plan buttons. The
  big button (`POST /api/bernie {"action": "ask"}`), the plan on
  offer from the state's `bernie.plan`, **Lock this plan** with the seconds
  left (`lock_left_s`); greyed when off. `#bn-lock` and `#bn-claude`
  are hidden by the stylesheet, so the script shows them with a real display
  value (`block`, `inline-block`): clearing the element's own style, as it
  did, left them hidden, and Lock this plan had never been on screen. Under the button's name (`#bn-sub`)
  only what it is doing: "Off", "checking…", "saying the plan…" or "press
  again to lock", and nothing while it waits (`small:empty` is hidden). "✓ API" shows
  when `bernie.claude`, beside the button's name
  (`#bn-claude`). Server text goes in with `textContent`.
- `stops.html` (`/stops`): for now a placeholder in the house style, with the tabs, saying the
  Stops screen is coming and that rivals' stops appear there once the app has recorded some.
- `review.html` (`/review`): logged laps per track and session, with a tread
  chart, each session's conditions, and per lap the rain, wetness, track
  temperature and tyre (wet laps tinted); the Note column names a lap's hit
  ("spin −8% FL, −5% RL, damage +3", the damage only when it rose).

**Track Guide Mode** (`state.track_guide`). `index.html` and `pit.html` each have
one `#tgm` section (`position:fixed; inset:0; z-index:1000`, under the chequered flag and over the
tabs) that `drawTgm(s.track_guide, s.waiting)` shows while `track_guide.on` is true: "TRACK GUIDE
MODE", the status in words (`TG_WORDS`: WAITING, WARM-UP, LEARNING THE TRACK, GUIDING, DISABLED, NO
GUIDE FOR THIS LAYOUT) with its line under it (the warm-up's label, the reason, or the next corner as
"Turn 1 . TGR Corner . right" with a middle dot, and its tip), "Last call: ..." and the layout. Every
word goes in with `textContent`; type is sized by `clamp()` on the screen's width and height. While
it shows, the page sets `html.tgm` (the tab bar is hidden), makes everything under it `inert`, closes
an open dialog on Main, and never plays the chequered flag over it. `tabs.js` (`guideMode`) sets
`html.tgm` on the other pages from the same state, where `tabs.css` hides the Stops and Review tabs
and a `.tgm-cover` built there covers Stops, Review and Setup ("Track Guide Mode is on"), with
everything but the bar `inert`; those pages ask for the state once as they open so the cover is
there at once, and the Pit tab carries no pit call in the mode. Off, all is as it was.

**Execute Race Plan** on Main (`#rp-go`) is hidden unless `state.saved_plans` is 1 or more
(`rpShow`; hidden until the first state arrives).

**The corner data** (`track-corners.json`) lives in this folder so the download carries it with
the pages, but it is not a page and is never served (trackcorners.py reads it).

The main and pit pages poll `/api/state` every 250 ms and draw only when the
answer has a `session` key. Speeds arrive in km/h and are shown in mph.

## Threads and processes

| Thread or process | Started by | What it does |
|---|---|---|
| Main thread | `serve()` | Runs the HTTP server (`ThreadingHTTPServer`). |
| One thread per HTTP request | the server (daemon threads) | Copies the pre-encoded JSON under `App.lock`, reads history files, or takes a POST. |
| Polling loop | `App.start()` (daemon) | Polls the source and runs the update above, about ten times a second. |
| `lmu-web-api` | `LmuSource.poll()`, the first time the game is found | Wakes every 5 s and GETs from the game's web API with a 2.5 s timeout: the pit-menu stop estimate (all its parts) and the pit menu's settings (tyres and the DAMAGE text included) every time, car numbers, new tyres and the car's compounds every sixth time (about 30 s), the pit timing until it has an answer. While the car is in the pit lane it also wakes every second for the pit menu and the estimate only (`FAST_PATHS`, so a repair chosen in the box shows at once); the full passes stay 5 s apart by the clock (`due()`), so the large garage screens are not read more often. Keeps the latest values. Not started with `--no-web-api`. |
| Claude request | `Strategist.maybe_ask()` (daemon) | One at a time, only with the Claude link. |
| `ask-bernie` | `AskBernie.tick()` (daemon) | One Ask Bernie question to Claude (`Strategist.ask_once()`, at most 20 s); its answer is taken only while that ask is still waiting. |
| `rain-check` | `RainCheck.start()` from `Engineer._rain_tick()` (daemon) | One re-check of the race plan in the wet (`Strategist.ask_once()`, at most 30 s); taken on the polling thread by `RainCheck.poll()` only while that check is still waiting. |
| `updater` | `Updater.start()` from `serve()` (daemon), and the start window | Waits 20 s, then about once a minute: checks GitHub at most once a day (`latest.json`), and in "auto" mode (packaged only) downloads at idle priority, unpacks and self-tests the new version. Does nothing while a game runs or a session is live. |
| `results-check` | `App.start()` via `Watcher.start()` (daemon) | Every 10 s, at background priority (`updater.background_mode()`): with races waiting and no game running and no session live, looks for their results files and checks them (results_xml.py); while a game runs, only finds the folder from the game's path (at most every 5 minutes). |
| `started` | `when_ready()` (daemon) | Waits for the first poll pass, then writes `update\started.json` on a trial start. |
| Updater programs (processes) | `Updater` and `at_start()` | `update\new\RaceEngineer.exe --self-test` (no window, idle priority), and `--apply-update`, which swaps the files, starts the new version on trial and watches for `started.json`. |
| Piper voice helper (process) | `App.start()` when the voice is on and Piper is chosen, `POST /api/voice` choosing Piper or switching the voice on, or, after it has stopped, its watch (at once, then 5, 15 and 60 s after its last start) | `voice_helper.py` (packaged: `voice\RaceEngineerVoice.exe`), no window. Loads the voice once and says lines sent as JSON on its stdin; answers on its stdout. Inside it: a reader of stdin, and the `Announcer` thread that makes and plays each line. Exits when its stdin closes. |
| `piper-out`, `piper-err`, `piper-watch` | `PiperVoice.start()` (daemon) | Read the helper's answers and its error output; the watch: its timeouts every 0.5 s, and starting it again when it has stopped. |
| Windows voice (process) | the first line the Windows voice says (when chosen) | A hidden `powershell.exe` process using System.Speech `SpeakAsync`; reads `say`, `stop` and `rate` commands on its stdin and prints `done <id>`. |
| `announcer`, `windows-voice` | the first line for the Windows voice (daemon) | Step the Windows voice's queue; read its `done` lines. |

After start-up (the first `poll()` runs on the main thread inside `App`'s
constructor), only the polling thread touches the source and the Engineer's
working data. Other
threads talk to it through small hand-offs: a plan tap sets a pending choice that
the next update picks up (`Engineer.select_plan`), the voice switch sets
`Speaker.on`, a voice choice goes through `Speaker.configure()` (under the
Speaker's own lock), a Claude key goes through `Strategist.save_key()` (one at a
time; the new client is swapped in under the Strategist's lock), the race plan
picked with Execute Race Plan (or posted by a script) is kept under `App.lock` and given to the Engineer
by the loop itself (`App._offer_plan` then `Engineer.set_baseline`), the car
book and the wish to start or stop a practice data run are handed over the same
one-way way (`Engineer.set_car_book`, `Engineer.data_run`), and the
published state is immutable bytes. The car book's file is the one thing both
sides touch: the loop writes it once a run is done, the race plan's
requests read it, each under the book's own lock. The saved plans file
(`logs\race-plans.json`) is shared between programs, the start window and the
race engineer: every change is made under its own lock file and moved into
place whole (savedplans.py).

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

The Strategist and the Speaker live for the whole run. So does the mode
(`App.mode`); in Track Guide Mode each new session also gets a new
`TrackGuide` (the warm-up count, the corners learnt and a disabled mode all
start afresh) and its own `Radio`, `PitCalls` and `Traffic` with their
switched calls off (`App._new_guide`). At a session change the
Strategist forgets the last session's re-check, its answer and the incident it
checked (`new_session()`; an answer still on its way is dropped), and the
Speaker's last line ("Last call:" on the pit screen) is cleared, and its on/off
setting, the voice chosen and the Piper helper are kept. After a session change the track answer is rebuilt on the next
update.

The car book and the saved race plan live for the whole run too. Before the old
Engineer is dropped, `engineer_done()` calls its `close()`, so a practice data
run still under way is ended and what it measured goes to the car book (the
same when the game goes away or its session ends (`game_gone()`; not on a short
wait such as a replay or iRacing stalling), at `App.close()` as the app
stops, and at `App.console_close()` as its console window is closed). The new Engineer is given the car book
at once, and the saved plan, read again from `logs\race-plan.json`, at its first
update when the new session is a race at the plan's game and track.

## Errors in the loop

- `SourceNotReady` from `poll()`, or from `Engineer.update()` when a reading has
  no player car and there is no good state yet: the published state becomes
  just `{"waiting": "<message>", "server_time": ..., "voice": ..., "claude": ..., "bernie": ...,
  "baseline": null, "data_run": null}`. The pages keep the last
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
  on the Setup page as "Last call failed: ...") and the calculated pick is shown.
  A key Anthropic stops accepting, or no credentials at all, stops the calls
  until a key is added (the Setup page, the start window or the set-up file)
  or the app restarts.

## Design rules

- **Standard library only.** The tablet needs a browser and nothing else; the
  sim PC needs Python or the packaged build. The one optional extra, the
  `anthropic` package for the Claude link, is imported inside a `try` and the app
  works fully without it. The Piper voice's engine (`sherpa_onnx`) is imported
  only by `voice_helper.py`, which runs as its own process with its own Python
  environment; no module of the app imports the helper (a test scans for this).
- **Only the voice chosen speaks.** A call waits for a Piper helper that is
  loading or has stopped, and never goes to Windows' own voice. A pit call cuts
  in over a gap or sector line.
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
  speeds in mph, figures said the British way ("one point nought five").
