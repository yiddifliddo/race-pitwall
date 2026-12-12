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

# Laps of fuel and energy still in the car when it reaches the pits on a plan. Burn varies
# from lap to lap (2.78-2.88 L a lap at Watkins Glen, about 2% either way), so a stop
# reached with nothing in hand is a stop the car may not reach.
RESERVE_LAPS = 0.15


@dataclass
class Assumptions:
    pit_lane_loss_s: float = 32.0      # time lost driving the pit lane vs staying out
    stationary_s: float = 8.0          # fixed time to put the fuel hose on and take it off: only when fuel goes in
    refuel_l_per_s: float = 2.2
    energy_pct_per_s: float = 2.5      # virtual energy refill rate
    tyre_change_s: float = 18.0        # extra time for four new tyres
    save_cost_s_per_pct: float = 0.09  # lap time lost per 1% of fuel/energy saved
    max_save_pct: float = 12.0         # most saving a driver can sustain
    yellow_pit_discount: float = 0.45  # a stop under yellow costs this share of normal
    finish_margin_laps: float = 1.0    # extra on the last fill: a timed race can run a lap longer than predicted


def build_plans(*, current_lap: int, lap_frac: float, laps_to_finish: float | None,
                fuel_l: float, fuel_per_lap: float | None, capacity_l: float,
                energy_pct: float | None = None, energy_per_lap: float | None = None,
                yellow: bool = False, margin_laps: float = 0.5,
                tyre_tread: float | None = None, tyre_rate: float | None = None,
                tyre_threshold: float = 25.0, tyre_sets_left: int | None = None,
                assume: Assumptions | None = None, _follow: dict | None = None) -> list[dict]:
    """Return up to three plans, each a list of stops with the lap to pit at.

    `current_lap` is the lap the player is on (completed laps + 1). A stop
    "on lap N" means pitting at the end of lap N.

    Tyres: `tyre_tread` / `tyre_rate` are the tread left and wear per lap of the
    wheel that will wear out first. A stop takes new tyres only when the
    current set would drop below `tyre_threshold` before the following stop.
    When a set would be run past the wear limit on the run-long plan (whether
    or not that plan stops for fuel) and a new set is there to be fitted, a
    plan that stops for tyres is offered as well: each set is changed at the
    last time past the pits before it reaches the limit.

    Time stopped, as the game's own pit-menu estimate works it out (it tracked
    max(hose time + fuel time, energy time) to about 0.1 s over a whole race;
    that is the game's estimate, not a stop timed with a stopwatch): fuel and
    virtual energy go in side by side, the fixed `stationary_s` for the fuel
    hose counts on the fuel side only and only if fuel goes in, and a tyre
    change is added on top because tyres are not done while refuelling.
    """
    a = assume or Assumptions()
    if not fuel_per_lap or laps_to_finish is None:
        return []
    rest = 1.0 - lap_frac
    has_energy = energy_pct is not None and bool(energy_per_lap)
    tyres_known = tyre_tread is not None and bool(tyre_rate)

    def simulate(key: str, name: str, idea: str, *, first_stop_after: int | None = None,
                 save: float = 0.0, fresh_tyres_first: bool = False, for_tyres: bool = False) -> dict | None:
        """Walk the race: pit after `first_stop_after` line crossings (or as late as
        possible), then run each following stint as long as the car allows. With
        `for_tyres` the tyres can end a stint too: a set that will not last to the
        finish is changed at the last crossing before it reaches the wear limit."""
        k = 1.0 - save / 100.0
        fpl = fuel_per_lap * k
        epl = energy_per_lap * k if has_energy else None
        fuel, energy = fuel_l, energy_pct
        tread, sets = tyre_tread, tyre_sets_left
        low = tyre_tread                              # the least tread any set is run down to
        tyre_risk = False
        remaining = laps_to_finish
        lap = current_lap
        seg = rest                                    # distance to the next line crossing
        stops: list[dict] = []
        time_cost = 0.0

        def reach_on(f: float, e: float | None) -> float:
            n = f / fpl
            return min(n, e / epl) if has_energy else n

        while True:
            reach = reach_on(fuel, energy)
            first = not stops
            # A stop asked for by lap, for tyres, is made even if the fuel would last.
            committed = first and fresh_tyres_first and first_stop_after is not None
            set_ends = None                           # crossings until this set is at the wear limit
            if for_tyres and tyres_known and (sets is None or sets > 0):
                in_hand = (tread - tyre_threshold) / tyre_rate
                if in_hand < remaining - 1e-9:        # it will not see the finish
                    set_ends = max(1, int(math.floor(in_hand - seg + 1e-9)) + 1)
            if reach >= remaining + margin_laps - 1e-6 and not committed and set_ends is None:
                break                                 # (tolerance: a fill sized for the stint lands exactly here)
            chances = int(round(remaining - seg))     # line crossings left before the finish
            if chances < 1:
                break                                 # last lap: nothing left to decide
            if first and first_stop_after is not None:
                crossings = first_stop_after
            else:
                crossings = int(math.floor(reach - seg - RESERVE_LAPS)) + 1 if reach >= seg + RESERVE_LAPS else 0
                if set_ends is not None and crossings > 0:
                    crossings = min(crossings, set_ends)
            crossings = min(crossings, chances)
            if crossings <= 0:
                return None                           # cannot reach the pits on this plan
            run = seg + (crossings - 1)
            if run > reach - RESERVE_LAPS + 1e-9:
                return None
            fuel -= run * fpl
            if has_energy:
                energy -= run * epl
            remaining -= run
            lap += crossings - 1

            # Fill only what the next stint needs.
            stint = remaining + margin_laps + a.finish_margin_laps
            energy_to = None
            if has_energy:
                stint = min(stint, 100.0 / epl)
                energy_to = max(energy, min(100.0, stint * epl))
            add = min(max(0.0, stint * fpl - fuel), capacity_l - fuel)
            # No fuel to speak of (it would show as +0 L): the hose never goes on.
            fill_s = a.stationary_s + add / a.refuel_l_per_s if round(add, 1) > 0 else 0.0
            if has_energy:
                fill_s = max(fill_s, (energy_to - energy) / a.energy_pct_per_s)
            cost = a.pit_lane_loss_s + fill_s

            new_tyres = None
            if tyres_known:
                tread -= run * tyre_rate
                low = min(low, tread)
                if tread < tyre_threshold:
                    tyre_risk = True                  # worn past the limit before this stop
                next_run = min(remaining, stint)
                new_tyres = (tread - next_run * tyre_rate < tyre_threshold or (first and fresh_tyres_first)
                             or (set_ends is not None and crossings >= set_ends))
                if new_tyres and sets is not None and sets <= 0:
                    new_tyres, tyre_risk = False, tread - next_run * tyre_rate < tyre_threshold
                if new_tyres:
                    tread = 100.0
                    cost += a.tyre_change_s
                    if sets is not None:
                        sets -= 1
            if first and yellow and crossings == 1:
                cost *= a.yellow_pit_discount
            stops.append({
                "lap": lap, "in_laps": round(run, 1), "add_l": round(add, 1),
                "energy_to_pct": None if energy_to is None else round(energy_to),
                "new_tyres": new_tyres, "est_stop_s": round(cost),
            })
            time_cost += cost
            fuel += add
            if has_energy:
                energy = energy_to
            lap += 1
            seg = 1.0
            if len(stops) > max(12, int(laps_to_finish) + 2):    # a guard only: every stint is a lap or more
                return None
        if tyres_known:
            low = min(low, tread - remaining * tyre_rate)
            if tread - remaining * tyre_rate < tyre_threshold:
                tyre_risk = True                      # final stint ends below the limit
        save_cost = save * a.save_cost_s_per_pct * laps_to_finish
        return {
            "key": key, "name": name, "idea": idea, "stops": stops, "stop_count": len(stops),
            "save_pct": round(save, 1), "est_time_cost_s": round(time_cost + save_cost, 1),
            "tyre_risk": tyre_risk if tyres_known else None,
            "tyre_sets_used": sum(1 for st in stops if st["new_tyres"]),
            "end_tread_pct": None if not tyres_known else round(tread - remaining * tyre_rate, 1),
            "min_tread_pct": None if not tyres_known else round(low, 1),
            "for_tyres": for_tyres,                   # stops are timed by the tyres as well as the fuel
        }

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

    base = simulate("long", "Run long", "Stay out as long as the car allows, then full stints.")
    if base is None:
        return []
    if base["stop_count"] == 0:
        base.update(name="Run to the finish", idea="No stop needed on current numbers.")
        plans = [base]
        if base["tyre_risk"]:                         # never "no stop needed" when only the fuel lasts
            base["idea"] = "The fuel lasts to the finish, but the tyres go past the wear limit before the end."
        # A stop for a new set at the last time past the pits with the worst tyre still
        # above the limit (the end of this lap if it is below already).
        swap = stop_for_tyres(base)
        if swap:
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


def _label(plans: list[dict]) -> list[dict]:
    best = min(p["est_time_cost_s"] for p in plans)
    for letter, p in zip("ABC", plans):
        p["id"] = letter
        p["vs_best_s"] = round(p["est_time_cost_s"] - best, 1)
    return plans
