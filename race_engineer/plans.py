"""Candidate pit strategies (Plan A, B, C) worked out by arithmetic.

The numbers here are always calculated by code so they are right; Claude's job
(see strategist.py) is to choose between the plans and explain why, given
what is happening in the race.

Time costs are rough estimates from the assumptions below, used only to rank
plans against each other. Tune them once real stops have been measured.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from . import team as teammod

# Laps of fuel and energy still in the car when it reaches the pits on a plan. Burn varies
# from lap to lap (2.78-2.88 L a lap at Watkins Glen, about 2% either way), so a stop
# reached with nothing in hand is a stop the car may not reach.
RESERVE_LAPS = 0.15

WHEELS = ("FL", "FR", "RL", "RR")
# Some corners only at a stop, as the driver's wording has them: an axle, a side, one tyre
# (raceday.OPTIONS; all four is a new set, none is none).
PART_CHANGES = frozenset(frozenset(c) for c in (("FL", "FR"), ("RL", "RR"), ("FL", "RL"), ("FR", "RR"),
                                                 ("FL",), ("FR",), ("RL",), ("RR",)))

# Le Mans Ultimate cars with virtual energy have no "FUEL:" item in the pit menu. The driver
# sets an energy target and a FUEL RATIO instead, and the tank is filled to target % x ratio
# litres (the GT3 at Watkins Glen started on 100% x 0.96 = 96 L). The game's menu runs from
# 0.01 to 1.20; the source sends the real top of the menu when it has read it.
RATIO_MAX = 1.20

# Team races with a least driving time per driver: a plan that leaves a driver within this many
# laps of it is tried with its stops spaced evenly. The planned times rest on the race-length
# estimate and stop times, and a stub of a last stint is easily a few minutes shorter than planned.
MIN_DRIVE_SPARE_LAPS = 3.0
_NO_BETTER: set = set()      # team plans for which even spacing was tried and did no better

# Worn tyres: a stop takes new ones when, kept, they would go below this tread before the next
# stop or the finish (the wear limit is lower: a set below it is finished), with at least
# CHANGE_MIN_LAPS laps after the stop (a splash near the end keeps them). Looking ahead, not at the
# tread at the stop: else a stop made just before 45 would dodge the change and look cheaper.
TYRE_CHANGE_PCT = 45.0
CHANGE_MIN_LAPS = 5.0

# A timed race and a change of tyre kind (see laps_after_change): the clock is taken to run out this
# far round the last lap of the forecast, for the laps that fit after the change on the new kind.
CHANGE_CLOCK_AT = 0.75


def laps_after_change(laps: float, factor: float | None) -> float:
    """The laps still to run after a stop that changes the kind of tyre, in a timed race.

    `laps` is what the race-length forecast gives on the lap time of now (the old kind), and
    `factor` that lap time over the one expected on the new kind. Where in the last of those laps
    the clock runs out is not known (anywhere: the time left is between `laps` - 1 and `laps` of
    them), so it is taken to run out CHANGE_CLOCK_AT of the way round, and the laps on the new kind
    are as many as begin in that time. One more lap is planned for once it is more likely than about
    one in four: a lap of fuel too many costs a few seconds at the stop, one too few a stop more.
    Never fewer than `laps` (new tyres that are no quicker change nothing, the safe way round), and
    `factor` None or 1 or less is `laps` as given.
    """
    if not factor or factor <= 1.0 or laps <= 1.0 - CHANGE_CLOCK_AT:
        return laps
    return max(laps, float(math.ceil((laps - 1.0 + CHANGE_CLOCK_AT) * factor - 1e-9)))


def _ratio_up(x: float) -> float:
    """Up to the next 0.01, as the pit menu steps (a whisker over a step is not a step more)."""
    return math.ceil(round(x * 100.0, 6)) / 100.0


def _litres_up(add: float, room: float) -> float:
    """The litres of a fixed plan's fill as the driver sets them, 0.1 L at a time: up to the next
    0.1 L (a whisker over a step is not a step more), and where that is more than the tank has room
    for, the last 0.1 L that fits. Never below zero."""
    up = math.ceil(round(add * 10.0, 6)) / 10.0
    if up > room + 1e-9:
        up = math.floor(round(room * 10.0, 6)) / 10.0
    return max(0.0, up)


def stint_ratio(*, energy_to_pct: float, fuel_per_lap: float, energy_per_lap: float,
                lap_ratio: float | None, capacity_l: float,
                ratio_max: float | None = None) -> tuple[float, bool]:
    """The fuel ratio for a stint started on `energy_to_pct`, and whether it had to be capped.

    `lap_ratio` is the thirstiest litres-per-1%-energy of the recent clean laps (this is how
    the driver's style feeds in). The ratio is at least that, rounded up to the menu's
    0.01 steps, and raised if need be so that fuel lasts RESERVE_LAPS longer than energy
    over the stint. It is never above the top of the menu, nor above the ratio at which the
    tank is already full (more would add nothing): capped = True says the stint will run
    out of fuel before energy.
    """
    e = max(1.0, energy_to_pct)
    need = fuel_per_lap / energy_per_lap + RESERVE_LAPS * fuel_per_lap / e
    if lap_ratio:
        need = max(need, lap_ratio)
    top = min(ratio_max or RATIO_MAX, _ratio_up(capacity_l / e))
    r = max(0.01, _ratio_up(need))
    return (top, True) if r > top + 1e-9 else (r, False)


@dataclass
class Assumptions:
    pit_lane_loss_s: float = 32.0      # time lost driving the pit lane vs staying out
    stationary_s: float = 8.0          # fixed time to put the fuel hose on and take it off: only when fuel goes in
    refuel_l_per_s: float = 2.2
    energy_pct_per_s: float = 2.5      # virtual energy refill rate
    tyre_change_s: float = 18.0        # extra time for four new tyres
    # iRacing: the tyres are changed while the fuel goes in, so a stop with both stands the longer
    # of the two (stopwatch.PitModel's `concurrent`, the same rule). False (Le Mans Ultimate): the
    # tyres on top, as the game's own pit-menu estimate has them.
    tyres_with_fuel: bool = False
    save_cost_s_per_pct: float = 0.09  # lap time lost per 1% of fuel/energy saved
    max_save_pct: float = 12.0         # most saving a driver can sustain
    yellow_pit_discount: float = 0.45  # a stop under a full-course yellow costs this share of normal (only
                                       # where the game slows the field: never Le Mans Ultimate, model.py)
    finish_margin_laps: float = 1.0    # extra on the last fill: a timed race can run a lap longer than predicted
    # A driver swap (team races). Not checked live: the time is assumed, and the swap is assumed
    # to run alongside the fuel and energy (so it is hidden when they take longer), not on top
    # of them. Le Mans Ultimate's pit-menu estimate gives the swap time once a swap is set in the
    # menu, and shows whether it adds to the stop; then the game's figures are used instead.
    driver_swap_s: float = 20.0
    swap_with_fuel: bool = True


def stand_s(fill_s: float, tyres_s: float, a: Assumptions) -> float:
    """The time stood still for the fuel and energy (`fill_s`) and the tyres (`tyres_s`, 0 for none):
    the tyres on top (Le Mans Ultimate), or the longer of the two where they go on together (iRacing:
    `a.tyres_with_fuel`), as stopwatch.PitModel.stand has it. The pit lane, a repair and a driver
    swap are not in it."""
    if not tyres_s:
        return fill_s
    return max(fill_s, tyres_s) if a.tyres_with_fuel else fill_s + tyres_s


def stop_cost_s(plan: dict) -> float:
    """A plan's time cost without what it loses on track (`pace_cost_s`: tyre fade, fuel weight and
    cold out-laps, see build_plans' `pace`): the stops, the saving and the laps on the wrong kind of
    tyre only, as the plans were costed before. For sums that weigh the fade and the fuel themselves
    (the undercut, the crossover)."""
    return plan["est_time_cost_s"] - (plan.get("pace_cost_s") or 0.0)


def _pace_figure(v, positive: bool = False) -> float | None:
    """A measured figure for build_plans' `pace`: a finite number of 0 or more (above 0 with
    `positive`), else None (not measured: the term is left out)."""
    if not isinstance(v, (int, float)) or isinstance(v, bool) or not math.isfinite(v) or v < 0:
        return None
    return float(v) if v > 0 or not positive else None


def build_plans(*, current_lap: int, lap_frac: float, laps_to_finish: float | None,
                fuel_l: float, fuel_per_lap: float | None, capacity_l: float,
                energy_pct: float | None = None, energy_per_lap: float | None = None,
                yellow: bool = False, margin_laps: float = 0.5,
                tyre_tread: float | None = None, tyre_rate: float | None = None,
                tyre_threshold: float = 25.0, tyre_sets_left: int | None = None,
                tyre_change_pct: float | None = TYRE_CHANGE_PCT,
                tyre_change_tread: float | None = None, tyre_change_rate: float | None = None,
                assume: Assumptions | None = None, fuel_ratio_lap: float | None = None,
                fuel_ratio_max: float | None = None, crew: teammod.Crew | None = None,
                change: dict | None = None, repair_s: float = 0.0, tyre_fresh_rate: float | None = None,
                pace: dict | None = None,
                _follow: dict | None = None, _fixed: dict | None = None) -> list[dict]:
    """Return up to three plans, each a list of stops with the lap to pit at.

    `current_lap` is the lap the player is on (completed laps + 1). A stop
    "on lap N" means pitting at the end of lap N.

    Tyres: `tyre_tread` / `tyre_rate` are the tread left and wear per lap of the
    wheel that will wear out first. A stop takes new tyres when the current
    set would drop below `tyre_threshold` before the following stop, and when
    it would drop below `tyre_change_pct` (45) before the next stop (or the
    finish), with CHANGE_MIN_LAPS (5) or more laps to it and a set to spare: one
    not needed later to keep the race above the wear limit (None: only the
    first). That test follows `tyre_change_tread` / `tyre_change_rate`, the wheel
    that goes below 45 first (default: the wheel above).
    When a set would be run past the wear limit on the run-long plan (whether
    or not that plan stops for fuel) and a new set is there to be fitted, a
    plan that stops for tyres is offered as well: each set is changed at the
    last time past the pits before it reaches the limit.

    Time stopped, as the game's own pit-menu estimate works it out (it tracked
    max(hose time + fuel time, energy time) to about 0.1 s over a whole race;
    that is the game's estimate, not a stop timed with a stopwatch): fuel and
    virtual energy go in side by side, the fixed `stationary_s` for the fuel
    hose counts on the fuel side only and only if fuel goes in, and a tyre
    change is added on top because tyres are not done while refuelling. In
    iRacing (`assume.tyres_with_fuel`) the tyres are changed while the fuel goes
    in: a stop with both stands the longer of the two (stand_s, the rule of
    stopwatch.PitModel), and a driver swap is hidden under that.

    Fuel ratio (`fuel_ratio_lap` given: a Le Mans Ultimate car with virtual energy whose pit
    menu has no fuel item): a stop sets an energy target and a fuel ratio, and the tank is
    filled to target x ratio litres (never above the tank, never drained). Each stop says
    the ratio for its stint (see stint_ratio) and the litres that follow from it; the litres
    added time the fuel side of the stop as usual. Reaching the next stop is checked on
    whichever runs out first, fuel or energy, with that ratio.

    Team races (`crew` given, two or more drivers; see team.py): no stint is longer than the
    maximum a driver may stay in the car (the first one counts the time the driver in the car
    has done already), so a stop comes sooner if need be. The stops that are driver swaps are
    then chosen (team.assign) and say who takes over (`swap_to`); a swap adds to a stop only
    what is not hidden under the fuel and energy (`swap_extra_s`). The plan gives each
    driver's time at the finish (`drivers`). Without a team every stop's `swap_to` is None.

    A change of tyre kind (`change` given: the lap-time crossover, crossover.py, says the other kind
    of tyre is quicker): {"to": "wet", "name": "Wet", "gain_s_per_lap": g, "horizon_laps": h,
    "sets_left": n or None, "tyre_rate": wear per lap on the new kind or None, "box": the call is to
    change now}. The first stop takes new tyres of that kind, whatever the fuel or the tread say
    (with the tyre change time), and so does every later tyre stop (the conditions are taken to
    hold: the game's forecast only marks the plans afterwards, weather.mark_plans). Every lap still
    run on the old kind before the first stop, up to the horizon, costs `gain_s_per_lap`
    (`compound_cost_s`, part of `est_time_cost_s`), so running long pays for each lap on the wrong
    tyres. With no new set of that kind left (`sets_left` 0)
    nothing is changed and the plan says `change_blocked`. With "box", a plan that stops this lap
    is always offered ("now"), even when the fuel would reach the finish. Without `change` every
    stop's `compound` and `compound_name` are None and `compound_change` False, every plan's
    `compound_cost_s` is 0.0 and `change_to` None, and the plans are otherwise as they always were.

    The laps after the change are run on the new kind, so the stop that changes it is sized for
    them (see laps_after_change): `change` may also give "laps_factor", the lap time the race is
    planned on over the lap time expected on the new kind (a timed race: more laps fit when the new
    kind is quicker; None or 1 or less: the same laps, as in a race of so many laps), "laps_max", the
    most laps from now a lap limit allows when the race has one as well as the clock (None: no cap),
    and "fuel_per_lap" / "energy_per_lap", the burn on the new kind (None: as now). Up to that stop the
    car is on the old kind, and nothing before it changes. In a team race the stints after the change
    are timed at the new kind's lap time (the lap time now over "laps_factor"), so the drivers' times
    still add up to the time the race has left.

    Damage (`repair_s`, seconds; the Engineer's state["damage"], after a hit: hits.py): the repair is
    made at the next stop, so it is added to the FIRST stop's time stopped (its `est_stop_s`, and the
    plan's time cost), and that stop says `repair_s` (whole seconds). Later stops are as usual; a plan
    with no stop has no repair. 0 (the default) changes nothing and adds no key.

    After a hit that took tread (`tyre_fresh_rate`: the wear per lap a new set is planned at, the
    fastest-wearing wheel's; the Engineer gives the rate from before the hit, or the raised rate
    after it while the car is still damaged): a new set fitted in the plan wears at this rate, not
    at the rate of the worn wheel the old set is planned on (that wheel may be the one the hit
    lumped, wearing faster than a new tyre will). None (the default) changes nothing.

    Time on track (`pace`: the Engineer's measured figures; see engineer._plan_pace): the plans are
    ranked on what they lose on track as well as in the pits, with only the figures that were
    measured, never assumed ones. {"fade_s_per_lap": lap time lost a lap for each lap of tyre age,
    "tyre_age_laps": the laps the set on the car has done now, "fuel_s_per_l": lap time a litre on
    board costs, "cold_tyre_s": what the out-lap on a new set loses}, each None when not measured.
    As raceplan.py costs a spread, against a car with no tyre age and no fuel in it: the fade x the
    age of each tyre, lap by lap (a quarter of it a corner, so a stop for some corners only freshens
    those), the fuel effect x the litres on board, lap by lap, and the cold out-lap, a quarter of it
    for each new tyre fitted. The plan then says `pace_cost_s` (the three together, part of
    `est_time_cost_s`, so of `vs_best_s` and `wait_costs_s` too) and `pace_parts_s` ({"fade",
    "fuel_weight", "cold"}, seconds, None for a term left out). The fade needs the tyre age too. With
    a change of tyre kind in the plans (`change`) the fade and the cold out-lap are left out: they
    were measured on the kind the car is on. None, or nothing measured, (the default) changes
    nothing and adds no key. Neither a stop's `est_stop_s` nor a team's stint times hold any of it.
    """
    a = assume or Assumptions()
    ch = change if change and change.get("to") else None
    blocked = bool(ch and ch.get("sets_left") == 0)
    if blocked:
        ch = None
    if not fuel_per_lap or laps_to_finish is None:
        return []
    rest = 1.0 - lap_frac
    has_energy = energy_pct is not None and bool(energy_per_lap)
    ratio_mode = has_energy and fuel_ratio_lap is not None
    tyres_known = tyre_tread is not None and bool(tyre_rate)
    team_on = crew is not None and len(crew.names) >= 2 and bool(crew.lap_s)
    # Time on track (`pace`): only the figures measured. The fade and the cold out-lap are the kind
    # of tyre on the car's: left out of plans that change the kind.
    pv = pace if isinstance(pace, dict) else {}
    fade_c = _pace_figure(pv.get("fade_s_per_lap"), positive=True)
    age0 = _pace_figure(pv.get("tyre_age_laps"))
    fade_c = None if ch is not None or age0 is None else fade_c
    fuel_c = _pace_figure(pv.get("fuel_s_per_l"), positive=True)
    cold_c = None if ch is not None else _pace_figure(pv.get("cold_tyre_s"), positive=True)
    pace_on = fade_c is not None or fuel_c is not None or cold_c is not None

    def walk_race(*args, **kw) -> dict | None:
        """_walk(), with the worn-tyre rule (tyre_change_pct) as a preference only: where sets are
        counted and the walk with it runs a set past the wear limit (or lower) that the walk without
        it does not, the one without it (the rule spent a set a later stint needed)."""
        plan = _walk(*args, **kw)
        worn = plan is not None and plan.pop("_worn", False)
        if plan is None or not worn or tyre_sets_left is None or not plan["tyre_risk"]:
            return plan
        alt = _walk(*args, **kw, worn_rule=False)
        if alt is not None:
            alt.pop("_worn", None)
            if not alt["tyre_risk"] or alt["min_tread_pct"] > plan["min_tread_pct"]:
                return alt
        return plan

    def _walk(key: str, name: str, idea: str, *, first_stop_after: int | None = None,
              save: float = 0.0, fresh_tyres_first: bool = False, for_tyres: bool = False,
              even_s: tuple[float | None, float | None] | None = None, worn_rule: bool = True,
              plan_laps: list[int] | None = None, plan_tyres: list | None = None,
              made_now: bool = False, corners: dict | None = None,
              first_fill: dict | None = None, free_after: bool = False) -> dict | None:
        """Walk the race: pit after `first_stop_after` line crossings (or as late as
        possible), then run each following stint as long as the car allows. With
        `for_tyres` the tyres can end a stint too: a set that will not last to the
        finish is changed at the last crossing before it reaches the wear limit. With
        `even_s` (team races, see simulate()): (the longest the stint from now may be, the
        longest each one after a stop may be, that stop included); None = no limit.
        With `plan_laps` (see fixed_plan()) the stops are made at the end of exactly those laps and
        nowhere else, each fill sized for the stint to the next of them (the last for the finish);
        `plan_tyres` says, stop by stop, new tyres or not (None: the tyre rules decide), or the
        corners a stop changes (a tuple of one or two: "Front Mediums. Keep Rears."; see fixed_plan),
        with `corners` ({"tread", "rates"}: each wheel's tread now and wear a lap) to follow each
        wheel through such a stop. None when
        a lap cannot be reached, or the last fill does not reach the finish. A fill for the stint to
        the next planned stop is the one a rounded figure can leave short, so there the energy
        target is the whole percent rounded up, and a car with a fuel item beside its energy takes
        RESERVE_LAPS more fuel than energy, as a ratio gives. And the litres of every planned stop,
        the last included, are the 0.1 L the driver sets (_litres_up: the next 0.1 L up, never over
        the tank), and the walk goes on with exactly those litres, so the plan worked again after
        the stop, from a car set as the stop showed, is never refused for a rounded figure. (A car
        with a fuel ratio is filled by the game to target x ratio: nothing of it is rounded here.)
        `first_fill` ({"add_l", "energy_to_pct", "fuel_ratio"}, each None for the walk's own): the
        first stop takes exactly that (Ask Bernie: Claude's choice, worked out with these sums), never
        more than the tank has room for; with `free_after` the walk goes on after the planned stops as
        build_plans does (each stint as long as the car allows) instead of ending there."""
        k = 1.0 - save / 100.0
        fpl = fuel_per_lap * k
        epl = energy_per_lap * k if has_energy else None
        fuel, energy = fuel_l, energy_pct
        tread, sets = tyre_tread, tyre_sets_left
        rate = tyre_rate                              # wear per lap: the new kind's after a change of kind
        changed = False                               # the change of tyre kind has been made
        # Team races: the lap time of the stint being walked. After a change of kind in a timed race
        # the laps are the new kind's (more of them, see laps_after_change), so quicker ones.
        stint_lap_s = crew.lap_s if team_on else None
        lap_s_after = stint_lap_s
        low = tyre_tread                              # the least tread any set is run down to
        # The wheel that goes below tyre_change_pct first (it may not be the one that reaches the limit first).
        t45 = tyre_change_tread if tyre_change_tread is not None and tyre_change_rate else tyre_tread
        r45 = tyre_change_rate if tyre_change_tread is not None and tyre_change_rate else tyre_rate
        tyre_risk = False
        used_worn = False                             # a stop took tyres for the worn rule alone
        # Each wheel's tread and wear a lap (FL FR RL RR), for a stop that changes some of them only;
        # `parted`: such a stop has been made in the walk (the worst wheel is then worked from these).
        ct = list(corners["tread"]) if corners else None
        cr = list(corners["rates"]) if corners else None
        parted = False
        remaining = laps_to_finish
        lap = current_lap
        seg = rest                                    # distance to the next line crossing
        stops: list[dict] = []
        time_cost = 0.0
        # Per stop, for the driver swaps: laps run to it, its cost, the time stood still for fuel
        # and energy (a swap is hidden under it), the yellow discount, and whether it is a full fill.
        runs: list[float] = []
        costs: list[float] = []
        fills: list[float] = []
        discs: list[float] = []
        fulls: list[bool] = []
        # Time on track (`pace`): each tyre's age (FL FR RL RR) and what the fade, the fuel on board
        # and the cold out-laps have cost so far.
        ages = [age0 or 0.0] * 4
        on_track_s = {"fade": 0.0, "fuel_weight": 0.0, "cold": 0.0}

        def reach_on(f: float, e: float | None) -> float:
            n = f / fpl
            return min(n, e / epl) if has_energy else n

        def on_track(laps: float) -> None:
            """What `laps` more on track cost from here, the fuel as it is now in the car (the
            figures as raceplan.py sums them for a spread: the age and the fuel at the middle of each
            lap)."""
            nonlocal ages
            if fade_c is not None:
                on_track_s["fade"] += fade_c / 4.0 * sum(x * laps + laps * laps / 2.0 for x in ages)
                ages = [x + laps for x in ages]
            if fuel_c is not None:
                on_track_s["fuel_weight"] += fuel_c * max(0.0, fuel * laps - fpl * laps * laps / 2.0)

        while True:
            reach = reach_on(fuel, energy)
            first = not stops
            planned = plan_laps is not None and len(stops) < len(plan_laps)      # a stop of the plan still to make
            # A stop asked for by lap, for tyres, is made even if the fuel would last; so is a planned one.
            committed = (first and fresh_tyres_first and first_stop_after is not None) or planned
            set_ends = None                           # crossings until this set is at the wear limit
            if for_tyres and tyres_known and (sets is None or sets > 0):
                in_hand = (tread - tyre_threshold) / rate
                if in_hand < remaining - 1e-9:        # it will not see the finish
                    set_ends = max(1, int(math.floor(in_hand - seg + 1e-9)) + 1)
            stint_ends = None                         # crossings until the driver in the car reaches the maximum stint
            if team_on and crew.max_stint_s and plan_laps is None:    # (a fixed plan's laps are not moved)
                cap = (crew.max_stint_s - (crew.block_s if first else costs[-1])) / stint_lap_s
                if cap < remaining - 1e-9:
                    stint_ends = max(1, int(math.floor(cap - seg + 1e-9)) + 1)
            cap_s = None if not (team_on and even_s) else even_s[0] if first else even_s[1]
            if cap_s:
                cap = (cap_s - (0.0 if first else costs[-1])) / stint_lap_s
                if cap < remaining - 1e-9:
                    ends = max(1, int(math.floor(cap - seg + 1e-9)) + 1)
                    stint_ends = ends if stint_ends is None else min(stint_ends, ends)
            if reach >= remaining + margin_laps - 1e-6 and not committed and set_ends is None and stint_ends is None:
                break                                 # (tolerance: a fill sized for the stint lands exactly here)
            chances = int(round(remaining - seg))     # line crossings left before the finish
            if chances < 1:
                if planned:
                    return None                       # a stop planned for the last lap or after the finish
                break                                 # last lap: nothing left to decide
            if plan_laps is not None and (planned or not free_after):
                if not planned:
                    return None                       # the planned stops do not get the car to the finish
                crossings = plan_laps[len(stops)] - lap + 1
                if crossings > chances:
                    return None                       # planned for after the finish
            elif first and first_stop_after is not None:
                crossings = first_stop_after
            else:
                crossings = int(math.floor(reach - seg - RESERVE_LAPS)) + 1 if reach >= seg + RESERVE_LAPS else 0
                if set_ends is not None and crossings > 0:
                    crossings = min(crossings, set_ends)
                if stint_ends is not None and crossings > 0:
                    crossings = min(crossings, stint_ends)
            crossings = min(crossings, chances)
            if crossings <= 0:
                return None                           # cannot reach the pits on this plan
            run = seg + (crossings - 1)
            # A fixed plan's stop at the end of the lap the car is on (`made_now`): the car is to make
            # it, so it is taken while the car reaches the pits at all, reserve or none.
            reserve = 0.0 if (first and plan_laps is not None and made_now and crossings == 1) else RESERVE_LAPS
            if run > reach - reserve + 1e-9:
                return None
            on_track(run)
            fuel -= run * fpl
            if has_energy:
                energy -= run * epl
            remaining -= run
            lap += crossings - 1
            if ct is not None:
                ct = [t - run * r for t, r in zip(ct, cr)]

            # The stop that changes the kind of tyre: it is always the first (the change takes new
            # tyres there whatever the tread says, unless no set is left). From here the laps are run
            # on the new kind: as many as fit in the time left at its pace, at its burn.
            compound_change = (ch is not None and first and not changed
                               and (not tyres_known or sets is None or sets > 0))
            if compound_change:
                more = laps_after_change(remaining, ch.get("laps_factor"))
                if ch.get("laps_max") is not None:    # a lap limit as well as the clock: no more than it allows
                    more = max(remaining, min(more, float(ch["laps_max"]) - (laps_to_finish - remaining)))
                if team_on and (ch.get("laps_factor") or 0.0) > 1.0:
                    lap_s_after = crew.lap_s / ch["laps_factor"]
                remaining = more
                if ch.get("fuel_per_lap"):
                    fpl = ch["fuel_per_lap"] * k
                if has_energy and ch.get("energy_per_lap"):
                    epl = ch["energy_per_lap"] * k

            # Fill only what the next stint needs.
            stint = remaining + margin_laps + a.finish_margin_laps
            to_plan = None                            # a fixed plan: the laps to its next stop (None: to the finish)
            if plan_laps is not None and len(stops) + 1 < len(plan_laps):
                to_plan = float(plan_laps[len(stops) + 1] - lap)
                stint = to_plan + margin_laps + RESERVE_LAPS      # reached with the reserve, like every stop
            energy_to = None
            if has_energy:
                stint = min(stint, 100.0 / epl)
                energy_to = max(energy, min(100.0, stint * epl))
            ratio = None
            if ratio_mode:
                # The game fills to energy target x ratio: the energy target as the menu takes it,
                # a whole percent (rounded up for the stint to a fixed plan's next stop).
                target = max(1, math.ceil(energy_to - 1e-9) if to_plan is not None else round(energy_to))
                ratio, capped = stint_ratio(energy_to_pct=target, fuel_per_lap=fpl, energy_per_lap=epl,
                                            lap_ratio=fuel_ratio_lap, capacity_l=capacity_l,
                                            ratio_max=fuel_ratio_max)
                want_l = min(capacity_l, (stint + RESERVE_LAPS) * fpl)       # fuel for this stint
                if capped and target < 100 and target * ratio < want_l:
                    # The top of the menu's ratio is too low for this stint: more energy is the
                    # only way to more fuel (target x ratio), so the energy target goes up.
                    target = min(100, math.ceil(want_l / ratio - 1e-9))
                    energy_to = max(energy_to, float(target))
                    ratio, capped = stint_ratio(energy_to_pct=target, fuel_per_lap=fpl, energy_per_lap=epl,
                                                lap_ratio=fuel_ratio_lap, capacity_l=capacity_l,
                                                ratio_max=fuel_ratio_max)
                add =max(0.0, min(capacity_l, target * ratio) - fuel)
            elif has_energy and to_plan is not None:
                # A fuel item beside the energy, and a fixed plan's next stop to reach: the fuel lasts
                # RESERVE_LAPS longer than the energy, as a ratio gives, so the 0.1 L the litres are
                # shown to never leaves that stop out of reach.
                add = min(max(0.0, (stint + RESERVE_LAPS) * fpl - fuel), capacity_l - fuel)
            else:
                add = min(max(0.0, stint * fpl - fuel), capacity_l - fuel)
            if first and first_fill:
                # The first stop's fill as given (Ask Bernie: Claude's choice), the walk's own where a
                # figure is None. A fuel ratio fills to target x ratio, as the game does.
                e_set, r_set, l_set = (first_fill.get(f) for f in ("energy_to_pct", "fuel_ratio", "add_l"))
                if has_energy and e_set is not None:
                    energy_to = max(energy, min(100.0, float(e_set)))
                if ratio_mode:
                    if r_set is not None:
                        ratio = float(r_set)
                    if e_set is not None or r_set is not None:
                        target = max(1, round(energy_to))
                        add = max(0.0, min(capacity_l, target * ratio) - fuel)
                elif l_set is not None:
                    add = max(0.0, min(float(l_set), capacity_l - fuel))
            if plan_laps is not None and not ratio_mode:
                # A fixed plan's litres are set by hand: what goes in is what is shown.
                add = _litres_up(add, capacity_l - fuel)
            # No fuel to speak of (it would show as +0 L): the hose never goes on.
            fill_s = a.stationary_s + add / a.refuel_l_per_s if round(add, 1) > 0 else 0.0
            if has_energy:
                fill_s = max(fill_s, (energy_to - energy) / a.energy_pct_per_s)
            cost = a.pit_lane_loss_s + fill_s

            new_tyres = None
            tyre_s = 0.0                              # the tyre change's time (stand_s)
            # A fixed plan's own choice at this stop (None: the rules below). A change of kind takes new
            # tyres whatever the plan says.
            pick = None
            if plan_tyres is not None and len(stops) < len(plan_tyres) and not (first and ch is not None):
                pick = plan_tyres[len(stops)]
            # Some corners only ("Front Mediums. Keep Rears."): new tyres, counted four to a set. Not
            # once the plan has changed the kind of tyre: every stop on the new kind is all four.
            part = None
            if isinstance(pick, tuple):
                part, pick = (None if changed else pick), True
            need = len(part) / 4.0 if part else 1.0   # the sets this stop's new tyres are
            if tyres_known:
                tread -= run * rate
                t45 -= run * r45
                low = min(low, tread)
                if tread < tyre_threshold:
                    tyre_risk = True                  # worn past the limit before this stop
                next_run = min(remaining, stint)
                # Worn: kept, the tyres would go below tyre_change_pct before the next stop (the laps
                # this fill reaches) or the finish. Only with a set to spare: one not needed later to
                # keep the race above the wear limit, else the change now is the one that runs a set
                # past it later.
                to_next = reach_on(fuel + add, energy_to)
                if to_next >= 1.0 + RESERVE_LAPS:     # the next stop as the walk will place it
                    to_next = float(math.floor(to_next - 1.0 - RESERVE_LAPS + 1e-9) + 1)
                lap_s_next = lap_s_after if compound_change else stint_lap_s
                if team_on and crew.max_stint_s:      # a driver's longest stint ends it sooner
                    to_next = min(to_next, (crew.max_stint_s - cost) / lap_s_next)
                if team_on and even_s and even_s[1]:
                    to_next = min(to_next, (even_s[1] - cost) / lap_s_next)
                to_next = min(remaining, to_next)
                if plan_laps is not None and planned and (to_plan is not None or not free_after):
                    # a fixed plan: the next stop is where the plan has it
                    next_run = to_next = remaining if to_plan is None else min(remaining, to_plan)
                spare = sets is None or sets - 1 >= max(0, math.ceil(
                    (remaining * rate - (100.0 - tyre_threshold)) / (100.0 - tyre_threshold) - 1e-9))
                worn = (worn_rule and tyre_change_pct is not None and to_next >= CHANGE_MIN_LAPS and spare
                        and t45 - to_next * r45 < tyre_change_pct)
                others = (tread - next_run * rate < tyre_threshold
                          or (first and (fresh_tyres_first or ch is not None))      # a change of kind: new tyres
                          or (set_ends is not None and crossings >= set_ends))
                new_tyres = others or worn
                if pick is not None:
                    others = new_tyres = pick
                if new_tyres and sets is not None and sets < need - 1e-9:
                    new_tyres = False
                    tyre_risk = tyre_risk or tread - next_run * rate < tyre_threshold
                if new_tyres and part and ct is not None:
                    # Some corners only: those new, the others as they are; the wheel that reaches the
                    # limit first is the one followed from here.
                    parted = True
                    ct = [100.0 if w in part else t for w, t in zip(WHEELS, ct)]
                    worn_out = [i for i in range(4) if cr[i] > 0]
                    if worn_out:
                        j = min(worn_out, key=lambda i: (ct[i] - tyre_threshold) / cr[i])
                        tread = t45 = ct[j]
                        rate = r45 = cr[j]
                    tyre_s = a.tyre_change_s
                    if sets is not None:
                        sets -= need
                elif new_tyres:
                    used_worn = used_worn or not others
                    tread = t45 = 100.0
                    if ct is not None:
                        ct = [100.0] * 4
                        if parted:                    # (the wheel followed was one of a part set)
                            rate = max(rate, max(cr))
                    r45 = max(r45, rate)              # on a new set the fastest-wearing wheel goes first
                    if tyre_fresh_rate:               # after a hit: the new set wears at this rate
                        rate = r45 = tyre_fresh_rate
                    tyre_s = a.tyre_change_s
                    if sets is not None:
                        sets -= need
            elif first and ch is not None:            # no tread figures (iRacing on track): the change still needs tyres
                new_tyres = True
                tyre_s = a.tyre_change_s
                if sets is not None:
                    sets -= 1
            elif pick is not None:                    # no tread figures: the plan's choice, if there is a set to fit
                new_tyres = pick and (sets is None or sets >= need - 1e-9)
                if new_tyres:
                    tyre_s = a.tyre_change_s
                    if sets is not None:
                        sets -= need
            if compound_change:                       # (new_tyres is True here: see above)
                changed = True
                stint_lap_s = lap_s_after             # the stints from here are on the new kind
                if ch.get("tyre_rate"):               # wear per condition: the new kind's rate from here on
                    rate = r45 = ch["tyre_rate"]
            # The tyres on top of the fuel and energy (Le Mans Ultimate), or alongside them (iRacing):
            # stand_s, the rule of stopwatch.PitModel.
            if tyre_s:
                cost = a.pit_lane_loss_s + stand_s(fill_s, tyre_s, a) if a.tyres_with_fuel else cost + tyre_s
            # Time on track (`pace`): the tyres fitted here start again from new, and each costs a
            # quarter of a cold out-lap.
            fitted = (part or WHEELS) if new_tyres else ()
            if fade_c is not None and fitted:
                ages = [0.0 if w in fitted else x for w, x in zip(WHEELS, ages)]
            if cold_c is not None:
                on_track_s["cold"] += cold_c * len(fitted) / 4.0
            repair = repair_s if first and repair_s and repair_s > 0 else 0.0
            cost += repair                            # damage repaired at the next stop: time stopped
            disc = a.yellow_pit_discount if first and yellow and crossings == 1 else 1.0
            cost *= disc
            # The energy target as it is shown: a whole percent, and never less than the stint to a
            # fixed plan's next stop needs (the last fill has the finish margin on top, as ever).
            shown = None if energy_to is None else math.ceil(energy_to - 1e-9) if to_plan is not None \
                else round(energy_to)
            stops.append({
                "lap": lap, "in_laps": round(run, 1), "add_l": round(add, 1),
                "energy_to_pct": shown,
                "new_tyres": new_tyres, "est_stop_s": round(cost),
                # Fuel-ratio cars: the ratio to set, and the litres in the tank after the stop.
                "fuel_ratio": ratio, "fuel_after_l": None if ratio is None else round(fuel + add, 1),
                # Team races: the driver who takes over here (None: no swap), and what the swap adds.
                "swap_to": None, "swap_extra_s": None,
                # A change of tyre kind (the crossover): the kind and the game's name fitted from this
                # stop on (None: no change in the plan), and whether this is the stop that changes it.
                "compound": ch["to"] if changed else None, "compound_name": ch.get("name") if changed else None,
                "compound_change": compound_change,
            })
            if new_tyres and part and not compound_change:
                stops[-1]["corners"] = list(part)     # the corners changed: "Front Mediums. Keep Rears."
            if repair > 0:
                stops[-1]["repair_s"] = round(repair)
            if plan_laps is not None:                 # the laps the game shows beside the energy percent
                stops[-1]["energy_laps"] = None if shown is None else round(shown / epl, 1)
            runs.append(run)
            costs.append(cost)
            fills.append(stand_s(fill_s, tyre_s, a) if a.tyres_with_fuel else fill_s)   # (a swap is hidden under it)
            discs.append(disc)
            # A full fill, near enough: the next stint is a whole one (90% of a tank or battery or more).
            fulls.append(fuel + add >= 0.9 * capacity_l or (energy_to is not None and energy_to >= 90.0))
            time_cost += cost
            fuel += add
            if has_energy:
                energy = energy_to
            lap += 1
            seg = 1.0
            if len(stops) > max(12, int(laps_to_finish) + 2):    # a guard only: every stint is a lap or more
                return None
        on_track(remaining)                           # the last stint, to the flag
        if tyres_known:
            low = min(low, tread - remaining * rate)
            if tread - remaining * rate < tyre_threshold:
                tyre_risk = True                      # final stint ends below the limit
        drivers, drivers_note = None, None
        if team_on:
            lap_s = crew.lap_s
            # Each stint's time: the laps, and for every stint after the first the stop before it. The
            # stints after a change of kind (the first stop) at the new kind's lap time (stint_lap_s).
            stints = [(runs[0] if stops else remaining) * lap_s]
            stints += [runs[j] * stint_lap_s + costs[j - 1] for j in range(1, len(stops))]
            if stops:
                stints.append(remaining * stint_lap_s + costs[-1])
            plan_tyres = any(s["new_tyres"] for s in stops)
            # What a swap adds to each stop: all of it if it does not run alongside the fuel and
            # energy, else only what they do not cover.
            lost = [(max(f, a.driver_swap_s) - f if a.swap_with_fuel else a.driver_swap_s) * dc
                    for f, dc in zip(fills, discs)]
            penalty = [(0.0 if full else teammod.W_PARTIAL) + (teammod.W_NO_TYRES if plan_tyres and not s["new_tyres"]
                                                                else 0.0) for full, s in zip(fulls, stops)]
            who = teammod.assign(crew, stints, lost, penalty, [s["lap"] for s in stops])
            for j, s in enumerate(stops):
                if who[j + 1] != who[j]:
                    s.update(swap_to=crew.names[who[j + 1]], swap_extra_s=round(lost[j], 1),
                             est_stop_s=round(costs[j] + lost[j]))
                    time_cost += lost[j]
            drivers, drivers_note = teammod.table(crew, stints, who)
        save_cost = save * a.save_cost_s_per_pct * laps_to_finish
        # A change of tyre kind: every lap still run on the old kind, up to the horizon, costs the gain.
        compound_cost = 0.0
        if ch is not None:
            before = runs[0] if stops else laps_to_finish
            horizon = ch.get("horizon_laps")
            compound_cost = max(0.0, (ch.get("gain_s_per_lap") or 0.0) *
                                min(before, laps_to_finish if horizon is None else horizon))
        # Time on track (`pace`): the measured terms only (0.0 with none, and then no key).
        pace_cost = on_track_s["fade"] + on_track_s["fuel_weight"] + on_track_s["cold"] if pace_on else 0.0
        out = {
            "key": key, "name": name, "idea": idea, "stops": stops, "stop_count": len(stops),
            # Team races: each driver's time on this plan (None without a team), and a broken rule.
            "drivers": drivers, "drivers_note": drivers_note,
            "save_pct": round(save, 1),
            "est_time_cost_s": round(time_cost + save_cost + compound_cost + pace_cost, 1),
            "tyre_risk": tyre_risk if tyres_known else None,
            # New sets fitted, four tyres a set: a stop for two new tyres is half of one.
            "tyre_sets_used": math.ceil(sum(len(st.get("corners") or WHEELS) for st in stops if st["new_tyres"]) / 4.0
                                        - 1e-9),
            "end_tread_pct": None if not tyres_known else round(tread - remaining * rate, 1),
            "min_tread_pct": None if not tyres_known else round(low, 1),
            "for_tyres": for_tyres,                   # stops are timed by the tyres as well as the fuel
            # The change of tyre kind in the plan (None: none), and what running on the old kind costs.
            "compound_cost_s": round(compound_cost, 1), "change_to": ch["to"] if ch is not None else None,
        }
        if pace_on:                                   # what it loses on track, measured terms only
            out["pace_cost_s"] = round(pace_cost, 1)
            out["pace_parts_s"] = {k: round(v, 1) if c is not None else None
                                   for (k, v), c in zip(on_track_s.items(), (fade_c, fuel_c, cold_c))}
        if change and change.get("to"):
            out["change_blocked"] = blocked           # no new set of that kind left: not changed
        if used_worn:
            out["_worn"] = True                       # (walk_race: dropped before it is returned)
        return out

    def short_s(plan: dict) -> float:
        """Team races: the most any driver is short of the minimum on this plan, with
        MIN_DRIVE_SPARE_LAPS to spare for the race-length estimate (0 when nobody is)."""
        if not plan.get("drivers") or not crew.min_drive_s:
            return 0.0
        need = crew.min_drive_s + MIN_DRIVE_SPARE_LAPS * crew.lap_s
        return max(0.0, max(need - r["planned_s"] for r in plan["drivers"]))

    def simulate(*args, **kw) -> dict | None:
        """walk_race(), and in a team race where a driver ends up short of the minimum, or well
        short of their share, the same number of stops spaced evenly instead, if that is better
        (each stop as late as the car allows tends to leave a stub of a last stint, and the
        driver who gets it too little time). Spaced evenly from now, or after the first stop,
        which may not come later."""
        plan = walk_race(*args, **kw)
        if not plan or not team_on or not plan["stops"] or not plan["drivers"]:
            return plan
        n = plan["stop_count"]
        ahead_s = sum(r["planned_s"] - r["driven_s"] for r in plan["drivers"])    # driving still to do
        first_s = plan["stops"][0]["in_laps"] * crew.lap_s
        allow = 2.0 * crew.lap_s                     # this far below a driver's share is near enough

        def worse(p: dict) -> tuple[float, float]:   # (short of the minimum, short of the share beyond `allow`)
            return short_s(p), max(0.0, max(r["target_s"] - r["planned_s"] for r in p["drivers"]) - allow)

        best = plan
        if worse(plan) == (0.0, 0.0):
            return plan
        # Ten times a second, the same plan: once spacing has been tried and did no better, it
        # is not tried again until the stops or the drivers' times move.
        tried = (args, tuple(sorted(kw.items())), tuple(s["lap"] for s in plan["stops"]),
                 tuple(round(r["planned_s"] / 30.0) for r in plan["drivers"]), crew.current)
        if tried in _NO_BETTER:
            return plan
        for slack in (0.0, 0.5, 1.0):                # a little longer each try, if a stop is added
            for even in ((ahead_s / (n + 1),) * 2, (None, (ahead_s - first_s) / n)):
                alt = walk_race(*args, **kw, even_s=tuple(None if e is None else e + slack * crew.lap_s
                                                          for e in even))
                if alt and alt["stop_count"] == n:
                    (s0, h0), (s1, h1) = worse(best), worse(alt)
                    if s1 < s0 - 1.0 or (s1 <= s0 + 1e-9 and h1 < h0 - crew.lap_s):
                        best = alt
            if worse(best) == (0.0, 0.0):
                break
        if best is plan:
            if len(_NO_BETTER) > 2048:
                _NO_BETTER.clear()
            _NO_BETTER.add(tried)
        return best

    def pit_window(base: dict) -> dict | None:
        """The pit window for the next stop: from the earliest lap a stop keeps the fewest stops (one
        earlier needs another stop to the finish) to the latest the car allows (Run long's stop).
        {"from": lap, "to": lap, "stops": n}; None with no stop. (Run long never stops for the tyres
        alone; the check is for safety.)"""
        if not base["stops"] or base.get("for_tyres"):
            return None
        latest = base["stops"][0]["lap"]
        n = base["stop_count"]
        lo, hi = 1, latest - current_lap + 1          # crossings before the first stop
        if hi <= 1:
            return {"from": latest, "to": latest, "stops": n}
        while lo < hi:                                # fewer stops the later the first one: search
            mid = (lo + hi) // 2
            p = walk_race("window", "", "", first_stop_after=mid)
            if p is not None and p["stop_count"] <= n:
                hi = mid
            else:
                lo = mid + 1
        return {"from": current_lap + lo - 1, "to": latest, "stops": n}

    def stop_for_tyres(base: dict) -> dict | None:
        """The plan that keeps every set above the wear limit, when running long does not and
        there is a set to fit. Four tyres at a time: no single-side changes here."""
        if not base["tyre_risk"] or not (tyre_sets_left is None or tyre_sets_left > 0):
            return None
        swap = simulate("tyres", "Stop for tyres", "", for_tyres=True)
        if not swap or not swap["stops"] or [s["lap"] for s in swap["stops"]] == [s["lap"] for s in base["stops"]]:
            return None
        if swap["tyre_risk"] and swap["min_tread_pct"] <= base["min_tread_pct"]:
            return None                               # no better for the tyres than running long
        n = swap["stop_count"] - base["stop_count"]
        if base["stop_count"] == 0:
            swap["idea"] = ("One stop for a new set when these reach the wear limit." if n == 1 else
                            f"{n} stops for new sets, each when the tyres reach the wear limit.") + \
                           " The fuel would last without."
        else:
            swap["idea"] = "Stops timed so the tyres are changed before they reach the wear limit" + \
                           (f": {n} more stop{'s' if n != 1 else ''} than running long." if n > 0 else ".")
        if swap["tyre_risk"]:
            swap["idea"] += " Even so, not enough new sets to stay above the limit to the end."
        return swap

    if _follow is not None:                           # one fixed plan: see follow_plan()
        stop_lap = _follow.get("stop_lap")
        fixed = simulate("locked", "Locked plan", "",
                         first_stop_after=None if stop_lap is None else stop_lap - current_lap + 1,
                         save=_follow.get("save_pct") or 0.0,
                         fresh_tyres_first=bool(_follow.get("fresh_tyres")),
                         for_tyres=bool(_follow.get("for_tyres")))
        return [fixed] if fixed else []
    if _fixed is not None:                            # stops at given laps: see fixed_plan()
        fixed = walk_race(_fixed["key"], _fixed["name"], _fixed["idea"],
                          plan_laps=_fixed["laps"], plan_tyres=_fixed["tyres"], made_now=bool(_fixed.get("made_now")),
                          corners=_fixed.get("corners"), first_fill=_fixed.get("first_fill"),
                          free_after=bool(_fixed.get("free_after")))
        return [fixed] if fixed else []

    base = simulate("long", "Run long", "Stay out as long as the car allows, then full stints.")
    if base is None:
        return []
    base["window"] = pit_window(base)
    if base["stop_count"] == 0:
        base.update(name="Run to the finish", idea="No stop needed on current numbers.")
        plans = [base]
        if base["tyre_risk"]:                         # never "no stop needed" when only the fuel lasts
            base["idea"] = "The fuel lasts to the finish, but the tyres go past the wear limit before the end."
        # A stop for a new set at the last time past the pits with the worst tyre still
        # above the limit (the end of this lap if it is below already).
        swap = stop_for_tyres(base)
        if ch is not None and ch.get("box"):
            # The crossover says change now: a stop this lap is offered even though the fuel lasts.
            now = simulate("now", "Pit now", "Stop at the end of this lap.", first_stop_after=1,
                           fresh_tyres_first=True)
            if now and now["stops"]:
                plans.append(now)
        if swap and len(plans) < 3:
            plans.append(swap)
        return _label(plans)
    plans = [base]

    early = simulate("now", "Pit now",
                     "Stop at the end of this lap" + (" while the yellow makes it cheap." if yellow else "."),
                     first_stop_after=1)
    if early and [s["lap"] for s in early["stops"]] != [s["lap"] for s in base["stops"]]:
        # What is lost by leaving this stop one more lap. Next to nothing means there is no
        # hurry (the same stops a lap later do as well), and then "Pit now" is not a call
        # to make for the driver: see strategist.pick. None = the car cannot wait a lap.
        later = simulate("next", "", "", first_stop_after=2)
        early["wait_costs_s"] = None if later is None else round(later["est_time_cost_s"] - early["est_time_cost_s"], 1)
        plans.append(early)

    # Plan C. Tyres first: if running long takes a set past the wear limit, the plan that does not...
    third = stop_for_tyres(base)
    # ...else the smallest sustained saving that removes one stop...
    target = base["stop_count"] - 1
    steps = range(1, int(a.max_save_pct * 2) + 1) if third is None else ()
    for step in steps:
        save = step * 0.5
        cand = simulate("save", "Save to cut a stop",
                        f"Lift and coast {save:.1f}% a lap to make it on {target} stop{'s' if target != 1 else ''}.",
                        save=save)
        if cand and cand["stop_count"] <= target:
            third = cand
            break
    # ...or, when saving cannot remove a stop, the same stops with fresh tyres early.
    if third is None and tyres_known and base["stops"][0]["new_tyres"] is False \
            and (tyre_sets_left is None or tyre_sets_left > 0):
        third = simulate("tyres", "Fresh tyres early",
                         "Same stops as running long, but take new tyres at the next one for pace.",
                         fresh_tyres_first=True)
    if third:
        plans.append(third)
    return _label(plans)


def follow_plan(*, stop_lap: int | None, save_pct: float = 0.0, fresh_tyres: bool = False,
                for_tyres: bool = False, **race) -> dict | None:
    """Re-work one committed plan from the car's live numbers.

    `stop_lap` is the lap the driver has committed to pit at the end of (None =
    as late as the car allows). `for_tyres`: the plan is "Stop for tyres", so later
    stops go on being timed by the tyres too. `race` takes the same arguments as
    build_plans. Returns None when the car cannot reach that lap on the fuel or
    energy it has.
    """
    if stop_lap is not None and stop_lap < race["current_lap"]:
        return None
    out = build_plans(**race, _follow={"stop_lap": stop_lap, "save_pct": save_pct, "fresh_tyres": fresh_tyres,
                                       "for_tyres": for_tyres})
    return out[0] if out else None


def _tyre_pick(t):
    """A fixed plan's tyre choice at a stop as the walk takes it: True (four new), False (none), None
    (the tyre rules decide), or a tuple of the corners changed when it is some only (an axle, a side,
    one tyre: PART_CHANGES; FL FR RL RR order). A list or tuple of all four is True, an empty one
    False; anything else is None."""
    if isinstance(t, bool) or t is None:
        return t
    if isinstance(t, (list, tuple)) and all(isinstance(c, str) for c in t) and len(set(t)) == len(t):
        got = tuple(c for c in WHEELS if c in t)
        if len(got) == len(t):
            if not got:
                return False
            if len(got) == 4:
                return True
            if frozenset(got) in PART_CHANGES:
                return got
    return None


def _wheels(tread, rates) -> dict | None:
    """{"tread", "rates"}: each wheel's tread % and wear a lap, FL FR RL RR; None unless both are four
    numbers (the rates none below zero)."""
    try:
        if not isinstance(tread, (list, tuple)) or not isinstance(rates, (list, tuple)) \
                or len(tread) != 4 or len(rates) != 4:
            return None
        t = [float(x) for x in tread]
        r = [float(x) for x in rates]
        if any(isinstance(x, bool) for x in list(tread) + list(rates)) \
                or not all(math.isfinite(x) for x in t + r) or any(x < 0 for x in r):
            return None
        return {"tread": t, "rates": r}
    except (TypeError, ValueError):
        return None


def fixed_plan(*, stop_laps: list[int], new_tyres: list | None = None,
               key: str = "fixed", name: str = "Race plan", idea: str = "", made_now: bool = False,
               corner_tread: list | None = None, corner_rates: list | None = None,
               first_fill: dict | None = None, free_after: bool = False,
               **race) -> dict | None:
    """A whole-race plan with its stops at given laps (the race plan the driver picked).

    The stops are made at the end of exactly the laps in `stop_laps`, in order, and nowhere else;
    laps already behind `current_lap` are ignored (those stops have been made). `new_tyres[i]` says
    whether stop i fits four new tyres; None there, or no list, lets the tyre rules of build_plans
    decide for that stop. (A set that is not there is not fitted, and a change of tyre kind takes
    new tyres whatever the list says.) `race` takes the same arguments as build_plans; `yellow` is
    ignored: a stop is always planned green.

    Some corners only (a saved plan's "Front Mediums. Keep Rears."): `new_tyres[i]` the corners
    changed, a list or tuple of an axle, a side or one tyre (_tyre_pick). That stop then says them
    ("corners", in FL FR RL RR order; pitcalls.tyre_words words it) and takes new tyres, counted four
    to a set (two new tyres are half a set: `tyre_sets_used` and the sets left alike). With
    `corner_tread` and `corner_rates` (each wheel's tread % now and wear a lap) the walk follows each
    wheel through such a stop, the kept ones as they are; without them the stop is taken as a new
    set for the tread, as before. A change of tyre kind, and every stop after it, is all four ("All
    New Wets").

    Each fill is sized for the stint to the NEXT planned stop, with the reserves every stop is
    reached with (RESERVE_LAPS and `margin_laps`), not for the rest of the race; the last stop
    fills for the finish as build_plans does. The ratio, the litres and the time stopped are the
    same sums. What is shown for a stint to the next planned stop is never less than it needs: the
    energy target is rounded up to the whole percent (not to the nearest), and a car with a fuel
    item beside its energy takes RESERVE_LAPS more fuel than energy, as a ratio gives. (The last
    fill has the finish margin on top, and its energy is shown as the other plans show it.) The
    litres of every stop, the last included, are the next 0.1 L up (`add_l`; never more than the
    tank has room for: there, the last 0.1 L that fits), and the plan is worked on with exactly
    those litres. So a car set as a stop shows carries at least what the plan counted on, and the
    plan worked again after that stop is not refused for a rounded figure. A car with a fuel ratio
    is filled by the game to target x ratio, and its litres are as build_plans gives them.

    The plan and its stops have the keys follow_plan gives, and each stop says `energy_laps` as
    well: the laps its energy target lasts, as the game shows them beside the percent (None for a
    car without virtual energy).

    `made_now`: a planned stop at the end of the lap the car is on is taken while the car reaches
    the pits at all, with RESERVE_LAPS in hand or not (the stop is to be made, and its fill is sized
    from what the car will have left); every other stop is reached with RESERVE_LAPS. Only True
    counts; the default is the rule for every stop.

    Ask Bernie's choices (Claude's, worked out with these sums, bernie.app_sums): `first_fill`
    ({"add_l", "energy_to_pct", "fuel_ratio"}, each None for the plan's own) is what the first stop
    takes, never more than the tank has room for, and the stint after it is checked on exactly that;
    `free_after` True: after the last planned stop the race is walked on as build_plans walks it (each
    stint as long as the car allows, the tyre rules deciding), not ended there. Neither changes
    anything when left out.

    Returns None when a planned stop cannot be reached on what the car carries, when a stint is
    longer than a full load allows, when the laps do not get the car to the finish (a stop on the
    last lap or after it included), and when the laps or the figures cannot be planned on (not
    whole numbers, not in order, no burn figure yet, a figure missing or of the wrong kind: an
    `assume`, a `crew` or a `change` that is not one). Never raises.
    """
    try:
        laps = [int(x) for x in stop_laps]
        if any(isinstance(x, bool) or x != n for x, n in zip(stop_laps, laps)) \
                or any(b <= a for a, b in zip(laps, laps[1:])):
            return None
        tyres = [_tyre_pick(t) for t in new_tyres or ()] + [None] * len(laps)
        ahead = [i for i, n in enumerate(laps) if n >= race["current_lap"]]
        fixed = {"key": key, "name": name, "idea": idea, "made_now": made_now is True,
                 "laps": [laps[i] for i in ahead], "tyres": [tyres[i] for i in ahead]}
        wheels = _wheels(corner_tread, corner_rates)
        if wheels is not None:
            fixed["corners"] = wheels
        if first_fill:
            fixed["first_fill"] = dict(first_fill)
        if free_after is True:
            fixed["free_after"] = True
        out = build_plans(**dict(race, yellow=False), _fixed=fixed)
    except (TypeError, ValueError, ArithmeticError, KeyError, AttributeError, IndexError):
        return None
    return out[0] if out else None


def _label(plans: list[dict]) -> list[dict]:
    best = min(p["est_time_cost_s"] for p in plans)
    for letter, p in zip("ABC", plans):
        p["id"] = letter
        p["vs_best_s"] = round(p["est_time_cost_s"] - best, 1)
    return plans
