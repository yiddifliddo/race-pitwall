"""The race plan: the figures a race is planned on, the pit spreads to choose from, and the plan kept.

Before a race the driver gives the race length. Everything else is a figure with a word for where it
came from (figures): measured in a practice data run for this car (the car book), the game's own pit
timing, earlier sessions here in this class, else assumed. From those, spreads() lists the sensible
ways to place the stops, side by side, quickest first, and the driver picks one. The plan picked is
kept in one small file (load, save, clear), and in the race the engineer follows its stop laps and
tyre choices; when the race drifts away from it, respread() places the same shape again over what is
left of the race.

The app only reads the game: every number here is advice the driver sets by hand, so the start load
is given in the order the game's garage shows it (virtual energy %, the laps beside it, the fuel
ratio, the litres carried). Litres = energy % x ratio, as the game works them out; a car without
virtual energy gets litres and laps only.

The spreads. For the fewest stops that finish the race:
  long_first   full stints, then one short one to the finish
  short_first  one short stint (SHORT_FIRST_LAPS at least), then full ones
  even         every stint the same length
and, when their laps differ from those:
  tyres        every stint the same length and none longer than a set of tyres lasts (the wear
               limit), with as many stops as makes the race quickest (up to MORE_STOPS more: tyres
               that fade fast can pay for a stop)
  even_more    one more stop than the car needs, when that comes within NEAR_S of the quickest
A race the car does without a stop has one spread of its own (no_stop).

Every spread's stops go to plans.fixed_plan, so each fill, each ratio and each time stopped is the
sum the race itself uses. The tyre choice at each stop is the quickest of every keep / change
combination that stays above the wear limit and inside the sets there are, for any number of stops.
It is not found by trying them all (2^stops of them): what a set costs depends only on the stop it
is fitted at and the stop it comes off at, so the best way on from each stop a set is fitted at is
worked out once, from the last stop back, for each number of sets still to use (stops x stops x
sets sums). The fills do not depend on the tyres, so the choice adds up the tyre change time, the
cold out-lap and the fade itself and fixed_plan is asked twice a spread (this runs on the PC the
game runs on).

What a spread costs: the time in the pits (the pit lane and the time stood still, every stop) and
the lap time lost on track against a car with no tyre age and no fuel in it: fade x the age of the
set, lap by lap, and the fuel effect x the litres on board, plus a cold out-lap for every new set
fitted at a stop. A measured pit lane loss already holds one cold out-lap (it is the in-lap and
out-lap against ordinary laps), so the cold out-lap is added only when the pit lane figure is not
"measured". Spreads with the same stop count and the same start load stand nearly the same time in
the pits (the same fuel goes in over the race); what tells them apart is mostly the time on track and
the tyres. A spread that starts light (short first) puts in at its stops what it did not start
with, and that shows in its time in the pits.

No spread counts on a cheap stop: Le Mans Ultimate has no safety car and no working full-course
yellow, and every stop is planned at racing speed.

No spread plans a stint to the very edge of a load. A burn figure moves a little from lap to lap
(7.40% a lap, then 7.42%), and a plan with a stint right at a full load is knocked over by that. So
the longest stint a spread has is what a full load reaches, less the reserve the stop is reached
with (the margin, for the stint to the finish), less SLACK_LAPS. And a race can run longer than
it was planned at: races are run to the clock, and the laps a clock gives move with the pace, the
stops and the leader, by two laps at the most. So every spread, and every spread made again in the
race with a stop still to make, fits the race as given and the race up to EXTRA_LAPS laps longer,
its last stint taking the extra laps, whether the race was given in laps or in minutes. Only the
last stint is sized for them: the stints that end at a stop, and their fills, are as they would be
without. (What is guaranteed, exactly: see spreads and respread.)

Standard library only. Pure sums: no clock but the one "saved" stamp (and the short wait before a
file another thread holds is tried again), no network, nothing of the engineer imported. The one
file written is the saved plan.
"""
from __future__ import annotations

import json
import math
import os
import re
import threading
import time
from dataclasses import dataclass, replace
from pathlib import Path

from . import plans
from .undercut import COLD_TYRE_S, FUEL_S_PER_L

FIGURES = ("lap_s", "fuel_per_lap", "energy_per_lap", "fuel_ratio_lap", "fuel_ratio_max", "capacity_l",
           "wear_per_lap", "tyre_limit_pct", "fade_s_per_lap", "fuel_s_per_l", "cold_tyre_s",
           "pit_lane_loss_s", "stationary_s", "refuel_l_per_s", "energy_pct_per_s", "tyre_change_s")
# The wear of each corner, kept beside the worst tyre's (wear_per_lap) by the practice data run from
# this version on: the car book and the Race Day Brief's plans (raceday.py) read them. The race and
# figures() do not: wear_per_lap stays the figure a set lasts by, so older readers are unchanged.
CORNER_FIGURES = ("wear_fl_per_lap", "wear_fr_per_lap", "wear_rl_per_lap", "wear_rr_per_lap")
BOOK_FIGURES = FIGURES + CORNER_FIGURES   # every figure the car book keeps
MULT_RANGE = (0.1, 10.0)   # a fuel use or tyre wear multiplier outside this is not one
WORDS = ("measured", "game", "history", "assumed", "typed")     # where a figure came from, best first but "typed"

TYRE_LIMIT_PCT = 25.0      # assumed: tread below this is a finished set (tyres.TyreTracker's own figure)
FADE_S_PER_LAP = 0.03      # assumed: lap time lost per lap of tyre age, until a data run measures it
MARGIN_LAPS = 0.5          # the margin every fill carries (build_plans' own margin_laps)
SLACK_LAPS = 0.3           # no stint is planned closer than this to what a full load reaches (less its reserve)
# Every race plan fits the race this many laps longer than it was planned at (the last stint takes
# them): the owner's rule, races are only ever timed and run two laps longer at the most.
EXTRA_LAPS = 2
SHORT_FIRST_LAPS = 3       # the short-first spread's first stint, before the start, is never shorter than this
MAX_STOPS = 60             # no race is planned with more stops than this
MORE_STOPS = 2            # the tyre-life spread looks at up to this many stops more than it needs
NEAR_S = 30.0              # one more stop than needed is listed when it is within this of the quickest
MAX_RACE_LAPS = 5000

# A figure outside its range is not a figure (a slip of the finger on the page, a damaged file).
_RANGES = {"lap_s": (10.0, 1800.0), "fuel_per_lap": (0.05, 60.0), "energy_per_lap": (0.05, 60.0),
           "fuel_ratio_lap": (0.01, 5.0), "fuel_ratio_max": (0.01, 5.0), "capacity_l": (1.0, 500.0),
           "wear_per_lap": (0.001, 50.0), "tyre_limit_pct": (0.0, 95.0), "fade_s_per_lap": (0.0, 2.0),
           "fuel_s_per_l": (0.0, 0.2), "cold_tyre_s": (0.0, 30.0), "pit_lane_loss_s": (0.0, 300.0),
           "stationary_s": (0.0, 60.0), "refuel_l_per_s": (0.1, 50.0), "energy_pct_per_s": (0.05, 100.0),
           "tyre_change_s": (0.0, 120.0)}
# A corner's wear a lap: the worst tyre's range. (Not in _RANGES, which is FIGURES' own: what may be
# typed and sent to /api/plan.)
CORNER_RANGE = _RANGES["wear_per_lap"]
_PIT = ("pit_lane_loss_s", "stationary_s", "refuel_l_per_s", "energy_pct_per_s", "tyre_change_s")

NAMES = {"long_first": "Long first", "short_first": "Short first", "even": "Even split", "tyres": "Tyre life",
         "even_more": "One more stop", "no_stop": "No stop"}
IDEAS = {"long_first": "Full stints from the start, then one short stint to the finish.",
         "short_first": "One short stint first, then full stints to the finish.",
         "even": "Every stint about the same length.",
         "tyres": "Shorter stints, so no set of tyres is run for long.",
         "even_more": "One more stop than the car needs, with every stint about the same length.",
         "no_stop": "No stop: the load the car starts on reaches the finish."}


def _num(v) -> float | None:
    """The number as a float; None for anything that is not one: not finite, a bool, or a whole
    number too large to be a float (a damaged file can hold hundreds of digits)."""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    try:
        x = float(v)
    except OverflowError:
        return None
    return x if math.isfinite(x) else None


def _ok(name: str, v) -> float | None:
    """The figure when it is a number inside its range, else None."""
    x = _num(v)
    lo, hi = _RANGES[name]
    return x if x is not None and lo <= x <= hi else None


# -- the figures -------------------------------------------------------------------------------------

_DATE = re.compile(r"^\d{4}-\d\d-\d\d$")


def _fig(v, src: str, n=None, at=None) -> dict:
    return {"v": v, "from": src,
            "n": n if isinstance(n, int) and not isinstance(n, bool) and n >= 0 else None,
            "at": at if isinstance(at, str) and _DATE.match(at) else None}


def _assumed(a=None) -> dict:
    """The figures that have an assumption to fall back on (the others are not known until seen).
    `a`: the plans.Assumptions to take the pit figures from. What is not one is passed over, and so
    is a figure in it that is not a number in its range: plans.Assumptions() as it comes."""
    d = plans.Assumptions()
    out = {"fuel_ratio_max": plans.RATIO_MAX, "tyre_limit_pct": TYRE_LIMIT_PCT, "fade_s_per_lap": FADE_S_PER_LAP,
           "fuel_s_per_l": FUEL_S_PER_L, "cold_tyre_s": COLD_TYRE_S}
    for name in _PIT:
        given = _ok(name, getattr(a, name, None)) if isinstance(a, plans.Assumptions) else None
        out[name] = getattr(d, name) if given is None else given
    return out


def lane_figure(lanes, cls: str | None) -> dict | None:
    """The pit lane's loss at this track for the class, read from a stoptime.LaneBook (nothing is
    written): the player's own stops ("measured": the in-lap and out-lap against ordinary laps, so it
    holds a cold out-lap), else what the game's results files and drive-throughs agree on
    ("history"). None with neither."""
    if lanes is None:
        return None
    try:
        own = lanes.loss(cls)
        if own is not None:
            return _fig(own, "measured", len((lanes.by_class.get(cls or "") or {}).get("loss_s") or []))
        learnt = lanes.learnt(cls)
        return None if learnt is None else _fig(learnt[0], "history", learnt[1])
    except (AttributeError, TypeError, ValueError, IndexError):
        return None


def figures(car_entry: dict | None = None, seed: dict | None = None, lane=None, stand: dict | None = None,
            assume: plans.Assumptions | None = None, typed: dict | None = None) -> dict:
    """Every figure a race is planned on, each {"v": number or None, "from": one of WORDS, "n": the
    laps or stops it rests on or None, "at": "YYYY-MM-DD" or None}. Layered, best first:

      typed      a value typed on the page ({name: number})
      measured   the car book's entry for this car at this track (`car_entry`: {"at", "fig": {name:
                 {"v", "n", "from", "at"}}}; a figure the book itself only read from the game keeps
                 "game", one it marks assumed is passed over)
      game       the game's own pit figures (`stand`: {name: number}, the names of FIGURES; the
                 source's pit timing)
      measured   for the pit lane only, `lane`: lane_figure()'s dict, or a bare number measured from
                 the player's own stops
      history    history.seed() for the class (`seed`: fuel, energy and lap time; the wear of the
                 wheel that wears fastest)
      assumed    plans.Assumptions (`assume`; what is not one is taken as none given:
                 plans.Assumptions() as it comes) and the constants; None where nothing can be assumed
                 (the burn, the tank, the wear): not known until it is seen

    `energy_per_lap` None is a car without virtual energy. A value outside its range is passed over.
    Never raises."""
    book = car_entry.get("fig") if isinstance(car_entry, dict) and isinstance(car_entry.get("fig"), dict) else {}
    book_at = car_entry.get("at") if isinstance(car_entry, dict) else None
    seed = seed if isinstance(seed, dict) else {}
    stand = stand if isinstance(stand, dict) else {}
    typed = typed if isinstance(typed, dict) else {}
    base = _assumed(assume)
    if not isinstance(lane, dict):
        lane = None if _num(lane) is None else {"v": lane, "from": "measured"}
    out = {}
    for name in FIGURES:
        layers = [_fig(_ok(name, typed.get(name)), "typed")]
        entry = book.get(name)
        if isinstance(entry, dict) and entry.get("from") not in ("assumed", "history", "waiting"):
            at = entry.get("at") if isinstance(entry.get("at"), str) and _DATE.match(entry["at"]) else book_at
            layers.append(_fig(_ok(name, entry.get("v")), "game" if entry.get("from") == "game" else "measured",
                               entry.get("n"), at))
        layers.append(_fig(_ok(name, stand.get(name)), "game"))
        if name == "pit_lane_loss_s" and lane is not None:
            layers.append(_fig(_ok(name, lane.get("v")), lane.get("from") if lane.get("from") in WORDS else "measured",
                               lane.get("n"), lane.get("at")))
        if name == "wear_per_lap":                    # the wheel that wears fastest is the one a set lasts by
            wheels = seed.get(name) if isinstance(seed.get(name), (list, tuple)) else [seed.get(name)]
            worst = max((x for x in (_ok(name, w) for w in wheels) if x is not None), default=None)
            layers.append(_fig(worst, "history", seed.get("laps")))
        elif name in ("lap_s", "fuel_per_lap", "energy_per_lap"):
            layers.append(_fig(_ok(name, seed.get(name)), "history", seed.get("laps")))
        layers.append(_fig(base.get(name), "assumed"))
        out[name] = next((f for f in layers if f["v"] is not None), layers[-1])
    return out


def values(fig) -> dict:
    """{name: number or None} for every figure, from figures()'s dict or from plain numbers (the
    saved plan's "fig", a body posted by the page). A value outside its range is None."""
    out = {}
    for name in FIGURES:
        x = fig.get(name) if isinstance(fig, dict) else None
        out[name] = _ok(name, x.get("v") if isinstance(x, dict) else x)
    return out


# -- the session's multipliers -----------------------------------------------------------------------
# The idea is CrewChief's (its Fuel.cs keeps each lap's fuel divided by the session's fuel multiplier,
# and multiplies it back when the data is used). The fuel use multiplier scales the burn (fuel and
# energy alike: the fuel ratio is unchanged), the tyre wear multiplier the wear (each corner's too).
# A run's figures are kept at 1x, each with "x", the multiplier it was driven at; a figure with no
# "x" (a run from before this version, or one the game gave no multiplier for) is taken as 1x.

MULT_FIGURES = {"fuel_per_lap": "fuel_x", "energy_per_lap": "fuel_x", "wear_per_lap": "wear_x",
                **{name: "wear_x" for name in CORNER_FIGURES}}


def mult(v) -> float | None:
    """A multiplier inside MULT_RANGE, else None."""
    x = _num(v)
    lo, hi = MULT_RANGE
    return x if x is not None and lo <= x <= hi else None


def multipliers(got) -> dict:
    """The fuel use and tyre wear multipliers of a session (the source's extra["session_rules"], a
    run's result "rules", or {"fuel_x", "wear_x"}): {"fuel_x": float or None, "wear_x": float or
    None}, None for one not known. Never raises."""
    got = got if isinstance(got, dict) else {}
    return {"fuel_x": mult(got.get("fuel_x")), "wear_x": mult(got.get("wear_x"))}


def driven_at(entry) -> dict:
    """The multipliers an entry's figures were driven at, from its figures' "x": {"fuel_x", "wear_x":
    the multiplier, or None when no figure says (taken as 1x)}. Two figures that differ (runs at
    different multipliers merged): the burn's or the worst tyre's."""
    fig = entry.get("fig") if isinstance(entry, dict) and isinstance(entry.get("fig"), dict) else {}
    out = {"fuel_x": None, "wear_x": None}
    for name in ("fuel_per_lap", "energy_per_lap", "wear_per_lap", *CORNER_FIGURES):
        key = MULT_FIGURES[name]
        f = fig.get(name)
        if out[key] is None and isinstance(f, dict):
            out[key] = mult(f.get("x"))
    return out


def at_rules(entry, rules=None) -> dict | None:
    """A car book entry (datarun.CarBook.entry's copy, datarun.read_book's) with its burn and wear at
    a session's multipliers (`rules`: multipliers()'s, or the source's extra["session_rules"]): each
    such figure kept at 1x is multiplied by the session's. A multiplier the session does not give (no web API, a
    setting that does not read, another game) leaves the figure at the multiplier it was driven at,
    as it was measured: what the app did before it knew of multipliers. A copy; None for no entry."""
    if not isinstance(entry, dict):
        return None
    want = multipliers(rules)
    fig = entry.get("fig") if isinstance(entry.get("fig"), dict) else {}
    out = {}
    for name, f in fig.items():
        f = dict(f) if isinstance(f, dict) else f
        key = MULT_FIGURES.get(name)
        v = _num(f.get("v")) if key and isinstance(f, dict) else None
        if v is not None:
            x = want[key] if want[key] is not None else (mult(f.get("x")) or 1.0)
            f["v"] = round(v * x, 5)
        out[name] = f
    return dict(entry, fig=out)


# -- the race length ---------------------------------------------------------------------------------

def race_laps(laps=None, minutes=None, lap_s=None) -> dict | None:
    """The laps to plan: {"laps": whole laps, "from": "laps" or "minutes"}. The laps as given, else
    the laps a car alone completes in the time at `lap_s`: it crosses the line once more after the
    clock runs out, so floor(time / lap) + 1. (That lap is not room to spare: it is the lap the car
    runs to the flag.) A timed race is a guess until it is run (the pace, the stops and the leader
    all move it); every spread's room for EXTRA_LAPS more is there for that. None with
    neither, or a length that is not one: laps outside 1 to MAX_RACE_LAPS, minutes outside 1 to
    6000 (the saved plan's own range), a lap time outside its range (_RANGES)."""
    n = _num(laps)
    if n is not None:
        return {"laps": int(math.ceil(n - 1e-9)), "from": "laps"} if 1 <= n <= MAX_RACE_LAPS else None
    m, t = _num(minutes), _ok("lap_s", lap_s)
    if m is None or t is None or not _RACE["minutes"][0] <= m <= _RACE["minutes"][1]:
        return None
    n = math.floor(m * 60.0 / t + 1e-9) + 1
    return {"laps": int(n), "from": "minutes"} if n <= MAX_RACE_LAPS else None


# -- the sums ----------------------------------------------------------------------------------------

@dataclass(frozen=True)
class _Car:
    """The figures the spreads are worked on (see _car)."""
    fpl: float                     # litres a lap
    epl: float | None              # virtual energy % a lap; None: a car without it
    ratio_lap: float | None        # litres per 1% of energy on the thirstiest laps; None: no fuel ratio in the menu
    ratio_max: float | None
    cap: float
    wear: float | None             # tread % a lap of the fastest-wearing wheel; None: not known
    limit: float
    fade: float
    fuel_s: float
    cold: float                    # what a new set costs on its out-lap, over the pit lane (0: the lane holds it)
    assume: plans.Assumptions


def _car(fig) -> _Car | None:
    """The car from its figures; None without a burn figure or a tank size (nothing can be planned).
    A figure not given is the assumed one. The cold out-lap is left out when the pit lane loss is
    "measured" (it is in it already); plain numbers do not say where they came from, so it is counted."""
    v = values(fig)
    if v["fuel_per_lap"] is None or v["capacity_l"] is None:
        return None
    for name, x in _assumed(plans.Assumptions()).items():
        if v[name] is None:
            v[name] = x
    lane = fig.get("pit_lane_loss_s") if isinstance(fig, dict) else None
    lane_measured = isinstance(lane, dict) and lane.get("from") == "measured"
    epl = v["energy_per_lap"]
    return _Car(fpl=v["fuel_per_lap"], epl=epl, ratio_lap=v["fuel_ratio_lap"] if epl else None,
                ratio_max=v["fuel_ratio_max"], cap=v["capacity_l"], wear=v["wear_per_lap"],
                limit=v["tyre_limit_pct"], fade=v["fade_s_per_lap"], fuel_s=v["fuel_s_per_l"],
                cold=0.0 if lane_measured else v["cold_tyre_s"],
                assume=replace(plans.Assumptions(), **{k: v[k] for k in _PIT}))


def _ratio(car: _Car, energy_pct: float) -> tuple[float, bool]:
    return plans.stint_ratio(energy_to_pct=energy_pct, fuel_per_lap=car.fpl, energy_per_lap=car.epl,
                             lap_ratio=car.ratio_lap, capacity_l=car.cap, ratio_max=car.ratio_max)


def _full_laps(car: _Car) -> float:
    """The laps a full load lasts: the tank, or 100% of energy with the fuel its ratio gives."""
    if not car.epl:
        return car.cap / car.fpl
    fuel = car.cap if car.ratio_lap is None else min(car.cap, 100.0 * _ratio(car, 100.0)[0])
    return min(fuel / car.fpl, 100.0 / car.epl)


def _up(litres: float) -> float:
    return math.ceil(litres * 10.0 - 1e-9) / 10.0       # the next 0.1 L


def _start(car: _Car, stint: float, energy_pct: float | None = None) -> tuple[dict, float, float | None]:
    """What to set in the garage for a load that lasts `stint` laps (the formation lap and the
    reserves already in it), or for `energy_pct` when the driver gives the energy: (the load in the
    game's order, the litres, the energy). The energy is a whole percent, rounded up, as the menu
    takes it; the ratio is plans.stint_ratio's and the litres energy x ratio, never over the tank."""
    energy = ratio = None
    if not car.epl:
        fuel = min(car.cap, _up(stint * car.fpl))
    else:
        stint = min(stint, 100.0 / car.epl)
        energy = energy_pct if energy_pct is not None else float(min(100, max(1, math.ceil(stint * car.epl - 1e-9))))
        if car.ratio_lap is None:                     # a fuel item in the menu: the litres for the same laps
            laps = stint if energy_pct is None else energy / car.epl + plans.RESERVE_LAPS
            fuel = min(car.cap, _up(laps * car.fpl))
        else:
            ratio, capped = _ratio(car, energy)
            want = min(car.cap, (stint + plans.RESERVE_LAPS) * car.fpl)
            if energy_pct is None and capped and energy < 100 and energy * ratio < want:
                # The top of the ratio is too low for this stint: more energy is the only way to
                # more fuel, as at a stop (plans.build_plans).
                energy = float(min(100, math.ceil(want / ratio - 1e-9)))
                ratio, capped = _ratio(car, energy)
            fuel = min(car.cap, energy * ratio)
    shown = {"energy_pct": None if energy is None else int(energy),
             "energy_laps": None if energy is None else round(energy / car.epl, 1),
             "fuel_ratio": ratio, "fuel_l": round(fuel, 1), "fuel_laps": round(fuel / car.fpl, 1)}
    return shown, fuel, energy


def _front(total: int, caps: list[int]) -> list[int] | None:
    """`total` laps over the stints, each as long as it may be from the first on (a lap at least
    left for each later one): full stints, then what is left. None when they do not hold the laps."""
    out, rem = [], total
    for i, cap in enumerate(caps):
        k = min(cap, rem - (len(caps) - i - 1))
        if k < 1:
            return None
        out.append(k)
        rem -= k
    return out if rem == 0 else None


def _even(total: int, caps: list[int]) -> list[int] | None:
    """`total` laps over the stints as evenly as whole laps allow. A stint that may not be that long
    takes what it may, and the others share the rest."""
    n = len(caps)
    edges = [-(-(i * total) // n) for i in range(n + 1)]
    out = [b - a for a, b in zip(edges, edges[1:])]
    if all(1 <= k <= cap for k, cap in zip(out, caps)):
        return out
    out, rem, left = [0] * n, total, n
    for i in sorted(range(n), key=lambda j: caps[j]):       # the shortest first
        out[i] = min(caps[i], -(-rem // left))
        rem -= out[i]
        left -= 1
    return out if rem == 0 and min(out) >= 1 else None


def _layout(shape: str, total: int, caps: list[int]) -> list[int] | None:
    """The stints of a shape, in times past the pits (the finish line the last): None when the laps
    do not fit them."""
    if shape == "long_first":
        return _front(total, caps)
    if shape == "short_first":
        back = _front(total, caps[::-1])
        return None if back is None else back[::-1]
    return _even(total, caps)


def _caps(car: _Car, env: dict, n: int, shrink: int = 0, tyre_life: bool = False) -> list[int]:
    """The most times past the pits each of the n + 1 stints may be: what fixed_plan will allow (a
    stop is reached with RESERVE_LAPS in hand, the finish with the margin), less SLACK_LAPS, so no
    stint is planned to the very edge of its load. In a race under way the car carries what it
    carries: when the pits at the end of this lap are all it reaches, that stop is allowed without
    the slack, and without the reserve when it reaches them on less (it has to be made: there is
    no later one; plans.fixed_plan's made_now). `tyre_life`: and no stint longer than a set lasts
    to the wear limit (the set on the car has its laps already). With a stop still to make, or
    before the start: the last stint EXTRA_LAPS shorter, so it can take the laps the race may turn
    out longer (_longer)."""
    reach, full, frac, margin = env["reach"], env["full"], env["frac"], env["margin"]
    if n == 0:
        caps = [math.floor(reach - margin - SLACK_LAPS + frac + 1e-9)]
    else:
        first = math.floor(reach - plans.RESERVE_LAPS - SLACK_LAPS + frac + 1e-9)
        if env["live"] and first < 1 <= math.floor(reach + frac + 1e-9):
            first = 1
        caps = [first] + [math.floor(full - plans.RESERVE_LAPS - SLACK_LAPS + 1e-9)] * (n - 1) \
            + [math.floor(full - margin - SLACK_LAPS + 1e-9)]
    caps = [c - shrink for c in caps]
    if tyre_life and car.wear:
        # (A set already past its laps in a race under way: the next time past the pits.)
        life = (100.0 - car.limit) / car.wear
        caps = [min(c, max(1, math.floor(life - (env["age"] if i == 0 else 0.0) + 1e-9))) for i, c in enumerate(caps)]
    caps[-1] -= _longer(env, n)
    return caps


def _longer(env: dict, stops: int) -> int:
    """How many laps longer than the race as given a spread must fit as well, its last stint taking
    them: EXTRA_LAPS before the start or with a stop still to make, whether the race was given in
    laps or in minutes (every race is taken as run to the clock); 0 in a race under way with every
    stop made (the race length read in the race has settled by then, and the last fill was sized
    on it)."""
    return EXTRA_LAPS if stops > 0 or not env["live"] else 0


def _tyres_ok(car: _Car, runs: list[float], age: float, sets: int | None, picks: list[bool]) -> bool:
    """Whether a tyre choice (new tyres or not at each stop) keeps every set above the wear limit and
    fits no more new sets than there are. The tread is worked as _tyre_choice works it."""
    if sets is not None and sum(picks) > sets:
        return False
    if not car.wear:
        return True
    tread = 100.0 - age * car.wear
    for i, run in enumerate(runs):
        if i and picks[i - 1]:
            tread = 100.0
        tread -= run * car.wear
        if tread < car.limit:
            return False
    return True


def _tyre_choice(car: _Car, runs: list[float], age: float, sets: int | None) -> tuple[list[bool], int | None]:
    """New tyres or not at each stop: (the quickest choice that keeps every set above the wear limit
    and fits no more sets than there are, the fewest new sets that keep above the limit whatever
    there are; None when no choice does). `runs`: the laps of each stint; `age`: the laps on the set
    now. A change costs the tyre change time and the cold out-lap; a kept set goes on fading. When
    nothing stays above the limit with the sets there are, the choice that goes least far below it.
    The tread is worked as plans.build_plans works it, so the two agree on what is past the limit.

    The quickest of every keep / change combination, for any number of stops, without trying them
    all: what a set costs and how far it is worn depend only on the stop it is fitted at and the
    stop it comes off at (`life`), so the best way to the finish from each stop a set is fitted at
    is worked out once, from the last stop back, for each number of changes still allowed (`best`).
    Of two choices that cost the same, the one that changes later."""
    n = len(runs) - 1                                 # the stops
    change = car.assume.tyre_change_s + car.cold
    # life[j][k]: the set fitted at stop j (0: the set on the car now) and taken off at stop k
    # (n + 1: run to the finish): what its fade costs, and the least tread it is run down to.
    life = []
    for j in range(n + 1):
        tread = 100.0 - age * car.wear if car.wear and not j else 100.0
        laps, cost, low, row = (0.0 if j else age), 0.0, 100.0, [None] * (n + 2)
        for i in range(j, n + 1):
            cost += car.fade * (laps * runs[i] + runs[i] * runs[i] / 2.0)
            laps += runs[i]
            if car.wear:
                tread -= runs[i] * car.wear
                low = min(low, tread)
            row[i + 1] = (cost, low)
        life.append(row)

    def best(score, most: int) -> tuple[float, list[bool]] | None:
        """The choice with the least score and no more than `most` changes: (its score, new tyres
        or not at each stop); None when no choice is allowed. `score(a set's life, the score of
        the race after it is taken off; None: it is run to the finish)` is the score from that
        set on, None for a life that is not allowed."""
        free = most >= n                              # a change at every stop would do: they are not counted
        table: list[list] = []                        # table[c][j]: from the set fitted at stop j, c more changes allowed
        for c in range(1 if free else most + 1):
            row: list = [None] * (n + 1)
            after = row if free else table[c - 1] if c else None
            for j in range(n, -1, -1):
                # Kept to the finish, else the next change as late as may be: an earlier one must be
                # better by more than the order of the sums can make it (a tie is the later change).
                got, at = score(life[j][n + 1], None), None
                for k in range(n, j, -1) if after is not None else ():
                    if after[k] is not None:
                        s = score(life[j][k], after[k][0])
                        if s is not None and (got is None or s < got - 1e-9):
                            got, at = s, k
                row[j] = None if got is None else (got, at)
            table.append(row)
        if table[-1][0] is None:
            return None
        picks, c, j = [False] * n, len(table) - 1, 0
        while table[c][j][1] is not None:
            j = table[c][j][1]
            picks[j - 1] = True
            c -= 0 if free else 1
        return table[-1][0][0], picks

    def safe(low: float) -> bool:
        return not (car.wear and low < car.limit)

    def time_lost(allowed):
        """The score that is the time a choice loses: the fade, and what every change costs."""
        def score(set_life, rest):
            if not allowed(set_life[1]):
                return None
            return set_life[0] if rest is None else set_life[0] + change + rest
        return score

    def changes(set_life, rest):                      # the score that is the new sets fitted, above the limit
        return None if not safe(set_life[1]) else 0 if rest is None else 1 + rest

    def wear(set_life, rest):                         # the score that is how far down the most worn set is run
        return -set_life[1] if rest is None else max(-set_life[1], rest)

    most = n if sets is None else max(0, min(n, sets))
    fewest = best(changes, n)
    need = None if fewest is None else fewest[0]
    got = best(time_lost(safe), most) if need is not None and need <= most else None
    if got is None:
        # Nothing stays above the limit with the sets there are: the least worn the most worn set
        # can be (to six places: not told apart by the order of the sums), and the quickest choice
        # that does no worse.
        floor = round(-best(wear, most)[0], 6)
        got = best(time_lost(lambda low: round(low, 6) >= floor), most)
    return got[1], need


def _race(car: _Car, st: dict) -> dict:
    """What plans.fixed_plan takes, for the car as it is in `st`. The tyre choices are given stop by
    stop, so the worn-tyre rule (tyre_change_pct) is off."""
    return dict(current_lap=st["lap"], lap_frac=st["frac"], laps_to_finish=st["to_go"], fuel_l=st["fuel"],
                fuel_per_lap=car.fpl, capacity_l=car.cap, energy_pct=st["energy"] if car.epl else None,
                energy_per_lap=car.epl, margin_laps=st["margin"],
                tyre_tread=100.0 - st["age"] * car.wear if car.wear else None, tyre_rate=car.wear,
                tyre_threshold=car.limit, tyre_sets_left=st["sets"], tyre_change_pct=None, assume=car.assume,
                fuel_ratio_lap=car.ratio_lap, fuel_ratio_max=car.ratio_max,
                # (A race under way: a stop at the end of this lap is to be made, see _caps.)
                made_now=st.get("live") is True)


def _evaluate(car: _Car, st: dict, crossings: list[int], key: str, keep: list | None = None) -> dict | None:
    """One spread worked out: its stops from plans.fixed_plan with the tyre choice searched, and
    what it costs. None when fixed_plan cannot make it (a stint the car does not reach), or, where
    the race may turn out longer (_longer), cannot make it at each length up to that too: the same
    stops, the last stint taking the laps more. There the tyres are chosen for the longest race, so
    a set that is safe is safe at every length. `keep`: the driver's own choice at each stop (True,
    False, or None for none): with one for each stop of this spread it is kept, stop for stop,
    when it keeps every set above the wear limit and fits no more sets than there are."""
    stop_laps, lap = [], st["lap"] - 1
    for k in crossings[:-1]:
        lap += k
        stop_laps.append(lap)
    race = dict(_race(car, st), key=key, name=NAMES[key], idea=IDEAS[key])
    plan = plans.fixed_plan(stop_laps=stop_laps, new_tyres=[False] * len(stop_laps), **race)
    if plan is None or plan["stop_count"] != len(stop_laps):
        return None
    runs = [crossings[0] - st["frac"]] + [float(k) for k in crossings[1:-1]]
    runs = runs + [st["to_go"] - sum(runs)] if stop_laps else [st["to_go"]]
    longer = _longer(st, len(stop_laps))
    worn = runs[:-1] + [runs[-1] + float(longer)]
    picks, need = _tyre_choice(car, worn, st["age"], st["sets"])
    if keep is not None and len(keep) == len(picks):
        own = [k if isinstance(k, bool) else p for k, p in zip(keep, picks)]
        if _tyres_ok(car, worn, st["age"], st["sets"], own):
            picks = own
    if any(picks):
        plan = plans.fixed_plan(stop_laps=stop_laps, new_tyres=picks, **race)
        if plan is None:
            return None
    for extra in range(1, longer + 1):               # each length up to the longest, not the longest alone
        more = plans.fixed_plan(stop_laps=stop_laps, new_tyres=picks, **dict(race, laps_to_finish=st["to_go"] + extra))
        if more is None or more["stop_count"] != len(stop_laps):
            return None
    new = [bool(s["new_tyres"]) for s in plan["stops"]]
    fuel, age, track, stints = st["fuel"], st["age"], 0.0, []
    for i, run in enumerate(runs):
        if i:
            fuel += plan["stops"][i - 1]["add_l"]
            if new[i - 1]:
                age = 0.0
                track += car.cold
        # Against a car with no tyre age and no fuel in it: the fade at the set's age through the
        # stint, and the weight of the fuel on board at the middle of each lap.
        track += car.fade * (age * run + run * run / 2.0)
        track += car.fuel_s * max(0.0, fuel * run - car.fpl * run * run / 2.0)
        fuel -= run * car.fpl
        age += run
        fresh = new[i - 1] if i else bool(st.get("new_set"))      # the set the car starts the race on is a new one
        stints.append({"laps": int(run) if run == int(run) else round(run, 1), "tyres": "new" if fresh else "kept",
                       "tyre_laps_at_end": round(age, 1)})
    pit = plan["est_time_cost_s"]
    return {"key": key, "laps": stop_laps, "picks": new, "plan": plan, "stints": stints, "pit": pit, "track": track,
            "total": pit + track, "risk": bool(plan["tyre_risk"]), "need": need, "start": None}


def _state(car: _Car, env: dict, crossings: list[int]) -> tuple[dict, dict | None]:
    """The car at the point the spread is planned from, and the start load when that is the garage:
    a race under way has what the car carries now; before the start the load is sized for the first
    stint (with the formation lap and the reserves fixed_plan sizes every fill with), unless the
    driver gave the energy. A load that is to last to the finish (no stop) holds the laps the race
    may turn out longer too (EXTRA_LAPS; the finish margin the last fill carries when that is more);
    a load for a stint that ends at a stop does not: those laps fall in the last stint only."""
    if "fuel" in env:
        return env, None
    form = env["formation"]
    if env["given"] is not None:
        shown, fuel, energy = env["given"]
    else:
        # (The margin, never less than SLACK_LAPS: the first stint keeps the slack every stint has,
        # whatever margin the spreads are asked for.)
        last = max(car.assume.finish_margin_laps, float(_longer(env, 0)))
        spare = max(env["margin"], SLACK_LAPS) + (last if len(crossings) == 1 else plans.RESERVE_LAPS)
        shown, fuel, energy = _start(car, crossings[0] + form + spare)
    return dict(env, fuel=fuel - form * car.fpl, energy=None if energy is None else energy - form * car.epl), shown


def _build(car: _Car, env: dict, shape: str, n: int, key: str | None = None, tyre_life: bool = False,
           keep: list | None = None) -> dict | None:
    """A shape with n stops, worked out; None when the laps do not fit it. fixed_plan has the last
    word on what the car reaches: where it refuses, the stints are tried a lap shorter (twice).
    `keep`: the driver's own tyre choices (_evaluate)."""
    for shrink in range(3):
        caps = _caps(car, env, n, shrink, tyre_life)
        crossings = _layout(shape, env["total"], caps)
        if crossings is None:
            return None
        if "fuel" not in env and shape == "short_first" and n and crossings[0] < SHORT_FIRST_LAPS:
            # Before the start: the short stint is never a lap or two (a stop on lap 1 is called
            # before there is a lap of figures, and a start load of two laps has nothing in hand).
            # It is SHORT_FIRST_LAPS long, and the stints after it are full from the finish back.
            first = min(SHORT_FIRST_LAPS, caps[0])
            rest = _front(env["total"] - first, caps[1:][::-1]) if first >= SHORT_FIRST_LAPS else None
            if rest is None:
                return None
            crossings = [first] + rest[::-1]
        if "fuel" in env and shape == "short_first" and n and crossings[0] == 1 and crossings[1] > 1 and caps[0] > 1:
            # A race under way: the short stint is not ended on the lap the car is on when it goes
            # further (the call needs a lap's notice).
            crossings[:2] = [2, crossings[1] - 1]
        st, shown = _state(car, env, crossings)
        got = _evaluate(car, st, crossings, key or shape, keep)
        if got is not None:
            got["start"] = shown
            return got
    return None


def _fewest(car: _Car, env: dict) -> int | None:
    """The fewest stops that finish the race."""
    for n in range(MAX_STOPS + 1):
        if _build(car, env, "long_first", n, key="no_stop" if n == 0 else None) is not None:
            return n
    return None


def _order(r: dict) -> tuple:
    return r["risk"], r["total"]                      # a spread that keeps its tyres above the limit first


def _tyre_life(car: _Car, env: dict, fewest: int, planned: int | None = None, keep: list | None = None) -> dict | None:
    """The tyre-life spread: even stints, none longer than a set lasts, with the number of stops
    (from the fewest that allow it, up to MORE_STOPS more) that makes the race quickest. `planned`
    (a race under way: the stops the plan still has): that many when it is one of the numbers
    looked at, so a plan that still fits keeps its stops; and when the fewest that allow it are
    more than that, the fewest. `keep`: the driver's own tyre choices (_evaluate)."""
    best, last = None, MAX_STOPS
    n = fewest
    while n <= last:
        got = _build(car, env, "even", n, key="tyres", tyre_life=True, keep=keep)
        if got is not None:
            if planned is not None and (n == planned or (best is None and n > planned)):
                return got
            if best is None:
                last = min(last, n + MORE_STOPS)
            if best is None or _order(got) < _order(best):
                best = got
        n += 1
    return best


def _shapes(car: _Car, env: dict) -> list[dict]:
    """Every spread for the race in `env`, worked out, quickest first (see the module notes)."""
    fewest = _fewest(car, env)
    if fewest is None:
        return []
    out: list[dict] = []

    def add(r: dict | None) -> None:
        if r is not None and all(r["laps"] != o["laps"] for o in out):     # the same laps are the same spread
            out.append(r)

    if fewest == 0:
        add(_build(car, env, "even", 0, key="no_stop"))
    else:
        for shape in ("long_first", "short_first", "even"):
            add(_build(car, env, shape, fewest))
    add(_tyre_life(car, env, fewest))
    more = _build(car, env, "even", fewest + 1, key="even_more") if fewest < MAX_STOPS else None
    if more is not None and out:
        best = min(out, key=_order)
        if (more["risk"], more["total"] - NEAR_S) <= _order(best):
            add(more)
    out.sort(key=_order)
    return out


def _warnings(car: _Car, r: dict, tyre_sets: int | None) -> list[str]:
    out = []
    if tyre_sets is not None and r["need"] is not None and r["need"] + 1 > tyre_sets:
        out.append(f"Needs {r['need'] + 1} sets of tyres, you have {tyre_sets}.")
    if r["risk"]:
        out.append("A set of tyres is run below the wear limit.")
    if car.wear is None:
        out.append("No tyre wear figure yet: the wear limit is not checked.")
    return out


def spreads(*, race_laps: float, fig: dict, tyre_sets: int | None = None, formation_laps: float = 0.0,
            start_energy_pct: float | None = None, margin_laps: float = MARGIN_LAPS,
            timed: bool = False) -> list[dict]:
    """The pit spreads for a race of `race_laps` laps, quickest first (see the module notes for the
    shapes and the sums). `fig`: figures()'s dict, or plain numbers by the same names. `tyre_sets`:
    the sets of tyres there are for the race, the one the car starts on counted (None: not
    limited). `formation_laps`: laps driven before the start on the load the car starts with.
    `start_energy_pct`: the energy the car starts on, when the driver has set it (else the load is
    sized for the first stint). `timed`: the race is run to the clock (the saved plan's race has
    "minutes") and `race_laps` is race_laps()'s estimate. Kept for the callers that give it, but it
    changes nothing: every race is taken as run to the clock (EXTRA_LAPS).

    What is guaranteed of every spread listed:
      - plans.fixed_plan takes its stop laps and tyre choices from its start load (the formation
        laps driven), with the stops where the spread has them;
      - no stint is at the edge of its load: each stint that ends at a stop is no longer than what
        a full load reaches, less RESERVE_LAPS, less SLACK_LAPS (the first: the load the car
        starts on, the formation laps off it), and the stint to the finish no longer than a full
        load reaches, less the margin, less SLACK_LAPS; the start load holds the first stint with
        RESERVE_LAPS and the margin in hand, the margin never taken as less than SLACK_LAPS;
      - no stop is planned before the end of lap SHORT_FIRST_LAPS: the short-first spread's short
        stint is that long at least (or the spread is not listed);
      - the same stop laps and tyre choices are taken by plans.fixed_plan for a race of
        `race_laps` + 1 up to `race_laps` + EXTRA_LAPS laps too, from the same start load, the
        last stint taking the extra laps (and that stint, EXTRA_LAPS longer, is still SLACK_LAPS
        inside its load; with no stop, the start load holds them). The stints that end at a stop
        are as long as they would be without, so no fill but the last is the heavier for them. The
        tyres are chosen for the longest race, so a set above the wear limit there is above it at
        every length. The times listed are for `race_laps`.

    Each spread: {"key", "name", "idea", "start": {"energy_pct", "energy_laps", "fuel_ratio",
    "fuel_l", "fuel_laps"} (the game's order; a car without virtual energy has the litres and their
    laps only), "stints": [{"laps", "tyres": "new" or "kept", "tyre_laps_at_end"}], "stops":
    fixed_plan's stops, "stop_laps", "new_tyres" (the two lists a saved plan keeps), "stop_count",
    "tyre_sets_used" (the set the car starts on counted), "pit_time_s", "track_time_s", "total_s",
    "vs_best_s" (0.0 for the first), "warnings"}.

    A spread that runs a set below the wear limit (in the race as given: one that would only in the
    race run long is not warned of) is listed after those that do not, however quick
    it adds up: the fade is not a figure to trust past the limit. [] when there is nothing to plan on
    (no burn figure, no tank size, no race length). Never raises."""
    try:
        car = _car(fig)
        laps = _num(race_laps)
        if car is None or laps is None or not 1 <= laps <= MAX_RACE_LAPS:
            return []
        total = int(math.ceil(laps - 1e-9))
        form = min(5.0, max(0.0, _num(formation_laps) or 0.0))
        sets = None if tyre_sets is None else max(1, int(tyre_sets))
        margin = min(5.0, max(0.0, MARGIN_LAPS if _num(margin_laps) is None else _num(margin_laps)))
        env = {"lap": 1, "frac": 0.0, "to_go": float(total), "total": total, "age": form, "new_set": True,
               "sets": None if sets is None else sets - 1, "margin": margin, "full": _full_laps(car),
               "formation": form, "given": None, "live": False}
        env["reach"] = env["full"] - form
        given = _num(start_energy_pct)
        if car.epl and given is not None and 1 <= given <= 100:
            env["given"] = _start(car, 0.0, float(round(given)))
            env["reach"] = min(env["given"][1] / car.fpl, env["given"][2] / car.epl) - form
        found = _shapes(car, env)
        best = found[0]["total"] if found else 0.0
        return [{"key": r["key"], "name": NAMES[r["key"]], "idea": IDEAS[r["key"]], "start": r["start"],
                 "stints": r["stints"], "stops": r["plan"]["stops"], "stop_laps": r["laps"], "new_tyres": r["picks"],
                 "stop_count": len(r["laps"]), "tyre_sets_used": 1 + sum(r["picks"]),
                 "pit_time_s": round(r["pit"], 1), "track_time_s": round(r["track"], 1),
                 "total_s": round(r["total"], 1), "vs_best_s": round(r["total"] - best, 1),
                 "warnings": _warnings(car, r, sets)} for r in found]
    except (TypeError, ValueError, ArithmeticError, KeyError):
        return []


def respread(shape: str, *, fig: dict, current_lap: int, lap_frac: float, laps_to_finish: float, fuel_l: float,
             energy_pct: float | None = None, tyre_laps: float = 0.0, tyre_sets_left: int | None = None,
             margin_laps: float = MARGIN_LAPS, timed: bool = False,
             keep_tyres: list[bool | None] | None = None) -> dict | None:
    """The same shape spread again over what is left of a race, from the live numbers: the lap the
    car is on and how far round it, the laps to the finish, the fuel (and energy) in the car now, the
    laps on the set of tyres now and the new sets still there (None: not limited). `fig`: the plan's
    figures with the live burn put in (plain numbers will do). `timed`: the race is run to the
    clock; kept for the callers that give it, it changes nothing (every race is taken as run to the
    clock: see below). `keep_tyres`: the plan as it stands, one entry for each planned stop
    still to make: the driver's tyre choice there (True: new tyres, False: kept, None: no choice
    made); [] says no planned stop is left, None (no list) that the plan is not known.

    Returns {"shape", "stop_laps", "new_tyres"}: the stops still to make, for plans.fixed_plan.

    How many stops: the fewest that now finish the race, and never more ("long_first",
    "short_first", "even", and "no_stop", which is spread evenly when it no longer reaches the
    finish). Two shapes have stops of their own on top, and keep them only while the plan still
    has them: "even_more" has one more than the fewest when it fits, unless `keep_tyres` shows the
    plan has no more stops left than the fewest (then the fewest); "tyres" has the stops the tyres
    want (no stint longer than a set lasts): as many as `keep_tyres` has when that is one of the
    numbers it looks at, else the fewest that allow it when those are more than the plan has, else
    the quickest of them. The fewest is worked with the slack below, so a car that reaches the
    finish with less than SLACK_LAPS over the margin still gets a stop.

    Where they go: the first of them is where the car is now. "long_first" runs as far as what it
    carries goes, and "short_first" stops early enough for every later stint to be a full one (but
    not on the lap it is on when the car goes further: a lap's notice). With no planned stop left
    (`keep_tyres` []) and the finish out of reach, the stop that is added goes as late as the car
    can go on what it carries, whatever the shape: it is a splash, and the later it is made the
    surer the figures. ("short_first" with a stop more than the plan has stays short first: laid out
    long first, the stop added goes last, past the real finish whenever the race only read long for
    a while, and the plan is changed twice more instead of once.)

    The tyres: with as many stops as `keep_tyres` has entries, the driver's own choices are kept,
    stop for stop (an entry that is None is chosen here), when they keep every set above the wear
    limit and fit no more new sets than are left; otherwise, and with any other number of stops,
    the choice is made afresh (the quickest that is safe).

    What is guaranteed of the stops returned:
      - plans.fixed_plan takes them from the live numbers given, with the stops at those laps;
      - no stint is at the edge of its load: the first stop is reached with RESERVE_LAPS and
        SLACK_LAPS in hand on what the car carries now (but when the pits at the end of this lap
        are all the car reaches, that stop is given, reached with what is left, the reserve or
        less: it must be made; plans.fixed_plan takes it with made_now),
        each later stint that ends at a stop is no longer than a full load reaches, less
        RESERVE_LAPS, less SLACK_LAPS, and the stint to the finish no longer than a full load
        reaches (with no stop: what the car carries now), less the margin, less SLACK_LAPS;
      - with a stop still to make: plans.fixed_plan takes the same stops and tyre choices with
        `laps_to_finish` + 1 up to `laps_to_finish` + EXTRA_LAPS too, the last stint taking the
        extra laps (still SLACK_LAPS inside its load), and the tyres are chosen for the longest
        race. With no stop to make nothing is added: the race length read in the race has settled
        once the stops are made.

    None when there is nothing to spread: an unknown shape, no figures, or no stop the car can reach
    on what it carries. Never raises."""
    try:
        car = _car(fig)
        lap, frac, to_go, fuel = _num(current_lap), _num(lap_frac), _num(laps_to_finish), _num(fuel_l)
        energy = _num(energy_pct)
        if not isinstance(shape, str) or shape not in NAMES or car is None or None in (lap, frac, to_go, fuel) \
                or (car.epl and energy is None):
            return None
        if lap < 1 or lap != int(lap) or not 0.0 <= frac < 1.0 or to_go <= 0 or to_go > MAX_RACE_LAPS or fuel < 0:
            return None
        reach = fuel / car.fpl if not car.epl else min(fuel / car.fpl, max(0.0, energy) / car.epl)
        margin = min(5.0, max(0.0, MARGIN_LAPS if _num(margin_laps) is None else _num(margin_laps)))
        env = {"lap": int(lap), "frac": frac, "to_go": to_go, "total": int(round(to_go - (1.0 - frac))) + 1,
               "age": max(0.0, _num(tyre_laps) or 0.0),
               "sets": None if tyre_sets_left is None else max(0, int(tyre_sets_left)),
               "margin": margin, "full": _full_laps(car), "reach": reach, "fuel": fuel, "energy": energy,
               "live": True}
        fewest = _fewest(car, env)
        if fewest is None:
            return None
        keep = list(keep_tyres) if isinstance(keep_tyres, (list, tuple)) else None
        planned = None if keep is None else len(keep)
        if planned == 0 and fewest > 0:
            got = _build(car, env, "long_first", fewest, key=shape)
        elif shape == "tyres":
            got = _tyre_life(car, env, fewest, planned, keep)
        elif shape == "even_more":
            more = planned is None or planned > fewest
            got = (_build(car, env, "even", fewest + 1, key=shape, keep=keep) if more and fewest < MAX_STOPS else None) \
                or _build(car, env, "even", fewest, key=shape, keep=keep)
        elif shape == "no_stop":
            got = _build(car, env, "even", fewest, key=shape, keep=keep)
        else:
            got = _build(car, env, shape, fewest, keep=keep)
        if got is None:                               # the laps the fewest stops were found with
            got = _build(car, env, "long_first", fewest, key=shape, keep=keep)
        return None if got is None else {"shape": shape, "stop_laps": got["laps"], "new_tyres": got["picks"]}
    except (TypeError, ValueError, ArithmeticError, KeyError):
        return None


# -- the saved plan ----------------------------------------------------------------------------------

FILE_VERSION = 1
FILE_NAME = "race-plan.json"
BAD_NAME = "race-plan.bad.json"
GAMES = ("lmu", "iracing", "sim")
NAME_MAX = 80
MAX_LAP = 9999
_STAMP = re.compile(r"^\d{4}-\d\d-\d\d \d\d:\d\d$")
_PLAN_ID = re.compile(r"^[0-9a-f]{12}$")     # a saved plan's id (savedplans.new_id)
_NAME_MARKS = " -_.'&()"
_RACE = {"laps": (1.0, float(MAX_RACE_LAPS)), "minutes": (1.0, 6000.0), "tyre_sets": (1.0, 99.0),
         "formation_laps": (0.0, 5.0)}
_START = {"energy_pct": (0.0, 100.0), "energy_laps": (0.0, 1000.0), "fuel_ratio": (0.0, 5.0),
          "fuel_l": (0.0, 500.0), "fuel_laps": (0.0, 1000.0)}
_LOCK = threading.Lock()   # one writer at a time
RETRIES = 3                # a read or a move Windows refuses (another thread holds the file) is tried again
RETRY_S = 0.02             # this long after


def short_name(text) -> str | None:
    """A track or car name as the plan keeps it: letters, digits, spaces and - _ . ' & ( ) only (any
    other character is dropped, a tab or a line end is a space), at most NAME_MAX long. None when
    nothing is left."""
    if not isinstance(text, str):
        return None
    kept = "".join(ch if ch.isalnum() or ch in _NAME_MARKS else " " if ch.isspace() else "" for ch in text)
    kept = " ".join(kept.split())[:NAME_MAX].strip()
    return kept or None


def _numbers(got, ranges: dict) -> dict:
    """The known keys of a block that hold a number in range (whole numbers stay whole)."""
    out = {}
    for name, (lo, hi) in ranges.items():
        x = _num(got.get(name)) if isinstance(got, dict) else None
        if x is not None and lo <= x <= hi:
            out[name] = int(x) if x == int(x) and isinstance(got[name], int) else x
    return out


WHEELS = ("FL", "FR", "RL", "RR")
# The tyre changes a stop may have, as the driver's wording has them: none, all four, an axle, a
# side, one tyre (raceday.OPTIONS). Never three, never a diagonal.
CHANGES = frozenset(frozenset(c) for c in ((), WHEELS, ("FL", "FR"), ("RL", "RR"), ("FL", "RL"), ("FR", "RR"),
                                            ("FL",), ("FR",), ("RL",), ("RR",)))


def _stop_corners(given, new_tyres: list) -> list[list[str]] | None:
    """A plan's "tyre_corners" as it is kept: one list a stop of the corners changed (FL FR RL RR
    order), each a change the driver's wording has, and each agreeing with that stop's "new_tyres"
    (a stop with new tyres changes some, one without none). None when it is not one: not given, not
    one a stop, a stop the tyre rules decide (new_tyres None), or any entry that is not one."""
    if not isinstance(given, (list, tuple)) or len(given) != len(new_tyres):
        return None
    out = []
    for c, new in zip(given, new_tyres):
        if not isinstance(new, bool) or not isinstance(c, (list, tuple)) or len(c) > 4 \
                or any(not isinstance(w, str) for w in c) or len(set(c)) != len(c):
            return None
        got = [w for w in WHEELS if w in c]
        if len(got) != len(c) or frozenset(got) not in CHANGES or bool(got) != new:
            return None
        out.append(got)
    return out


def clean(plan) -> dict | None:
    """A plan as it is kept: the known keys only, each a number, a bool, a known word, or a short
    track / car / class name (short_name). Anything else is dropped: the file can be edited, and
    the page that sends a plan is on the driver's network. None when what is left is not a plan (no
    known shape, no race length, stop laps that are not whole laps in order). Never raises: a shape
    that is a list or an object is not a known shape, a number of hundreds of digits not a number.

    {"v": 1, "saved": "YYYY-MM-DD HH:MM" or None, "game": one of GAMES or None, "track", "car",
    "cls", "race": {"laps" or "minutes", "tyre_sets", "formation_laps"}, "shape", "name" (the
    shape's own), "stop_laps": [...], "new_tyres": [True / False / None, ...] (one a stop), "start":
    {...}, "fig": {name: number}}, and when given: "title" (a saved plan's own name), "plan_id"
    (its id in the saved plans), "kind" ("dry" or "wet"), "tyre_name", "tyre_corners" (the corners
    each stop changes: _stop_corners) and "corner_wear" (each corner's wear a lap, FL FR RL RR)."""
    if not isinstance(plan, dict) or not isinstance(plan.get("shape"), str) or plan["shape"] not in NAMES:
        return None
    laps = plan.get("stop_laps")
    if not isinstance(laps, list) or len(laps) > MAX_STOPS:
        return None
    if any(isinstance(x, bool) or not isinstance(x, int) or not 1 <= x <= MAX_LAP for x in laps) \
            or any(b <= a for a, b in zip(laps, laps[1:])):
        return None
    race = _numbers(plan.get("race"), _RACE)
    if "laps" in race:
        race.pop("minutes", None)                     # one length: the laps when both are given
    elif "minutes" not in race:
        return None
    tyres = plan.get("new_tyres") if isinstance(plan.get("new_tyres"), list) else []
    tyres = [t if isinstance(t, bool) else None for t in tyres[:len(laps)]]
    start = _numbers(plan.get("start"), _START)
    saved = plan.get("saved")
    # A plan from the Race Day Brief's saved plans (Execute Race Plan on Main) also keeps its own
    # name, its id there, the conditions it was made for and the dry tyre's name. Each is left out
    # when it is not given: an earlier version's clean() drops them, and its plans are as before.
    more = {}
    title = short_name(plan.get("title"))
    if title:
        more["title"] = title
    pid = plan.get("plan_id")
    if isinstance(pid, str) and _PLAN_ID.match(pid):
        more["plan_id"] = pid
    if plan.get("kind") in ("dry", "wet"):
        more["kind"] = plan["kind"]
    tyre = short_name(plan.get("tyre_name"))
    if tyre:
        more["tyre_name"] = tyre[:30].strip()
    # The corners each stop changes ("Front Mediums. Keep Rears."), one list a stop, and each
    # corner's wear a lap, when the plan says them: an earlier version's clean() drops them and
    # follows the plan with all four or none at each stop, as before.
    corners = _stop_corners(plan.get("tyre_corners"), tyres + [None] * (len(laps) - len(tyres)))
    if corners is not None:
        more["tyre_corners"] = corners
    wear = plan.get("corner_wear")
    lo, hi = CORNER_RANGE
    if isinstance(wear, list) and len(wear) == 4 and all(
            not isinstance(c, bool) and _num(c) is not None and lo <= _num(c) <= hi for c in wear):
        more["corner_wear"] = [_num(c) for c in wear]
    return {**more, "v": FILE_VERSION, "saved": saved if isinstance(saved, str) and _STAMP.match(saved) else None,
            "game": plan.get("game") if plan.get("game") in GAMES else None,
            "track": short_name(plan.get("track")), "car": short_name(plan.get("car")),
            "cls": short_name(plan.get("cls")), "race": race, "shape": plan["shape"], "name": NAMES[plan["shape"]],
            "stop_laps": list(laps), "new_tyres": tyres + [None] * (len(laps) - len(tyres)),
            "start": {k: start.get(k) for k in _START},
            "fig": {k: v for k, v in values(plan.get("fig")).items() if v is not None}}


# The wait between tries: its own name, so a test can count this module's waits alone (patching
# time.sleep counts every other thread's sleep as well).
_pause = time.sleep


def _again(do):
    """`do()`, tried again up to RETRIES times, RETRY_S apart, while it is refused with a
    PermissionError: Windows refuses a read, a delete, and a move onto a file, at the instant
    another thread has that file open. The last refusal is raised."""
    for left in range(RETRIES, -1, -1):
        try:
            return do()
        except PermissionError:
            if not left:
                raise
            _pause(RETRY_S)


def read(folder) -> tuple[dict | None, str]:
    """The saved plan and what the file was: "ok", "none" (no file), "damaged" (not a plan this
    version can read), "newer" (a later version's: left alone, never used) or "unreadable" (the
    file could not be opened, after the tries of _again). Nothing is ever changed or deleted here,
    and nothing is raised."""
    try:
        raw = _again((Path(folder) / FILE_NAME).read_bytes)
    except FileNotFoundError:
        return None, "none"
    except (OSError, ValueError, TypeError):
        return None, "unreadable"
    try:
        data = json.loads(raw.decode("utf-8"))
    except (ValueError, RecursionError):              # (bytes that are not text are a ValueError too)
        return None, "damaged"
    v = data.get("v") if isinstance(data, dict) else None
    if isinstance(v, bool) or not isinstance(v, int):
        return None, "damaged"
    if v > FILE_VERSION:
        return None, "newer"
    plan = clean(data)
    return (plan, "ok") if plan is not None else (None, "damaged")


def load(folder) -> dict | None:
    """The saved race plan in `folder` (the logs folder), or None: no file, a damaged one, or one
    from a newer version (see read). Never raises."""
    return read(folder)[0]


def save(folder, plan, saved: str | None = None) -> dict | None:
    """Keep `plan` (cleaned: see clean) as the race plan in `folder`, stamped `saved` ("YYYY-MM-DD
    HH:MM"; the local time now when not given: the one clock in this module). Written to a temporary
    file of its own and moved into place, so a reader never sees half a file. Returns the plan as
    kept, or None when it was not: not a plan, a newer version's file there (never written over), a
    damaged file that could not be put aside (it is kept as BAD_NAME), or the disk refused (a move
    refused because another thread holds the file at that instant is tried again first: _again)."""
    kept = clean(plan)
    if kept is None:
        return None
    kept["saved"] = saved if isinstance(saved, str) and _STAMP.match(saved) else time.strftime("%Y-%m-%d %H:%M")
    with _LOCK:
        try:
            path = Path(folder) / FILE_NAME
        except TypeError:
            return None
        was = read(folder)[1]
        if was in ("newer", "unreadable"):
            return None
        tmp = path.with_name(f"{path.name}.{os.getpid()}-{threading.get_ident()}.tmp")
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            if was == "damaged":
                _again(lambda: os.replace(path, path.with_name(BAD_NAME)))
            tmp.write_text(json.dumps(kept, separators=(",", ":")), encoding="utf-8")
            _again(lambda: os.replace(tmp, path))
            return kept
        except OSError:
            try:
                tmp.unlink()
            except OSError:
                pass
            return None


def clear(folder) -> bool:
    """Forget the saved plan. True when no plan is left; False when the file there is not one this
    version wrote and read (damaged, newer, unreadable: left as it is) or it could not be removed
    (a delete refused because another thread holds the file at that instant is tried again first:
    _again)."""
    with _LOCK:
        was = read(folder)[1]
        if was == "none":
            return True
        if was != "ok":
            return False
        try:
            _again((Path(folder) / FILE_NAME).unlink)
            return True
        except FileNotFoundError:
            return True
        except OSError:
            return False
