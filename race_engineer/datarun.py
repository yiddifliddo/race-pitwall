"""The practice data run: one practice session with one pit stop that measures a car's figures.

The race plan (raceplan.py) is worked out from figures: the burn, the fuel ratio, how fast the tyres
wear and fade, what a litre of fuel costs in lap time, what a stop takes. The game works none of
them out for the driver, and each car is different. A data run finds them: the driver sets the car
as told in the garage, drives a first stint, makes one stop for four new tyres and a fill to 100%,
and drives a second stint. Clean laps give the burn, the ratio, the wear and the fade; the stop
gives the time stood still and the refuel or energy refill speed (it always puts fuel in).

Two kinds of run, two practice sessions, both needed for a car at a track (the car book keeps which
were completed, and when):

  "60"  a 60 minute session: START LIGHT, on the first stint's laps and a margin (light_load), and
        fill to 100% at the stop. Two stints on different loads at the same tyre ages are what make
        the lap time per litre measurable.
  "90"  a 90 minute session: START FULL (100%), and top up to 100% at the stop: two long stints at
        race weight. Both stints carry the same load, so the lap time per litre is left assumed
        (unless an earlier run measured it).

The kind is the minutes chosen on Main's Practice Session button; a run with none (a script's
POST /api/datarun with no minutes) is the 90 kind when the game's clock shows NINETY_FROM_S or more at the run's start
(less CLOCK_SLACK_S), else the 60 kind. A light start is never let run dry: it is worked on the car
book's measured burn until this session has its own, its margin is bigger when neither is there
(FIRST_RUN_EXTRA_LAPS: earlier sessions' figures at most), and when the laps show the load will not
reach the planned stop the stop is moved earlier and said. It must be really lighter than a full
load (light_enough): the first stint is cut short for that, and when it would be too short the car
starts full and is told why. A 60 that started full on Bernie's own call (nothing known yet for a
light start, or a light start too short) counts as the 60 minute session; one the driver took out
full against her light call does not. The car book keeps which it was ("starts").

What is in the car is read from the car, never from the pit menu: the tank (litres, and the virtual
energy) as the car leaves the pits, the way CrewChief reads Le Mans Ultimate (a figure is taken once
the car is moving, MOVING_KPH, and taken again on the out-lap when the fuel rises by more than
RISE_L). That load, its ratio (litres / energy %) and the burn plan the stop: whichever of the fuel
and the energy runs out first. It is said once, plainly, as the car leaves ("The car reads virtual
energy 100 percent. Fuel ratio 0.60. 60 litres."), with what it differs from when it is not what
was given or what the pit menu shows. Each stint keeps its own load: the first stint's is never
written over by a later one.

Three parts, none of which knows the engineer (it feeds them plain numbers):

  CarBook   the figures kept per game, track, car and kind of tyre in one small file
            (logs\\car-book.json), in the shape raceplan.figures takes as its `car_entry`.
  the fits  fuel_ratio (litres per 1% of energy, with the margin the ratio calls already carry),
            load_fit (lap time per litre and fade per lap of tyre age, one least-squares fit over
            both stints), stand_check (the time stood still against the game's own estimate).
  DataRun   the run itself: garage -> run1 -> box -> run2 -> done. It says what to set in the
            garage, gives the engineer the one stop to call (a baseline plan), counts the laps, says
            what it measured, gives its figures so far for the car book as it goes (once a lap, and
            at the stop: take_progress), and at the end gives them all (and, when the run was
            completed by its plan, which session it was). Every write of one run carries its own
            mark (run_id), so the book keeps it as one run however often it is written, and a run
            cut off by the app being closed or killed has its figures in the book up to its last lap.

The session's multipliers (the idea is CrewChief's: its Fuel.cs keeps each lap's fuel at 1x): Le Mans
Ultimate's session settings, read from its web API (lmu_source.parse_session_rules), give the fuel
use and tyre wear multipliers. The run keeps the ones it was driven at, and the car book keeps the
burn (fuel and energy) and the wear (the worst tyre and each corner) divided by them, at 1x, each
figure with "x", the multiplier it was driven at. They are multiplied back for the session that uses
them (at_rules: the engineer, the plan page; the Race Day Brief by the race's own multipliers). A
figure with no "x" (an entry from before this version, or a run with no multiplier read) is taken
as 1x, and where a session's multiplier is not known a figure is used as it was driven.

The app only reads the game: every number here is advice the driver sets by hand, so a load is given
in the order the game's garage shows it (virtual energy %, the laps beside it, the fuel ratio, the
litres carried; litres = energy % x ratio). A car without virtual energy gets litres and laps.

The driver must drive into and out of the pit lane for the stop. Going back to the garage by the
menu measures nothing: the run says so, and plans the stop again from where the session is (or ends
with what it has when there is no time left).

The car is the car MODEL as the game names it, never an entry or team name and never a driver's.
When the model is not known the class stands in and the entry says so ("car_known" false).

The file: versioned, written to a temporary file of its own and moved into place (tried again a few
times when Windows refuses the move because another thread holds the file). A file that cannot be
used (damaged, or another version's) is put aside as car-book.bad.json (a later one as
car-book.bad.2.json and on: the first is never written over) and a new book begun; a row
of the wrong shape is dropped on its own. Nothing here raises for what a file holds. Every entry is
kept for good, with the track and air temperature its latest run was measured at: nothing is ever
dropped for being old. The engineer reads this car's entry by itself in every session (practice,
qualifying and the race), so a race plans from what the data run measured from lap 1.

Standard library only (and pitcalls.tyre_words, for the tyres the ratio line names). Pure sums: no
clock (the date a run was made is given by the caller; a run's mark is random), no threads of its
own, no network, and no file touched but the car book's own.
"""
from __future__ import annotations

import json
import math
import os
import re
import statistics
import threading
import time
from pathlib import Path

from . import plans, raceplan
from . import undercut as uc

BOOK_NAME = "car-book.json"
BAD_NAME = "car-book.bad.json"
BAD_KEEP = 5                   # damaged books kept put aside: the first, then .2 to .5 (the last replaced)
BOOK_VERSION = 1
# A file larger than this is not a car book. Every entry is kept for good (there is no cap on how
# many): an entry is about 2 kB, so this is room for some 25,000 cars, tracks and kinds of tyre. A
# put that would make the file larger than this is refused (the file stays as it was), so the book
# never grows into a file it would itself put aside as damaged.
BOOK_MAX_BYTES = 50_000_000
TEMP_RANGE_C = (-40.0, 90.0)   # a track or air temperature outside this is not one
KINDS = ("dry", "inter", "wet")            # the kind of tyre a run was made on
FROM = ("measured", "game")                # where a figure in the book came from
CAR_MAX = 60                               # a car or class name is at most this long
TYRES_MAX = 8                              # the compounds a car book entry lists for the car, at most

MIN_CLEAN = 5              # clean laps before the burn and the fuel ratio are measured (uc.MIN_LAPS on a set)
RATIO_LAPS = 5             # the thirstiest lap is looked for among this many recent ones (as Engineer.ratio_laps)
WEAR_MIN_LAPS = 2          # counted laps before the tyre wear is a figure (tyres.MIN_LAPS)
LOAD_GAP_L = 10.0          # the two stints' loads must be this far apart for the lap time per litre
SINGULAR = 0.02            # tyre age and fuel explain each other to within this share: they cannot be told apart
OUTLIER_K = 4.0            # a lap further off the lap-time fit than this many of the laps' own spread is left out
OUTLIER_MIN_S = 1.0        # ... but never one closer to it than this
# A lap time per litre or a fade is kept as measured only when its give or take (one standard error)
# is no more than this share of it, or this much, whichever is larger: a figure the lap-to-lap noise
# could have made is not a measurement. The share of a lap time per litre is taken of no more than
# FUEL_SE_OF (a usual figure), so a figure the noise made too big does not widen what is allowed.
FUEL_SE_SHARE, FUEL_SE_MIN, FUEL_SE_OF = 0.25, 0.004, 0.03
FADE_SE_SHARE, FADE_SE_MIN = 0.5, 0.01
STAND_APART_S = 3.0        # the stand measured replaces the game's estimate when they differ by more than this
STINT_MIN_LAPS = 8         # the first stint is at least this long
FULL_LOAD_SPARE_LAPS = 0.3     # ... and never longer than a full load reaches, less this
PIT_OUT_CLEAN = 3          # clean laps wanted after the out-lap, for the pit lane
MIN_PLAN_LAPS = STINT_MIN_LAPS + PIT_OUT_CLEAN + 1     # fewer laps left than this: no stop is planned
STOP_LAPS = 1              # laps of the session kept for the stop itself
DEFAULT_RUN_S = 3600.0     # a session with no clock is planned as a 60 minute run
RUN_MINUTES = (60, 90)     # the session lengths the driver may choose for a run (Main's Practice Session button)
SESSIONS = ("60", "90")    # the two kinds of run, both needed: light start then full, or full and full
NINETY_FROM_S = 75 * 60.0  # a run with no minutes chosen is the 90 kind when the clock shows this much or more
CLOCK_SLACK_S = 60.0       # ... less this: the clock read a moment after the press has run on a little
# A light start (the 60 kind) carries the first stint's laps and a margin: the margin every fill has
# (STOP_MARGIN_LAPS) when the burn planned on is a measured one, the car book's for this car or this
# session's own laps; when it is not (a first run: earlier sessions' figures at most), this many laps more.
FIRST_RUN_EXTRA_LAPS = 3.0
# The light start must be really lighter than a full one, or the lap time per litre cannot be told
# from the two stints: lighter by LIGHTER_SHARE of the full load, or 1.5 x LOAD_GAP_L litres if that
# is more (lighter_laps' rule). The first stint is cut short for it, to no fewer than LIGHT_MIN_LAPS
# (the fit's clean laps, with the out-lap and the in-lap that are not clean); shorter than that, the
# car starts full and the run says why (LIGHT_SHORT_WORDS).
LIGHT_MIN_LAPS = MIN_CLEAN + 2
LIGHTER_SHARE = 0.25       # lighter_laps: the second load this share of the first lighter, or 1.5 x LOAD_GAP_L if more
SERVED = 0.5               # this much more fuel (L) or energy (%) at the pit exit: the car was serviced
START_WAIT_S = 5.0         # the start line waits this long in the garage for the pit menu's ratio to be read
# The tank as the car leaves the pits (each stint's "seen" load), read the way CrewChief reads Le Mans
# Ultimate: not in the garage (its figures there can be junk, and are zeroed on the first entry), only
# once the car is out of the pits and moving at this speed or more (10 m/s), and taken again on the
# out-lap when the fuel rises by more than RISE_L.
MOVING_KPH = 36.0
RISE_L = 1.0
# The ratio the car reads is "not the one given" (or not the one in the pit menu) when it is this far
# from it: 0.02 or more apart at two places.
SAID_APART = 0.015
# How a run's first stint was loaded (the car book's "starts", so whether a run counts stays
# decidable): "light" (the light start called and driven), "full_called" (Bernie called the full
# start: the 90 kind, or a 60 with nothing known yet for a light start or a light start too short),
# "full_driver" (she called a light start and the car left the pits heavier: the driver's choice).
START_FILLS = ("light", "full_called", "full_driver")
# Out of the pits heavier than the light start called by more than this (energy %, or litres for a
# car without virtual energy), and no longer light (LIGHTER_SHARE): the driver chose a full start.
LIGHT_SLACK = 5.0
# What a fill carries over the laps it is for (the margin every fill has, and the extra lap the last
# fill has: the same two the engineer's own plan for the stop uses).
STOP_MARGIN_LAPS = raceplan.MARGIN_LAPS + plans.Assumptions().finish_margin_laps

_LOCK = threading.RLock()  # one reader or writer of a book file at a time
_DATE = re.compile(r"^(\d{4})-(\d\d)-(\d\d)$")
_RUN_ID = re.compile(r"^[0-9a-f]{8,32}$")   # a run's own mark in the book (DataRun.run_id): no name, no clock
_PIT = ("stationary_s", "refuel_l_per_s", "energy_pct_per_s", "tyre_change_s")


def _num(v) -> float | None:
    """The number as a float; None for anything that is not one (a bool, not finite, a whole number
    too large to be a float)."""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    try:
        x = float(v)
    except OverflowError:
        return None
    return x if math.isfinite(x) else None


def _pos(v) -> float | None:
    x = _num(v)
    return x if x is not None and x > 0 else None


def _ok(name: str, v) -> float | None:
    """The figure when it is a number inside raceplan's range for it, else None (the corners'
    wear figures, raceplan.CORNER_FIGURES, included)."""
    if name in raceplan.FIGURES:
        return raceplan.values({name: v})[name]
    if name in raceplan.CORNER_FIGURES:
        x = _num(v)
        lo, hi = raceplan.CORNER_RANGE
        return x if x is not None and lo <= x <= hi else None
    return None


def _date(text) -> str | None:
    """"YYYY-MM-DD" when the text is a date, else None."""
    m = _DATE.match(text) if isinstance(text, str) else None
    if not m or not (1 <= int(m.group(2)) <= 12 and 1 <= int(m.group(3)) <= 31):
        return None
    return text


def _temp(v) -> float | None:
    """A track or air temperature (degrees C) as the book keeps it, to 0.1; None when it is not one."""
    x = _num(v)
    return round(x, 1) if x is not None and TEMP_RANGE_C[0] <= x <= TEMP_RANGE_C[1] else None


def _name(text) -> str | None:
    """A car or class name as the book keeps it (raceplan.short_name, at most CAR_MAX long)."""
    kept = raceplan.short_name(text)
    return kept[:CAR_MAX].strip() or None if kept else None


def _again(do):
    """`do()`, tried again while Windows refuses it with a PermissionError (another thread has the
    file open at that instant): raceplan's own rule, its tries and its wait."""
    for left in range(raceplan.RETRIES, -1, -1):
        try:
            return do()
        except PermissionError:
            if not left:
                raise
            time.sleep(raceplan.RETRY_S)


def _bad_names() -> list[str]:
    """The names a book that cannot be used is put aside as: car-book.bad.json, then
    car-book.bad.2.json and on, BAD_KEEP of them."""
    stem, dot, ext = BAD_NAME.rpartition(".")
    return [BAD_NAME] + [f"{stem}.{n}{dot}{ext}" for n in range(2, BAD_KEEP + 1)]


def _put_aside(path: Path) -> str:
    """Move a book that cannot be used out of the way, never over one put aside before (the first
    damaged copy is the one most worth having): the first of _bad_names that is free, and when they
    are all taken the last of them is replaced. The name used."""
    names = _bad_names()
    for name in names[:-1]:
        if path.with_name(name).exists():
            continue
        try:
            os.rename(path, path.with_name(name))       # (refused on Windows when the name is taken)
            return name
        except FileExistsError:
            continue
    os.replace(path, path.with_name(names[-1]))
    return names[-1]


# -- the car book ------------------------------------------------------------------------------------

def _figure(name: str, got, at: str | None = None) -> dict | None:
    """One figure as the book keeps it: {"v", "n", "from", "at"}, and for a figure a multiplier
    scales (MULT_FIGURES) "x": the multiplier the run was driven at, when it was known (its "v" is
    then at 1x); or None when it is not one (an unknown name, a value outside its range, a word that
    is not "measured" or "game"). A plain number is taken as measured."""
    if isinstance(got, dict):
        v, n, src, when = got.get("v"), got.get("n"), got.get("from"), got.get("at")
    else:
        v, n, src, when = got, None, "measured", None
    v = _ok(name, v)
    if v is None or src not in FROM:
        return None
    n = n if isinstance(n, int) and not isinstance(n, bool) and 0 <= n <= 100000 else None
    out = {"v": round(v, 5), "n": n, "from": src, "at": _date(when) or at}
    x = _mult(got.get("x")) if isinstance(got, dict) and name in MULT_FIGURES else None
    if x is not None:
        out["x"] = x
    return out


# -- the session's multipliers -----------------------------------------------------------------------
# The sums are raceplan's (pure: the Race Day Brief's raceday.py uses them too): the burn and the wear
# are kept at 1x, each with "x", the multiplier it was driven at (see raceplan.at_rules).

MULT_FIGURES = raceplan.MULT_FIGURES
_mult = raceplan.mult
multipliers = raceplan.multipliers
driven_at = raceplan.driven_at
at_rules = raceplan.at_rules


def sessions_of(got) -> dict:
    """The practice sessions a car book entry (or its "sessions") says were completed: {"60": the
    date of the last one completed, "YYYY-MM-DD", or None, "90": the same}. Anything that is not a
    date is None."""
    if isinstance(got, dict) and isinstance(got.get("sessions"), dict):
        got = got["sessions"]
    got = got if isinstance(got, dict) else {}
    return {k: _date(got.get(k)) for k in SESSIONS}


def sessions_lines(sessions: dict) -> tuple[str, str]:
    """The practice sessions as the screens show them, two lines: (what is done, for the green line:
    "60 minute session done", "60 and 90 minute sessions done" or ""; what is still to do, for the
    amber line, and only that: "90 minute session still to do", "60 and 90 minute sessions still to
    do" or "")."""
    done = [k for k in SESSIONS if isinstance(sessions, dict) and sessions.get(k)]
    left = [k for k in SESSIONS if k not in done]

    def both(keys: list[str]) -> str:
        return f"{keys[0]} minute session" if len(keys) == 1 else " and ".join(keys) + " minute sessions"
    return (f"{both(done)} done" if done else "", f"{both(left)} still to do" if left else "")


def sessions_words(sessions: dict) -> str:
    """The practice sessions still to do, in words for the end of a run: "60 minute session done. 90
    minute session still to do.", "Both practice sessions done.", "60 and 90 minute sessions still
    to do."."""
    done, left = sessions_lines(sessions)
    if not left:
        return "Both practice sessions done."
    return f"{done}. {left}." if done else f"{left}."


def _start_mark(got, at: str | None = None) -> dict | None:
    """How a run's first stint was loaded, as the car book keeps it (checked: the file can be
    edited): {"fill": one of START_FILLS, "ratio": the first stint's ratio as the car read it,
    "ratio2": the second stint's, "at": the day}; None when it is not one."""
    if not isinstance(got, dict) or got.get("fill") not in START_FILLS:
        return None
    return {"fill": got["fill"], "ratio": _said_ratio(got.get("ratio")), "ratio2": _said_ratio(got.get("ratio2")),
            "at": _date(got.get("at")) or at}


def _said_ratio(v) -> float | None:
    """A fuel ratio to two places, as the menu shows it; None when it is not one."""
    x = _ok("fuel_ratio_lap", v)
    return None if x is None else round(x, 2)


def starts_of(got) -> dict:
    """How the latest run of each kind was loaded at its start (a car book entry, or its "starts"):
    {"60": _start_mark's {"fill", "ratio", "ratio2", "at"} or None, "90": the same}. So whether a
    60 that started full was Bernie's call ("full_called": it counts) or the driver's
    ("full_driver": it does not) can still be told later."""
    if isinstance(got, dict) and isinstance(got.get("starts"), dict):
        got = got["starts"]
    got = got if isinstance(got, dict) else {}
    return {k: _start_mark(got.get(k)) for k in SESSIONS}


def book_key(game, track, car, kind="dry") -> str | None:
    """The car book's key for this car at this track on this kind of tyre, or None when one of them
    is not known (`car`: the car MODEL, or the class when the model is not known). Two lookups with
    the same key are the same entry."""
    return _key(game, track, car, kind)


def _key(game, track, car, kind) -> str | None:
    """game | track | car | kind of tyre, or None when one of them is not known. The names hold no
    "|" (raceplan.short_name drops it), so a key reads one way only."""
    track, car = raceplan.short_name(track), _name(car)
    if game not in raceplan.GAMES or kind not in KINDS or not track or not car:
        return None
    return f"{game}|{track}|{car}|{kind}"


def _entry(row) -> dict | None:
    """An entry as read from the file, checked (the file can be edited): the known keys only, each
    of the kind it must be. None when it is not an entry."""
    if not isinstance(row, dict):
        return None
    track, car, cls = raceplan.short_name(row.get("track")), _name(row.get("car")), _name(row.get("cls"))
    at = _date(row.get("at"))
    if _key(row.get("game"), track, car, row.get("kind")) is None or at is None:
        return None
    got = row.get("fig") if isinstance(row.get("fig"), dict) else {}
    fig = {}
    for name in raceplan.BOOK_FIGURES:
        f = _figure(name, got.get(name), at) if isinstance(got.get(name), dict) else None
        if f is not None:
            fig[name] = f
    if not fig:
        return None
    runs = row.get("runs")
    runs = runs if isinstance(runs, int) and not isinstance(runs, bool) and 1 <= runs <= 100000 else 1
    out = {"game": row["game"], "track": track, "car": car, "cls": cls, "kind": row["kind"],
           "car_known": row.get("car_known") is not False, "runs": runs, "at": at,
           "track_temp_c": _temp(row.get("track_temp_c")), "air_temp_c": _temp(row.get("air_temp_c")), "fig": fig,
           "sessions": sessions_of(row.get("sessions"))}
    out.update(tyre_names(row))
    starts = {k: v for k, v in starts_of(row.get("starts")).items() if v is not None}
    if starts:
        out["starts"] = starts
    run = _run_mark(row.get("run"), at)
    if run is not None:
        out["run"] = run
    return out


def tyre_names(got) -> dict:
    """The tyre names a car book entry (or a run's result "tyres") keeps, checked (the file can be
    edited): {"tyre_name": the game's name for the compound the run was driven on ("Medium"),
    "tyres": the compounds the car has, as the game lists them (["Medium", "Wet"])}, each only when
    it is one. A run from before this version has neither: {}."""
    if not isinstance(got, dict):
        return {}
    out = {}
    name = _name(got.get("tyre_name"))
    if name:
        out["tyre_name"] = name
    names = got.get("tyres")
    if isinstance(names, (list, tuple)):
        kept: list[str] = []
        for n in names[:TYRES_MAX]:
            n = _name(n)
            if n and n.casefold() not in (k.casefold() for k in kept):
                kept.append(n)
        if kept:
            out["tyres"] = kept
    return out


def _run_mark(got, at: str | None = None) -> dict | None:
    """The latest run's mark in an entry, checked (the file can be edited): {"id": the run's own
    mark, "was": the entry's figures from before that run}, or None when it is not one."""
    if not isinstance(got, dict) or not isinstance(got.get("id"), str) or not _RUN_ID.match(got["id"]):
        return None
    was_in = got.get("was") if isinstance(got.get("was"), dict) else {}
    was = {}
    for name in raceplan.BOOK_FIGURES:
        f = _figure(name, was_in.get(name), at) if isinstance(was_in.get(name), dict) else None
        if f is not None:
            was[name] = f
    return {"id": got["id"], "was": was}


def _read_file(path) -> tuple[dict | None, str, tuple | None]:
    """A car book file read: (the entries by key, what the file was, its signature (changed at,
    size)): "ok", "none" (no file), "damaged", "version" (another version's) or "unreadable" (it
    could not be opened). Nothing is changed or moved. Never raises."""
    def get():
        with open(path, "rb") as f:
            st = os.fstat(f.fileno())
            return f.read(BOOK_MAX_BYTES + 1), (st.st_mtime_ns, st.st_size)
    try:
        raw, sig = _again(get)
    except FileNotFoundError:
        return None, "none", None
    except (OSError, ValueError, TypeError):
        return None, "unreadable", None
    try:
        if len(raw) > BOOK_MAX_BYTES:
            raise ValueError("too large to be a car book")
        data = json.loads(raw.decode("utf-8-sig"))        # (a byte order mark is how Notepad saves)
    except (ValueError, RecursionError):                  # not UTF-8, not JSON, too deep, too large
        return None, "damaged", sig
    v = data.get("v") if isinstance(data, dict) else None
    if isinstance(v, bool) or not isinstance(v, int) or v < 1 or not isinstance(data.get("cars"), list):
        return None, "damaged", sig
    if v != BOOK_VERSION:
        return None, "version", sig
    cars: dict[str, dict] = {}
    for row in data["cars"]:
        e = _entry(row)
        if e is not None:
            key = _key(e["game"], e["track"], e["car"], e["kind"])
            cars.pop(key, None)
            cars[key] = e
    return cars, "ok", sig


def _copy(e: dict) -> dict:
    """An entry as it is given out (CarBook.entry, read_book): a copy, without the run's mark. The
    tyre names are there only when the entry has them (a run from before this version has none)."""
    out = {"car": e["car"], "cls": e["cls"], "runs": e["runs"], "at": e["at"], "kind": e["kind"],
           "car_known": e["car_known"], "track_temp_c": e.get("track_temp_c"),
           "air_temp_c": e.get("air_temp_c"), "fig": {k: dict(f) for k, f in e["fig"].items()},
           "sessions": dict(e["sessions"])}
    if e.get("tyre_name"):
        out["tyre_name"] = e["tyre_name"]
    if e.get("tyres"):
        out["tyres"] = list(e["tyres"])
    if e.get("starts"):
        out["starts"] = {k: dict(v) for k, v in e["starts"].items()}
    return out


def read_book(folder) -> tuple[list[dict], str]:
    """The car book in the logs folder `folder`, read only: (every entry, the newest first, and what
    the file was: "ok", "none", "damaged", "version" or "unreadable"). Each entry is CarBook.entry's
    copy with its "game" and "track" as well. Unlike opening a CarBook, nothing is ever written,
    renamed or put aside, whatever the file holds: the start window's Race Day Brief reads the book
    with this while the race engineer may be writing it. ([], what it was) when it cannot be read.
    Never raises."""
    try:
        path = Path(folder) / BOOK_NAME
    except TypeError:
        return [], "none"
    with _LOCK:
        cars, was, _ = _read_file(path)
    if was != "ok":
        return [], was
    got = sorted(enumerate(cars.values()), key=lambda x: (x[1]["at"], x[0]), reverse=True)
    return [dict(_copy(e), game=e["game"], track=e["track"]) for _, e in got], "ok"


class CarBook:
    """The car book: what data runs measured, per game, track, car and kind of tyre.

    `folder` is the logs folder (the file in it is BOOK_NAME), or None: then nothing is read and
    nothing is written, ever. `problem` is None, or plain words when the file there could not be
    used: a damaged file, or one of another version, is put aside as BAD_NAME and a new book begun
    (it is never raised). An entry is {"car", "cls", "runs", "at", "track_temp_c", "air_temp_c",
    "fig": {name: {"v", "n", "from", "at"}}, "sessions"} with the names of raceplan.FIGURES, which
    is what raceplan.figures takes as `car_entry`; "sessions" is {"60": "YYYY-MM-DD" or None, "90":
    ...}, the practice sessions (kinds of data run) completed for this car here, each with the day of
    the last one. The temperatures are the latest run's (degrees C as the
    game gives them, the mean over its counted laps; None when the game gave none). "fig" may also
    hold the wear of each corner (raceplan.CORNER_FIGURES: from this version on, beside the worst
    tyre's wear_per_lap), and the entry "tyre_name" and "tyres" (tyre_names: the compound the run
    was driven on and the compounds the car has); an entry from before this version has neither,
    and an older version reading the book drops them (it rebuilds each entry from its own keys). The
    burn and the wear (MULT_FIGURES) are kept at 1x, each with "x": the session multiplier the run
    was driven at (put's `rules`); one with no "x" is taken as 1x (at_rules scales them for a
    session, driven_at says what they were driven at). In the file an
    entry may also hold "run": {"id", "was"}, the latest run's own mark and the figures from before
    it, so a run written as it goes is one run (put's `run`); it is never given out.

    Every entry is kept for good: nothing is ever dropped for being old, however many there are.

    Any number of CarBook objects may be open on one file, from any thread: each put reads the file
    again before it merges, and the readers notice a file that changed."""

    def __init__(self, folder):
        try:
            self.folder = Path(folder) if folder else None
        except TypeError:
            self.folder = None
        self._cars: dict[str, dict] = {}         # key -> entry, the oldest first
        self._sig = None                         # the file as last read: (changed at, size); None: no file
        self._blocked = False                    # the file is there and cannot be read or put aside: never written over
        self._aside: str | None = None           # what happened to a file that was put aside
        self._unread: str | None = None          # ... and to one that cannot be read now
        with _LOCK:
            self._load()

    @property
    def problem(self) -> str | None:
        return self._unread or self._aside

    # -- the file ----------------------------------------------------------------------------------
    def _path(self) -> Path:
        return self.folder / BOOK_NAME

    def _read(self) -> tuple[dict | None, str, tuple | None]:
        """(the entries, what the file was, its signature): "ok", "none" (no file), "damaged",
        "version" (another version's) or "unreadable" (it could not be opened). Never raises."""
        return _read_file(self._path())

    def _load(self) -> None:
        """Read the file into memory (called under the lock). A file that cannot be used is put
        aside (_put_aside: never over one put aside before); one that cannot be read now, or cannot
        be put aside, blocks the saves."""
        if self.folder is None:
            return
        cars, was, sig = self._read()
        if was == "ok":
            self._cars, self._sig, self._blocked, self._unread = cars, sig, False, None
        elif was == "none":
            self._cars, self._sig, self._blocked, self._unread = {}, None, False, None
        elif was == "unreadable":
            self._sig, self._blocked = False, True       # (False: read again at the next look)
            self._unread = "The car book could not be read: nothing is saved to it for now."
        else:
            what = "was damaged" if was == "damaged" else "is from another version"
            self._cars, self._unread = {}, None
            try:
                path = self._path()
                name = _again(lambda: _put_aside(path))
                self._sig, self._blocked = None, False
                self._aside = f"The car book {what}: put aside as {name}, a new one begun."
            except OSError:
                self._sig, self._blocked = sig, True
                self._aside = f"The car book {what} and could not be put aside: nothing is saved to it."

    def _sync(self) -> None:
        """Read the file again when it is not the file last read (called under the lock)."""
        if self.folder is None:
            return
        try:
            st = os.stat(self._path())
            sig = (st.st_mtime_ns, st.st_size)
        except FileNotFoundError:
            sig = None
        except OSError:
            return
        if sig != self._sig:
            self._load()

    def _write(self, cars: dict[str, dict]) -> bool:
        """The book written: to a temporary file of its own, then moved into place."""
        path = self._path()
        tmp = path.with_name(f"{path.name}.{os.getpid()}-{threading.get_ident()}.tmp")
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            text = json.dumps({"v": BOOK_VERSION, "cars": list(cars.values())}, separators=(",", ":"))
            if len(text.encode("utf-8")) > BOOK_MAX_BYTES:
                return False                     # (it would no longer read as a car book: the file stays)
            tmp.write_text(text, encoding="utf-8")
            _again(lambda: os.replace(tmp, path))
        except (OSError, ValueError, TypeError):
            try:
                tmp.unlink()
            except OSError:
                pass
            return False
        try:
            st = os.stat(path)
            self._sig = (st.st_mtime_ns, st.st_size)
        except OSError:
            self._sig = False
        return True

    # -- reading -----------------------------------------------------------------------------------
    def entry(self, game, track, car, kind="dry") -> dict | None:
        """The entry for this car at this track on this kind of tyre, a copy: {"car", "cls", "runs",
        "at", "track_temp_c", "air_temp_c", "fig": {name: {"v", "n", "from", "at"}}, "sessions": {"60", "90"}} (and
        "car_known", "kind", and "starts" when a run driven to its plan's end said how it was loaded:
        starts_of), or None. `track` as the game names it (it is kept as
        raceplan.short_name(track)); `car` the car model, or the class name when the model is not
        known."""
        key = _key(game, track, car, kind)
        if key is None or self.folder is None:
            return None
        with _LOCK:
            self._sync()
            e = self._cars.get(key)
            return None if e is None else _copy(e)

    def sessions(self, game, track, car, kind="dry") -> dict:
        """The practice sessions completed for this car at this track on this kind of tyre, and only
        those (sessions_of): {"60": "YYYY-MM-DD" or None, "90": ...}, both None with no entry. Read
        from the file again when it changed, as entry() is; cheap enough to ask now and then while
        the figures (entry) are read once a session."""
        key = _key(game, track, car, kind)
        if key is None or self.folder is None:
            return sessions_of(None)
        with _LOCK:
            self._sync()
            return sessions_of(self._cars.get(key))

    def newest(self, game, track, car) -> dict | None:
        """The newest entry for this car at this track on any kind of tyre (entry()'s copy), or
        None: whether a practice data run was ever made with it there."""
        got = [e for e in (self.entry(game, track, car, kind) for kind in KINDS) if e is not None]
        return max(got, key=lambda e: e["at"]) if got else None

    def rows(self) -> list:
        """Every entry in short, the newest first: [{"game", "track", "car", "cls", "kind", "at",
        "runs", "car_known", "track_temp_c", "air_temp_c", "sessions": {"60": date or None, "90": date or
        None}}]. Copies."""
        if self.folder is None:
            return []
        with _LOCK:
            self._sync()
            got = [(e["at"], i, e) for i, e in enumerate(self._cars.values())]
        got.sort(key=lambda x: (x[0], x[1]), reverse=True)
        return [{**{k: e.get(k) for k in ("game", "track", "car", "cls", "kind", "at", "runs", "car_known",
                                          "track_temp_c", "air_temp_c")},
                 "sessions": dict(e["sessions"])} for _, _, e in got]

    # -- writing -----------------------------------------------------------------------------------
    def put(self, game, track, car, kind, cls, fig, at, temps: dict | None = None,
            session=None, run=None, tyres: dict | None = None, start: dict | None = None,
            rules: dict | None = None) -> bool:
        """Merge one run's figures into the entry for this car and save the book. `fig`: {name:
        {"v", "n", "from": "measured" or "game"}} by raceplan.BOOK_FIGURES' names (a plain number is
        taken as measured); `at`: the day of the run, "YYYY-MM-DD". Each figure the run gives replaces the
        entry's, the figures it does not give stay, and the entry's runs go up by one. The corners'
        wear (raceplan.CORNER_FIGURES) is taken only all four together; a run that gives the worst
        tyre's wear without all four corners leaves the entry with the worst tyre only. `tyres`:
        {"tyre_name", "tyres"} (tyre_names; DataRun.result's "tyres"), the names the run gave
        replacing the entry's; None keeps the entry's. `car` is the
        car MODEL; None, or the class name, when the model is not known (the class is then the
        entry's car and it says "car_known" false). `temps`: {"track_temp_c", "air_temp_c"} as the
        run measured them (the entry then has this run's; None for one the game did not give).
        `session`: "60" or "90" when the run was a
        practice session completed by its plan (DataRun.result), so the entry's "sessions" keeps
        it with the day; None (a run ended early, or a run still on) leaves the sessions as they were.

        `run`: the run's own mark (DataRun.run_id), for a run written again and again as it goes
        (DataRun.take_progress, then its result). The put of a run the entry already has is the
        same run again: its runs are not counted again, and its figures so far go over the entry's
        figures from before that run (kept in the entry as "run": {"id", "was"}), so a figure an
        earlier put of it gave and this one does not give is the one from before the run again.
        None: a run written once (the entry's mark is dropped).

        `start`: how the run's first stint was loaded (DataRun.result's "start": {"session": "60" or
        "90", "fill": one of START_FILLS, "ratio", "ratio2"}), for a run driven to the end of its
        plan: the entry's "starts" keeps it for that kind of run, with the day, over the one before
        (starts_of). None leaves the entry's as they were.

        `rules`: the fuel use and tyre wear multipliers the run was driven at (multipliers():
        DataRun.result's "rules", from the game's session settings). The burn (fuel and energy) is
        kept divided by the fuel multiplier and the wear (the worst tyre and each corner) by the
        wear multiplier, so the book holds them at 1x, each with "x": the multiplier it was driven
        at. One not known (None, or no `rules`) keeps the figure as measured, with no "x": taken as
        1x, as every entry from before this version is.

        False when nothing was saved: no folder, a game, track, kind or date that is not one, no
        figure in range, a file that cannot be read or moved now, or a book that would grow past
        BOOK_MAX_BYTES. Never raises."""
        try:
            when, cls_name, model = _date(at), _name(cls), _name(car)
            known = bool(model) and (cls_name is None or model.lower() != cls_name.lower())
            key = _key(game, track, model or cls_name, kind)
            if self.folder is None or key is None or when is None or not isinstance(fig, dict):
                return False
            new = {}
            mult = multipliers(rules)
            for name in raceplan.BOOK_FIGURES:
                f = _figure(name, fig.get(name), when) if fig.get(name) is not None else None
                if f is not None:
                    f = dict(f, at=when)
                    f.pop("x", None)             # (only `rules` says what a run was driven at)
                    x = mult[MULT_FIGURES[name]] if name in MULT_FIGURES else None
                    if x is not None:            # kept at 1x, with the multiplier it was driven at
                        v = _ok(name, f["v"] / x)
                        if v is None:
                            continue
                        f.update(v=round(v, 5), x=x)
                    new[name] = f
            # The corners' wear is kept from one run, all four, or not at all: a run that measured
            # the worst tyre without all four corners leaves none (the worst tyre only), so a corner
            # from an older run never stands beside this run's worst tyre.
            corners = all(name in new for name in raceplan.CORNER_FIGURES)
            if not corners:
                for name in raceplan.CORNER_FIGURES:
                    new.pop(name, None)
            if not new:
                return False
            names = tyre_names(tyres)
            with _LOCK:
                self._load()                     # the file as it is now: another book may have written
                if self._blocked:
                    return False
                old = self._cars.get(key)
                done = sessions_of(old)
                if session in SESSIONS:
                    done[session] = when
                temps = temps if isinstance(temps, dict) else {}
                mark = run if isinstance(run, str) and _RUN_ID.match(run) else None
                again = mark is not None and old is not None and (old.get("run") or {}).get("id") == mark
                # The figures this run goes over: the entry's from before it (the same run again), else
                # the entry's as they are.
                was = old["run"]["was"] if again else (old["fig"] if old else {})
                runs = old["runs"] if again else (old["runs"] if old else 0) + 1
                merged = {**was, **new}
                if "wear_per_lap" in new and not corners:
                    for name in raceplan.CORNER_FIGURES:
                        merged.pop(name, None)
                entry = {"game": game, "track": raceplan.short_name(track), "car": model or cls_name,
                         "cls": cls_name, "kind": kind, "car_known": known,
                         "runs": min(100000, runs), "at": when,
                         "track_temp_c": _temp(temps.get("track_temp_c")),
                         "air_temp_c": _temp(temps.get("air_temp_c")),
                         "fig": merged, "sessions": done}
                # The tyre names: this run's where it gave them, else the entry's own.
                entry.update({k: v for k, v in tyre_names(old).items() if k not in names})
                entry.update(names)
                # How each kind of run was loaded at its start: this run's for its kind, else the entry's.
                starts = {k: v for k, v in starts_of(old).items() if v is not None}
                mark_start = _start_mark(start, when) if isinstance(start, dict) else None
                if mark_start is not None and start.get("session") in SESSIONS:
                    starts[start["session"]] = dict(mark_start, at=when)
                if starts:
                    entry["starts"] = starts
                if mark is not None:
                    entry["run"] = {"id": mark, "was": {k: dict(f) for k, f in was.items()}}
                cars = {k: e for k, e in self._cars.items() if k != key}
                cars[key] = entry                # the newest last; every other entry is kept as it is
                if not self._write(cars):
                    return False
                self._cars = cars
                return True
        except (OSError, TypeError, ValueError, AttributeError, KeyError):
            return False


# -- the fits ----------------------------------------------------------------------------------------

def fuel_ratio(laps, *, capacity_l=None, ratio_max=None, energy_to_pct: float = 100.0) -> dict | None:
    """The fuel ratio from clean laps: `laps` is [(fuel used L, energy used %), ...], the oldest
    first. Returns {"lap": litres per 1% of energy on the thirstiest of the last RATIO_LAPS laps (the
    figure plans.build_plans takes as fuel_ratio_lap), "say": the ratio to set for a stint started on
    `energy_to_pct`, which is that with the margin the ratio calls already carry (plans.stint_ratio:
    fuel to last plans.RESERVE_LAPS longer than the energy, up to the menu's next 0.01), "capped":
    the top of the menu or the tank is too low for it, "mid": the middle lap's, "give": the give or
    take (half the spread of the laps), "n", "fuel_per_lap", "energy_per_lap"}; None with fewer
    than MIN_CLEAN laps that used both."""
    good = []
    for row in laps or ():
        try:
            f, e = _pos(row[0]), _pos(row[1])
        except (TypeError, IndexError, KeyError):
            continue
        if f is not None and e is not None:
            good.append((f, e))
    if len(good) < MIN_CLEAN:
        return None
    ratios = [f / e for f, e in good]
    lap = max(ratios[-RATIO_LAPS:])
    fpl, epl = statistics.median(f for f, _ in good), statistics.median(e for _, e in good)
    say, capped = plans.stint_ratio(energy_to_pct=energy_to_pct, fuel_per_lap=fpl, energy_per_lap=epl,
                                    lap_ratio=lap, capacity_l=_pos(capacity_l) or 1e6, ratio_max=_pos(ratio_max))
    return {"lap": lap, "say": say, "capped": capped, "mid": statistics.median(ratios),
            "give": (max(ratios) - min(ratios)) / 2.0, "n": len(good), "fuel_per_lap": fpl, "energy_per_lap": epl}


def _rows(stint) -> list[tuple[float, float, float]]:
    """A stint's laps as (tyre age, lap time, fuel on board), the ones with all three a number."""
    out = []
    for row in stint or ():
        try:
            a, t, f = _num(row[0]), _pos(row[1]), _num(row[2])
        except (TypeError, IndexError, KeyError):
            continue
        if a is not None and t is not None and f is not None:
            out.append((a, t, f))
    return out


def _solve(rows: list[tuple[float, float, float]]) -> tuple | None:
    """The least-squares fit of lap time on tyre age and fuel over `rows` [(age, time, fuel), ...]:
    (fade, per litre, base, residual variance, saa, sff, det); None when age and fuel cannot be
    told apart (or there are too few laps)."""
    n = len(rows)
    if n < 4:
        return None
    ma, mt, mf = (sum(r[i] for r in rows) / n for i in range(3))
    saa = sum((a - ma) ** 2 for a, _, _ in rows)
    sff = sum((f - mf) ** 2 for _, _, f in rows)
    saf = sum((a - ma) * (f - mf) for a, _, f in rows)
    sat = sum((a - ma) * (t - mt) for a, t, _ in rows)
    sft = sum((f - mf) * (t - mt) for _, t, f in rows)
    det = saa * sff - saf * saf
    if saa <= 0 or sff <= 0 or det <= SINGULAR * saa * sff:
        return None
    fade = (sff * sat - saf * sft) / det
    c = (saa * sft - saf * sat) / det
    base = mt - fade * ma - c * mf
    rss = sum((t - base - fade * a - c * f) ** 2 for a, t, f in rows)
    return fade, c, base, rss / (n - 3), saa, sff, det


def load_fit(stints, *, min_laps: int = MIN_CLEAN, gap_l: float = LOAD_GAP_L) -> tuple[dict | None, str | None]:
    """Lap time per litre of fuel on board and fade per lap of tyre age, from ONE least-squares fit
    of lap time on tyre age and fuel over every stint: lap time = base + fade x age + per litre x
    fuel. `stints` is [[(tyre age in laps, lap time s, fuel on board at mid lap L), ...], ...], clean
    laps only, one list for each time the car left the pits.

    Within one stint the fuel falls as the tyres age, lap for lap, so one stint cannot tell the two
    apart. Two stints on different loads at the same tyre ages can: the fit needs two stints of
    `min_laps` clean laps each whose loads, taken back to tyre age 0, are `gap_l` litres or more
    apart. Every set is taken as new at age 0 and the track as the same for both stints.

    Returns (fit, None) or (None, why in plain words). fit: {"fuel_s_per_l", "fuel_se", "fade_s_per_lap"
    (None when the laps got quicker as the tyres aged), "fade_se", "base_s" (the lap with new tyres
    and no fuel), "n" (laps used), "gap_l", "stints"}. The two "se" are the give or take (one standard
    error). A lap far slower than its stint's middle one is left out (undercut.pace_laps), and so,
    once, is a lap far off the fit itself (OUTLIER_K, OUTLIER_MIN_S: a spin the 4% rule let through);
    a fit that cannot tell age from fuel is refused, and so is a result no car shows
    (undercut.FUEL_C_RANGE). How sure the figures are is the caller's to judge, from the "se"."""
    legs = [rows for rows in (uc.pace_laps(_rows(s)) for s in stints or ()) if len(rows) >= max(3, min_laps)]
    if len(legs) < 2:
        return None, f"Needs two stints with {max(3, min_laps)} clean laps each."
    # The burn a lap, from how the fuel falls with age inside the stints, takes each stint's load
    # back to tyre age 0: the loads at the same ages are what must differ.
    sxx = sxy = 0.0
    for rows in legs:
        ma, mf = sum(a for a, _, _ in rows) / len(rows), sum(f for _, _, f in rows) / len(rows)
        sxx += sum((a - ma) ** 2 for a, _, _ in rows)
        sxy += sum((a - ma) * (f - mf) for a, _, f in rows)
    burn = -sxy / sxx if sxx > 0 else 0.0
    loads = [sum(f for _, _, f in rows) / len(rows) + burn * sum(a for a, _, _ in rows) / len(rows) for rows in legs]
    gap = max(loads) - min(loads)
    if gap < gap_l:
        return None, (f"The fuel loads of the stints were {gap:.0f} litres apart at the same tyre age: "
                      f"{gap_l:.0f} or more are needed.")
    rows = [r for leg in legs for r in leg]
    got = _solve(rows)
    if got is not None:
        # A lap far off the fit (a spin, an off, a slow car in the way that the 4% rule let
        # through) is left out, once: more than OUTLIER_K times the laps' own spread from it
        # (the median distance, as a standard deviation), and never closer than OUTLIER_MIN_S.
        fade, c, base = got[0], got[1], got[2]
        off = [abs(t - base - fade * a - c * f) for a, t, f in rows]
        cut = max(OUTLIER_K * 1.4826 * statistics.median(off), OUTLIER_MIN_S)
        if max(off) > cut:
            legs = [kept for kept in ([r for r in leg if abs(r[1] - base - fade * r[0] - c * r[2]) <= cut]
                                      for leg in legs) if len(kept) >= max(3, min_laps)]
            if len(legs) < 2:
                return None, f"Needs two stints with {max(3, min_laps)} clean laps each."
            rows = [r for leg in legs for r in leg]
            got = _solve(rows)
    if got is None:
        return None, "Tyre age and fuel moved together in these laps: the two cannot be told apart."
    fade, c, base, var, saa, sff, det = got
    n = len(rows)
    if not uc.FUEL_C_RANGE[0] <= c <= uc.FUEL_C_RANGE[1]:
        return None, f"The laps gave {c:.3f} seconds a litre, which is not a figure a car shows: not kept."
    return {"fuel_s_per_l": c, "fuel_se": math.sqrt(max(0.0, var * saa / det)),
            "fade_s_per_lap": fade if fade >= 0.0 else None, "fade_se": math.sqrt(max(0.0, var * sff / det)),
            "base_s": base, "n": n, "gap_l": gap, "stints": len(legs)}, None


def stand_estimate(times, *, add_l: float = 0.0, energy_added_pct: float | None = None,
                   new_tyres: bool = False) -> float | None:
    """The seconds stood still the game's own pit figures give for what went in, as plans.py adds
    them up: the hose and the litres, or the energy, whichever is longer, and four tyres on top.
    `times`: the game's figures by plans.Assumptions' names (the source's extra["pit_times"]); a
    figure the game did not give is the assumed one. None when it gave none of them."""
    given = {k: _pos(times.get(k)) for k in _PIT} if isinstance(times, dict) else {}
    if not any(v is not None for v in given.values()):
        return None
    a = plans.Assumptions()
    get = lambda k: given[k] if given[k] is not None else getattr(a, k)     # noqa: E731
    add = max(0.0, _num(add_l) or 0.0)
    fuel_s = get("stationary_s") + add / get("refuel_l_per_s") if round(add, 1) > 0 else 0.0
    energy = max(0.0, _num(energy_added_pct) or 0.0)
    return max(fuel_s, energy / get("energy_pct_per_s")) + (get("tyre_change_s") if new_tyres else 0.0)


def stand_check(still_s, game_s, apart_s: float = STAND_APART_S) -> dict | None:
    """The time stood still at the stop against the game's estimate of it. {"still_s", "game_s",
    "diff_s" (measured less estimate), "replace": they differ by more than `apart_s`, so the stand
    measured takes the estimate's place for this car, "v": the stand to use, "from": "measured" or
    "game", "scale": measured over estimate when it replaces, else 1.0}. With no estimate the stand
    measured is all there is (nothing to check it against); None when no stand was measured."""
    still, game = _pos(still_s), _pos(game_s)
    if still is None:
        return None
    if game is None:
        return {"still_s": still, "game_s": None, "diff_s": None, "replace": False, "v": still,
                "from": "measured", "scale": 1.0}
    replace = abs(still - game) > apart_s
    return {"still_s": still, "game_s": game, "diff_s": still - game, "replace": replace,
            "v": still if replace else game, "from": "measured" if replace else "game",
            "scale": still / game if replace else 1.0}


# -- the run plan ------------------------------------------------------------------------------------

def _up(litres: float) -> float:
    return math.ceil(litres * 10.0 - 1e-9) / 10.0       # the next 0.1 L


def session_laps(time_left_s, lap_s) -> int | None:
    """The laps the session still allows at this lap time, STOP_LAPS of them kept for the stop. A
    session with no clock is taken as DEFAULT_RUN_S long. None without a lap time."""
    lap = _ok("lap_s", lap_s)
    if lap is None:
        return None
    left = _pos(time_left_s) or DEFAULT_RUN_S
    return max(0, int(left / lap + 1e-9) - STOP_LAPS)


def start_load(*, has_energy: bool, capacity_l=None, fuel_per_lap=None, energy_per_lap=None, ratio_lap=None,
               ratio_set=None, ratio_max=None, fuel_item: bool | None = None) -> dict:
    """What to set in the garage, in the game's own order: {"energy_pct", "energy_laps",
    "fuel_ratio", "fuel_l", "fuel_laps", "ratio_from", "full_laps"}; what is not known is None.

    A car with virtual energy starts on 100%. Its ratio is the measured one with its margin when
    there is one (`ratio_lap`: litres per 1% of energy, from the car book; "ratio_from" "measured"),
    else the ratio the pit menu is set to now (`ratio_set`, "menu": the game's own, which is
    cautious), else none. Litres = energy x ratio, never over the tank. A car whose menu has a fuel
    item (`fuel_item` True) gets the litres for the same laps. A car without virtual energy starts
    on a full tank. "full_laps" is the laps the load lasts."""
    cap, fpl, epl = _ok("capacity_l", capacity_l), _ok("fuel_per_lap", fuel_per_lap), _ok("energy_per_lap", energy_per_lap)
    out = {"energy_pct": None, "energy_laps": None, "fuel_ratio": None, "fuel_l": None, "fuel_laps": None,
           "ratio_from": None, "full_laps": None}
    if not has_energy:
        out["fuel_l"] = None if cap is None else round(cap, 1)
        if cap is not None and fpl:
            out["fuel_laps"] = out["full_laps"] = round(cap / fpl, 1)
        return out
    out["energy_pct"] = 100
    if epl:
        out["energy_laps"] = out["full_laps"] = round(100.0 / epl, 1)
    ratio, lap_ratio = None, _ok("fuel_ratio_lap", ratio_lap)
    top = _ok("fuel_ratio_max", ratio_max)
    if fuel_item is not True and lap_ratio is not None:
        both = bool(fpl and epl)                 # (without the burn the margin is worked on the ratio alone)
        ratio = plans.stint_ratio(energy_to_pct=100.0, fuel_per_lap=fpl if both else lap_ratio,
                                  energy_per_lap=epl if both else 1.0, lap_ratio=lap_ratio,
                                  capacity_l=cap or 1e6, ratio_max=top)[0]
        out["ratio_from"] = "measured"
    elif fuel_item is not True and _ok("fuel_ratio_lap", ratio_set) is not None:
        ratio = _ok("fuel_ratio_lap", ratio_set)
        out["ratio_from"] = "menu"
    if ratio is not None:
        out["fuel_ratio"] = round(ratio, 2)
        out["fuel_l"] = round(100.0 * ratio if cap is None else min(cap, 100.0 * ratio), 1)
    elif fuel_item is True and cap is not None:
        out["fuel_l"] = round(min(cap, _up((100.0 / epl + plans.RESERVE_LAPS) * fpl)) if fpl and epl else cap, 1)
    if out["fuel_l"] is not None and fpl:
        out["fuel_laps"] = round(out["fuel_l"] / fpl, 1)
        out["full_laps"] = out["fuel_laps"] if out["full_laps"] is None else min(out["full_laps"], out["fuel_laps"])
    return out


def stop_load(*, stint_laps: float, has_energy: bool, capacity_l=None, fuel_per_lap=None, energy_per_lap=None,
              ratio_lap=None, ratio_set=None, ratio_max=None, fuel_item: bool | None = None,
              margin_laps: float = STOP_MARGIN_LAPS) -> dict:
    """What the one stop takes: four new tyres and only what a stint of `stint_laps` needs, with its
    margin: {"energy_to_pct", "energy_laps", "fuel_ratio", "fuel_l" (in the tank after the stop),
    "fuel_laps", "ratio_from", "new_tyres": True}; what is not known is None. The energy is a whole
    percent, rounded up; the ratio is plans.stint_ratio's for that energy (a short stint needs a
    higher ratio than a full one)."""
    cap, fpl, epl = _ok("capacity_l", capacity_l), _ok("fuel_per_lap", fuel_per_lap), _ok("energy_per_lap", energy_per_lap)
    out = {"energy_to_pct": None, "energy_laps": None, "fuel_ratio": None, "fuel_l": None, "fuel_laps": None,
           "ratio_from": None, "new_tyres": True}
    laps = max(0.0, _num(stint_laps) or 0.0) + margin_laps
    litres = None if not fpl else _up(laps * fpl) if cap is None else min(cap, _up(laps * fpl))
    if not has_energy:
        out["fuel_l"] = litres
    elif epl:
        energy = int(min(100, max(1, math.ceil(laps * epl - 1e-9))))
        out.update(energy_to_pct=energy, energy_laps=round(energy / epl, 1))
        lap_ratio = _ok("fuel_ratio_lap", ratio_lap)
        if fuel_item is True:
            out["fuel_l"] = litres
        elif lap_ratio is not None and fpl:
            ratio = plans.stint_ratio(energy_to_pct=float(energy), fuel_per_lap=fpl, energy_per_lap=epl,
                                      lap_ratio=lap_ratio, capacity_l=cap or 1e6, ratio_max=_ok("fuel_ratio_max", ratio_max))[0]
            out.update(fuel_ratio=round(ratio, 2), ratio_from="measured")
        elif _ok("fuel_ratio_lap", ratio_set) is not None:
            out.update(fuel_ratio=round(_ok("fuel_ratio_lap", ratio_set), 2), ratio_from="menu")
        if out["fuel_ratio"] is not None:
            out["fuel_l"] = round(energy * out["fuel_ratio"] if cap is None else min(cap, energy * out["fuel_ratio"]), 1)
    if out["fuel_l"] is not None and fpl:
        out["fuel_laps"] = round(out["fuel_l"] / fpl, 1)
    return out


def light_load(*, stint_laps: float, margin_laps: float, has_energy: bool, capacity_l=None, fuel_per_lap=None,
               energy_per_lap=None, ratio_lap=None, ratio_set=None, ratio_max=None,
               fuel_item: bool | None = None) -> dict | None:
    """The 60 kind's light start: the first stint's `stint_laps` and `margin_laps` more, never above
    full, with the keys start_load gives ({"energy_pct", "energy_laps", "fuel_ratio", "fuel_l",
    "fuel_laps", "ratio_from", "full_laps": the laps it lasts}) and "fill": "light",
    "margin_laps". Worked as stop_load works a stint's load (the energy a whole percent up, the ratio
    plans.stint_ratio's for that energy, litres to the next 0.1 L). None when it cannot be worked out
    (no energy burn for a car with virtual energy, no fuel burn for one without) or would be no
    lighter than a full load: then the car starts full."""
    cap, fpl, epl = _ok("capacity_l", capacity_l), _ok("fuel_per_lap", fuel_per_lap), _ok("energy_per_lap", energy_per_lap)
    if (has_energy and not epl) or (not has_energy and not fpl):
        return None
    margin = max(0.0, _num(margin_laps) or 0.0)
    got = stop_load(stint_laps=stint_laps, has_energy=has_energy, capacity_l=cap, fuel_per_lap=fpl,
                    energy_per_lap=epl, ratio_lap=ratio_lap, ratio_set=ratio_set, ratio_max=ratio_max,
                    fuel_item=fuel_item, margin_laps=margin)
    out = {"energy_pct": got["energy_to_pct"], "energy_laps": got["energy_laps"], "fuel_ratio": got["fuel_ratio"],
           "fuel_l": got["fuel_l"], "fuel_laps": got["fuel_laps"], "ratio_from": got["ratio_from"]}
    reach = [x for x in (out["energy_laps"], out["fuel_laps"]) if x is not None]
    out.update(full_laps=min(reach) if reach else None, fill="light", margin_laps=round(margin, 1))
    if has_energy:
        if out["energy_pct"] is None or out["energy_pct"] >= 100:
            return None
    elif out["fuel_l"] is None or (cap is not None and out["fuel_l"] >= cap):
        return None
    return out


def light_enough(light: dict | None, full: dict | None) -> bool:
    """The light start `light` (light_load) is lighter than the full one `full` (start_load) by
    LIGHTER_SHARE of it, or 1.5 x LOAD_GAP_L litres if that is more: two stints on loads that far
    apart measure the lap time per litre. Worked on the litres when both are known, else on the
    virtual energy (LIGHTER_SHARE of 100%). False when it cannot be told."""
    if not light or not full:
        return False
    light_l, full_l = _pos(light.get("fuel_l")), _pos(full.get("fuel_l"))
    if light_l is not None and full_l is not None:
        return full_l - light_l >= max(1.5 * LOAD_GAP_L, LIGHTER_SHARE * full_l) - 1e-9
    energy = _pos(light.get("energy_pct"))
    return energy is not None and energy <= 100.0 * (1.0 - LIGHTER_SHARE) + 1e-9


def fill_load(*, has_energy: bool, capacity_l=None, fuel_per_lap=None, energy_per_lap=None, ratio_lap=None,
              ratio_set=None, ratio_max=None, fuel_item: bool | None = None) -> dict:
    """What the one stop takes in both kinds of run: four new tyres and a fill to 100% (energy to
    100%, the ratio for a stint on it; a car without virtual energy, a full tank). The keys of
    stop_load ({"energy_to_pct", "energy_laps", "fuel_ratio", "fuel_l" (in the tank after the
    stop), "fuel_laps", "ratio_from", "new_tyres": True}) and "fill": "full"; what is not known is
    None. It is start_load's full load: the same figures, the same ratio."""
    full = start_load(has_energy=has_energy, capacity_l=capacity_l, fuel_per_lap=fuel_per_lap,
                      energy_per_lap=energy_per_lap, ratio_lap=ratio_lap, ratio_set=ratio_set,
                      ratio_max=ratio_max, fuel_item=fuel_item)
    return {"energy_to_pct": full["energy_pct"], "energy_laps": full["energy_laps"], "fuel_ratio": full["fuel_ratio"],
            "fuel_l": full["fuel_l"], "fuel_laps": full["fuel_laps"], "ratio_from": full["ratio_from"],
            "new_tyres": True, "fill": "full"}


def lighter_laps(load_l, fuel_per_lap) -> int | None:
    """The longest second stint whose load (with its margin) is lighter than the first stint's
    `load_l` by LIGHTER_SHARE of it, or 1.5 x LOAD_GAP_L if that is more: the two stints must carry
    different loads. At least 1; None without the load or the burn."""
    load, fpl = _pos(load_l), _pos(fuel_per_lap)
    if load is None or fpl is None:
        return None
    lighter = max(1.5 * LOAD_GAP_L, LIGHTER_SHARE * load)
    return max(1, math.floor((load - lighter) / fpl - STOP_MARGIN_LAPS + 1e-9))


def run_plan(*, time_left_s, lap_s, laps_done: int = 0, stint_done: int = 0, reach_laps=None,
             load_l=None, fuel_per_lap=None, reach2_laps=None) -> dict | None:
    """The run: two stints and one stop. {"laps": [stint 1, stint 2], "stop_lap" (box at the end of
    this lap), "end_lap" (the run is complete at the end of this lap), "session_laps"}.

    Stint 1 is about half the laps the session allows (session_laps, with the `stint_done` laps of
    it already driven), at least STINT_MIN_LAPS, and never more than the load reaches less
    FULL_LOAD_SPARE_LAPS (`reach_laps`: the laps the load the stint began on lasts). Stint 2 is the
    rest, never more than the fill at the stop reaches less FULL_LOAD_SPARE_LAPS (`reach2_laps`)
    and, when `load_l` and `fuel_per_lap` are given, no longer than leaves its load lighter than the
    first one's (lighter_laps; the data run itself no longer asks for that: its stop fills to
    100%). `laps_done`: the laps completed now.

    None without a lap time, and when fewer than MIN_PLAN_LAPS laps are left: no time for a stop."""
    left = session_laps(time_left_s, lap_s)
    done = max(0, int(stint_done))
    if left is None or left + done < MIN_PLAN_LAPS or left < PIT_OUT_CLEAN + 2:
        return None
    total = done + left
    stint1 = max(STINT_MIN_LAPS, -(-total // 2))
    reach = _pos(reach_laps)
    if reach is not None:
        stint1 = min(stint1, max(1, math.floor(reach - FULL_LOAD_SPARE_LAPS + 1e-9)))
    stint1 = max(min(stint1, total - 1), done + 1)       # (the lap in progress is the soonest there is)
    stint2 = total - stint1
    light = lighter_laps(load_l, fuel_per_lap)
    if light is not None:
        stint2 = min(stint2, light)
    reach2 = _pos(reach2_laps)
    if reach2 is not None:
        stint2 = min(stint2, max(1, math.floor(reach2 - FULL_LOAD_SPARE_LAPS + 1e-9)))
    if stint2 < 1:
        return None
    at = max(0, int(laps_done)) - done                   # the laps completed when the stint began
    return {"laps": [stint1, stint2], "stop_lap": at + stint1, "end_lap": at + stint1 + stint2, "session_laps": left}


# -- the words ---------------------------------------------------------------------------------------

def _laps(x: float) -> str:
    n = int(round(x))
    return "1 lap" if n == 1 else f"{n} laps"


def start_words(start: dict, stop: bool = True, session: str | None = None) -> str:
    """The start line, in the game's order: "Practice data run, 60 minutes. Virtual energy 50
    percent, 16 laps. Fuel ratio 0.99. You should see 50 litres. One stop, I will call it." A car
    without virtual energy: "Practice data run, 90 minutes. Fuel 60 litres, 22 laps. One stop, I
    will call it." `session` ("60" or "90") names the session; None leaves it out. A 60 minute
    session that has to start full (no lap time or no burn known yet, or a light start would leave
    too short a first stint: the start's "fill_why") says so first. What is not known is left out.
    `stop` False: the session is too short for a stop.

    A ratio that is only the pit menu's ("ratio_from" "menu": none measured for this car yet) is
    never said as the car's, nor the litres worked from it: the energy to set is said, and that
    Bernie reads the ratio from the car and measures it (READ_RATIO_WORDS). The pit menu is not
    always what loads the car: what the car has is read as it leaves the pits (DataRun)."""
    out = ["Practice data run." if session not in SESSIONS else f"Practice data run, {session} minutes."]
    if session == "60" and start.get("fill") != "light" and start.get("fill_why"):
        out.append(str(start["fill_why"]))
    energy, litres = start.get("energy_pct"), start.get("fuel_l")
    if energy is not None:
        laps = start.get("energy_laps")
        out.append(f"Virtual energy {int(round(energy))} percent" + (f", {_laps(laps)}." if laps else "."))
        out.extend(_ratio_said(start))
    elif litres is not None:
        laps = start.get("fuel_laps")
        out.append(f"Fuel {int(round(litres))} litres" + (f", {_laps(laps)}." if laps else "."))
    else:
        out.append("Full tank.")
    out.append("One stop, I will call it." if stop else "Not enough time for a stop.")
    return " ".join(out)


def _said_as(key: str, v):
    """A load figure as the words say it (the energy and the litres whole, the ratio to 0.01)."""
    x = _num(v)
    if x is None:
        return None
    return round(x, 2) if key == "fuel_ratio" else int(round(x))


def _ratio_said(start: dict) -> list[str]:
    """What the start or garage line says after the energy, for a car with virtual energy: a measured
    ratio and the litres it gives ("Fuel ratio 0.88.", "You should see 88 litres."), the litres of a
    car with a fuel item ("Fuel 60 litres."), or, with only the pit menu's ratio or none,
    READ_RATIO_WORDS: never the menu's ratio as if it were what loads the car."""
    ratio, litres = start.get("fuel_ratio"), start.get("fuel_l")
    if ratio is not None and start.get("ratio_from") != "menu":
        return [f"Fuel ratio {ratio:.2f}."] + ([f"You should see {int(round(litres))} litres."] if litres is not None else [])
    if ratio is None and litres is not None:
        return [f"Fuel {int(round(litres))} litres."]
    return [READ_RATIO_WORDS]


def load_words(start: dict) -> str:
    """The load to set, short, in the game's order: "Set virtual energy 100 percent. Fuel ratio 0.88.
    You should see 88 litres." (a car without virtual energy, or with a fuel item: "Set fuel 60
    litres."; with only the pit menu's ratio: "Set virtual energy 100 percent. I will read the fuel
    ratio from the car and measure it."). Empty when nothing is known."""
    energy, litres = start.get("energy_pct"), start.get("fuel_l")
    out = []
    if energy is not None:
        out.append(f"Set virtual energy {int(round(energy))} percent.")
        out.extend(_ratio_said(start))
    elif litres is not None:
        out.append(f"Set fuel {int(round(litres))} litres.")
    return " ".join(out)


def ratio_line(need, *, on=None, set_ratio=None, set_from: str | None = None, stop_ratio=None,
               tyres: str = "") -> str:
    """The ratio line, said once the ratio is measured: "This car needs fuel ratio 0.82. You are on
    0.60: the fuel runs out before the energy. Set 0.82 at the stop. All New Mediums." `need`: the
    ratio the car needs (fuel_ratio's "say"); `on`: the ratio the car is on now (this stint's load as
    the car read it leaving the pits: litres / energy %), its sentence left out when None: lower than
    `need` by more than RATIO_RIGHT the fuel runs out first, higher the energy does, else "right";
    `set_ratio`: the ratio the driver was given (`set_from` "said") or the pit menu showed as the car
    left (`set_from` "menu"), or None: when the car reads another one (SAID_APART) the line says it
    is the car's figure and what it is not ("The car reads 0.85, not the 0.60 in the pit menu: the
    energy runs out before the fuel."), never "You are on" a ratio he did not set; `stop_ratio`:
    the ratio to set at the stop still to come (None: no stop to set it at, or a car set in
    litres); `tyres`: the stop's tyres as the box calls say them (pitcalls.tyre_words), "" for
    none. The ratios to two places, as the menu shows them (the voice says "nought point
    eighty-two")."""
    need = round(float(need), 2)
    out = [NEED_WORDS.format(need=need)]
    got = _pos(on)
    if got is not None:
        got = round(got, 2)
        was = _pos(set_ratio)
        if was is not None and abs(was - got) > SAID_APART:
            who = (READ_GAVE_WORDS if set_from == "said" else READ_MENU_WORDS).format(on=got, set=round(was, 2))
        else:
            who = ON_WORDS.format(on=got)
        if abs(got - need) <= RATIO_RIGHT + 1e-9:
            tail = RIGHT_TAIL
        else:
            tail = SHORT_TAIL if got < need else LONG_TAIL
        out.append(f"{who}: {tail}")
    if _pos(stop_ratio) is not None:
        out.append(SET_WORDS.format(ratio=round(float(stop_ratio), 2)))
    if tyres:
        out.append(tyres.rstrip(".") + ".")
    return " ".join(out)


def seen_words(seen: dict, *, first: str | None = None, box_lap=None) -> str:
    """The out-lap check: what the car reads as it leaves the pits, once, in the game's order: "The
    car reads virtual energy 100 percent. Fuel ratio 0.60. 60 litres." (a car without virtual
    energy: "The car reads 60 litres."), then, when that ratio is not the one given or the one the
    pit menu showed ("set_ratio", "set_from" in `seen`), what it is not ("Not the 0.60 in the pit
    menu: the run follows the car."), which runs out first on the burn known (`first`: "fuel" or
    "energy", None when the burn is not known yet) and the lap to box on (`box_lap`, None: not
    planned yet). "" when the car read nothing."""
    litres, energy, ratio = _pos(seen.get("fuel_l")), _pos(seen.get("energy_pct")), _pos(seen.get("fuel_ratio"))
    if litres is None:
        return ""
    if energy is not None and ratio is not None:
        out = [SEEN_WORDS.format(energy=int(round(energy)), ratio=round(ratio, 2), litres=int(round(litres)))]
        was = _pos(seen.get("set_ratio"))
        if was is not None and abs(was - round(ratio, 2)) > SAID_APART:
            out.append((SEEN_GAVE_WORDS if seen.get("set_from") == "said" else SEEN_MENU_WORDS).format(set=round(was, 2)))
    else:
        out = [SEEN_LITRES_WORDS.format(litres=int(round(litres)))]
    if first in ("fuel", "energy") and energy is not None:
        out.append(FIRST_WORDS.format(what=first))
    if isinstance(box_lap, int) and not isinstance(box_lap, bool) and box_lap > 0:
        out.append(BOX_AT_WORDS.format(lap=box_lap))
    return " ".join(out)


# The ratio line (ratio_line), said once the ratio is measured: what the car needs, what it is on
# (when that is known), what to set at the stop and the stop's tyres.
NEED_WORDS = "This car needs fuel ratio {need:.2f}."
# Who says what the car is on: "You are on" when it is what he was given or the menu showed, else the
# car's own reading and what it is not (never "You are on" a ratio he did not set).
ON_WORDS = "You are on {on:.2f}"
READ_GAVE_WORDS = "The car reads {on:.2f}, not the {set:.2f} I gave"
READ_MENU_WORDS = "The car reads {on:.2f}, not the {set:.2f} in the pit menu"
SHORT_TAIL = "the fuel runs out before the energy."
LONG_TAIL = "the energy runs out before the fuel."
RIGHT_TAIL = "right."
ON_SHORT_WORDS = ON_WORDS + ": " + SHORT_TAIL
ON_LONG_WORDS = ON_WORDS + ": " + LONG_TAIL
ON_RIGHT_WORDS = ON_WORDS + ": " + RIGHT_TAIL
SET_WORDS = "Set {ratio:.2f} at the stop."
RATIO_RIGHT = 0.02         # the ratio on the car is right when it is this close to the one needed
FULL_START_WORDS = "Not enough known yet for a light start: start full."
# The 60 kind that cannot start light enough (LIGHT_MIN_LAPS, light_enough): a car that uses its load
# fast, or a first run's bigger margin. Bernie's own call: it counts as the 60 minute session.
LIGHT_SHORT_WORDS = "A light start would leave too short a first stint here: start full."
# A ratio that is only the pit menu's (none measured for this car yet): never said as the car's.
READ_RATIO_WORDS = "I will read the fuel ratio from the car and measure it."
# The out-lap check: what the car reads as it leaves the pits (each stint's "seen" load), in the game's
# order, said once; then what it is not, when it is not what was given or what the pit menu showed.
SEEN_WORDS = "The car reads virtual energy {energy} percent. Fuel ratio {ratio:.2f}. {litres} litres."
SEEN_LITRES_WORDS = "The car reads {litres} litres."
SEEN_GAVE_WORDS = "Not the {set:.2f} I gave: the run follows the car."
SEEN_MENU_WORDS = "Not the {set:.2f} in the pit menu: the run follows the car."
FIRST_WORDS = "The {what} runs out first."
BOX_AT_WORDS = "Box at the end of lap {lap}."
# A 60 minute session the driver took out full against her light-start call: the end line says why it
# is still to do (never said when she called the full start herself).
SIXTY_FULL_WORDS = "A full start against my light call is not the 60 minute session."
# The stop moved earlier: the load will not reach the lap it was planned on (the 60 kind's light
# start, or a load set lighter than asked).
MOVED_WORDS = "Box earlier, at the end of lap {lap}: the {what} will not last to lap {was}."
GARAGE_WORDS = "That was the garage, not a pit stop."
DONE_WORDS = "Data run complete."
ENDED_WORDS = "Data run ended."
# A run ended early (stopped, the session over, the game gone, the app closed) with figures for the
# car book: its end line says they are kept (they are written as the run goes, and once more at its end).
KEPT_WORDS = "Kept in the car book."
NOT_STARTED_WORDS = "It never started: it starts in the pits or the garage."
WAIT_WORDS = "Data run: box to start it."
# What was measured, in the words the last call uses, the most useful first.
_SAID = (("fuel_ratio_lap", "fuel ratio"), ("fuel_per_lap", "fuel use"), ("wear_per_lap", "tyre wear"),
         ("fade_s_per_lap", "tyre fade"), ("fuel_s_per_l", "lap time per litre"), ("pit_lane_loss_s", "the pit lane"))

# The checklist: key, label, unit, what it needs.
CHECKS = (("fuel_ratio_lap", "Fuel ratio", "", "5 clean laps"),
          ("fuel_per_lap", "Fuel per lap", "L", "5 clean laps"),
          ("energy_per_lap", "Energy per lap", "%", "5 clean laps"),
          ("lap_s", "Lap time", "s", "5 clean laps"),
          ("wear_per_lap", "Tyre wear per lap", "%", "2 counted laps"),
          ("fade_s_per_lap", "Tyre fade per lap", "s", "5 clean laps on a set"),
          ("fuel_s_per_l", "Lap time per litre", "s", "Both stints, 5 clean laps each"),
          ("cold_tyre_s", "Cold tyre out-lap", "s", "New tyres at the stop"),
          ("pit_lane_loss_s", "Pit lane time", "s", "Clean laps both sides of the stop"),
          ("stand", "Time stood still", "s", "The stop"),
          ("capacity_l", "Tank size", "L", "Read from the game"),
          ("fuel_ratio_max", "Top of the fuel ratio menu", "", "Read from the game"))
_ENERGY_ONLY = ("fuel_ratio_lap", "energy_per_lap", "fuel_ratio_max")
_DECIMALS = {"fuel_s_per_l": 3, "fade_s_per_lap": 3, "wear_per_lap": 2, "lap_s": 1, "stand": 1,
             "pit_lane_loss_s": 1, "cold_tyre_s": 1, "capacity_l": 1}


# -- the run -----------------------------------------------------------------------------------------

class DataRun:
    """One practice data run, fed plain numbers by the engineer: update() once every update, lap()
    once for every lap the car completes. It never reads the game and never writes a file.

    Phases (`phase`): "garage" (the car is in the garage or the pits: the load to set is worked out
    and said) -> "run1" (the first stint) -> "box" (the lap of the stop, and the stop) -> "run2" ->
    "done". What it gives back:

      take_words()     the lines to say now, [(key, text)], each once a run: "datarun_start",
                       "datarun_seen" (the out-lap check: what the car reads leaving the pits),
                       "datarun_seen2" (the same after the stop, only when it is not what the
                       stop asked for), "datarun_plan" (the lap to box on, when the out-lap
                       check could not say it yet: "The fuel runs out first. Box at the end of
                       lap 14."), "datarun_ratio",
                       "datarun_garage" (a second return: "datarun_garage2", and so on),
                       "datarun_wait" (turned on out on the track), "datarun_moved" (the stop
                       brought forward: "datarun_moved2", and so on), "datarun_done"
      take_baseline()  (plan,) or (None,) when the plan for the engineer changed, else None: the
                       plan is {"key": "datarun", "name": "Practice data run", "shape": "even",
                       "stop_laps": [lap], "new_tyres": [True], "start": {...}}
      state()          state["data_run"]
      take_progress()  the figures so far for the car book while the run is on, once a lap at most
                       (after a lap with something measured, and after the stop): result()'s
                       shape, never with a session; None when there is nothing new
      result()         the figures for the car book once the run is done (take_result(): once)

    Every write of this run carries `run_id` (CarBook.put's `run`): the book keeps it as one run.
    `keeps`: the engineer has a car book to write to (the end line of a run ended early then says
    its figures are kept: KEPT_WORDS).

    `car` is the car MODEL (None, or the class name, when it is not known: the class then stands
    in); `car_entry` the car book's entry for this car here (CarBook.entry), for the ratio to start
    on. `game`, `track`, `cls` and `kind` (the kind of tyre: "dry", "inter", "wet") only name the
    result.

    `minutes`: the session length the driver chose for this run (one of RUN_MINUTES), or None. It
    is the run's planned session length, counted from when the car first leaves the pits (garage
    -> run1); until then the whole length is planned on. The run is planned on the time left of it,
    unless the game's clock shows less time left, when the clock wins. With no clock it takes the
    place of DEFAULT_RUN_S. None: planned on the clock alone, as ever (DEFAULT_RUN_S with no clock).
    Kept for the run's life only: it is not a saved setting.

    `session`: the kind of run, "60" (start light, fill to 100% at the stop) or "90" (start full,
    top up to 100%): the minutes chosen, else worked out from the game's clock (NINETY_FROM_S less
    CLOCK_SLACK_S or more: "90"; less, or no clock: "60"), kept open in the garage until a clock is
    read, the start line is said or the car leaves the pits. `day`: the date of the run
    ("YYYY-MM-DD", given by the caller: there is no clock here), for state()["sessions"]."""

    def __init__(self, *, game=None, track=None, car=None, cls=None, kind="dry", car_entry: dict | None = None,
                 minutes=None, day=None, keeps: bool = True, run_id: str | None = None):
        # This run's own mark in the car book (CarBook.put's `run`): random, so no name and no clock.
        self.run_id = run_id if isinstance(run_id, str) and _RUN_ID.match(run_id) else os.urandom(8).hex()
        self.keeps = bool(keeps)
        self._progress_due = False               # something new was measured: take_progress gives it
        self.game = game if game in raceplan.GAMES else None
        self.track = raceplan.short_name(track)
        self.cls = _name(cls)
        model = _name(car)
        self.car_known = bool(model) and (self.cls is None or model.lower() != self.cls.lower())
        self.car = model or self.cls
        self.kind = kind if kind in KINDS else "dry"
        # The session length chosen for this run, in seconds (None: none chosen), and the session
        # time it is counted from (the car first leaving the pits).
        chosen = type(minutes) is int and minutes in RUN_MINUTES
        self.run_s = 60.0 * minutes if chosen else None
        self.minutes = minutes if chosen else None
        self._run_from: float | None = None
        self.session: str | None = str(minutes) if chosen else None
        # With no minutes the kind is the clock's, kept open (and worked out again) in the garage until
        # a clock is read, the start line is said or the car leaves.
        self._kind_fixed = chosen
        self.day = _date(day)
        # The practice sessions the car book had completed for this car here when the run began.
        self._sessions = sessions_of(car_entry)
        self.session_done = False                # completed by its plan: it counts as its session
        book = car_entry.get("fig") if isinstance(car_entry, dict) and isinstance(car_entry.get("fig"), dict) else {}
        self._book: dict[str, float] = {}        # the car book's figures, measured or the game's
        self._book_measured: set[str] = set()
        for name in raceplan.BOOK_FIGURES:
            f = _figure(name, book.get(name)) if isinstance(book.get(name), dict) else None
            if f is not None:
                self._book[name] = f["v"]
                if f["from"] == "measured":
                    self._book_measured.add(name)
        self.phase = "garage"
        self.complete = False                    # done with both stints driven (else it was ended early)
        self._f: dict = {}                       # the latest of each number fed (update)
        self._energy_car: bool | None = None     # the car has virtual energy (None: not seen yet)
        self._seen_pit = False                   # the car has been in the pits since the run was started
        self._pit_since = None                   # the session time it was first seen there
        self._was_in_pit = False
        self._plan: dict | None = None
        self._moves = 0                          # the times the stop was moved earlier (and said)
        self._start: dict | None = None          # the load to set in the garage
        self._seen: dict | None = None           # ... and what the car left the pits with (stint 1, as the car read it)
        self._seen2: dict | None = None          # ... and after the stop (stint 2): never written over the first
        self._box_said = False                   # the out-lap check said the lap to box on (else: the plan line)
        self._stop: dict | None = None           # the stop: what to take, then what was made of it
        self._stand: dict | None = None          # stand_check at the stop
        self._pit_fig: dict = {}                 # the pit figures from the stop: name -> {"v", "n", "from"}
        self._visit: dict | None = None          # the pit visit under way
        self._legs: list[dict] = []              # one for each time the car left the pits
        self._done = self._clean = 0             # laps completed in the run, and the clean ones
        self._lap_times: list[float] = []
        self._fuel_used: list[float] = []
        self._energy_used: list[float] = []
        self._both: list[tuple[float, float]] = []   # (fuel used, energy used) on the laps that gave both
        self._wear: list[float] = []
        self._wear_c: list[list[float]] = [[] for _ in raceplan.CORNER_FIGURES]   # each corner's, FL FR RL RR
        self._tyre_seen: str | None = None       # the compound the run was driven on, as the game names it
        self._tyre_list: list[str] | None = None # the compounds the car has, as the game lists them
        self._rules = multipliers(None)          # the session's multipliers the run is driven at (update)
        self._temps: dict[str, list[float]] = {"track_temp_c": [], "air_temp_c": []}   # on the counted laps
        self._ratio: dict | None = None          # fuel_ratio() of the laps so far
        self._fit: dict | None = None            # load_fit() of the stints so far
        self._fit_why: str | None = None
        self._fade_why: str | None = None        # why no fade was kept, when there are laps for one
        self._fig: dict = {}                     # what is measured so far: name -> {"v", "n", "from"}
        self._fed_sig = None
        self._checks: list[dict] = []
        self._note = ""
        self._garage_note = False                # the car went back to the garage instead of stopping
        self._garages = 0                        # ... how many times
        self._start_said: dict | None = None     # the load the start line said
        self._said: set[str] = set()
        self._words: list[tuple[str, str]] = []
        self._base_laps: list | None = None      # the stop laps of the plan last handed out
        self._base_out: tuple | None = None
        self._result: dict | None = None
        self._result_taken = False
        self._measure()

    # -- what the engineer asks ----------------------------------------------------------------------
    @property
    def active(self) -> bool:
        """The run is under way (not done): the practice plans and their box calls stay quiet."""
        return self.phase != "done"

    @property
    def measured_ratio(self) -> float | None:
        """Litres per 1% of energy as this run's own laps measure it (fuel_ratio's "lap": the
        thirstiest of the recent clean laps, the figure plans.build_plans takes as fuel_ratio_lap);
        None before MIN_CLEAN clean laps, and for a car without virtual energy. The engineer keeps it
        for its ordinary ratio calls for the rest of the session."""
        return None if self._ratio is None else self._ratio["lap"]

    def take_words(self) -> list[tuple[str, str]]:
        """The lines to say now: [(key, text)], handed out once."""
        out, self._words = self._words, []
        return out

    def baseline(self) -> dict | None:
        """The plan for Engineer.set_baseline as it stands: the one stop still to make, or None
        (no stop planned, the stop made, or the run done)."""
        if self._plan is None or self.phase not in ("garage", "run1", "box"):
            return None
        start = {k: v for k, v in (self._start or {}).items()
                 if _num(v) is not None and k not in ("full_laps", "margin_laps")}
        return {"key": "datarun", "name": "Practice data run", "shape": "even",
                "stop_laps": [self._plan["stop_lap"]], "new_tyres": [True], "start": start}

    def take_baseline(self) -> tuple | None:
        """(plan,) when the plan to follow changed since it was last taken ((None,): take it away),
        else None. The engineer hands it to set_baseline."""
        out, self._base_out = self._base_out, None
        return out

    def result(self) -> dict | None:
        """Once the run is done: {"game", "track", "car", "cls", "kind", "fig": {name: {"v", "n",
        "from"}}, "temps": {"track_temp_c", "air_temp_c"}, "session": "60" or "90" when the run was
        completed by its plan (session_done), else None} for CarBook.put (which wants the day as
        well), with raceplan.FIGURES' names and "from" "measured" or "game"; the temperatures are
        the mean over the run's counted laps (None when the game gave none), "run": run_id, "tyres":
        {"tyre_name", "tyres"} (tyre_names: the compound the laps were driven on and the car's
        compounds, each only when the game gave it) for CarBook.put's `tyres`. "fig" holds the
        corners' wear too (raceplan.CORNER_FIGURES) when all four were measured. "start": for a
        run driven to the end of its plan, how its first stint was loaded, {"session", "fill" (one
        of START_FILLS), "ratio" (the first stint's ratio as the car read it leaving the pits),
        "ratio2" (the second stint's)}, for CarBook.put's `start`; None otherwise. "rules": the
        session's {"fuel_x", "wear_x"} the run was driven at (None: not known), for CarBook.put's
        `rules`. None while the run is on, and when nothing was measured."""
        if self._result is None:
            return None
        start = self._result.get("start")
        return dict(self._result, fig={k: dict(v) for k, v in self._result["fig"].items()},
                    temps=dict(self._result["temps"]), tyres=dict(self._result["tyres"]),
                    rules=dict(self._result["rules"]),
                    start=None if start is None else dict(start))

    def take_progress(self) -> dict | None:
        """While the run is on: its figures so far for the car book, in result()'s shape with
        "session" None (a run not done is never its practice session), when something was measured
        since they were last taken (a lap with a measured figure, or the stop made); else None. So
        a run cut off with no end (the app killed) has its figures in the book up to its last lap.
        Once the run is done its figures are result()'s."""
        if not self._progress_due or self.phase == "done":
            return None
        self._progress_due = False
        got = self._figures()
        return None if got is None else dict(got, session=None)

    def _figures(self) -> dict | None:
        """The run's figures as they stand, for the car book: result()'s shape with "session" None,
        or None when nothing is measured yet."""
        if not any(v["from"] == "measured" for v in self._fig.values()):
            return None
        return {"game": self.game, "track": self.track, "car": self.car, "cls": self.cls, "kind": self.kind,
                "fig": {k: dict(v) for k, v in self._fig.items()},
                "temps": {k: round(statistics.fmean(v), 1) if v else None for k, v in self._temps.items()},
                "session": None, "run": self.run_id,
                "tyres": tyre_names({"tyre_name": self._tyre_seen, "tyres": self._tyre_list}),
                "rules": dict(self._rules)}

    def take_result(self) -> dict | None:
        """result(), handed out once."""
        if self._result is None or self._result_taken:
            return None
        self._result_taken = True
        return self.result()

    def end(self) -> None:
        """The run is ended now (the driver switched it off, or the session is going): it is done
        with what it has."""
        if self.phase != "done":
            self._finish()

    def state(self) -> dict:
        """state["data_run"]: {"on", "phase", "start": the load to set in the garage, in the game's
        order ({"energy_pct", "energy_laps", "fuel_ratio", "fuel_l", "fuel_laps", "ratio_from",
        "seen": what the car left the pits with}), "stop": the stop ({"lap", "energy_to_pct",
        "energy_laps", "fuel_ratio", "fuel_l", "new_tyres", "made", and once made "still_s",
        "game_s", "fuel_added_l", "energy_added_pct", "seen": what the car read leaving the pits
        after it}) or None, "laps": {"done", "clean", "plan":
        [stint 1, stint 2]}, "checks": [{"key", "label", "state": "measured" / "waiting" / "game" /
        "assumed", "v", "unit", "n", "need"}], "note", "car", "car_known", "session": "60" or "90"
        (None before the first update when no minutes were chosen), "minutes": the minutes chosen
        or None, "session_done": the run was completed by its plan (a "60" not taken out full by
        the driver against her light call),
        "sessions": {"60": date or None,
        "90": date or None}: the practice sessions completed for this car here, as the car book had
        them when the run began and with this one once it is done}. "start" also has "fill":
        "light" (the 60 kind's light start) or "full", "margin_laps" (the light start's margin),
        "fill_why" (a 60 that starts full: why, FULL_START_WORDS or LIGHT_SHORT_WORDS, else None)
        and "how" (START_FILLS: how the car really left, once it has; None before); "stop" has
        "fill": "full" (it fills to 100%). A "seen" load is {"energy_pct", "fuel_l", "fuel_ratio"
        (litres / energy %; None for a car without virtual energy), "set_ratio", "set_from": the
        ratio the driver was given ("said") or the pit menu showed ("menu") as the car left, or None}
        as the car read it leaving the pits. "ratio_on": the ratio the car is on now (this stint's
        "seen"), None before it is read."""
        start = None
        if self._start is not None:
            start = {k: v for k, v in self._start.items() if k != "full_laps"}
            start["seen"] = None if self._seen is None else dict(self._seen)
            start["how"] = self._fill_how() if self._seen is not None else None
        sessions = dict(self._sessions)
        if self.session_done and self.session in SESSIONS and self.day:
            sessions[self.session] = self.day
        stop = None if self._stop is None else dict(self._stop)
        if stop is not None and stop.get("made"):
            stop["seen"] = None if self._seen2 is None else dict(self._seen2)
        on = self._on_ratio()
        return {"on": True, "phase": self.phase, "start": start, "stop": stop,
                "ratio_on": None if on is None else round(on, 2),
                "laps": {"done": self._done, "clean": self._clean,
                         "plan": list(self._plan["laps"]) if self._plan else []},
                "checks": [dict(c) for c in self._checks], "note": self._note,
                "car": self.car, "car_known": self.car_known, "session": self.session,
                "minutes": self.minutes, "session_done": self.session_done, "sessions": sessions}

    # -- the feed ------------------------------------------------------------------------------------
    def update(self, *, laps: int = 0, in_pit: bool = False, in_garage: bool | None = None, entry_seen: bool = True,
               standing: bool | None = None, elapsed_s=None, time_left_s=None, over: bool = False,
               fuel_l=None, energy_pct=None, capacity_l=None, tyre_age=None, tyre_set=None,
               lap_s=None, fuel_per_lap=None, energy_per_lap=None,
               ratio_set=None, ratio_max=None, fuel_item: bool | None = None,
               still_s=None, est_stop_s=None, pit_times: dict | None = None,
               lane_loss_s=None, cold_tyre_s=None, wear_per_lap=None, burn_measured: bool | None = None,
               tyre_name: str | None = None, wear_rates=None, tyre_list=None, speed_kph=None,
               rules: dict | None = None, clock_out: bool = False, at_line: bool = False) -> None:
        """Once every update, with what the engineer has (leave out, or give None for, what it has
        not):

          laps          laps the car has completed
          in_pit        in the pit lane, its box or the garage
          in_garage     in its garage stall (None when the game does not say)
          entry_seen    False when the car is in the pits without having been seen to drive in (put
                        there by the menu: rejoin.entry_seen)
          standing      stood still (under the pit-stop log's speed for it)
          elapsed_s, time_left_s, over      the session clock, and the session is over
          clock_out     the clock has run out and the car is on the lap it was on then, which still
                        counts (practice, qualifying, warm-up: the source's extra["clock_lap"] or
                        ["clock_lap_done"]): no time left, never "no clock" (an hour)
          at_line       with `over`: that lap was finished at the line before the session ended
                        (extra["clock_lap_done"]). A second stint then one lap short of the plan's
                        end was driven to the session's very end: completed by its plan
          fuel_l, energy_pct, capacity_l    in the car now (energy None: a car without it), the tank
          tyre_age, tyre_set                laps on the set fitted, and which set it is (a count)
          lap_s, fuel_per_lap, energy_per_lap   the lap time and burn the engineer plans on
          ratio_set, ratio_max, fuel_item   the pit menu: the fuel ratio set, its top, a fuel item
          still_s       the stop under way: seconds stood still so far (else `standing` is timed)
          est_stop_s    the game's estimate of the time stood still at the next stop, as the pit menu
                        is set now (the last one read before the car stands is the one checked)
          pit_times     the game's own pit figures (the source's extra["pit_times"])
          lane_loss_s, cold_tyre_s, wear_per_lap    measured by the engineer's own trackers, once
                                            they have them: the pit lane, the cold out-lap, the
                                            wear of the fastest-wearing wheel
          burn_measured True: `fuel_per_lap` (and `energy_per_lap`) are this session's own laps,
                        not earlier sessions' (a light start then takes the usual margin; None
                        keeps what was last said, False at first)
          tyre_name     the game's name for the compound on the car ("Medium": pitcalls.tyre_name),
                        for the stop's tyres in the ratio line ("All New Mediums"); None: "All
                        New Tyres". The last one given on the track is kept for the car book.
          wear_rates    the engineer's wear per lap of each corner, [FL, FR, RL, RR] (None for a
                        corner without one yet), for the corners' wear in the car book
          tyre_list     the compounds the car has, as the game lists them (["Medium", "Wet"]),
                        kept for the car book
          speed_kph     the car's speed: the tank is read as the car leaves the pits once it is
                        moving (MOVING_KPH); None: taken as moving
          rules         the session's fuel use and tyre wear multipliers (the source's
                        extra["session_rules"]: multipliers()), for the car book: its figures are
                        kept at 1x. One once known is kept for the run; None: not known (1x)"""
        for key, x in multipliers(rules).items():
            if x is not None:
                self._rules[key] = x
        f = self._f
        for key, v in (("elapsed_s", elapsed_s), ("time_left_s", time_left_s), ("fuel_l", fuel_l),
                       ("energy_pct", energy_pct), ("capacity_l", capacity_l), ("tyre_age", tyre_age),
                       ("tyre_set", tyre_set), ("lap_s", lap_s), ("fuel_per_lap", fuel_per_lap),
                       ("energy_per_lap", energy_per_lap), ("ratio_set", ratio_set), ("ratio_max", ratio_max),
                       ("lane_loss_s", lane_loss_s), ("cold_tyre_s", cold_tyre_s), ("wear_per_lap", wear_per_lap),
                       ("est_stop_s", est_stop_s), ("speed_kph", speed_kph)):
            x = _num(v)
            if x is not None:
                f[key] = x
            elif key in ("fuel_l", "energy_pct", "time_left_s", "tyre_age", "tyre_set", "speed_kph"):
                f.pop(key, None)                 # a reading of now: not kept when it is not given
        if isinstance(fuel_item, bool):
            f["fuel_item"] = fuel_item
        f["clock_out"] = bool(clock_out)
        if isinstance(burn_measured, bool):
            f["burn_measured"] = burn_measured
        name = tyre_name.strip()[:CAR_MAX] if isinstance(tyre_name, str) else ""
        if name:
            f["tyre_name"] = name
            if not in_pit:
                self._tyre_seen = name           # the compound the laps are driven on
        else:
            f.pop("tyre_name", None)             # a reading of now, as the fuel is
        if isinstance(wear_rates, (list, tuple)) and len(wear_rates) == len(raceplan.CORNER_FIGURES):
            f["wear_rates"] = tuple(_pos(r) for r in wear_rates)
        if isinstance(tyre_list, (list, tuple)):
            listed = tyre_names({"tyres": list(tyre_list)}).get("tyres")
            if listed:
                self._tyre_list = listed
        if isinstance(pit_times, dict):
            f["pit_times"] = {k: _pos(pit_times.get(k)) for k in _PIT if _pos(pit_times.get(k)) is not None}
        n = _num(laps)
        f["laps"] = max(0, int(n)) if n is not None else f.get("laps", 0)
        if not self._kind_fixed:
            # No minutes chosen: the kind of run from the game's clock at the run's start (with
            # CLOCK_SLACK_S for the moment since the press). Until a clock is read it is "60", and it
            # is not fixed: a clock read while the car is still in the garage decides it.
            clock = _pos(f.get("time_left_s"))
            self.session = "90" if clock is not None and clock >= NINETY_FROM_S - CLOCK_SLACK_S else "60"
            self._kind_fixed = clock is not None or self.phase != "garage"
        if "energy_pct" in f:
            self._energy_car = True              # (and it stays one when a reading drops out for a moment)
        elif self._energy_car is None and "fuel_l" in f:
            self._energy_car = False
        if self.phase == "done":
            return
        in_pit = bool(in_pit)
        if over:
            # Ended by the clock with the last lap finished at the line (at_line): a second stint one
            # lap short of the plan's end had no more laps to drive (the plan's laps are the clock's
            # forecast, the out-lap slower than it): the end of the plan, as an in-lap on its last lap
            # is (in the pit lane as the session ends, too: the in-lap rule below).
            last = ((bool(at_line) or bool(in_pit)) and self.phase == "run2" and self._plan is not None
                    and f.get("laps", 0) + 1 >= self._plan["end_lap"])
            self._finish(reached=last)
        elif self.phase == "garage":
            self._in_garage(in_pit)
        elif self.phase == "run2":
            if in_pit:
                # In again: the second stint is over. On its last lap (into the pit lane before the
                # line) it is the end of the plan.
                last = self._plan is not None and f.get("laps", 0) + 1 >= self._plan["end_lap"]
                self._finish(reached=last)
            else:
                self._watch_tank()
        elif in_pit:
            self._in_pits(in_garage, entry_seen, standing, still_s)
        else:
            if self._visit is not None:
                self._left_pits()
            if self.phase in ("run1", "box"):
                self._watch_tank()
                self._on_track()
            elif self.phase == "run2":
                self._watch_tank()
        self._was_in_pit = in_pit
        sig = (f.get("capacity_l"), f.get("ratio_max"), f.get("lane_loss_s"), f.get("cold_tyre_s"),
               f.get("wear_per_lap"), f.get("wear_rates"), self.phase)
        if sig != self._fed_sig:
            self._fed_sig = sig
            self._measure()

    def lap(self, *, lap: int | None = None, lap_s=None, clean: bool = False, fuel_l=None, fuel_used_l=None,
            energy_used=None, tyre_age=None, wear=None, track_temp_c=None, air_temp_c=None,
            wear_corners=None) -> None:
        """Once for every lap the car completes, after that update's update(): `lap` the laps
        completed now, `lap_s` its time, `clean` the engineer's own rule for a lap that counts (no
        pit time, not the lap out of the garage), `fuel_l` the fuel on board at the line,
        `fuel_used_l` and `energy_used` what the lap used (None when it was not a whole lap),
        `tyre_age` the laps on the set at the line, `wear` the tread the fastest-wearing wheel lost
        on the lap, `track_temp_c` and `air_temp_c` the temperatures as the game gives them (degrees
        C; None when it does not), `wear_corners` the tread each corner lost on the lap, [FL, FR,
        RL, RR] (None for a corner not counted)."""
        if self.phase not in ("run1", "box", "run2") or not self._legs:
            return
        n = _num(lap)
        if n is not None:
            self._f["laps"] = max(0, int(n))
        leg = self._legs[-1]
        self._done += 1
        leg["laps"] += 1
        t = _ok("lap_s", lap_s)
        if clean and t is not None:
            self._clean += 1
            leg["clean"] += 1
            self._lap_times.append(t)
            used, energy = _pos(fuel_used_l), _pos(energy_used)
            if used is not None:
                self._fuel_used.append(used)
            if energy is not None and self._energy_car:
                self._energy_used.append(energy)
                if used is not None:
                    self._both.append((used, energy))
            if _pos(wear) is not None:
                self._wear.append(_pos(wear))
            if isinstance(wear_corners, (list, tuple)) and len(wear_corners) == len(self._wear_c):
                for got, w in zip(self._wear_c, wear_corners):
                    if _pos(w) is not None:
                        got.append(_pos(w))
            for key, v in (("track_temp_c", track_temp_c), ("air_temp_c", air_temp_c)):
                if _temp(v) is not None:
                    self._temps[key].append(_temp(v))
            age, fuel = _num(tyre_age), _num(fuel_l)
            if fuel is not None and used is not None:
                fuel += used / 2.0               # on board at the middle of the lap
            leg["rows"].append((float(leg["laps"]) if age is None else age, t, fuel))
        self._measure()
        if any(v["from"] == "measured" for v in self._fig.values()):
            self._progress_due = True            # the figures so far, for the car book (take_progress)
        if self._ratio is not None and "datarun_ratio" not in self._said:
            self._say("datarun_ratio", self._ratio_words())
        if self.phase == "run2":
            if self._plan is not None and self._f["laps"] >= self._plan["end_lap"]:
                self._finish(reached=True)       # the end of the plan
            else:
                self._run2_note()
        else:
            self._fit_plan()
            if self._visit is None:              # (on the track: the stop may have been planned, or moved, just now)
                self._run1_note()

    # -- the phases ----------------------------------------------------------------------------------
    def _have(self, name: str, fed: str | None = None) -> float | None:
        """A figure to plan on: what the engineer fed, else the car book's."""
        return _ok(name, self._f.get(fed or name)) or self._book.get(name)

    def _ratio_lap(self) -> float | None:
        """The measured litres per 1% of energy: this run's, else the car book's (never an assumed one)."""
        if self._ratio is not None:
            return self._ratio["lap"]
        return self._book.get("fuel_ratio_lap") if "fuel_ratio_lap" in self._book_measured else None

    def _burn_of(self, name: str) -> float | None:
        """The burn to plan on (fuel_per_lap or energy_per_lap): this session's own laps once the
        engineer has them (burn_measured); before that the car book's MEASURED figure for this car
        when it has one, over what the engineer feeds then (earlier sessions' figures, or the lap in
        progress, which may be well off); else what it feeds, else the book's own."""
        if not self._f.get("burn_measured") and name in self._book_measured:
            return self._book[name]
        return self._have(name)

    def _burn(self) -> tuple[float | None, float | None]:
        return self._burn_of("fuel_per_lap"), (self._burn_of("energy_per_lap") if self._energy_car else None)

    def _seen_now(self) -> dict | None:
        """This stint's load as the car read it leaving the pits: the second stint's once it has
        one, else the first's; None before the car has been read."""
        if self.phase in ("run2", "done") and self._seen2 is not None:
            return self._seen2
        return self._seen

    def _on_ratio(self) -> float | None:
        """The fuel ratio the car is on now: the litres over the energy this stint left the pits
        with, as the car read them (_seen_now). Never the pit menu's or the start load's: None
        until the car has been read (and for a car without virtual energy)."""
        seen = self._seen_now() or {}
        fuel, energy = _pos(seen.get("fuel_l")), _pos(seen.get("energy_pct"))
        if fuel is not None and energy is not None:
            return fuel / energy
        return None

    def _ratio_words(self) -> str:
        """The ratio line (ratio_line): what the car needs (the measured ratio with its margin),
        what it is on (the car's own reading, and what it is not when that is not what he was given
        or what the menu showed), and, with the stop still to come, the ratio to set there (the
        stop's own: fill_load, none for a car set in litres) and its tyres (all four new:
        pitcalls.tyre_words with the game's name for the compound, "All New Tyres" when it is not
        known)."""
        stop_ratio, tyres = None, ""
        if self.phase in ("run1", "box") and not self._no_time():
            from .pitcalls import tyre_words     # (here: pitcalls is not needed to load this module)
            stop_ratio = fill_load(**self._load_args())["fuel_ratio"]
            tyres = tyre_words({"new_tyres": True}, self._f.get("tyre_name"))
        seen = self._seen_now() or {}
        return ratio_line(self._ratio["say"], on=self._on_ratio(), set_ratio=seen.get("set_ratio"),
                          set_from=seen.get("set_from"), stop_ratio=stop_ratio, tyres=tyres)

    # -- the tank as the car leaves the pits ---------------------------------------------------------
    def _watch_tank(self) -> None:
        """Out of the pits, on the stint's out-lap (no lap completed since it left): read the tank
        once the car is moving (_take_seen), and again when the fuel rises by more than RISE_L (the
        game's load put in late, or a reset), the way CrewChief reads Le Mans Ultimate."""
        leg = self._legs[-1] if self._legs else None
        if leg is None or leg["laps"] > 0:
            return
        second = self.phase == "run2"
        got = self._seen2 if second else self._seen
        fuel = _pos(self._f.get("fuel_l"))
        if got is None:
            self._take_seen(second)
        elif fuel is not None and fuel > (got.get("fuel_l") or 0.0) + RISE_L:
            self._take_seen(second, again=True)

    def _take_seen(self, second: bool = False, again: bool = False) -> bool:
        """The stint's load as the car reads it now, when it can be read: out of the pits, moving
        (MOVING_KPH; a speed not given is taken as moving), with fuel in the tank (and energy, for a
        car with virtual energy: a zero is the garage's junk, not a load). Kept as the stint's
        "seen" with the ratio the driver was given or the pit menu showed as he left ("set_ratio",
        "set_from"). The first stint's then plans the stop on what is really in the car (a full
        start planned again from it, a light one only brought forward), and the out-lap check is
        said once ("datarun_seen"); the second stint's is said ("datarun_seen2") only when it is
        not what the stop asked for. False when nothing could be read yet."""
        f = self._f
        fuel, energy = _pos(f.get("fuel_l")), _pos(f.get("energy_pct"))
        speed = _num(f.get("speed_kph"))
        if fuel is None or (self._energy_car and energy is None) or (speed is not None and speed < MOVING_KPH):
            return False
        ratio = fuel / energy if energy is not None else None
        set_ratio, set_from = None, None
        if second:
            set_ratio = _pos((self._stop or {}).get("fuel_ratio"))
            set_from = "said" if set_ratio is not None else None
        else:
            said = self._start_said or {}
            if said.get("ratio_from") == "measured" and _pos(said.get("fuel_ratio")) is not None:
                set_ratio, set_from = _pos(said["fuel_ratio"]), "said"
        if set_ratio is None and _ok("fuel_ratio_lap", f.get("ratio_set")) is not None:
            set_ratio, set_from = _ok("fuel_ratio_lap", f["ratio_set"]), "menu"
        seen = {"energy_pct": None if energy is None else round(energy, 1), "fuel_l": round(fuel, 1),
                "fuel_ratio": None if ratio is None else round(ratio, 2),
                "set_ratio": None if set_ratio is None else round(set_ratio, 2), "set_from": set_from}
        if second:
            self._seen2 = seen
            if not again and ratio is not None and set_ratio is not None and abs(round(ratio, 2) - set_ratio) > SAID_APART:
                self._say("datarun_seen2", seen_words(seen))
            return True
        self._seen = seen
        st = self._start or {}
        if st.get("fill") == "light" and self._fill_how() == "light":
            self._fit_plan()                     # a light start: the stop only ever brought forward
        else:
            # A full start (her call, or the driver's against her light call): the stop planned
            # again on what is really in the car, whichever of the fuel and the energy runs out first.
            reach = self._reach()
            self._plan = run_plan(time_left_s=self._time_left(), lap_s=self._have("lap_s"),
                                  laps_done=f.get("laps", 0), stint_done=0, reach_laps=reach,
                                  reach2_laps=self._full_laps()) or self._plan
            self._work_stop()
            self._emit()
        if not again:
            # (Out again after going back to the garage: its own line, the load may be another.)
            plan = self._plan
            key = "datarun_seen" if not self._garages else f"datarun_seen_g{self._garages + 1}"
            self._box_said = plan is not None
            self._say(key, seen_words(seen, first=self._first_out(), box_lap=plan["stop_lap"] if plan else None))
        self._run1_note()
        return True

    def _first_out(self) -> str | None:
        """Which runs out first on what the car carries now and the burn planned on: "fuel" or
        "energy"; None when the burn is not known (or the car has no virtual energy)."""
        f = self._f
        fpl, epl = self._burn()
        fuel, energy = f.get("fuel_l"), f.get("energy_pct")
        if not (fpl and epl and fuel is not None and energy is not None):
            return None
        return "fuel" if fuel / fpl < energy / epl else "energy"

    def _fill_how(self) -> str:
        """How the first stint was loaded (START_FILLS): "full_called" when Bernie called a full
        start (the 90 kind, or a 60 with FULL_START_WORDS or LIGHT_SHORT_WORDS); "full_driver" when
        she called a light start and the car left the pits heavier than that by more than
        LIGHT_SLACK and no longer light (the energy above 100% less LIGHTER_SHARE, or litres not
        light_enough); else "light"."""
        st = self._start or {}
        if st.get("fill") != "light":
            return "full_called"
        seen = self._seen or {}
        if self._energy_car:
            got, called = _pos(seen.get("energy_pct")), _pos(st.get("energy_pct"))
            heavy = got is not None and called is not None and got > called + LIGHT_SLACK \
                and got > 100.0 * (1.0 - LIGHTER_SHARE) + 1e-9
        else:
            got, called = _pos(seen.get("fuel_l")), _pos(st.get("fuel_l"))
            heavy = got is not None and called is not None and got > called + LIGHT_SLACK \
                and not light_enough({"fuel_l": got}, start_load(**self._load_args()))
        return "full_driver" if heavy else "light"

    def _say(self, key: str, text: str) -> None:
        if key not in self._said:
            self._said.add(key)
            self._words.append((key, text))

    def _emit(self) -> None:
        """Hand the plan to the engineer when its stop lap is not the one last handed out."""
        plan = self.baseline()
        laps = plan["stop_laps"] if plan else None
        if laps != self._base_laps:
            self._base_laps, self._base_out = laps, (plan,)

    def _in_garage(self, in_pit: bool) -> None:
        if in_pit:
            now = self._f.get("elapsed_s")
            if not self._seen_pit:
                self._seen_pit, self._pit_since = True, now
            self._work_garage()
            # The start line, once the load is known: at once for a car that is read in full, else
            # after a short wait for the pit menu (the ratio is read a moment after the car is).
            st = self._start
            read = self._energy_car is not None and self._kind_fixed and (
                st["fuel_ratio"] is not None or st["energy_pct"] is None or self._f.get("fuel_item") is True)
            waited = now is None or self._pit_since is None or now - self._pit_since >= START_WAIT_S
            if (read or (waited and self._energy_car is not None)) and "datarun_start" not in self._said:
                self._kind_fixed = True              # (said: the kind stays the one it names)
                self._say("datarun_start", start_words(st, stop=not self._no_time(), session=self.session))
                self._start_said = dict(st)
            # Why a 60 minute session starts full, when it does (fill_why), before what to do.
            why = f"{st['fill_why']} " if self.session == "60" and st.get("fill") != "light" and st.get("fill_why") else ""
            if self._garage_note:
                self._note = GARAGE_WORDS + " " + why + "Set the car as shown and drive out: the stop is planned again."
            else:
                self._note = why + "Set the car as shown, then drive out."
        elif self._seen_pit and self._was_in_pit:
            self._begin_leg()                    # out of the pits: the first stint
            self.phase = "run1"
            self._kind_fixed = True              # (the kind is the one the car left on)
            if self._run_from is None:
                self._run_from = self._f.get("elapsed_s")    # the chosen session length counts from here
            # What the car carries is read from the car as it leaves (never the pit menu's ratio):
            # now when it can be, else on the out-lap (_watch_tank).
            self._seen = None
            if not self._take_seen():
                self._fit_plan()
            self._run1_note()
        else:
            # Turned on out on the track: the engineer's own calls go on meanwhile (Engineer), and
            # the driver is told once how the run begins.
            self._say("datarun_wait", WAIT_WORDS)
            self._note = "Go to the pits or the garage to start the data run."

    def _time_left(self) -> float | None:
        """The session time left to plan the run on, in seconds: the game's clock (None with no
        clock: session_laps then takes DEFAULT_RUN_S). With a session length chosen (run_s): what is
        left of it since the car first left the pits (all of it before then), or the clock when
        that shows less."""
        clock = _pos(self._f.get("time_left_s"))
        if clock is None and self._f.get("clock_out"):
            clock = 1.0                          # run out, the last lap still on: none left, never "no clock"
        if self.run_s is None:
            return clock
        left = self.run_s
        now = self._f.get("elapsed_s")
        if now is not None and self._run_from is not None:
            left -= max(0.0, now - self._run_from)
        # (At least a second: none left is no laps, never "no clock", which would be an hour.)
        left = max(1.0, left)
        return left if clock is None else min(clock, left)

    def _no_time(self) -> bool:
        """The session is known to be too short for a stop (not: the lap time is not known yet)."""
        lap = self._have("lap_s") or self._median_lap()
        return self._plan is None and lap is not None

    def _load_args(self) -> dict:
        """The figures a load is worked on, as they stand now."""
        f = self._f
        fpl, epl = self._burn()
        return dict(has_energy=bool(self._energy_car), capacity_l=self._have("capacity_l"), fuel_per_lap=fpl,
                    energy_per_lap=epl, ratio_lap=self._ratio_lap(), ratio_set=f.get("ratio_set"),
                    ratio_max=self._have("fuel_ratio_max", "ratio_max"), fuel_item=f.get("fuel_item"))

    def _burn_known(self) -> bool:
        """The burn planned on (_burn) is a measured one: this session's own laps (burn_measured, fed
        by the engineer), or the car book's measured figures for this car (the energy too for a car
        with virtual energy), which _burn then plans on. Anything else (earlier sessions' figures, a
        lap in progress) is not: a first run."""
        if self._f.get("burn_measured"):
            return True
        book = self._book_measured
        return "fuel_per_lap" in book and (not self._energy_car or "energy_per_lap" in book)

    def margin_laps(self) -> float:
        """The light start's margin over the first stint: the margin every fill carries when the
        burn is known (_burn_known), FIRST_RUN_EXTRA_LAPS more when it is not."""
        return STOP_MARGIN_LAPS + (0.0 if self._burn_known() else FIRST_RUN_EXTRA_LAPS)

    def _work_garage(self) -> None:
        """The load to set and the run, from the time left and what is known now. The 90 kind
        starts full; the 60 kind starts on the first stint's laps and a margin (light_load), with
        the first stint cut short when that keeps the load really lighter than full (light_enough),
        or full when that cannot be worked out yet (no lap time or no burn: nothing is guessed,
        FULL_START_WORDS) or the first stint would be shorter than LIGHT_MIN_LAPS
        (LIGHT_SHORT_WORDS). The stop fills to 100% in both."""
        f = self._f
        args = self._load_args()
        full = start_load(**args)
        self._start = dict(full, fill="full", margin_laps=None, fill_why=None)
        lap = self._have("lap_s")
        self._plan = run_plan(time_left_s=self._time_left(), lap_s=lap, laps_done=f.get("laps", 0),
                              reach_laps=full["full_laps"], reach2_laps=full["full_laps"])
        if self.session == "60" and (lap is None or (self._plan is not None and not (
                args["energy_per_lap"] if args["has_energy"] else args["fuel_per_lap"]))):
            self._start["fill_why"] = FULL_START_WORDS       # no lap time or no burn yet: nothing is guessed
        if self.session == "60" and self._plan is not None and self._start["fill_why"] is None:
            # The first stint as planned (about half the session), cut short when that is what keeps
            # the light start really lighter than a full one (light_enough), to LIGHT_MIN_LAPS at the
            # least (or the plan's own, when that is shorter still).
            margin, light, laps = self.margin_laps(), None, self._plan["laps"][0]
            for laps in range(laps, min(laps, LIGHT_MIN_LAPS) - 1, -1):
                got = light_load(stint_laps=laps, margin_laps=margin, **args)
                if got is not None and light_enough(got, full):
                    light = got
                    break
            if light is None:
                self._start["fill_why"] = LIGHT_SHORT_WORDS          # it starts full, and says why
            else:
                self._start = dict(light, fill_why=None)
                if laps < self._plan["laps"][0]:
                    self._plan = run_plan(time_left_s=self._time_left(), lap_s=lap, laps_done=f.get("laps", 0),
                                          reach_laps=laps + FULL_LOAD_SPARE_LAPS, reach2_laps=full["full_laps"])
                if light["full_laps"] is not None and light["full_laps"] < self._plan["laps"][0] + FULL_LOAD_SPARE_LAPS:
                    # (A ratio from the menu too low for the energy: the stop where the fuel lasts to.)
                    self._plan = run_plan(time_left_s=self._time_left(), lap_s=self._have("lap_s"),
                                          laps_done=f.get("laps", 0), reach_laps=light["full_laps"],
                                          reach2_laps=full["full_laps"])
        self._work_stop()
        self._emit()

    def _work_stop(self) -> None:
        """What the stop takes, from the plan and the figures as they stand: four new tyres and a
        fill to 100% (fill_load), in both kinds of run."""
        if self._stop is not None and self._stop.get("made"):
            return
        if self._plan is None:
            self._stop = None
            return
        take = fill_load(**self._load_args())
        self._stop = dict(take, lap=self._plan["stop_lap"], made=False)

    def _full_laps(self) -> float | None:
        """The laps a fill to 100% lasts, on the figures as they stand (None when not known)."""
        return start_load(**self._load_args())["full_laps"]

    def _begin_leg(self) -> None:
        f = self._f
        self._legs.append({"from": f.get("laps", 0), "laps": 0, "clean": 0, "rows": [],
                           "fuel": f.get("fuel_l"), "energy": f.get("energy_pct")})

    def _reach(self) -> float | None:
        """The laps the car goes on what it carries now (None when the burn is not known)."""
        f = self._f
        fpl, epl = self._burn()
        fuel, energy = f.get("fuel_l"), f.get("energy_pct")
        got = [x for x in (fuel / fpl if fuel is not None and fpl else None,
                           energy / epl if energy is not None and epl else None) if x is not None]
        return min(got) if got else None

    def _fit_plan(self, missed: bool = False) -> None:
        """The first stint under way: plan the stop when there is none yet (no lap time was known
        in the garage) or its lap went by, and bring it forward when the car does not reach it on
        what it carries (a light start on a burn that turns out higher, a load set lighter than
        asked): that move is said (MOVED_WORDS), so a light start never runs dry. A stop that still
        fits stays where it is. The second stint is never planned longer than a fill to 100%
        lasts."""
        f = self._f
        laps = f.get("laps", 0)
        leg = self._legs[-1]
        done = max(0, laps - leg["from"])
        reach = self._reach()
        full = self._full_laps()
        first_plan = self._plan is None and not missed
        if self._plan is None or missed:
            self._plan = run_plan(time_left_s=self._time_left(), lap_s=self._have("lap_s"), laps_done=laps,
                                  stint_done=done, reach_laps=None if reach is None else done + reach,
                                  reach2_laps=full)
            if missed and self._plan is not None and self._plan["stop_lap"] <= laps + 1 \
                    and self._plan["laps"][1] > 1 and (reach is None or reach >= 2.0 + FULL_LOAD_SPARE_LAPS):
                # Not on the lap the car is on when it goes further: the call needs a lap's notice.
                p = self._plan
                p.update(laps=[p["laps"][0] + 1, p["laps"][1] - 1], stop_lap=p["stop_lap"] + 1)
        else:
            p = self._plan
            if reach is not None:
                last = laps + max(1, math.floor(reach - FULL_LOAD_SPARE_LAPS + 1e-9))     # the last lap it can box on
                if p["stop_lap"] > last:
                    was, cut = p["stop_lap"], p["stop_lap"] - last
                    p.update(laps=[p["laps"][0] - cut, p["laps"][1]], stop_lap=last, end_lap=p["end_lap"] - cut)
                    self._moved(last, was)
            if full is not None:
                most = max(1, math.floor(full - FULL_LOAD_SPARE_LAPS + 1e-9))
                if p["laps"][1] > most:
                    p.update(laps=[p["laps"][0], most], end_lap=p["stop_lap"] + most)
        self._work_stop()
        seen_key = "datarun_seen" if not self._garages else f"datarun_seen_g{self._garages + 1}"
        if first_plan and self._plan is not None and not self._box_said and seen_key in self._said \
                and self.phase in ("run1", "box"):
            # The out-lap check could not say the lap to box on yet (no lap time or burn then): said
            # once the stop is planned, on what the car carries and whichever runs out first.
            self._box_said = True
            key = "datarun_plan" if not self._garages else f"datarun_plan_g{self._garages + 1}"
            first = self._first_out()
            self._say(key, " ".join(([FIRST_WORDS.format(what=first)] if first else [])
                                    + [BOX_AT_WORDS.format(lap=self._plan["stop_lap"])]))
        self._emit()

    def _moved(self, lap: int, was: int) -> None:
        """The stop was brought forward to `lap` from `was`: said, each move once."""
        f = self._f
        fpl, epl = self._burn()
        by_fuel = f.get("fuel_l") / fpl if f.get("fuel_l") is not None and fpl else None
        by_energy = f.get("energy_pct") / epl if f.get("energy_pct") is not None and epl else None
        what = "energy" if by_energy is not None and (by_fuel is None or by_energy <= by_fuel) else "fuel"
        self._moves += 1
        key = "datarun_moved" if self._moves == 1 else f"datarun_moved{self._moves}"
        self._say(key, MOVED_WORDS.format(lap=lap, what=what, was=was))

    def _on_track(self) -> None:
        laps = self._f.get("laps", 0)
        if self._plan is not None and laps + 1 > self._plan["stop_lap"]:
            self._fit_plan(missed=True)          # the lap of the stop went by
        self.phase = "box" if self._plan is not None and laps + 1 >= self._plan["stop_lap"] else "run1"
        self._run1_note()

    def _run1_note(self) -> None:
        if self._plan is None:
            self._note = ("Not enough time for a stop: the run measures what it can." if self._no_time()
                          else "Stint 1 of 2. The stop is planned once a lap time is known.")
        elif self.phase == "box":
            self._note = "Box this lap: the data run's stop."
        else:
            self._note = f"Stint 1 of 2. Box at the end of lap {self._plan['stop_lap']}."

    def _run2_note(self) -> None:
        left = max(0, self._plan["end_lap"] - self._f.get("laps", 0)) if self._plan else 0
        self._note = f"Stint 2 of 2. {_laps(left)} to go."

    def _in_pits(self, in_garage, entry_seen, standing, still_s) -> None:
        """In the pit lane in the first stint: the stop, unless it turns out to be the garage."""
        f = self._f
        if self._visit is None:
            self._visit = {"lap": f.get("laps", 0) + 1, "fuel": f.get("fuel_l"), "energy": f.get("energy_pct"),
                           "age": f.get("tyre_age"), "set": f.get("tyre_set"), "still": 0.0,
                           "est": _pos(f.get("est_stop_s")),
                           "t": f.get("elapsed_s")}
            self.phase = "box"
            self._note = "In the pits: the data run's stop."
        v = self._visit
        if v.get("closed"):
            return
        if in_garage is True or entry_seen is False:
            # Serviced in its box before it went to the garage: the stop was made, and counts (by
            # what had gone in before the garage, which may change the load again by itself).
            if entry_seen is not False and v["still"] > 0.0 and v.get("was") and v["was"][0]:
                v["closed"] = True
            else:
                self._garage_return()
            return
        v["was"] = self._served(v)
        now, was = f.get("elapsed_s"), v["t"]
        if _pos(still_s) is not None:
            v["still"] = max(v["still"], _pos(still_s))
        elif standing and now is not None and was is not None and now > was:
            v["still"] += min(1.0, now - was)    # (a step is counted as a second at most, as the pit-stop log does)
        v["t"] = now
        if _pos(f.get("est_stop_s")) is not None and v["still"] <= 0.0:
            v["est"] = _pos(f["est_stop_s"])     # the game's estimate as last read before the car stood

    def _garage_return(self) -> None:
        """The car went back to the garage by the menu instead of making the stop: nothing was
        measured by it. The stop is planned again from where the session is, or the run ends with
        what it has when there is no time left for one."""
        self._visit = None
        self._garage_note = True
        self._garages += 1
        key = "datarun_garage" if self._garages == 1 else f"datarun_garage{self._garages}"
        f = self._f
        self._plan = None
        self._stop = None
        left = session_laps(self._time_left(), self._have("lap_s") or self._median_lap())
        if left is not None and left < MIN_PLAN_LAPS:
            self._say(key, GARAGE_WORDS)
            self._finish()
            return
        self.phase = "garage"
        self._seen_pit = True
        self._work_garage()
        # The load to set is worked out again (the ratio may be measured by now): said with the line
        # when it is not the one said before, so the driver does not set the old one.
        st, was = self._start or {}, self._start_said or {}
        # (Compared as said: a ratio that is only the pit menu's is not said, so its change is not new.)
        new = load_words(st) != load_words(was) if st.get("ratio_from") == "menu" or was.get("ratio_from") == "menu" \
            else any(_said_as(k, st.get(k)) != _said_as(k, was.get(k)) for k in ("energy_pct", "fuel_ratio", "fuel_l"))
        words = load_words(st) if new else ""
        self._say(key, f"{GARAGE_WORDS} {words}".strip())
        if words:
            self._start_said = dict(st)
        self._note = GARAGE_WORDS + " Set the car as shown and drive out: the stop is planned again."

    def _served(self, v: dict) -> tuple[bool, bool, float | None, float | None]:
        """What the pit visit has done to the car so far: (it was serviced, a new set went on, the
        litres that went in, the energy that went in)."""
        f = self._f
        fuel, energy = f.get("fuel_l"), f.get("energy_pct")
        added = None if fuel is None or v["fuel"] is None else fuel - v["fuel"]
        e_added = None if energy is None or v["energy"] is None else energy - v["energy"]
        age, tyre_set = f.get("tyre_age"), f.get("tyre_set")
        new = (tyre_set is not None and v["set"] is not None and tyre_set != v["set"]) or \
              (age is not None and v["age"] is not None and age < v["age"])
        return bool(new or (added or 0.0) > SERVED or (e_added or 0.0) > SERVED), bool(new), added, e_added

    def _left_pits(self) -> None:
        """Out of the pit lane in the first stint: the stop is made when the car was serviced (fuel
        or energy went in, or a new set went on); a drive through the lane is not the stop."""
        f = self._f
        v, self._visit = self._visit, None
        served, new, added, e_added = v["was"] if v.get("closed") else self._served(v)
        if not served:
            self._note = "Nothing went on or in: that was not the stop."
            return
        laps = f.get("laps", 0)
        planned = dict(self._stop or {"new_tyres": True})
        est = v["est"]
        if est is None:
            est = stand_estimate(f.get("pit_times"), add_l=max(0.0, added or 0.0),
                                 energy_added_pct=max(0.0, e_added or 0.0), new_tyres=new)
        self._stand = stand_check(v["still"], est)
        self._pit_fig = {}
        times = f.get("pit_times") or {}
        if self._stand is not None and self._stand["game_s"] is not None:
            # The game's own figures, checked against the stand: kept as the game's when it was
            # right, else scaled so that the same sum gives the stand measured (which part of the
            # stop was out cannot be told from one stop).
            k, src = self._stand["scale"], self._stand["from"]
            for name, v0 in times.items():
                x = v0 / k if name in ("refuel_l_per_s", "energy_pct_per_s") else v0 * k
                if _ok(name, x) is not None:
                    self._pit_fig[name] = {"v": _ok(name, x), "n": 1 if src == "measured" else None, "from": src}
        self._stop = dict(planned, made=True, lap=v["lap"], new_tyres=bool(new),
                          still_s=None if self._stand is None else round(self._stand["still_s"], 1),
                          game_s=None if self._stand is None or self._stand["game_s"] is None
                          else round(self._stand["game_s"], 1),
                          fuel_added_l=None if added is None else round(max(0.0, added), 1),
                          energy_added_pct=None if e_added is None else round(max(0.0, e_added), 1))
        self._seen2 = None                       # (read from the car on the out-lap: _watch_tank)
        self._begin_leg()
        self.phase = "run2"
        # The second stint: as planned, but no longer than the session and the load now allow.
        stint2 = self._plan["laps"][1] if self._plan else None
        left = session_laps(self._time_left(), self._have("lap_s") or self._median_lap())
        if left is not None:
            left += STOP_LAPS                    # the stop is behind: its lap is free again
            stint2 = left if stint2 is None else min(stint2, left)
        reach = self._reach()
        if reach is not None and stint2 is not None:
            stint2 = min(stint2, max(1, math.floor(reach - FULL_LOAD_SPARE_LAPS + 1e-9)))
        stint2 = max(1, stint2 if stint2 is not None else STINT_MIN_LAPS)
        self._plan = {"laps": [self._legs[-2]["laps"], stint2], "stop_lap": v["lap"], "end_lap": laps + stint2,
                      "session_laps": left}
        self._emit()                             # (the stop is made: the plan is taken away)
        self._run2_note()
        # The stop's figures, for the car book at once (update() works them out again before the
        # engineer takes them: the phase changed).
        self._progress_due = True

    def _median_lap(self) -> float | None:
        return statistics.median(self._lap_times) if self._lap_times else None

    def _finish(self, reached: bool = False) -> None:
        """Done, with what the run has: the figures for the car book, the last call, the plan taken
        away. The run is complete when the stop was made and the second stint was driven to the end
        of the plan (`reached`) or has the clean laps the fits need; else it was ended early. It
        counts as its practice session (session_done: "60" or "90" in the car book) only when it
        was completed by its plan: the stop made and the second stint driven to the plan's end,
        not stopped early and not cut short by the session's end. A "60" that started full counts
        when Bernie called the full start (nothing known yet for a light start, or a light start
        too short: "full_called"); one the driver took out full against her light call
        ("full_driver") does not, unless it measured the lap time per litre all the same, and the
        end line says why (SIXTY_FULL_WORDS). Starting on a lower ratio than the car needs is still
        a run: the stop only comes sooner. The result keeps how the first stint was loaded and both
        stints' ratios as the car read them ("start", for the car book's "starts")."""
        self._visit = None
        stop_made = bool(self._stop and self._stop.get("made"))
        self.complete = stop_made and len(self._legs) >= 2 and (reached or self._legs[-1]["clean"] >= MIN_CLEAN)
        self.phase = "done"
        self._measure()
        measured = {k: v for k, v in self._fig.items() if v["from"] == "measured"}
        driven = bool(stop_made and len(self._legs) >= 2 and reached and self.session in SESSIONS)
        how = self._fill_how()
        self.session_done = driven and (self.session != "60" or how != "full_driver" or "fuel_s_per_l" in measured)
        got = self._figures()
        start = None
        if driven:
            start = {"session": self.session, "fill": how, "ratio": (self._seen or {}).get("fuel_ratio"),
                     "ratio2": (self._seen2 or {}).get("fuel_ratio")}
        self._result = None if not measured or got is None else dict(
            got, session=self.session if self.session_done else None, start=start)
        self._progress_due = False
        names = []
        for key, word in _SAID:
            if key in measured:
                names.append(f"{word} {self._ratio['say']:.2f}" if key == "fuel_ratio_lap" and self._ratio else word)
        if not names:
            told = NOT_STARTED_WORDS if not self._legs else "Nothing could be measured: not enough clean laps."
        else:
            told = "Measured " + (names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]) + "."
        said = told
        if self._result is not None and book_key(self.game, self.track, self.car, self.kind) is not None:
            # Which practice sessions this car still needs here (the car book's, with this one).
            sessions = dict(self._sessions)
            if self.session_done:
                sessions[self.session] = self.day or "done"
            elif driven and self.session == "60":
                told = f"{told} {SIXTY_FULL_WORDS}"
            # Ended early: what it measured is kept all the same (said; the screen's note says
            # what became of the write itself: Engineer._run_state).
            kept = f" {KEPT_WORDS}" if self.keeps and not self.complete else ""
            said = f"{told}{kept} {sessions_words(sessions)}"
            told = f"{told} {sessions_words(sessions)}"
        head = DONE_WORDS if self.complete else ENDED_WORDS
        self._say("datarun_done", f"{head} {said}")
        self._note = f"{head} {told}"
        self._base_laps, self._base_out = None, (None,)

    # -- what is measured ----------------------------------------------------------------------------
    def _measure(self) -> None:
        """Work out again what the laps and the stop have measured so far (once a lap, and when a
        figure the engineer feeds changes), and the checklist from it."""
        f = self._f
        fig: dict = {}

        def put(name: str, v, n, src: str = "measured") -> None:
            x = _ok(name, v)
            if x is not None:
                fig[name] = {"v": x, "n": n, "from": src}

        if len(self._lap_times) >= MIN_CLEAN:
            put("lap_s", statistics.median(self._lap_times), len(self._lap_times))
        if len(self._fuel_used) >= MIN_CLEAN:
            put("fuel_per_lap", statistics.median(self._fuel_used), len(self._fuel_used))
        if self._energy_car and len(self._energy_used) >= MIN_CLEAN:
            put("energy_per_lap", statistics.median(self._energy_used), len(self._energy_used))
        cap, top = f.get("capacity_l"), f.get("ratio_max")
        self._ratio = fuel_ratio(self._both, capacity_l=cap or self._book.get("capacity_l"),
                                 ratio_max=top or self._book.get("fuel_ratio_max")) if self._energy_car else None
        if self._ratio is not None:
            put("fuel_ratio_lap", self._ratio["lap"], self._ratio["n"])
        if self._clean >= WEAR_MIN_LAPS and (f.get("wear_per_lap") or len(self._wear) >= WEAR_MIN_LAPS):
            put("wear_per_lap", f.get("wear_per_lap") or statistics.median(self._wear), len(self._wear) or self._clean)
        if self._clean >= WEAR_MIN_LAPS:
            # Each corner: the engineer's rate for it, else the median of its own counted laps. All
            # four or none (CarBook.put keeps them only together).
            rates = f.get("wear_rates") or (None,) * len(self._wear_c)
            got = [(r, len(w) or self._clean) if r else (statistics.median(w), len(w)) if len(w) >= WEAR_MIN_LAPS
                   else (None, 0) for r, w in zip(rates, self._wear_c)]
            if all(_ok(name, v) is not None for name, (v, _) in zip(raceplan.CORNER_FIGURES, got)):
                for name, (v, n) in zip(raceplan.CORNER_FIGURES, got):
                    put(name, v, n)
        stints = [leg["rows"] for leg in self._legs]
        self._fit, self._fit_why = load_fit(stints)
        self._fade_why = None
        fpl = fig["fuel_per_lap"]["v"] if "fuel_per_lap" in fig else None
        fit = self._fit
        if fit is not None:
            # Kept only when the laps pin it down (FUEL_SE_SHARE, FADE_SE_SHARE): else it is left
            # to the assumed figure, and the checklist says why.
            c, c_se = fit["fuel_s_per_l"], fit["fuel_se"]
            if c_se <= max(FUEL_SE_MIN, FUEL_SE_SHARE * min(c, FUEL_SE_OF)):
                put("fuel_s_per_l", c, fit["n"])
            else:
                self._fit_why = (f"The laps gave {c:.3f} seconds a litre, give or take {c_se:.3f}: "
                                 "too unsure to keep.")
            fade, fade_se = fit["fade_s_per_lap"], fit["fade_se"]
            if fade is not None and fade_se <= max(FADE_SE_MIN, FADE_SE_SHARE * fade):
                put("fade_s_per_lap", fade, fit["n"])
            elif fade is not None:
                self._fade_why = (f"The laps gave {fade:.3f} seconds a lap of tyre age, give or take "
                                  f"{fade_se:.3f}: too unsure to keep.")
        elif "fuel_s_per_l" in self._book_measured:
            # No fit over two stints: each set on its own (undercut.fit_fade), with the fuel's effect
            # taken off at the lap time per litre an earlier run measured for this car. (Never at an
            # assumed one: within a stint the fuel falls as the tyres age, so a wrong figure for the
            # fuel is a wrong fade, by that error times the burn.) The sets together by their laps.
            c = self._book["fuel_s_per_l"]
            got = [x for x in (uc.fit_fade(rows, c, fpl) for rows in stints) if x is not None]
            if got:
                n = sum(x["laps"] for x in got)
                fade = sum(x["s_per_lap"] * x["laps"] for x in got) / n
                fade_se = math.sqrt(sum((x["se"] * x["laps"]) ** 2 for x in got)) / n
                if fade >= 0.0 and fade_se <= max(FADE_SE_MIN, FADE_SE_SHARE * fade):
                    put("fade_s_per_lap", fade, n)
                else:
                    self._fade_why = (f"The laps gave {fade:.3f} seconds a lap of tyre age, give or take "
                                      f"{fade_se:.3f}: too unsure to keep.")
        else:
            self._fade_why = "Needs both stints for the lap time per litre, or a car book figure for it."
        made = self._stop if self._stop and self._stop.get("made") else None
        if made is not None:
            if made.get("new_tyres"):
                put("cold_tyre_s", f.get("cold_tyre_s"), 1)
            put("pit_lane_loss_s", f.get("lane_loss_s"), 1)
            fig.update({k: dict(v) for k, v in self._pit_fig.items() if k not in fig})
        put("capacity_l", cap, None, "game")
        if self._energy_car:
            put("fuel_ratio_max", top, None, "game")
        self._fig = fig
        self._checks = self._checklist()

    def _checklist(self) -> list[dict]:
        out = []
        over = self.phase == "done"
        made = self._stop if self._stop and self._stop.get("made") else None
        for key, label, unit, need in CHECKS:
            if key in _ENERGY_ONLY and self._energy_car is False:
                continue
            row = {"key": key, "label": label, "state": "assumed" if over else "waiting", "v": None,
                   "unit": unit, "n": None, "need": need}
            got = self._fig.get(key)
            if key == "stand":
                s = self._stand
                if s is not None:
                    row.update(state=s["from"], v=round(s["still_s"], 1), n=1)
                    if s["game_s"] is None:
                        row["need"] = "The game gave no estimate to check it against."
                    elif s["replace"]:
                        row["need"] = (f"The game said {s['game_s']:.1f} s: more than {STAND_APART_S:.0f} s out, "
                                       "so the time measured is used for this car.")
                    else:
                        row["need"] = f"The game said {s['game_s']:.1f} s: it agrees."
            elif got is not None:
                # (The ratio shown is the one to set, with its margin: the one Bernie says. The car
                # book keeps the lap's own, and the margin is added again when it is used.)
                v = self._ratio["say"] if key == "fuel_ratio_lap" and self._ratio else got["v"]
                row.update(state=got["from"], v=round(v, _DECIMALS.get(key, 2)), n=got["n"])
            elif key == "fuel_s_per_l" and self._fit_why and (over or (made is not None
                                                                         and self._legs[-1]["clean"] >= MIN_CLEAN)):
                row.update(state="assumed", need=self._fit_why)
            elif key == "fade_s_per_lap" and self._fade_why and over:
                row.update(state="assumed", need=self._fade_why)
            elif key == "cold_tyre_s" and made is not None and not made.get("new_tyres"):
                row.update(state="assumed", need="The stop kept the tyres: not measured.")
            out.append(row)
        return out
