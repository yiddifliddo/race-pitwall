# Race plan and practice data run: the plan (0.7.3)

> **Superseded in part.** The Race plan page (`/plan`, `plan.html`), its links on
> Main, the Pit screen and Setup, Setup's Race plan panel and the start window's
> "Race plan" button described below are gone. A race plan is now made in the
> start window's **Race Day Brief** (`briefwindow.py`, with the plans from
> `raceday.py`, the calendar from `schedule.py` and the saved plans in
> `savedplans.py`) and picked on Main with **Execute Race Plan**
> (`GET /api/plans`, `POST /api/plan` `{"use": id}`). The practice data run is
> Main's **Practice Session** button. What still holds from this design: the
> race plan the engineer follows in the race (`plans.fixed_plan`, the
> baseline, the spreads in `raceplan.py`), the car book and the practice data
> run, and the `/api/plan` addresses, kept for scripts. For the current
> behaviour see the user manual's [Race Day Brief](USER-MANUAL.md#race-day-brief)
> and [Race plan](USER-MANUAL.md#race-plan), and
> [STRATEGY.md](STRATEGY.md#the-race-day-briefs-plans). This file is kept as
> the record of the 0.7.3 design.

**Built.** Everything below is in the code for 0.7.3. The text is the design as
it was written, put right where the code differs; each change from the first
design is marked **Changed from the design**, and what is left for a later
release is listed at the end. How the sums work now, in full, is in
[STRATEGY.md](STRATEGY.md#the-race-plan); for the driver, the
[user manual](USER-MANUAL.md#race-plan).

Two things the owner asked for, built on one new engine feature.

1. **Race plan page** (`/plan`): before a race the driver enters the race length; the page fills in
   everything else from what practice measured (every figure editable, each marked measured or
   assumed), lists the sensible pit spreads side by side, and the driver picks one. In the race the
   engineer calls that plan and re-plans if the race drifts away from it.
2. **Practice data run**: a button, in the owner's words "Practice data run 60-90 min session with 1
   pitstop". Bernie tells the driver what to put in the car before the run (energy, laps, fuel ratio,
   litres), tells them when to box and what to take, and says when the run has what it needs. The run
   measures the figures the race plan uses, above all the **fuel ratio**, per car.
3. **The baseline** (engine): a whole multi-stop plan the engineer follows. Today a lock holds one
   stop lap only. Both features above use it.

## What the game shows (seen on the owner's screen, 2026-12-20, a GT3)

The app can only read the game. Every number below is advice the driver sets by hand.

- Garage, Car Setup > Powertrain > Engine: `Virtual Energy 88% (29.7 laps)`, `Fuel Ratio 0.84`, and
  under them `73.9L Fuel Carried`. The driver sets the energy and the ratio; the game shows the laps
  and the litres (litres = energy % x ratio).
- In the car, the "Pitstop" menu: `Virtual energy 88% 29 laps`, `Fuel ratio 0.84`, `Tyres:` and one
  line per wheel (`No Change`, `New Soft`). No litres line.
- In the car, by the speedo: fuel `73.8L (28.5 laps)` and `NRG 88.0% (28.9 laps)`. When the two lap
  figures match, the ratio is right. Fuel laps below energy laps means the fuel runs out first.
- The game's "Fuel" page: `Push 28.4 laps 49 mins 3.10%`, `Estimate 28.9 laps 50 mins 2.96%`, `Last`.
- **The game never works the ratio out for the driver.** Each car is different and the game's default
  ratio is always cautious (more fuel than the energy needs). Finding the real figure per car is the
  point of the data run.
- No safety car and no working full-course yellow in LMU: no spread may count on a cheap stop.

So every fuel instruction, spoken or shown, is given in the game's own order: **energy %, laps, fuel
ratio, litres carried**. A car without virtual energy gets litres (and laps) only.

## Part 1: `plans.fixed_plan` (plans.py)

`_walk` can fix the first stop only and sizes every fill for the rest of the race. Add:

```python
def fixed_plan(*, stop_laps: list[int], new_tyres: list[bool | None] | None = None,
               key="fixed", name="Race plan", idea="", made_now=False, **race) -> dict | None
```

- `race` is exactly what `build_plans` takes (same names, same defaults).
- The stops are made at the end of exactly these laps, in order (laps already behind `current_lap`
  are ignored). `new_tyres[i]` says whether stop i fits four new tyres; `None` = let the existing
  tyre rules decide for that stop.
- **Each fill is sized for the stint to the NEXT planned stop** (plus the same reserves the walk
  already uses: `RESERVE_LAPS`, `margin_laps`), not for the rest of the race. The last stop fills
  for the finish exactly as today (`margin_laps + finish_margin_laps`).
- Same stop dict keys as `build_plans` (`lap`, `in_laps`, `add_l`, `energy_to_pct`, `new_tyres`,
  `est_stop_s`, `fuel_ratio`, `fuel_after_l`, ...) and the same plan keys, so the pages and the
  spoken calls need no new wording. Extra stop key: `energy_laps` (energy_to_pct / energy_per_lap,
  one decimal), the laps the game shows beside the percent.
- Returns `None` when a planned stop cannot be reached on what the car carries, when a stint is
  longer than a full load allows, or when the laps do not get the car to the finish. Never raises.
- `yellow` is ignored (always planned green).
- Existing `build_plans` / `follow_plan` results must not change by one digit (all current tests pass
  untouched).
- **Changed from the design (added in the build):**
  - For a stint to a next planned stop the energy target is rounded up to the whole percent (not to
    the nearest), and a car with a fuel item beside its energy takes `RESERVE_LAPS` more fuel than
    energy, as a ratio gives, so a rounded figure never leaves that stop out of reach.
  - The litres of every stop of a car without a fuel ratio, the last included, are the 0.1 L the
    driver sets (`_litres_up`: the next 0.1 L up, never more than the tank has room for, there the
    last 0.1 L that fits), and the plan goes on with exactly those litres. A car with a fuel ratio
    is filled by the game to target x ratio: nothing of it is rounded.
  - `made_now=True`: a planned stop at the end of the lap the car is on is taken while the car
    reaches the pits at all, with `RESERVE_LAPS` in hand or not, and its fill is sized from what
    the car will have left. Every other stop is still reached with `RESERVE_LAPS`. The engineer
    and `raceplan.respread` use it; the page's spreads (before the start) do not.

## Part 2: `race_engineer/raceplan.py` (new, pure sums plus one small file)

### Figures

One dict of plain numbers, each with where it came from:

```python
FIGURES = ("lap_s", "fuel_per_lap", "energy_per_lap", "fuel_ratio_lap", "fuel_ratio_max", "capacity_l",
           "wear_per_lap", "tyre_limit_pct", "fade_s_per_lap", "fuel_s_per_l", "cold_tyre_s",
           "pit_lane_loss_s", "stationary_s", "refuel_l_per_s", "energy_pct_per_s", "tyre_change_s")
# each: {"v": number | None, "from": "measured" | "game" | "history" | "assumed" | "typed", "n": int | None,
#        "at": "YYYY-MM-DD" | None}
```

`fuel_ratio_lap` is litres per 1% of energy (the same figure `build_plans` takes). `energy_per_lap`
None = a car without virtual energy.

`figures(car_entry, seed, lane, stand, assume)` layers them, best first: the car book (Part 4,
"measured"), the game's own pit figures ("game"), `history.seed` for the class ("history"), then
`plans.Assumptions` and the constants ("assumed"). A value typed on the page is "typed".

### Race length

`race_laps(laps=None, minutes=None, lap_s=None)`: laps as given, or the laps a lone car completes
in the time at `lap_s` (crossing the line after the clock runs out: floor(time / lap) + 1). Says
which it used. A timed race is a guess until the race runs; the page says so.

### Spreads

```python
def spreads(*, race_laps: float, fig: dict, tyre_sets: int | None = None,
            formation_laps: float = 0.0, start_energy_pct: float | None = None,
            margin_laps: float = 0.5, timed: bool = False) -> list[dict]
```

(**Changed from the design:** `margin_laps` and `timed` were added; `timed` is True for a race
given in minutes. Since the two-laps-more change (in 0.7.3) it changes nothing: every race gets
the room for two laps more, see below.)

For the fewest stops that finish the race (N), and N+1 when it is within reach, it builds these
shapes and drops any that are the same laps as one already listed:

| key | name | the stints |
|---|---|---|
| `long_first` | Long first | full stints, then one short one to the flag |
| `short_first` | Short first | one short stint, then full ones |
| `even` | Even split | every stint the same length |
| `tyres` | Tyre life | even stints no longer than the tyres last to the wear limit, with N to N + 2 stops (`MORE_STOPS`): the quickest of those |
| `even_more` | One more stop | an even split with one stop more, listed when it is within 30 s of the quickest |
| `no_stop` | No stop | the race fits on one load |

For each shape: the stop laps go to `plans.fixed_plan` (so fills, ratios and stop times are the same
sums the race uses), with the tyre choice at each stop the quickest keep / change combination that
stays above the wear limit and inside `tyre_sets`. **Changed from the design:** the combinations are
not all tried (the design capped them at 2^stops with stops <= 8). What a set costs depends only on
the stop it is fitted at and the stop it comes off at, so the best way to the finish from each stop
a set is fitted at is worked out once, from the last stop back, for each number of sets still to
use: any number of stops (up to `MAX_STOPS`, 60). Of two choices that cost the same, the later
change. When no choice stays above the limit, the one that goes least far below it. A spread that
`fixed_plan` refuses is tried with its stints a lap shorter, twice, before it is dropped.

Each spread:

```python
{"key", "name", "idea",                       # idea: one plain sentence, no jargon
 "start": {"energy_pct", "energy_laps", "fuel_ratio", "fuel_l", "fuel_laps"},   # what to set in the garage
 "stints": [{"laps", "tyres": "new" | "kept", "tyre_laps_at_end"}],
 "stops": [...fixed_plan's stops...],
 "stop_laps", "new_tyres",                    # the two lists a saved plan keeps
 "stop_count", "tyre_sets_used",              # counts the set the car starts on
 "pit_time_s",                                # every stop: pit lane + stood still
 "track_time_s",                              # lap time lost to tyre age and fuel carried, against none
 "total_s", "vs_best_s",                      # pit_time_s + track_time_s; 0.0 for the quickest
 "warnings": [...]}                           # e.g. "Needs 5 sets of tyres, you have 4."
```

- Start load: energy for the first stint plus `formation_laps` plus the same reserves, capped at
  100%; the ratio from `plans.stint_ratio`; litres = min(capacity, energy x ratio). The margin in
  it is never taken as less than the slack (`SLACK_LAPS`, 0.3 of a lap), however small the margin
  asked for, so the first stint keeps the same slack every other stint keeps.
- No spread stops before the end of lap 3 (`SHORT_FIRST_LAPS`): short first is a first stint of 3
  laps at the least, the rest laid out from there. A stop on lap 1 or 2 would be called before
  there is a lap of figures to size it on.
- `track_time_s` = sum over laps of `fade_s_per_lap x tyre age` + `fuel_s_per_l x fuel on board at
  mid lap` + `cold_tyre_s` per new set fitted at a stop. Double counting: a measured pit lane loss
  already holds one cold out-lap, so `cold_tyre_s` is added only when the pit lane figure is not
  "measured".
- Pit time is nearly equal across spreads with the same stop count (the stand scales with what goes
  in). The page says so; the difference between spreads is mostly `track_time_s` and tyres.
- Sorted quickest first, except that a spread that runs a set below the wear limit comes after
  every one that does not (**changed from the design**: the fade is not a figure to trust past the
  limit). Never an LMU yellow or safety car in any idea or warning.
- **The slack (changed from the design, added in the build).** No stint is planned to the very edge
  of a load (`SLACK_LAPS`, 0.3 of a lap, in every spread): a stint that ends at a stop is no longer
  than a full load reaches less `RESERVE_LAPS` (0.15) less 0.3 (the first: the load the car starts
  on, the formation lap off it), and the stint to the finish no longer than a full load reaches
  less the margin (0.5) less 0.3. A burn figure moves a little from lap to lap (7.40% a lap, then
  7.42%), and a stint right at a full load was knocked over by that in the race.
- **Two laps more (changed late in 0.7.3; owner's rule, 21 December 2026: races are only ever
  timed, and run two laps longer at the most).** First planned for the release after 0.7.3, it
  shipped in 0.7.3; before it, a spread had room for one lap more in a race in minutes and none in
  a race in laps. Every spread, laps or minutes, also fits the race
  up to `EXTRA_LAPS` (2) laps longer: `fixed_plan` takes the same stop laps and tyre choices for
  `race_laps` + 1 and + 2 from the same start load, the last stint taking the extra laps and still
  0.3 lap inside its load. The last stint is never planned longer than a full load less the 2 laps
  (`_caps`); the stints that end at a stop are not cut short for it (Short first's first stint
  grows by a lap or two instead, below). The tyres are chosen for the race two laps longer; the
  tyre warning is judged on the race as given. A plan with no stop starts with fuel for the race
  two laps longer. `timed` is kept as an argument (the page and the Engineer still pass it) but no
  longer changes anything. The times listed are for `race_laps`. `race_laps` keeps its "+1" for a
  race in minutes: that is the lap the car runs to the flag after the clock, not room to spare.
  What it costs: the long first and even spreads mostly do not change (their last stint already
  had the room). Short first moves fuel from its last stint to its first: the owner's 94 laps at
  3.24 L a lap, 100 L tank, was [4, 30, 30, 30] starting on 15.1 L and is [6, 30, 30, 28] starting
  on 21.6 L; the fuel put in over the race is the same. A no-stop plan starts with 2 laps more
  fuel. A race within 2 laps of needing one more stop now gets that stop in its plans (with 3.24
  L a lap and 100 L, 29 and 30 laps take a stop, 59 and 60 two).
  Proved in the simulator (one-off study, not a test: 3 cars, Hypercar on energy with a fuel
  item, LMP2 on litres, LMGT3 on energy and a fuel ratio; long first, short first and even; 30
  seeds): races of so many laps run as planned, 1 and 2 laps longer (810 races) had no plan
  changed, no "Plan changed", no box call off a planned lap, no wrong fill, no extra stop and no
  car run dry. 3 laps longer, 10 of 270 changed the plan (9 once, 1 three times; all LMP2 short
  first, whose last stint was a full load: 7 add a short stop at lap 4), and in 2 more the
  simulated driver came in for a splash on the lap before last before any call; none ran dry.
  Races run to the clock (10 seeds, 82 races each), planned for the race as run and 1, 2 and 3
  laps shorter: none changed at 0, 1 or 2 laps longer; 3 laps longer, 8 changed the plan (all
  short first; 6 of them once, 7 first from lap 8 on), and no car ran dry. Without
  `Engineer._stops_laps` (see the Engineer rules) 1 of the races 2 laps longer was spread again
  on lap 3, as were 7 of the 9 changed races 3 laps longer.
  Races to the clock ended by the game's own rule (the leader's first line after the clock, then
  the player's next line; 3 cars x 3 shapes x 10 seeds x 4 clocks, 360 races, seeds 200 to 209):
  by the laps really run, 44 a lap shorter than planned, 91 as planned, 91 one longer, 93 two
  longer, 41 three or four longer. None ran dry, no fill was wrong, and no plan changed at 0 or 1
  lap longer or at 3 or 4. At 2 laps longer 1 of 93 changed (see the known limit below). The
  lowest a car had in hand on reaching a stop after a fill was 0.435 lap (0.122 before the margin
  fix below).

`respread(shape, *, fig, current_lap, lap_frac, laps_to_finish, fuel_l, energy_pct, tyre_laps,
tyre_sets_left, margin_laps, timed, keep_tyres)` (built as designed in Part 3, with these
guarantees): the first stop is reached with `RESERVE_LAPS` and `SLACK_LAPS` in hand on what the car
carries now, except that when the pits at the end of this lap are all the car reaches, that stop is
given and taken with what is left (`made_now`); every later stint keeps the slack as above; with
a stop still to make, the stops also fit the race up to `EXTRA_LAPS` laps longer (laps or minutes).
Long first, short first,
even and no stop take the fewest stops that finish; one more stop keeps its extra stop only while
the plan still has it; tyre life keeps the plan's count when that is one it looks at. With no
planned stop left, an added stop goes as late as the car can go (a splash). A short-first plan given
a stop more stays short first: the stop added goes early, as a short stint (laid out long first it
went last, past the real finish whenever the race only read long for a while, and the plan was then
changed twice more instead of once). The driver's tyre choices (`keep_tyres`) are kept stop for stop
when the stops are as many and the choices are safe on wear and sets.

### The saved plan

`logs\race-plan.json` (never under `tracks\`), written atomically like `pitbook.Book`:

```python
{"v": 1, "saved": "YYYY-MM-DD HH:MM", "game", "track", "car", "cls",
 "race": {"laps" | "minutes"}, "shape": key, "name", "stop_laps": [...], "new_tyres": [...],
 "start": {...}, "fig": {name: v}}             # numbers and fixed words only, no free text
```

`load(folder)`, `save(folder, plan)`, `clear(folder)`, `clean(plan)` (drops anything that is not a
known key with a number, bool, known word or a short track / car name). As built `race` also keeps
`tyre_sets` and `formation_laps`, and the plan keeps `cls`. A damaged file is put aside as
`race-plan.bad.json` when a plan is saved over it.

## Part 3: the baseline (engineer.py, pitcalls.py)

`Engineer.set_baseline(plan | None)`: handed over to the poll thread the same one-way route
`select_plan` uses. `plan` = `{"key": "raceplan" | "datarun", "name", "shape", "stop_laps",
"new_tyres", "start", "fig", "timed"}` (`"timed": True` for a race given in minutes). What is not
a plan is refused (None) and nothing is raised; the plan kept and the plan given back are copies.

- **Kept until it can be used.** With no burn figure yet it waits (state says "waiting for a lap");
  it is not dropped.
- While it is followed, each update re-works `plans.fixed_plan(stop_laps=the stops still ahead, ...)`
  from the live numbers. The plan fixes the **stop laps and the tyre choice**; every fill and ratio
  is worked out live for the planned stint. That plan is what `state["guide"]` follows, so the next
  stop call, the box countdown, the box call ("Box this lap. Energy to 85 percent. Fuel ratio 0.84.
  New tyres."), the Pit screen and the BOX cue all follow it with no new code.
- **After a stop the next planned stop lap is kept** (today a lock turns into "Run long").
- **Drift.** When `fixed_plan` returns None (the stop cannot be reached, a stint no longer fits, the
  race got longer or shorter), the same shape is spread again over what is left of the race
  (`raceplan.respread`), the baseline's laps are replaced, and one call is made, at once:
  "Plan changed. Box lap 16." The call says what the car takes as well only when that stop is this
  lap or the next ("Plan changed. Box lap 16. Energy to 85 percent. Fuel ratio 0.84. New tyres."):
  further ahead the fill is not known well enough to say, and the box call for the stop's own lap
  gives it. `state["baseline"]["changed"]` holds what changed for the screens. A missed stop (drove
  past the pit entry on the stop's lap) re-spreads the same way, at once.
  Small drift (a lap or two of burn) is absorbed by the fills and changes nothing.
- **A race where nothing happens follows the plan as given.** The rules that keep it so:
  - *The fill's own margin comes first.* The plan fits while `fixed_plan` takes it with the half
    lap of margin every fill carries, or with less of it, down to none. Only a plan that does not
    fit with no margin is off the race.
  - *A race run to the clock reads long.* Its length is counted at racing pace, without the time
    the stops still to come will cost, and with a lap of caution. So there the plan is taken to fit
    when it fits the race one lap shorter than it reads, and shorter again by the whole laps of
    time its stops still to come take (pit lane, hose and fill at the assumed rates, rounded down:
    `Engineer._stops_laps`, added late in 0.7.3), and a re-spread is made for the race a lap
    shorter and as it reads, both (`respread(timed=True)`). With no stop left and the finish out of
    reach only as the race reads, nothing is done until the car's last chance to stop is this lap
    or the next.
  - *Whole laps, not seconds.* The burn figure changes once a lap, so a plan that is off the race
    is spread again at the first moment of a lap, when it has been off since some point of an
    earlier lap and for at least 3 s. A reading that is wrong for a few seconds of one lap changes
    nothing. Only a car that reads as unable to go past the end of this lap is not kept waiting
    for the line (3 s, then at once).
  - *The holds.* 3 s before anything is done; 10 s before a plan that cannot be spread again is
    let go ("Race plan off. Following the best plan."), which is not taken back.
  - *Put-back.* A stop that was added is taken back when the plan as it was has fitted again for
    10 s, at the first moment of a lap, before any stop is made ("Plan changed. Box lap 22." or
    "Plan changed. No more stops."). It is not added again unless the plan is further from fitting
    than it was when the stop was added (by 1 % of the burn), or the car cannot wait.
  - *The fewest stops.* A plan that was spread again and has more stops than the live numbers need
    is spread again to the fewest, at the first moment of a lap: one call.
  - *The tyres stay the driver's.* A re-spread is given the driver's tyre choice for each stop
    still to make (`keep_tyres`), and keeps them when the stops are as many.
  - *The stop of this lap is made as called.* Once a stop is shown for this lap the plan is not
    changed on that lap; it is looked at again after the stop. What the stop takes is held as first
    shown unless it moves by more than it is said to (a percent of energy, a litre, 0.01 of
    ratio), and from three quarters of the lap it is not moved at all. If it does move after "Box
    this lap." was said, the box call is said again with the fill as it is: the fill heard last is
    the fill taken. One "Plan changed" a lap at most, and never a box call for a stop that is no
    longer in the plan.
  - *A stop at the end of this lap is to be made.* Every other stop is reached with the reserve
    (0.15 of a lap) in hand. The one at the end of the lap the car is on is taken while the car
    reaches the pits at all (`fixed_plan(made_now=True)`, and `respread` the same way): it is the
    last chance to stop. A car that burns a little more than planned has its fill sized from what
    it will have left; when the stint after it no longer fits either, the plan is spread again with
    this lap's stop kept and the box call said again with the new fill ("Plan changed. Box lap 13.
    Energy to 95 percent. ..."). It used to be let go ("Race plan off."), the stop made all the same.
  - *A stop on lap 1.* With no lap's burn figure yet, a plan whose first stop is the lap the car is
    on is worked on the plan's own figures (`fig`) and the race length from the lap limit or the
    clock, from the line to three quarters of the lap, so the stop is called and made.
  - *An added stop on a short-first plan stays short first.* Laid out long first, the stop added
    goes last: past the real finish whenever the race only read long for a while, and the plan is
    then changed twice more instead of once.
  - *Kept until it is the session's own.* A plan is spread again or let go only on a burn figure of
    the session's own (a lap counted); until then one that does not fit waits.
- **Rain.** While only a race plan is followed and nothing is locked, the crossover's call for a
  change of tyre kind goes through exactly as with no plan: "Box for wets." on the lap the engineer
  would call it, the stop shown for this lap with what the engineer's own "Box for wets" plan
  takes. The stop made, it counts as the plan's next stop, and the plan is spread again from there:
  one "Plan changed" (the screens: "Plan changed. Stopped for wets on lap 10."; the radio: "Plan
  changed. Box lap N."). The words never say "Locked plan" for a plan
  nobody locked. A plan the driver locked keeps its own lap, and the lap times are said as news
  ("Wets quicker. Locked plan stops lap 13."). This rule is one for the owner to confirm.
- **The driver stays in charge.** Locking A, B, C, the undercut, the cover or an Ask Bernie plan
  suspends the baseline (`"status": "suspended"`; Main and Pit say "Race plan paused"); unlocking
  goes back to it.
- The "quicker plan" offer (`guide["alt"]`) stays, but while a baseline is followed the plan picker
  is not asked. **Changed from the design:** the offer is shown (once a plan of the engineer's own
  has stayed 10 s or more quicker for 8 s) with its button, and never said, whatever the gain.
- `state["baseline"]`: `{"key", "name", "shape", "status": "waiting" | "following" | "suspended" |
  "done", "stop_laps", "next_lap", "changed": {"n", "at_lap", "why", "from", "to"} | None, "note",
  "n"}`; None with no baseline, or one for the other kind of session (a race plan only in a race,
  the data run's only outside one).
- Start call, once, in a race, when the baseline is first followed: "Race plan: long first. First
  stop lap 29." (key in `pitcalls`, said with the settled calls).
- `App` keeps the saved plan and gives it to each new `Engineer` whose session is a **race** at the
  plan's game and track (the Engineer is rebuilt at every session change), with `"timed": True`
  when the saved race is in minutes. The car is not compared: a plan made in one car is followed
  in another at that track, its fills worked from the live numbers.
- **Known limit.** A race 1 or 2 laps longer than the race plan was made for is followed as
  given (every plan has room for `EXTRA_LAPS`). One 3 or more laps longer can need a stop the
  plan does not have: the plan is spread again with a short extra stop, and Bernie says "Plan
  changed". In a race to the clock a race 2 laps longer can read 3 longer until its stops are
  made: `_stops_laps` rounds the stops' time down to whole laps, so a single stop of less than a
  lap counts for nothing. Seen once in 93 simulated races 2 laps longer: an LMP2 short first
  planned at 54 laps (stops 8 and 32) in a race that ran 56, one stop of about 0.7 lap still to
  come, read 57 laps once the lap of caution was taken off; on lap 10 the plan was spread again
  with a 9 L stop on lap 11 and the last stop moved to lap 35 ("Plan changed. Box lap 11."). No
  car ran dry. Rounding to the nearest lap would have kept that plan, but takes the race shorter
  than it is wherever the stops are quicker than assumed, so it is left rounded down.
- **The margin on a fill before the last (fixed in 0.7.3, before it went out).** In a race to
  the clock that reads long, a plan that fitted the race as it read only with less margin had
  that margin cut on every fill, not only the last: `_base_guide`'s `worked` tried the race as
  it reads at every margin (0.5 down to 0) before the race shorter by `BASELINE_CLOCK_LAPS` and
  `_stops_laps` at the full margin.
  An LMP2 short first planned at 46 laps, in a race that ran 48 and read 49 after the stops,
  reached its second stop with 0.12 lap in hand against 0.6. Now, with a stop after the next one
  still to come, `worked` tries the race as it reads and then the shorter race at the full margin
  before any margin is cut (that fill is for the stint to a stop, which the race's length does not
  change). With no stop after the next one, the order is as before: the last fill reaches the
  finish as the race reads, with less margin, before the shorter race is tried, so it is never
  sized for a race shorter than the reading when the reading is right.
- Words for a plan nobody locked: the "plans" key begins "Race plan followed." (or "Data run."),
  not "A plan is locked."; a re-check after an incident ends "Race plan still followed."; the
  strategy panel's note is "Not asked while the race plan is followed".

## Part 4: the practice data run (`race_engineer/datarun.py`, engineer.py)

### The car book

`logs\car-book.json`, same atomic write and version rule as the stand book. One entry per
`game | track | car | tyre kind (dry, inter, wet)`:

```python
{"car", "cls", "runs": int, "at": "YYYY-MM-DD", "fig": {name: {"v", "n", "from", "at"}}}
```

`car` is the car MODEL (so each car has its own ratio). LMU: the model text the game gives for the
player's car, never the entry name (entry names hold team names); iRacing: the car's screen name.
When the model is not known the class is used and the page says so. Sources put it in
`extra["car"]`; the lap log header gains `car`, `capacity_l` and, when read, `fuel_ratio_max`.

### The run

Started and stopped with `Engineer.data_run(True | False)` (same hand-over as `select_plan`). Only in
a session that is not a race or qualifying. All gathering is in memory inside the update loop; the
car book is written once, when the run is complete or the session ends, never while the car is
moving on a counted lap.

Phases, in `state["data_run"]["phase"]`:

1. `garage`: the car is in the garage. Works out the run from the time left and the lap time:
   stint 1 is about half the laps the session allows (never more than a full load reaches, at least
   8), then one stop, then stint 2. As built (**changed from the design**): the laps the session
   allows are the time left over the lap time, less one lap for the stop (a session with no clock is
   taken as 60 minutes); stint 1 is never more than the load reaches less 0.3 lap; stint 2 is no
   longer than leaves its load lighter than the first stint's by 15 L or a quarter of the start
   load, whichever is more; with fewer than 12 laps left (8, 3 clean laps after the out-lap, and 1)
   no stop is planned ("Not enough time for a stop.").
   Start load: **energy 100%**; ratio = the car book's measured ratio with its margin when there is
   one, else the ratio the pit menu is set to now (the game's default), else none.
   Bernie, once: "Practice data run. Virtual energy 100 percent, 33 laps. Fuel ratio 0.99. You should
   see 96 litres. One stop, I will call it." (litres cars: "Fuel 60 litres, 22 laps.")
   Shown on the screens in the game's order so it can be read against the garage screen.
2. `run1`: counts clean laps. At 5 clean laps the ratio is measured: "This car needs fuel ratio 0.86.
   You are on 0.99: the energy runs out before the fuel. Set 0.86 at the stop. All New Mediums."
3. `box`: the one stop, called like any stop (it is a baseline with `key: "datarun"`): "Box this
   lap. Energy to 55 percent. Fuel ratio 0.86. New tyres." The stop takes **four new tyres** and
   **less energy than the car started on** (only what stint 2 needs): two stints on different loads
   at the same tyre ages is what makes the lap time per litre measurable.
   The driver must drive in and out of the pit lane; returning to the garage from the menu measures
   nothing, and the run says so if that happens ("That was the garage, not a pit stop."), with the
   load to set when it is not the one said at the start ("... Set virtual energy 100 percent. Fuel
   ratio 0.88. You should see 88 litres."). Each time back in the garage is its own line
   (`datarun_garage`, `datarun_garage2`, ...).
   A run turned on out on the track waits for the pits ("Data run: box to start it.", once); until
   the car comes in, the engineer's own plans and box calls go on as without it.
   A car with no fuel ratio in its pit menu is never given one at the stop: energy and litres.
   A plan made in the garage before the burn is known (a first run) is cut once it is known, so
   the second stint's load is still clearly lighter than the first's.
4. `run2`: at least 3 clean laps after the out-lap for the pit lane, then on to the end of the plan.
5. `done`: "Data run complete." and what was measured. The driver can carry on. A run that never
   left the garage ends "Data run ended. It never started: it starts in the pits or the garage."

How sure the fit must be: the lap time per litre is kept as measured only when its give or take
(one standard error) is no more than a quarter of it (taken of 0.03 s a litre at most) or 0.004 s,
and the fade from the fit only when it is no more than half of it or 0.01 s; else the checklist
says why ("The laps gave 0.017 seconds a litre, give or take 0.005: too unsure to keep."), and the
figure from before stays (`CarBook.put` merges figure by figure): an earlier run's, else the
assumed one (0.02 s a litre, 0.03 s a lap of tyre age). With no fit over both stints, the
fade is worked out set by set only against a lap time per litre an earlier run measured for this
car (in the car book), never from one stint against an assumed one. A
lap far off the fit (a small spin the 4 % rule lets through: more than 4 x 1.48 x the middle
miss, and over 1 s) is left out once and the fit made again. A lap with a hit, a full-course
yellow, a spin, an off, a yellow where the car is or the game's lap-invalid flag is never a clean
lap for the run.
A damaged car book is put aside as `car-book.bad.json`, a later one as `car-book.bad.2.json` and
on (5 kept, the last replaced): the first damaged copy is never written over.

What it measures, and from what:

| figure | how | needs |
|---|---|---|
| fuel per lap, energy per lap | clean laps (existing trackers) | 5 clean laps |
| **fuel ratio** (litres per 1% energy) | fuel used / energy used on clean laps; the thirstiest recent lap plus the existing margin is what Bernie says | 5 clean laps |
| tyre wear per lap | existing tracker | 2 counted laps |
| lap time and fade per lap of tyre age | `undercut.fit_fade` on each set | 5 clean laps on a set |
| lap time per litre | NEW: one least-squares fit of lap time on tyre age and fuel on board over both stints (possible because the two stints carry different loads at the same ages) | both stints, 5 clean laps each, loads apart by 10 L or more |
| cold-tyre out-lap | existing | new tyres at the stop |
| pit lane time | existing `stoptime.lane_loss` / LaneBook | clean laps both sides of the stop |
| fill rate, tyre change time | the game's own figures ("game"), **checked** against the stop: time stood still against the game's estimate; if they differ by more than 3 s the measured stand replaces the estimate for this car and both are shown (as built: the game's pit figures are kept scaled by measured over estimate, marked measured) | the stop |
| tank size, top of the ratio menu | read | - |

`state["data_run"]`: `{"on", "phase", "start": {...}, "stop": {...} | None, "laps": {"done",
"clean", "plan": [stint1, stint2]}, "checks": [{"key", "label", "state": "measured" | "waiting" |
"game" | "assumed", "v", "unit", "n", "need"}], "note"}`; None when off.

While the run is on: the practice box-for-fuel calls and the plan picker are quiet (the run's
own stop is the plan); everything else (gaps, tyres, flags) is as normal.

## Part 5: server, pages, start window

> **Superseded.** `plan.html`, `PAGES["/plan"]`, the Setup page's Race plan
> panel and the start window's "Race plan" button are gone (see the note at
> the top). The `/api/plan` addresses below remain for scripts, and
> `POST /api/plan` also takes `{"use": id}` for Execute Race Plan.

- `PAGES["/plan"] = "plan.html"`. Not a tab: the four tabs stay as they are; the page carries the
  four-tab nav like Setup, polls `/api/state` and feeds `window.tabsCall(s)` so a BOX call still
  shows. CSS and JS inline, text built with `textContent`, mph, "box" wording, no paths, no names.
- `GET /api/plan`: `{"ok", "now": {"game", "track", "car", "cls", "kind", "live"} | None,
  "book": [{"game", "track", "car", "cls", "at", "runs"}], "saved": plan | None}`. As built it also
  has `"team"` (team drivers are set: the page says "Solo cars for now") and `"book_problem"`.
- `GET /api/plan/figures?game=&track=&car=&cls=&kind=`: the layered figures for that car and track.
- `POST /api/plan/spreads`: the spreads. Changes nothing. **Changed from the design:** the body is
  `{game, track, car, cls, kind, race: {laps} | {minutes}, typed, tyre_sets, formation_laps}`. The
  page sends only what was typed; the server layers the figures itself (the car book, the live
  session's game figures and pit lane, earlier sessions, assumed) and passes `timed` for a race in
  minutes.
- `POST /api/plan` `{"plan": {...}}` or `{"clear": true}`: saves or clears the race plan.
- `POST /api/datarun` `{"on": true | false}`.
- The POSTs follow `/api/select`'s rules (JSON only, size cap, exact keys, the origin check, numbers
  in range), since the driver's tablet must be able to use them; nothing in them names a file.
- `/api/state` gains `baseline` and `data_run`.
- **plan.html**, top to bottom, big and glanceable:
  1. Practice data run (first, since it comes before the race): the button "Practice data run
     (60 to 90 minute session, 1 pit stop)", what to set in the garage, and the checklist filling
     in as the run goes.
  2. Race: track and car (from this session, or picked from the car book), length (laps or minutes),
     tyre sets, formation lap yes / no.
  3. The figures: one row each with its value in a box that can be typed over and a chip
     `measured (14 laps, 20 Dec)` / `game` / `history` / `assumed`. Assumed rows say how to measure
     them ("needs a practice data run").
  4. The spreads side by side, quickest first. Each card: **Start on** in the game's order (Virtual
     Energy 88% (29.7 laps), Fuel Ratio 0.84, 73.9 L Fuel Carried), then each stop ("Lap 29: energy
     to 100% (29 laps), ratio 0.84, 4 new tyres"), tyre sets, time in the pits, and "quickest" or
     "+12 s". One button: **Use this plan**. The plan in use is marked, with **Clear**.
- **Setup page**: a "Race plan" panel with a link to `/plan` and the same data run button. Also: when
  the results folder is found, its box shows "Found automatically, nothing to set" in grey.
- **Start window**: a "Race plan" button (its own widget, not in `PAGE_BUTTONS`), and the same
  results folder hint.
- Main and Pit: the guide line shows "Race plan: Long first" while a baseline is followed, and the
  change note when it re-plans. During a data run, Pit shows the start load and the checklist line.

## Tests (each part brings its own)

- `tests/test_fixed_plan.py`: fills sized to the next stop; ratio cars and litres cars; None cases;
  build_plans unchanged.
- `tests/test_raceplan.py`: the owner's example (94 laps, 30-lap load: 30/30/30/4, 6/30/30/28 (was
  4/30/30/30 before the room for two laps more), even), every race fitting two laps more, tyre
  sets limit, start load = energy x ratio, no yellow words, the saved file is clean and atomic.
- `tests/test_baseline.py`: a simulated race follows a short-first plan through every stop; a
  thirstier race re-spreads and says "Plan changed" once; a lock suspends and unlock resumes; a new
  session keeps the plan; nothing is said twice.
- `tests/test_datarun.py`: a simulated 60 minute practice with fade, fuel weight and a ratio: the
  phases in order, the spoken calls, the per-litre fit within 20% of the simulator's own figure, the
  car book entry, the garage-return case, nothing written to the real logs.
- `tests/test_plan_page.py`: the page and endpoints (served with every header, bad bodies refused,
  another site refused, tablet allowed), no innerHTML, speeds in mph only.
- Server tests use ports from `RACE_ENGINEER_TEST_PORTS` only. No test plays sound, writes the
  registry, or touches the real `logs\` or `tracks\`.

## Known limits (as built)

- A race 3 or more laps longer than the race plan was made for can need a stop the plan does
  not have: the plan is spread again with a short extra stop, and Bernie says "Plan changed". (1
  or 2 laps longer is followed as given, except that a race to the clock 2 laps longer can read 3
  longer until its stops are made: once in 93 simulated races it changed the plan once.)
- Spoken fills are whole litres ("Fuel, 23 litres."); a plan for a car without a fuel ratio counts
  on the 0.1 L the driver sets, so the spoken figure can be up to half a litre under it.
- The data run keeps the lap time per litre and the tyre fade as measured only when their give or
  take is small enough (above); otherwise the figures from before stay: an earlier run's, else
  the assumed ones.
- The race plan and the data run have been checked only in the simulator and the tests.

Assumptions for the owner to confirm: the tyre fade of 0.03 s a lap for each lap of tyre age until
a data run measures it; "One more stop" listed only within 30 s of the quickest; the slack of 0.3
lap in every spread; and in rain, with only a race plan followed, "Box for wets" going through and
the plan then spread again.

## Not in this release (left for later)

Rejoin traffic per spread (needs the field, so it stays a race-time sum), per-compound books, team
races on the plan page (the page says "Solo cars for now" when team drivers are set).
