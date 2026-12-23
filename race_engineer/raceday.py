"""The Race Day Brief's plans: Plan A, B and C for one race, worked out before the race from the car
book and the race rules, and the checker every change the driver makes goes through.

Nothing here needs the server or a game: it reads a car book entry (datarun.read_book, which never
writes) and the race rules the driver checked, and gives plain dicts. The sums are raceplan's and
plans.fixed_plan's, the same ones the race itself uses, so a fill on a card is the fill the race
calls.

The three plans. Each letter always means the same kind of strategy:

  A  Fewest stops            full stints, the fewest stops inside the tyre wear limit: the quickest
                             of raceplan's "long_first" and "even" layouts (each also with no stint
                             longer than a set lasts) that passes every check, with the fewest
                             stops the fuel needs, or one or two more when the tyres need them
  B  Short first             a light start and an early first stop, then full stints ("short_first"),
                             with A's stops (more when that does not pass)
  C  Extra stop / tyre saver one stop more than A: raceplan's tyre-life layout when it has that
                             many stops, else the even layout
  A plan that passes no check with any stops in range is shown with its reasons (red).

A race the car runs without a stop has Plan A only. When two plans come out the same (the same box
laps and the same tyres) the later one says "No different strategy for this race" in place of a
copy. The quickest plan that passes every check is the recommended one.

Every plan gives the start and each stop in the game's order: virtual energy %, the laps beside it,
the fuel ratio, the litres you should see; then the estimated tread LEFT on each corner when you box
(the worst tyre's only, labelled so, for a car book entry from before the corners were kept), then
the tyres changed in the fixed wording; and the tread left at the flag. Every tyre figure shown or
said is % left, a new tyre 100%, as the game shows tread ("Tyres left: FL 59%  FR 57%  RL 70%  RR
69%"); the sums keep % worn inside ("wear") and tyreleft.py turns it at the last moment ("left").
A car on litres only has the litres and their laps in place of the energy and ratio.

The tyres at each stop are planned from the practice wear of each corner (the owner's decision 5):
all four ("All New Mediums"), the fronts ("Front Mediums. Keep Rears."), the rears, one side ("Left
Mediums. Keep Rights."), one tyre ("Just Front Left.") or none ("Keep These Tyres"). Never three
tyres, never two across a diagonal. The rule (_pick): at each stop the fewest new tyres that keep
every corner above the wear limit (TYRE_LIMIT_PCT: 25% left) to the next stop or the
flag, the race EXTRA_LAPS longer, with the tyres there are, unless more cost no time:
  - with room, in every stint: every corner is planned to last to the flag with the race EXTRA_LAPS
    longer, and to every stop with STOP_ROOM_LAPS more (the same 2 laps: the stop that many laps
    late), so no tyre is planned down to the limit at a stop either. Where that room cannot be had
    (the sets are short) the tyres are chosen to the stop itself, and the check says so (red). In
    the race (race_corners) the tread is measured, not estimated: no room past the next stop there;
  - the box time: four tyres take the car book's tyre change time (the practice data run's own stop,
    else the assumed 18 s); one or two take the two-tyre time the pit-time learning measured
    (pitbook.py's stand book, `tyre_times`) where there is one, else the same as four. A change at a
    stop costs its box time once, and each new tyre a quarter of the cold out-lap;
  - the pace: a worn tyre's fade counts only when the practice data run measured the fade (the
    assumed fade is no data to fit tyres on), and then fresher tyres are fitted only when they are
    meaningfully quicker: every new tyre must gain TYRE_WORTH_S (PACE_GAIN_S for two) on track or in
    the box, else it is kept, so fewer tyres break every tie and save tyre sets.
It is found for every combination at once, not by trying them all (see _pick). A race with more than
PARTIAL_MAX_STOPS stops is planned with all four or none at each stop. Tyre sets are counted as LMU
counts them, four tyres a set: a stop with two new tyres uses half a set. Every stop says why in one
short line (its "why", _why), the tyres as % left: "Rears 70% left: kept, 52% left at the flag",
"Rears 50% left: new, 19% left at the flag if kept", "All four kept, front right 43% left at lap 18",
with ", new 4 s quicker" where fresher tyres would be.

Where a stop that changes tyres goes (_place): the fuel gives the laps a stop can be on; the tyres
then place it there so the sets do even stints (the old and the new set of each corner changed
there worn as alike as can be: near half distance for one stop), not as late as the fuel allows
with a new set for the last few laps. Only when the practice measured the fade, and another lap
is PLACE_GAIN_S quicker counting that fade (and still passes every check, the room too), is the
stop put there instead. Each stop so placed says it in one short line ("placed", one for each stop,
"" for the others): "Lap 13: both front sets do 13 to 14 laps" (sets with different laps behind
them each said: "Lap 42: front sets do 21 laps, rear sets do 42 to 43 laps"), or "Lap 20: 6 s
quicker than lap 13, counting the tyre fade". The window stays every lap the plan works on. Plan B's short first
stop is its own idea and stays where it is; its later stops are placed. Plan C's stops all stay:
its even stints are its own idea (KEEP_ALL). A plan the driver changes (check) is worked as it is:
its stops are where the driver put them.

The stop counts looked at (_counts): the fewest the fuel needs to MORE_STOPS more; and where the
room makes the tyres need more stops than that (a long race: every set of the corner that wears
most lasts its laps to the limit less STOP_ROOM_LAPS, _tyre_fewest), the fewest the tyres allow to
MORE_STOPS more. The checker's "at most" follows (_needed).

The flag line says which tyres are new since the last stop, as % left ("text"): "Flag: new fronts
FL 92% FR 91% · rears RL 61% RR 55%", "Flag: all four new FL 92% ...", "Flag: tyres left FL 59%
..." (none new, or no stop).

The checks, after every change (check): every stop reached with the reserve and the slack raceplan
plans every stint with, counting the formation laps; the race 2 laps longer (raceplan.EXTRA_LAPS)
still reached, and its last stint still inside the wear limit; no corner past the limit at a stop
or at the flag, nor at a stop made STOP_ROOM_LAPS late ("Front right 19% left at box lap 24 if you
box 2 laps late: limit 25% left."); no more new tyres than the sets give; no stop before lap 3 or on the last lap; from
the fewest stops the fuel needs to MORE_STOPS more than the fewest a plan passes with. A change that does not work says why in one
line ("Lap 21 is too far on 50% energy: latest lap is 19.", "Front right 19% left at the flag:
limit 25% left."). A tyre choice is never swapped for another: a choice that does not work is
refused and said.

Each stop also has its window: the earliest and latest box lap the plan works with that stop alone
moved, the start load held as planned. And an "if wet" fill (decision 4): the energy, ratio and
litres for All New Wets at that stop, worked on the car book's wet figures when there are some (a
plan made from wet practice: its own), else on the dry burn and the dry lap time slowed by
WET_LAP_FACTOR, and then marked "estimate". In a timed race slower wet laps mean fewer laps, never
more. No wet fill for a car without wets. It is shown under each stop (wet_text: "If wet: Energy 55%
· 11 laps · Ratio 0.92 · 50 L (estimate)") on the dialog's strategy lines, in a saved plan's brief
(Main's RACE BRIEF card) and, for the first stop, once at the end of Bernie's spoken brief.

The game's forecast (Le Mans Ultimate's race forecast, when the game gives one: weather.py) marks the
stints that may need wets, so not every stop reads the same "if wet": the start and each stop get
"rain" ({"pct", "from_lap"}: the highest chance of rain forecast in the stint that follows, at or
above weather.FORECAST_MARK_PCT; None else), and a marked stop's fill reads "Forecast rain 40% from
lap 18. If wet: Energy 55% ..." (wet_text). The plans themselves never change for it: the fills, the
stops and the tyres are the same with or without a forecast, and it is never a tyre call. A plan's
place in the race is its laps (a point at half distance is half the race's laps in), so a lap race
has it as well as a race to time, and before the race the points are placed from the race's own
start. No forecast (no game, iRacing, an answer that does not read): nothing is marked and nothing
is said.

Multipliers: the car book keeps the practice burn and wear at 1x, each with the multiplier it was
driven at (datarun.py and raceplan.at_rules: the idea is CrewChief's), so the race's tyre wear and
fuel multipliers are the race's own: a race at 2x is set at 2x, whatever the practice ran at. A
figure from before the multipliers were kept (or one the game gave no multiplier for) is taken as
1x. The rules are filled from the game's session settings when Le Mans Ultimate is running in the
race's session, else from what the practice was driven at (schedule.race_rules), and the driver
can change them. The wear multiplier scales each corner's wear; the fuel multiplier scales the burn,
fuel and energy alike (the fuel ratio is unchanged). The plan's "fig" is the figures with both
already in, so a plan kept from here needs no multiplier in the race.

No plan counts on a cheap stop: Le Mans Ultimate has no safety car and no working full-course
yellow, and every stop is planned at racing speed.

Standard library only. Pure sums: no clock, no files, no network, nothing of the engineer.
"""
from __future__ import annotations

import math
from dataclasses import replace
from functools import lru_cache

from . import plans, raceplan, tyreleft
from . import weather as wx

LETTERS = ("A", "B", "C")
PLAN_NAMES = {"A": "Fewest stops", "B": "Short first", "C": "Extra stop / tyre saver"}
SAME_WORDS = "No different strategy for this race"
WHEELS = ("FL", "FR", "RL", "RR")
WHEEL_WORDS = {"FL": "Front left", "FR": "Front right", "RL": "Rear left", "RR": "Rear right"}
# The tyre changes a stop may have: none, all four, an axle, a side, one tyre. Never three, never a
# diagonal (they are not in the driver's wording).
OPTIONS = ((), ("FL", "FR", "RL", "RR"), ("FL", "FR"), ("RL", "RR"), ("FL", "RL"), ("FR", "RR"),
           ("FL",), ("FR",), ("RL",), ("RR",))
_ALLOWED = {frozenset(o) for o in OPTIONS}
PARTIAL_MAX_STOPS = 5      # more stops than this: all four or none at each stop (the sums stay quick)
STOP_ROOM_LAPS = raceplan.EXTRA_LAPS   # every corner is planned to last this many laps past every stop (the room the flag has)
PLACE_GAIN_S = 5.0         # a tyre stop goes where the sets do even stints unless another lap is this much quicker (measured fade)
KEEP_ALL = 1 << 20         # _place's `fixed` for Plan C: every stop stays (its stints are even: its own idea)
PACE_GAIN_S = 3.0          # fresher tyres "meaningfully quicker": two new tyres gain this much (s) to the next stop
TYRE_WORTH_S = PACE_GAIN_S / 2.0   # ... so a new tyre that is not needed is fitted only for this much
TWO_RANGE = (1.0, 40.0)    # a two-tyre box time outside this (s) is not one
# The pairs a stop may keep or change, in the words the cards use.
GROUPS = ((("FL", "FR"), "Fronts"), (("RL", "RR"), "Rears"), (("FL", "RL"), "Lefts"), (("FR", "RR"), "Rights"))
MORE_STOPS = 2             # a plan may have up to this many stops more than the race needs
FIRST_STOP_LAP = raceplan.SHORT_FIRST_LAPS     # no stop before the end of this lap
TYRE_LIMIT_PCT = raceplan.TYRE_LIMIT_PCT       # tread left at the wear limit (assumed, as in the race)
WET_LAP_FACTOR = 1.10      # assumed: a wet lap this much slower than a dry one, with no wet figures
MULT_RANGE = raceplan.MULT_RANGE   # a wear or fuel multiplier outside this is not one
FORMATION_DEFAULT = 1
TYRE_SETS_MAX = 99
RELAX_STEP = 5.0           # nothing keeps above the limit: the limit is lowered this much at a time
NO_DATA_WORDS = "Practice Track Data Required"
WORST_ONLY_WORDS = "Tyre wear: worst tyre only. Run the 60 or 90 again for each corner."
NO_WEAR_WORDS = "No tyre wear figure yet: the wear limit is not checked."
MULT_WORDS = "Practice data is kept at 1x: set the race's own multipliers (1x is normal)."
NO_MULT_WORDS = "This practice data does not say what multiplier it was driven at: taken as 1x."
RAIN_WORDS = "Rain: Bernie puts wets on at this plan's next stop and works out the fill live."


def _num(v) -> float | None:
    return raceplan._num(v)


# -- the race rules ----------------------------------------------------------------------------------

def rules(given) -> dict:
    """The race rules as the plans take them, checked (each from a typed box, a saved plan or a
    calendar): {"laps" or "minutes" (laps when both: raceplan's own range), "tyre_sets": the sets
    for the race with the one the car starts on (1 to TYRE_SETS_MAX; None: no limit), "dry_tyre":
    the game's name for the dry tyre or None, "wets": wets allowed (True unless said not),
    "wear_x", "fuel_x": the race's own multipliers (MULT_RANGE; 1.0 when not one),
    "formation_laps": 0 to 5 (FORMATION_DEFAULT when not given)}. Never raises."""
    g = given if isinstance(given, dict) else {}
    out: dict = {}
    laps, minutes = _num(g.get("laps")), _num(g.get("minutes"))
    if laps is not None and raceplan._RACE["laps"][0] <= laps <= raceplan._RACE["laps"][1]:
        out["laps"] = int(math.ceil(laps - 1e-9))
    elif minutes is not None and raceplan._RACE["minutes"][0] <= minutes <= raceplan._RACE["minutes"][1]:
        out["minutes"] = minutes
    sets = _num(g.get("tyre_sets"))
    out["tyre_sets"] = int(sets) if sets is not None and sets == int(sets) and 1 <= sets <= TYRE_SETS_MAX else None
    out["dry_tyre"] = raceplan.short_name(g.get("dry_tyre"))
    out["wets"] = g.get("wets") is not False
    for key in ("wear_x", "fuel_x"):
        x = _num(g.get(key))
        out[key] = x if x is not None and MULT_RANGE[0] <= x <= MULT_RANGE[1] else 1.0
    form = _num(g.get("formation_laps"))
    out["formation_laps"] = form if form is not None and 0 <= form <= 5 else FORMATION_DEFAULT
    return out


# -- the tyre names ----------------------------------------------------------------------------------

def _category(name) -> str:
    from .weather import compound_category    # (weather.py is pure: it only names the kinds)
    return compound_category(name)


def _gt3(cls) -> bool:
    return isinstance(cls, str) and "gt3" in cls.replace(" ", "").lower()


def tyre_names(entry: dict | None, race: dict | None = None) -> dict:
    """The tyres the plans name: {"dry": the dry tyre's game name or None ("All New Tyres"), "wet":
    the wet tyre's or None (the car has none, or wets are not allowed), "list": the car's compounds
    as the practice data run read them ([] for an entry from before they were kept), "note": a line
    when the typed dry tyre was not used, else None}. Never a compound the car does not have: with
    the car's list, only names in it; an LMGT3 is only ever Medium and Wet."""
    entry = entry if isinstance(entry, dict) else {}
    race = race if isinstance(race, dict) else {}
    listed = [n for n in entry.get("tyres") or [] if isinstance(n, str)]
    folded = [n.casefold() for n in listed]
    gt3 = _gt3(entry.get("cls"))

    def fits(name) -> bool:
        if not isinstance(name, str) or not name or _category(name) != "dry":
            return False
        if listed and name.casefold() not in folded:
            return False
        return not gt3 or name.casefold() == "medium"

    def as_listed(name: str) -> str:
        return listed[folded.index(name.casefold())] if name.casefold() in folded else name

    typed = race.get("dry_tyre")
    dry = next((as_listed(n) for n in (typed, entry.get("tyre_name")) if fits(n)), None)
    if dry is None:
        dry = next((n for n in listed if fits(n)), None) or ("Medium" if gt3 and (not listed or "medium" in folded)
                                                             else None)
    note = None
    if typed and (dry is None or typed.casefold() != dry.casefold()):
        note = f"The car has no {typed} tyre: {dry or 'its own dry tyre'} is used."
    wet = None
    if race.get("wets", True) is not False:
        wet = next((n for n in listed if _category(n) == "wet"), None)
        if wet is None and not listed:
            wet = "Wet"                               # (no list: the name every car with wets uses)
    return {"dry": dry, "wet": wet, "list": list(listed), "note": note}


def tyre_words(corners, name: str | None) -> str:
    """A stop's tyres in the fixed wording: "All New Mediums", "Front Mediums. Keep Rears.",
    "Rear Mediums. Keep Fronts.", "Left Mediums. Keep Rights.", "Right Mediums. Keep Lefts.",
    "Just Front Left." (one tyre), "Keep These Tyres". `corners`: the corners changed."""
    from .pitcalls import tyre_words as said     # (here: pitcalls is not needed to load this module)
    got = [c for c in WHEELS if c in (corners or ())]
    if not got:
        return said({"new_tyres": False}, name)
    if len(got) == 4:
        return said({"new_tyres": True}, name)
    return said({"corners": got, "new_tyres": True}, name) + "."


def wet_words(name: str) -> str:
    """All new wets, by the wet tyre's own name: "All New Wets"."""
    from .pitcalls import tyre_words as said
    return said({"compound_change": True, "compound": "wet", "compound_name": name})


# -- the practice data -------------------------------------------------------------------------------

def _corner_rates(entry: dict | None) -> list[float] | None:
    """The wear a lap of each corner, FL FR RL RR, from the car book entry; None unless all four."""
    fig = entry.get("fig") if isinstance(entry, dict) and isinstance(entry.get("fig"), dict) else {}
    got = []
    for name in raceplan.CORNER_FIGURES:
        f = fig.get(name)
        x = _num(f.get("v")) if isinstance(f, dict) else None
        lo, hi = raceplan.CORNER_RANGE
        if x is None or not lo <= x <= hi:
            return None
        got.append(x)
    return got


def practice_rows(entries) -> list[dict]:
    """The practice data list (datarun.read_book's entries, newest first): one row each, {"game",
    "track", "car", "cls", "kind", "at", "track_temp_c", "sessions": {"60", "90"}, "can_plan": a
    60 or a 90 minute session is done, "status": NO_DATA_WORDS, "60 only: 90 not done yet.", "90
    only: 60 not done yet." or "" (both done), "wear": "corners", "worst" or None, "wear_words",
    "tyres": the car's compounds, "tyre_name": the tyre the practice was driven on or None}."""
    out = []
    for e in entries if isinstance(entries, list) else []:
        if not isinstance(e, dict):
            continue
        ses = e.get("sessions") if isinstance(e.get("sessions"), dict) else {}
        done = [k for k in ("60", "90") if ses.get(k)]
        status = NO_DATA_WORDS if not done else "" if len(done) == 2 else \
            ("60 only: 90 not done yet." if done == ["60"] else "90 only: 60 not done yet.")
        wear = "corners" if _corner_rates(e) else "worst" if (e.get("fig") or {}).get("wear_per_lap") else None
        out.append({"game": e.get("game"), "track": e.get("track"), "car": e.get("car"), "cls": e.get("cls"),
                    "kind": e.get("kind"), "at": e.get("at"), "track_temp_c": e.get("track_temp_c"),
                    "sessions": {k: ses.get(k) for k in ("60", "90")}, "can_plan": bool(done), "status": status,
                    "wear": wear, "wear_words": "Tyre wear: each corner." if wear == "corners"
                    else WORST_ONLY_WORDS if wear == "worst" else NO_WEAR_WORDS,
                    "tyres": list(e.get("tyres") or []),
                    "tyre_name": e.get("tyre_name") if isinstance(e.get("tyre_name"), str) else None})
    return out


def _scaled(entry: dict | None, race: dict) -> dict:
    """raceplan.figures for the entry with the race's multipliers in: the wear (and each corner's)
    times wear_x, the fuel and energy a lap times fuel_x."""
    fig = raceplan.figures(car_entry=entry)
    corners = _corner_rates(entry)
    for name, x in (("wear_per_lap", race["wear_x"]), ("fuel_per_lap", race["fuel_x"]),
                    ("energy_per_lap", race["fuel_x"])):
        v = fig[name]["v"]
        if name == "wear_per_lap" and corners:
            v = max(corners)                          # (the worst corner is the worst tyre)
        if v is not None:
            fig[name] = dict(fig[name], v=v * x)
    return fig


def two_tyre_s(tyre_times, four_s) -> float | None:
    """The box time for one or two new tyres, from the pit-time learning (`tyre_times`: {"tyres2_s":
    two tyres as the stand book learnt them, "tyres4_s": four the same way, or None}); `four_s`: the
    car book's four-tyre time the plans use. Against a learnt four, two take the same share of this
    car's four (an online crew's 19.5 s of 24 s is 0.81 of it); with no learnt four, their own time.
    None when there is none, or it is not shorter than four: one or two tyres then take as long as
    four."""
    tt = tyre_times if isinstance(tyre_times, dict) else {}
    two, four_learnt, four = _num(tt.get("tyres2_s")), _num(tt.get("tyres4_s")), _num(four_s)
    if two is None or four is None or not TWO_RANGE[0] <= two <= TWO_RANGE[1]:
        return None
    if four_learnt is not None and four_learnt > 0:
        two = four * two / four_learnt
    return round(two, 1) if two < four - 0.05 else None


class _Setup:
    """Everything one race is planned on: the car (raceplan's), each corner's wear a lap (the
    multiplier in), the race's laps, the formation laps, the tyres there are, the box time for one
    or two tyres (`two_s`: None, as long as four) and whether the fade is the practice's own (`pace`)."""

    def __init__(self, entry, race: dict, wet_entry=None, tyre_times=None):
        self.entry = entry if isinstance(entry, dict) else {}
        self.race = race
        self.fig = _scaled(entry, race)
        self.car = raceplan._car(self.fig)
        corners = _corner_rates(entry)
        self.corners_known = corners is not None
        self.two_s = None if self.car is None else two_tyre_s(tyre_times, self.car.assume.tyre_change_s)
        # The fade counts in the tyre choice only as the practice data run measured it.
        self.pace = (self.fig.get("fade_s_per_lap") or {}).get("from") == "measured"
        worst = None if self.car is None else self.car.wear
        self.rates = [c * race["wear_x"] for c in corners] if corners else [worst] * 4
        self.names = tyre_names(entry, race)
        lap_s = raceplan.values(self.fig)["lap_s"]
        self.lap_s = lap_s
        got = raceplan.race_laps(race.get("laps"), race.get("minutes"), lap_s)
        self.total = None if got is None else got["laps"]
        self.timed = "minutes" in race and "laps" not in race
        self.form = float(race["formation_laps"])
        sets = race.get("tyre_sets")
        self.tyres_allowed = None if sets is None else 4 * (sets - 1)
        if not isinstance(wet_entry, dict) and self.entry.get("kind") == "wet":
            wet_entry = self.entry                    # (wet practice: its own figures are the wet ones)
        self.wet_fig = _scaled(wet_entry, race) if isinstance(wet_entry, dict) else None

    def env(self, given: dict | None = None) -> dict:
        """raceplan's environment before the start (as raceplan.spreads makes it), the tyres left
        to the checks here. `given`: the start load held ({"energy_pct"} or, a litres car,
        {"fuel_l"}), else sized for the first stint."""
        car = self.car
        env = {"lap": 1, "frac": 0.0, "to_go": float(self.total), "total": self.total, "age": self.form,
               "new_set": True, "sets": None, "margin": raceplan.MARGIN_LAPS, "full": raceplan._full_laps(car),
               "formation": self.form, "given": None, "live": False}
        env["reach"] = env["full"] - self.form
        given = given if isinstance(given, dict) else {}
        e, f = _num(given.get("energy_pct")), _num(given.get("fuel_l"))
        if car.epl and e is not None and 1 <= e <= 100:
            env["given"] = raceplan._start(car, 0.0, float(round(e)))
        elif not car.epl and f is not None and 0 < f <= car.cap:
            env["given"] = ({"energy_pct": None, "energy_laps": None, "fuel_ratio": None, "fuel_l": round(f, 1),
                             "fuel_laps": round(f / car.fpl, 1)}, f, None)
        if env["given"] is not None:
            _, fuel, energy = env["given"]
            env["reach"] = (fuel / car.fpl if energy is None else min(fuel / car.fpl, energy / car.epl)) - self.form
        return env


def _setup(entry, race, wet_entry=None, tyre_times=None) -> tuple[_Setup | None, str | None]:
    """The setup, or (None, why not in one line)."""
    if not isinstance(entry, dict):
        return None, f"{NO_DATA_WORDS}: do the 60 and 90 minute practice sessions at this track in this car first."
    ses = entry.get("sessions") if isinstance(entry.get("sessions"), dict) else {}
    if not (ses.get("60") or ses.get("90")):
        return None, f"{NO_DATA_WORDS}: do the 60 and 90 minute practice sessions at this track in this car first."
    s = _Setup(entry, race, wet_entry, tyre_times)
    if s.car is None:
        return None, "The practice data has no fuel figure or tank size: run the 60 or 90 again."
    if s.total is None:
        return None, "No race length: give the minutes or the laps."
    return s, None


# -- the tyres ---------------------------------------------------------------------------------------

def _options(s: _Setup, stops: int) -> tuple:
    """The tyre changes looked at for each stop: every one with each corner's wear known and no more
    than PARTIAL_MAX_STOPS stops, else none or all four."""
    if s.corners_known and stops <= PARTIAL_MAX_STOPS:
        return OPTIONS
    return OPTIONS[:2]


def _pick(car, rates: list, start: list[float], runs: list[float], options: tuple, limit: float,
          allowed: int | None, *, two_s: float | None = None, pace: bool = False,
          room: float = 0.0) -> tuple[list[tuple], float] | None:
    """The tyre change at each stop by the rule (see the module's notes) that keeps every corner's
    tread at `limit` or above with the tyres there are, and every corner `room` laps past every stop
    (the last stint has the laps the race may run longer already): (a change for each stop, its score); None when none does. `runs`: the laps
    of each stint, the last with the laps the race may run longer. `start`: each corner's laps on
    the set on the car now (the age its wear is reckoned from), `allowed` the new tyres there are
    (None: no limit), `two_s` the box time for one or two tyres (None: as long as four), `pace`:
    the fade counts (it was measured).

    The score: each stop with a change, its box time (four tyres the tyre change time, one or two
    `two_s`) and for each new tyre a quarter of the cold out-lap and TYRE_WORTH_S (what a tyre must
    gain to be fitted when it is not needed); with `pace`, each corner a quarter of the fade times
    its age, lap by lap. What a corner costs and how far it is worn depend only on the stop it was
    fitted at, so the best way on from each stop is worked once for each set of fitted-at stops and
    tyres left (lru_cache): stops x combinations, not combinations ^ stops. Of two that score the
    same, the one with fewer new tyres in all, then the one with fewer at the earlier stop (two new
    fronts now and all four at the next, not all four now and the fronts at the next)."""
    n = len(runs) - 1
    pre = [0.0]
    for r in runs:
        pre.append(pre[-1] + r)
    four = car.assume.tyre_change_s
    part = four if two_s is None else min(two_s, four)
    quarter = car.fade / 4.0 if pace else 0.0

    def ages(k: int, fits: tuple) -> list[float]:
        """Each corner's laps at the start of stint k (fits: the stop each was fitted at, -1 the
        set the car starts on)."""
        return [a0 + pre[k] if j < 0 else pre[k] - pre[j] for a0, j in zip(start, fits)]

    def stint(k: int, fits: tuple) -> float | None:
        """Stint k run on these tyres: its fade, or None when a corner goes below the limit (at a
        stint that ends at a stop: `room` laps past it, every corner)."""
        run, cost = runs[k], 0.0
        more = room if k < n else 0.0
        for a, rate in zip(ages(k, fits), rates):
            if rate and 100.0 - (a + run + more) * rate < limit - 1e-9:
                return None
            cost += quarter * (a * run + run * run / 2.0)
        return cost

    @lru_cache(maxsize=None)
    def best(k: int, fits: tuple, left) -> tuple | None:
        """From stop k (after stint k - 1) to the flag: (cost, tyres, changes) or None."""
        if k > n:
            return (0.0, 0, ())
        got = None
        for opt in options:
            if left is not None and len(opt) > left:
                continue
            now = tuple(k if c in opt else f for c, f in zip(WHEELS, fits))
            run = stint(k, now)
            if run is None:
                continue
            rest = best(k + 1, now, None if left is None else left - len(opt))
            if rest is None:
                continue
            box = (four if len(opt) == 4 else part) + (car.cold / 4.0 + TYRE_WORTH_S) * len(opt) if opt else 0.0
            cost = run + rest[0] + box
            # Of two that score the same: fewer new tyres in all, then fewer at this stop (the
            # tyres changed later), then the first in OPTIONS (none before all four).
            key = (round(cost, 6), rest[1] + len(opt), len(opt))
            if got is None or key < got[3]:
                got = (cost, rest[1] + len(opt), (opt,) + rest[2], key)
        return got

    first = stint(0, (-1,) * 4)
    if first is None:
        return None
    got = best(1, (-1,) * 4, allowed)
    return None if got is None else (list(got[2]), first + got[0])


def _choose(s: _Setup, runs: list[float], strict: bool = False) -> tuple[list[tuple], bool] | None:
    """The tyres for each stop, on the set the car starts on (the formation laps on every corner):
    (the changes, whether a corner had to be run below the limit). Every corner with
    STOP_ROOM_LAPS of room at every stop where that can be had, else to the stop itself (the check
    then says it). With nothing above the
    limit, the limit is lowered RELAX_STEP at a time (the plan that goes least far below it), and
    the plan is marked. `strict`: None when the room cannot be had (that plan never passes the checks:
    _place's laps are looked at no further)."""
    return _relaxed(s.car, s.rates, [s.form] * 4, runs, _options(s, len(runs) - 1), s.tyres_allowed,
                    two_s=s.two_s, pace=s.pace, strict=strict)


def _relaxed(car, rates: list, start: list[float], runs: list[float], options: tuple,
             allowed: int | None, *, two_s: float | None = None, pace: bool = False,
             room: float = STOP_ROOM_LAPS, strict: bool = False) -> tuple[list[tuple], bool] | None:
    """_choose for any car and any set (see _pick); `room`: the laps past every stop each corner
    is planned to last, where that can be had (0: none); `strict`: None when it cannot be had."""
    limit = car.limit
    if room:
        got = _pick(car, rates, start, runs, options, limit, allowed, two_s=two_s, pace=pace, room=room)
        if got is not None:
            return got[0], False
        if strict:
            return None
    while True:
        got = _pick(car, rates, start, runs, options, limit if limit > 0 else -1e9, allowed, two_s=two_s, pace=pace)
        if got is not None:
            return got[0], limit < car.limit
        if limit <= 0:
            return [()] * (len(runs) - 1), True
        limit = max(0.0, limit - RELAX_STEP)


# -- the tyres in the race ---------------------------------------------------------------------------

def race_corners(fig, *, runs, tread, rates, tyres_left=None, keep=None, two_s=None, pace=False) -> dict | None:
    """The tyres at each stop still to make in the race, by the rule the plans before the race use
    (_pick: at each stop the fewest new tyres, all four, an axle, a side or one tyre, that keep every
    corner above the wear limit with the new tyres there are), from the tyres on the car now: the
    tread is measured here, so no room past the next stop. `two_s`: the box time for one or two tyres (None: as long
    as four); `pace`: the fade in `fig` was measured (it then counts, as before the race).

    `fig`: the plan's figures as the race has them (plain numbers: the burn and the tank at least, and
    the pit and tyre figures; `tyre_limit_pct` the wear limit). `runs`: the laps of each stint from
    here (from now to the first stop, then stop to stop, the last to the flag, with the laps the race
    may run longer). `tread`: each corner's tread % now, FL FR RL RR; `rates`: each corner's wear a
    lap; `tyres_left`: the new tyres there are, one by one (None: no limit). `keep`: the plan's own
    tyres for these stops (one each: the corners changed, a list), kept when they still hold (every
    corner above the limit, no more new tyres than there are).

    {"corners": [the corners changed at each stop, a tuple in FL FR RL RR order], "kept": the plan's
    own were kept, "risk": a corner goes below the limit whatever is done}; None when there is
    nothing to work on (no figure, a corner's tread or wear not known, no stop). A race with more
    than PARTIAL_MAX_STOPS stops still to make: all four or none at each. Never raises."""
    try:
        car = raceplan._car(fig)
        n = len(runs) - 1 if isinstance(runs, (list, tuple)) else -1
        if car is None or n < 1 or not isinstance(tread, (list, tuple)) or not isinstance(rates, (list, tuple)) \
                or len(tread) != 4 or len(rates) != 4:
            return None
        t = [_num(x) for x in tread]
        r = [_num(x) for x in rates]
        laps = [_num(x) for x in runs]
        if None in t or None in r or None in laps or any(x < 0 for x in r) or any(x < 0 for x in laps):
            return None
        # Each corner's age as its tread says it: the laps it has done at its own rate.
        start = [(100.0 - min(100.0, max(0.0, a))) / b if b > 0 else 0.0 for a, b in zip(t, r)]
        allowed = None if tyres_left is None else max(0, int(tyres_left))
        limit = car.limit
        if keep is not None and len(keep) == n:
            picks = [_as_corners(k) for k in keep]
            if all(p is not None and frozenset(p) in _ALLOWED for p in picks) \
                    and (allowed is None or sum(len(p) for p in picks) <= allowed):
                fits = [-1] * 4
                pre = [0.0]
                for x in laps:
                    pre.append(pre[-1] + x)
                ok = True
                for k, run in enumerate(laps):
                    if k:
                        fits = [k if c in picks[k - 1] else f for c, f in zip(WHEELS, fits)]
                    for i, (j, rate) in enumerate(zip(fits, r)):
                        age = start[i] + pre[k + 1] if j < 0 else pre[k + 1] - pre[j]
                        if rate and 100.0 - age * rate < limit - 1e-9:
                            ok = False
                if ok:
                    return {"corners": [tuple(p) for p in picks], "kept": True, "risk": False}
        options = OPTIONS if n <= PARTIAL_MAX_STOPS else OPTIONS[:2]
        two = _num(two_s)
        corners, risk = _relaxed(car, r, start, [float(x) for x in laps], options, allowed,
                                 two_s=two if two is not None and two > 0 else None, pace=pace is True, room=0)
        return {"corners": [tuple(c) for c in corners], "kept": False, "risk": risk}
    except (TypeError, ValueError, ArithmeticError, KeyError, AttributeError, IndexError):
        return None


# -- one plan worked out -----------------------------------------------------------------------------

def _as_corners(pick) -> tuple | None:
    """A stop's tyres as the corners changed: a list of corner codes, True (all four), False or
    None (none). None when it is not one."""
    if pick is True:
        return OPTIONS[1]
    if pick is False or pick is None:
        return ()
    if isinstance(pick, (list, tuple)) and all(c in WHEELS for c in pick) and len(set(pick)) == len(pick):
        return tuple(c for c in WHEELS if c in pick)
    return None


def _wear(rates: list, ages: list[float], known: bool) -> dict:
    """The wear when the car boxes (% worn): {"FL", "FR", "RL", "RR"} with each corner's figures,
    else {"worst"}; None where there is no wear figure."""
    if known:
        return {c: None if r is None else round(min(100.0, a * r), 1) for c, r, a in zip(WHEELS, rates, ages)}
    r = rates[0]
    return {"worst": None if r is None else round(min(100.0, max(ages) * r), 1)}


def _work(s: _Setup, stop_laps, picks=None, given: dict | None = None, light: bool = False,
          strict: bool = False) -> dict:
    """One plan worked out and checked: its stops at `stop_laps`, the tyres at each (`picks`: one
    for each stop, see _as_corners; None: chosen here), the start load `given` (held) or sized for
    the first stint. {"ok", "reasons": [one line each], ...the plan (see plan_race)}. `light`: the
    checks only (for the windows). `strict` (tyres chosen here): a plan whose tyres cannot keep the
    room comes back failed at once, with no tyres worked (it never passes: _place's laps). Never
    raises for what it is given."""
    car, total = s.car, s.total
    reasons: list[str] = []
    try:
        laps = [int(x) for x in stop_laps]
        if any(isinstance(x, bool) or x != n for x, n in zip(stop_laps, laps)):
            raise ValueError
    except (TypeError, ValueError):
        return {"ok": False, "reasons": ["The box laps must be whole laps."]}
    for a, b in zip(laps, laps[1:]):
        if b <= a:
            reasons.append(f"Two stops on lap {b}." if a == b else "The box laps must be in order.")
            return {"ok": False, "reasons": reasons}
    for lap in laps:
        if lap < FIRST_STOP_LAP:
            reasons.append(f"Box lap {lap} is too early: no stop before lap {FIRST_STOP_LAP}.")
        elif lap >= total:
            reasons.append(f"Box lap {lap} is on or after the last lap ({total}): no stop there.")
    if reasons:
        return {"ok": False, "reasons": reasons}
    n = len(laps)
    crossings = [laps[0]] + [b - a for a, b in zip(laps, laps[1:])] + [total - laps[-1]] if laps else [total]
    env = s.env(given)
    if env["given"] is None and given and any(_num(given.get(k)) is not None for k in ("energy_pct", "fuel_l")):
        return {"ok": False, "reasons": ["The start load is not one: energy 1 to 100%, litres up to the tank."]}
    # Every stint inside what the load reaches, with the reserve and the slack, and the last one with
    # the laps the race may run longer (raceplan's own caps: what the plans are made inside).
    caps = raceplan._caps(car, env, n)
    if n == 0 and env["given"] is not None:
        # A held load with no stop is checked by the room plan_race sizes one with (raceplan._state:
        # the margin, never less than the slack, and the laps the race may run longer), so a plan's
        # own start load, held as it was saved, still passes. fixed_plan has the last word below.
        last = max(car.assume.finish_margin_laps, float(raceplan._longer(env, 0)))
        caps = [math.floor(env["reach"] - max(env["margin"], raceplan.SLACK_LAPS) - last + env["frac"] + 1e-9)]
    for i, (k, cap) in enumerate(zip(crossings, caps)):
        if k <= cap:
            continue
        if n == 0:
            reasons.append(f"No stop: the start load does not reach the flag with {raceplan.EXTRA_LAPS} laps room.")
        elif i == 0:
            if env["given"] is None:
                load = "a full load"
            elif car.epl:
                load = f"{env['given'][2]:.0f}% energy"
            else:
                load = f"{env['given'][1]:.0f} litres"
            reasons.append(f"Lap {laps[0]} is too far on {load}: latest lap is {max(0, cap)}.")
        elif i < n:
            reasons.append(f"Box lap {laps[i]} is too far from box lap {laps[i - 1]} on a full load: "
                           f"latest lap is {laps[i - 1] + max(0, cap)}.")
        else:
            reasons.append(f"The flag is too far from box lap {laps[-1]} on a full load, with "
                           f"{raceplan.EXTRA_LAPS} laps room: the last stop is lap {total - max(0, cap)} at the earliest.")
    if reasons:
        return {"ok": False, "reasons": reasons}
    st, shown = raceplan._state(car, env, crossings)
    longer = raceplan._longer(env, n)
    runs = [float(k) for k in crossings]
    worn_runs = runs[:-1] + [runs[-1] + float(longer)]
    # The tyres: the driver's, never swapped; else chosen here.
    risk = False
    if picks is None:
        got = _choose(s, worn_runs, strict)
        if got is None:
            return {"ok": False, "reasons": ["No tyres keep the room at every stop."]}
        corners, risk = got
    else:
        given_picks = list(picks) + [None] * (n - len(picks)) if isinstance(picks, (list, tuple)) else [None] * n
        corners = []
        for i, p in enumerate(given_picks[:n]):
            c = _as_corners(p)
            if c is None or frozenset(c) not in _ALLOWED:
                names = ", ".join(WHEEL_WORDS[w] for w in WHEELS if isinstance(p, (list, tuple)) and w in p) or "that"
                reasons.append(f"Stop {i + 1}: {names} is not one of the tyre changes. Pick all four, the fronts, "
                               "the rears, one side, one tyre or none.")
                c = ()
            corners.append(c)
    if reasons:
        return {"ok": False, "reasons": reasons}
    race = dict(raceplan._race(replace(car, wear=None), st), key="raceday", name="Race Day Brief", idea="")
    new = [bool(c) for c in corners]
    plan = plans.fixed_plan(stop_laps=laps, new_tyres=new, **race)
    if plan is None or plan["stop_count"] != n:
        return {"ok": False, "reasons": ["The fuel does not work out for these stops: move a stop or add one."]}
    for extra in range(1, longer + 1):
        more = plans.fixed_plan(stop_laps=laps, new_tyres=new, **dict(race, laps_to_finish=st["to_go"] + extra))
        if more is None or more["stop_count"] != n:
            return {"ok": False, "reasons": [f"The fuel does not reach the flag if the race runs {extra} "
                                             f"{'lap' if extra == 1 else 'laps'} longer: move a stop or add one."]}
    # Each corner's laps at every stop and at the flag (the set the car starts on has the formation laps).
    fits, at_stop, pre = [-1] * 4, [], [0.0]
    for r in runs:
        pre.append(pre[-1] + r)

    def ages(k: float, at: list) -> list[float]:
        return [s.form + k if j < 0 else k - pre[j] for j in at]

    for i in range(n):
        at_stop.append(ages(pre[i + 1], fits))
        fits = [i + 1 if c in corners[i] else f for c, f in zip(WHEELS, fits)]
    flag = ages(pre[-1], fits)
    flag_long = ages(pre[-1] + longer, fits)
    limit_worn = 100.0 - car.limit
    # Every stint with room, not only the last: at each stop every corner still inside the limit
    # if the stop is made STOP_ROOM_LAPS late (as the flag is checked with the race that much longer).
    late = [(f"at box lap {laps[i]} if you box {STOP_ROOM_LAPS} laps late", [x + STOP_ROOM_LAPS for x in a])
            for i, a in enumerate(at_stop)]
    for where, at in [(f"at box lap {laps[i]}", a) for i, a in enumerate(at_stop)] + [("at the flag", flag)] \
            + [(f"at the flag if the race runs {longer} laps longer", flag_long)] + late:
        for c, r, a in zip(WHEELS, s.rates, at):
            if r and a * r > limit_worn + 1e-9:
                who = WHEEL_WORDS[c] if s.corners_known else "Tyres"
                what = "" if s.corners_known else " (worst tyre)"
                # Said as % left, as the game shows tread (tyreleft.py). (Past the limit never reads as
                # the limit: 75.4% worn is 24.6% left, said 24%.)
                pct = tyreleft.left_pct(min(100.0, a * r), car.limit)
                line = f"{who} {pct:.0f}% left {where}{what}: limit {car.limit:.0f}% left."
                if line not in reasons and not any(x.startswith(f"{who} ") for x in reasons):
                    reasons.append(line)
    need = sum(len(c) for c in corners)
    if s.tyres_allowed is not None and need > s.tyres_allowed:
        have = s.race["tyre_sets"]
        reasons.append(f"Needs {need // 4 + 1} sets of tyres, you have {have}." if need % 4 == 0
                       else f"Needs {need} new tyres, you have {s.tyres_allowed} ({have} sets with the one you start on).")
    if light:
        return {"ok": not reasons, "reasons": reasons}
    # What it costs: the time in the pits (fixed_plan's), and on track the fade of each corner, the
    # fuel on board and a quarter of a cold out-lap for each new tyre.
    fuel, track = st["fuel"], 0.0
    stops_out = []
    for i, run in enumerate(runs):
        age = ages(pre[i], _fits_at(corners, i))
        if i:
            stop = plan["stops"][i - 1]
            arrive = fuel
            fuel += stop["add_l"]
            track += car.cold * len(corners[i - 1]) / 4.0
            stops_out.append(_stop_view(s, i, laps[i - 1], stop, arrive, fuel, corners[i - 1], at_stop[i - 1]))
        track += car.fade / 4.0 * sum(a * run + run * run / 2.0 for a in age)
        track += car.fuel_s * max(0.0, fuel * run - car.fpl * run * run / 2.0)
        fuel -= run * car.fpl
    for i, stop in enumerate(stops_out):
        stop["why"] = _why(s, i, laps, corners, at_stop[i], runs, longer)
    # (fixed_plan gives every change the four-tyre time: a stop for one or two takes the learnt one.)
    pit = plan["est_time_cost_s"]
    if s.two_s is not None:
        pit -= sum(1 for c in corners if 0 < len(c) < 4) * (car.assume.tyre_change_s - s.two_s)
    start = dict(shown, tyres=tyre_words(OPTIONS[1], s.names["dry"]))
    start["fuel_l"] = round(start["fuel_l"], 1)
    return {"ok": not reasons and not risk, "reasons": reasons, "risk": risk, "stop_laps": laps,
            "tyres": [list(c) for c in corners], "start": start, "stops": stops_out,
            "flag": _flag(s, total, flag, corners[-1] if corners else ()),
            "stop_count": n, "new_tyres_used": need, "tyre_sets_used": 1 + math.ceil(need / 4.0),
            "pit_time_s": round(pit, 1), "track_time_s": round(track, 1), "total_s": round(pit + track, 1)}


def _flag(s: _Setup, lap: int, ages: list[float], new=()) -> dict:
    """The tyres at the flag: {"lap", "wear" (% worn), "left" (whole % left, as shown and said),
    "new": the corners new since the last stop (changed there), "text": flag_text's line}."""
    wear = _wear(s.rates, ages, s.corners_known)
    left = tyreleft.left_view(wear, s.car.limit)
    new = [c for c in WHEELS if c in (new or ())]
    return {"lap": lap, "wear": wear, "left": left, "new": new, "text": flag_text(left, new)}


def _group_words(corners) -> str:
    """Corners as the flag line names them: "fronts", "rears", "lefts", "rights", "front right"
    (one), "kept" (three)."""
    got = set(corners)
    pair = next((words.lower() for g, words in GROUPS if set(g) == got), None)
    if pair:
        return pair
    return WHEEL_WORDS[next(iter(got))].lower() if len(got) == 1 else "kept"


def flag_text(left, new=()) -> str:
    """The tyres at the flag in one line, % LEFT, saying which are new since the last stop: "Flag:
    new fronts FL 92% FR 91% · rears RL 61% RR 55%", "Flag: new front right FR 91% · kept FL 50% RL
    61% RR 55%", "Flag: all four new FL 92% FR 91% RL 95% RR 94%", "Flag: tyres left FL 59% FR 57%
    RL 70% RR 69%" (none new); the worst tyre only: "Flag: tyres 57% left (worst tyre)" ("new tyres"
    when all four are new). `left`: the flag's "left"; `new`: the corners changed at the last stop.
    "" with no wear figure."""
    if not isinstance(left, dict):
        return ""
    new = [c for c in WHEELS if c in (new or ())]
    if "worst" in left:
        if left["worst"] is None:
            return ""
        return f"Flag: {'new tyres' if len(new) == 4 else 'tyres'} {left['worst']}% left (worst tyre)"
    if all(left.get(c) is None for c in WHEELS):
        return ""

    def one(group) -> str:
        return " ".join(f"{c} {'-' if left.get(c) is None else str(left[c]) + '%'}" for c in group)
    kept = [c for c in WHEELS if c not in new]
    if not new:
        return f"Flag: tyres left {one(WHEELS)}"
    if not kept:
        return f"Flag: all four new {one(WHEELS)}"
    return f"Flag: new {_group_words(new)} {one(new)} · {_group_words(kept)} {one(kept)}"


def _fits_at(corners: list[tuple], k: int) -> list[int]:
    """The stop each corner was last fitted at before stint k (-1: the set the car starts on)."""
    fits = [-1] * 4
    for i in range(k):
        fits = [i + 1 if c in corners[i] else f for c, f in zip(WHEELS, fits)]
    return fits


def _stop_view(s: _Setup, n: int, lap: int, stop: dict, arrive: float, after: float, corners: tuple,
               ages: list[float]) -> dict:
    """A stop as the cards show it, in the game's order: the box lap, the energy %, its laps, the
    fuel ratio, the litres you should see after the fill (the fill itself as "add_l"), then the
    tyres when you box ("wear": % worn, kept for the sums; "left": whole % left, as shown and
    said), then the tyres."""
    ratio = stop.get("fuel_ratio")
    litres = stop.get("fuel_after_l") if ratio is not None and stop.get("fuel_after_l") is not None else after
    fuel_l = round(min(s.car.cap, litres), 1)
    wear = _wear(s.rates, ages, s.corners_known)
    return {"n": n, "lap": lap, "window": None, "energy_pct": stop.get("energy_to_pct"),
            "energy_laps": stop.get("energy_laps"), "fuel_ratio": ratio, "fuel_l": fuel_l,
            "fuel_laps": round(fuel_l / s.car.fpl, 1), "add_l": stop.get("add_l"), "arrive_l": round(max(0.0, arrive), 1),
            "wear": wear, "left": tyreleft.left_view(wear, s.car.limit), "corners": list(corners),
            "tyres": tyre_words(corners, s.names["dry"]), "why": "", "wet": None}


def _pct(x: float, limit_left: float) -> str:
    """A wear (% worn) as the driver reads it: whole percent LEFT, "55% left" (tyreleft.py); past
    the limit never read as the limit (75.4% worn: "24% left", never "25% left")."""
    return f"{tyreleft.left_pct(min(100.0, x), limit_left)}% left"


def _why(s: _Setup, i: int, laps: list[int], corners: list[tuple], ages: list[float], runs: list[float],
         longer: int) -> str:
    """Why stop i (from 0) takes the tyres it does, in one short line of clauses split by ", " (the
    cards put each on its own line). The tyres are said as % LEFT (a new tyre 100%, as the game
    shows tread: tyreleft.py) when you box and, kept, at the next stop or the flag, as the card
    shows them (the choice also counted the room: the race EXTRA_LAPS longer, or STOP_ROOM_LAPS past
    the next stop):
      some kept   "Rears 70% left: kept, 52% left at the flag" (the corners kept; three: the one
                  with the least left)
      none        "All four kept, front right 43% left at lap 18" (the corner that ends lowest)
      all four    the pair it was nearest keeping: "Rears 50% left: new, 19% left at the flag if
                  kept", "... if kept, too near the limit" (inside it, not with the room), or
                  "Rears 70% left: new as well" (it could have been kept: fitted for the pace, or as
                  the later stops need)
    with ", new 4 s quicker" where fresher tyres for the corners kept would gain PACE_GAIN_S or more
    to the next stop or the flag on the fade the practice measured (with the assumed fade, never: it
    is no practice data). A car book entry with the worst tyre only says "Tyres". "" with no wear
    figure."""
    car = s.car
    if car.wear is None or not s.rates or any(r is None for r in s.rates):
        return ""
    chosen = set(corners[i])
    last = i + 1 == len(laps)
    run = runs[i + 1]
    run_long = run + (longer if last else STOP_ROOM_LAPS)
    where = "the flag" if last else f"lap {laps[i + 1]}"
    limit_worn = 100.0 - car.limit
    now = {c: a * r for c, a, r in zip(WHEELS, ages, s.rates)}
    end = {c: (a + run) * r for c, a, r in zip(WHEELS, ages, s.rates)}
    end_long = {c: (a + run_long) * r for c, a, r in zip(WHEELS, ages, s.rates)}
    pct = lambda x: _pct(x, car.limit)                  # noqa: E731

    def quicker(group) -> str:
        """", new 4 s quicker" when fresh tyres there gain PACE_GAIN_S to the next stop or the flag
        on the practice's own fade."""
        gain = car.fade / 4.0 * sum(a * run for c, a in zip(WHEELS, ages) if c in group)
        return f", new {gain:.0f} s quicker" if s.pace and gain >= PACE_GAIN_S - 1e-9 else ""

    if not s.corners_known:
        w, e = max(now.values()), max(end.values())
        if not chosen:
            return f"Tyres {pct(w)}: kept, {pct(e)} at {where}" + quicker(WHEELS)
        e_long = max(end_long.values())
        if e_long > limit_worn + 1e-9:
            return f"Tyres {pct(w)}: new, {pct(e)} at {where} if kept" + ("" if e > limit_worn else ", too near the limit")
        return f"Tyres {pct(w)}: new as well"
    if not chosen:
        c = max(WHEELS, key=lambda x: end[x])
        return f"All four kept, {WHEEL_WORDS[c].lower()} {pct(end[c])} at {where}" + quicker(WHEELS)
    if len(chosen) < 4:
        kept = [c for c in WHEELS if c not in chosen]
        label = next((words for g, words in GROUPS if set(g) == set(kept)), None)
        if label is None:                               # three kept: the most worn says it
            c = max(kept, key=lambda x: end[x])
            label, kept_w = WHEEL_WORDS[c], now[c]
        else:
            kept_w = max(now[c] for c in kept)
        return f"{label} {pct(kept_w)}: kept, {pct(max(end[c] for c in kept))} at {where}" + quicker(kept)
    # All four: the pair it was nearest keeping says why it was not.
    group, label = min(GROUPS, key=lambda g: (max(end_long[c] for c in g[0]), GROUPS.index(g)))
    w, e, e_long = max(now[c] for c in group), max(end[c] for c in group), max(end_long[c] for c in group)
    if e_long > limit_worn + 1e-9:
        return f"{label} {pct(w)}: new, {pct(e)} at {where} if kept" + ("" if e > limit_worn else ", too near the limit")
    return f"{label} {pct(w)}: new as well" + quicker(group).replace(", new ", ", ")


def why_lines(why: str | None) -> list[str]:
    """A stop's "why" as the cards show it under the tyre call: one clause a line ("Rears 70% left:
    kept" over "52% left at the flag"); [] with none."""
    return [x for x in (why or "").split(", ") if x]


# -- the windows and the wet fills -------------------------------------------------------------------

def _windows(s: _Setup, got: dict) -> None:
    """Each stop's window: the earliest and the latest box lap the plan works with that stop alone
    moved, the start load held as planned and the tyres as planned."""
    laps, held = got["stop_laps"], _held(s, got)
    for i, stop in enumerate(got["stops"]):
        lo = hi = laps[i]
        low_end = laps[i - 1] + 1 if i else FIRST_STOP_LAP
        high_end = laps[i + 1] - 1 if i + 1 < len(laps) else s.total - 1
        while lo - 1 >= low_end and _work(s, laps[:i] + [lo - 1] + laps[i + 1:], got["tyres"], held, light=True)["ok"]:
            lo -= 1
        while hi + 1 <= high_end and _work(s, laps[:i] + [hi + 1] + laps[i + 1:], got["tyres"], held, light=True)["ok"]:
            hi += 1
        stop["window"] = [lo, hi]


def _held(s: _Setup, got: dict) -> dict:
    """The plan's start load, to hold while one stop is moved."""
    start = got["start"]
    return {"energy_pct": start["energy_pct"]} if s.car.epl else {"fuel_l": start["fuel_l"]}


def _wet_car(s: _Setup) -> tuple:
    """(the car on wets, its lap time, whether that is an estimate): the car book's wet figures for
    this car when there are some, else the dry car with the lap WET_LAP_FACTOR slower."""
    if s.wet_fig is not None:
        wet = raceplan._car(s.wet_fig)
        lap = raceplan.values(s.wet_fig)["lap_s"]
        if wet is not None and lap is not None:
            return wet, lap, False
    return s.car, None if s.lap_s is None else s.lap_s * WET_LAP_FACTOR, True


def _wet_fills(s: _Setup, got: dict) -> None:
    """Each stop's "if wet" fill: All New Wets there, the fill for the stint to the next stop (or
    the flag), in the game's order. In a timed race the laps to the flag are the fewer the slower
    wet laps give, never more than the dry plan's. Each fill carries the room the plan's own fill
    there does (plans.fixed_plan's): to the next stop the margin and the reserve, to the flag the
    margin and the finish margin, its energy rounded as that last fill's is. So on the same figures
    (a plan from wet practice, or an estimate over the same laps) the "if wet" fill is the stop's own
    fill, never a lap more."""
    name = s.names["wet"]
    if not name or not got["stops"]:
        return
    car, wet_lap, estimate = _wet_car(s)
    laps = got["stop_laps"]
    for i, stop in enumerate(got["stops"]):
        if i + 1 < len(laps):
            stint = laps[i + 1] - laps[i]
            want = stint + plans.RESERVE_LAPS + raceplan.MARGIN_LAPS
        else:
            stint = s.total - laps[i]
            if s.timed and wet_lap and s.lap_s:
                left_s = s.race["minutes"] * 60.0 - laps[i] * s.lap_s
                stint = max(1, min(stint, math.floor(max(0.0, left_s) / wet_lap + 1e-9) + 1))
            want = stint + raceplan.MARGIN_LAPS + car.assume.finish_margin_laps
            if car.epl:
                # (The last fill's energy is rounded, not rounded up: fixed_plan's to the finish.)
                want = max(1, round(min(want, 100.0 / car.epl) * car.epl)) / car.epl
        shown, _, _ = raceplan._start(car, want)
        stop["wet"] = {"energy_pct": shown["energy_pct"], "energy_laps": shown["energy_laps"],
                       "fuel_ratio": shown["fuel_ratio"], "fuel_l": shown["fuel_l"],
                       "fuel_laps": shown["fuel_laps"], "laps": stint,
                       "tyres": wet_words(name), "estimate": estimate}


def _finish(s: _Setup, got: dict) -> dict:
    if got.get("stops") is not None:
        _windows(s, got)
        _wet_fills(s, got)
    return got


# -- Plans A, B and C --------------------------------------------------------------------------------

def _notes(s: _Setup) -> list[str]:
    out = []
    ses = s.entry.get("sessions") or {}
    if ses.get("60") and not ses.get("90"):
        out.append("60 only: 90 not done yet.")
    elif ses.get("90") and not ses.get("60"):
        out.append("90 only: 60 not done yet.")
    if s.car.wear is None:
        out.append(NO_WEAR_WORDS)
    elif not s.corners_known:
        out.append(WORST_ONLY_WORDS)
    if s.race["wear_x"] != 1.0 or s.race["fuel_x"] != 1.0:
        line = f"Race multipliers: tyre wear x{s.race['wear_x']:g}, fuel use x{s.race['fuel_x']:g}. {MULT_WORDS}"
        at = raceplan.driven_at(s.entry)
        if any(s.race[k] != 1.0 and at[k] is None for k in ("wear_x", "fuel_x")):
            line += f" {NO_MULT_WORDS}"
        out.append(line)
    if s.names["note"]:
        out.append(s.names["note"])
    if s.two_s is not None:
        out.append(f"Box time learnt from past stops: one or two tyres {s.two_s:.0f} s, four "
                   f"{s.car.assume.tyre_change_s:.0f} s.")
    return out


def _plan_fig(s: _Setup) -> dict:
    """The figures a plan is kept with ({name: number}, the multipliers in): with "corners" (each
    corner's wear a lap, or None), "fade_measured" (the practice measured the fade: it counts in the
    tyre choice) and "tyres2_s" (the learnt box time for one or two tyres, or None), so a saved
    plan's brief works it out as the dialog did."""
    return dict(raceplan.values(s.fig), corners=list(s.rates) if s.corners_known else None,
                fade_measured=s.pace, tyres2_s=s.two_s)


def plan_fig(entry, race_rules, tyre_times=None) -> dict | None:
    """_plan_fig for a car book entry and the race rules (what a saved plan keeps); None when the
    entry has nothing to plan on."""
    try:
        s = _Setup(entry, rules(race_rules), tyre_times=tyre_times)
        return _plan_fig(s) if s.car is not None else None
    except (TypeError, ValueError, ArithmeticError, KeyError, AttributeError):
        return None


def _fewest(s: _Setup) -> int | None:
    return raceplan._fewest(s.car, s.env())


def _builds(s: _Setup, env: dict, shapes, n: int, key=None) -> list[dict]:
    """raceplan's layouts of these shapes with n stops, each as it lays them out, again with no
    stint longer than a set lasts (tyre_life), and again with no stint longer than a set lasts with
    the room every stop keeps (STOP_ROOM_LAPS); those that lay out."""
    cars = [(s.car, False), (s.car, True)]
    if s.car.wear:
        roomy = replace(s.car, limit=min(100.0, s.car.limit + STOP_ROOM_LAPS * s.car.wear))
        cars.append((roomy, True))
    got = [raceplan._build(car, env, shape, n, key=key, tyre_life=life) for shape in shapes for car, life in cars]
    return [r for r in got if r is not None]


def _a_shapes(n: int) -> tuple:
    """Plan A's layouts with n stops: (shapes, key)."""
    return (("even",), "no_stop") if n == 0 else (("long_first", "even"), None)


def _sets_at(got: dict, i: int, total: int) -> tuple[float, list[tuple]] | None:
    """The sets of the corners stop i changes, the one taken off and the one put on: (the most worn
    of them when it comes off (% worn; the new set at its next change or the flag), and for each
    group of those corners with the same sets (fitted and taken off on the same laps: the fronts
    and the rears differ where the rears were kept before) (the corners, the fewest and the most laps
    one of their sets does)). None when the stop changes none or there is no wear figure."""
    laps, tyres, stops = got["stop_laps"], got["tyres"], got["stops"]
    if not tyres[i]:
        return None
    flag = (got.get("flag") or {}).get("wear") or {}
    worn, groups = [], {}

    def wear_of(w: dict, c: str):
        return w.get(c, w.get("worst")) if isinstance(w, dict) else None

    for c in [w for w in WHEELS if w in tyres[i]]:
        fitted = next((laps[j] for j in range(i - 1, -1, -1) if c in tyres[j]), 0)
        off = next((j for j in range(i + 1, len(laps)) if c in tyres[j]), None)
        worn += [wear_of(stops[i]["wear"], c), wear_of(stops[off]["wear"] if off is not None else flag, c)]
        runs = (laps[i] - fitted, (laps[off] if off is not None else total) - laps[i])
        groups.setdefault(runs, []).append(c)
    if any(w is None for w in worn):
        return None
    return max(worn), [(tuple(cs), min(runs), max(runs)) for runs, cs in groups.items()]


def _set_words(corners, both: bool = True) -> str:
    """Who does the laps in a "placed" line: "both front sets", "both rear sets", "both left sets",
    "both right sets", "the sets" (all four), "both front right tyres" (one). Not `both` (one group
    of several in the line): "front sets", "front right tyres", "FL FR RL sets"."""
    got = set(corners)
    if len(got) == 4:
        return "the sets"
    pair = next((words.lower() for g, words in GROUPS if set(g) == got), None)
    first = "both " if both else ""
    if pair:
        return f"{first}{pair[:-1]} sets"
    if len(got) == 1:
        return f"{first}{WHEEL_WORDS[next(iter(got))].lower()} tyres"
    return "the sets" if both else " ".join(c for c in WHEELS if c in got) + " sets"


def _do_words(few: int, most: int) -> str:
    return f"{few} laps" if few == most else f"{few} to {most} laps"


def _place(s: _Setup, got: dict, fixed: int = 0) -> dict:
    """The plan with each stop that changes tyres placed for the tyres as well as the fuel (see the
    module's notes): moved, one at a time and the others held, to the lap where the sets it takes off
    and puts on are worn most alike (of those as alike, the quickest), among the laps where the plan
    passes every check and that stop still changes tyres; with the fade the practice measured, to a
    lap PLACE_GAIN_S quicker than that instead. Twice over, as moving one stop changes the sets of
    the others. `fixed`: the stops before this one stay (Plan B's short first stop). The tyres are
    chosen afresh at every lap looked at, the start load sized for the first stint. The plan comes
    back with "placed": one line for each stop ("" where the stop was not placed for the tyres: it
    changes none, the fuel leaves it one lap, or the quickest lap is where the sets do even stints).
    A plan with no stop, or no wear figure, comes back as it is."""
    n = len(got.get("stop_laps") or [])
    if not got.get("stops") or s.car.wear is None or not s.rates or any(r is None for r in s.rates):
        return dict(got, placed=[""] * n)
    shape, total = got.get("shape"), s.total
    cur, why = got, [None] * n
    for _ in range(2):
        moved = False
        for i in range(fixed, n):
            if not cur["tyres"][i]:
                continue
            laps = cur["stop_laps"]
            lo = laps[i - 1] + 1 if i else FIRST_STOP_LAP
            hi = laps[i + 1] - 1 if i + 1 < n else total - 1
            options = []
            for lap in range(lo, hi + 1):
                w = cur if lap == laps[i] else _work(s, laps[:i] + [lap] + laps[i + 1:], strict=True)
                if w.get("stops") is None or not w.get("ok") or not w["tyres"][i]:
                    continue
                sets = _sets_at(w, i, total)
                if sets is not None:
                    options.append((lap, w, sets))
            if len(options) < 2:
                continue                                  # (one lap or none: the fuel places it)
            even = min(options, key=lambda o: (round(o[2][0], 1), o[1]["total_s"], o[0]))
            quick = min(options, key=lambda o: (o[1]["total_s"], o[0]))
            # (Said only where the tyres and the time want different laps: where they agree, the
            # fuel and the time put it there anyway.)
            pick, words = even, ("sets",) if quick[0] != even[0] else None
            if s.pace and quick[1]["total_s"] < even[1]["total_s"] - PLACE_GAIN_S - 1e-9:
                pick, words = quick, ("quicker", even[1]["total_s"] - quick[1]["total_s"], even[0])
            if pick[0] != laps[i]:
                moved = True
            cur, why[i] = pick[1], words
        if not moved:
            break
    placed = []
    for i in range(n):
        sets = _sets_at(cur, i, total) if why[i] else None
        if sets is None:
            placed.append("")
        elif why[i][0] == "quicker":
            placed.append(f"Lap {cur['stop_laps'][i]}: {why[i][1]:.0f} s quicker than lap {why[i][2]}, "
                          "counting the tyre fade")
        elif len(sets[1]) == 1:
            corners, few, most = sets[1][0]
            placed.append(f"Lap {cur['stop_laps'][i]}: {_set_words(corners)} do {_do_words(few, most)}")
        else:
            # (Sets with different laps behind them, the rears kept at an earlier stop: each said.)
            placed.append(f"Lap {cur['stop_laps'][i]}: " + ", ".join(
                f"{_set_words(corners, both=False)} do {_do_words(few, most)}" for corners, few, most in sets[1]))
    return dict(cur, shape=shape, placed=placed)


def _tyre_fewest(s: _Setup) -> int:
    """The fewest stops the tyres allow, at the least (no plan with fewer passes the checks): every
    set of the corner that wears most lasts its laps to the limit less the room every stop and the
    flag keep (STOP_ROOM_LAPS), and its sets run the race and the formation laps between them. 0
    with no wear figure."""
    rate = max((r for r in s.rates if r), default=None)
    life = None if not rate else (100.0 - s.car.limit) / rate - STOP_ROOM_LAPS
    if not life or life <= 0:
        return 0
    return max(0, math.ceil((s.total + s.form) / life - 1e-9) - 1)


def _counts(s: _Setup, fewest: int) -> list[tuple[int, int]]:
    """The stop counts looked at, as (from, to) ranges in turn: the fewest the fuel needs to
    MORE_STOPS more; then, where the tyres need more stops than that (a long race: every set
    with room), the fewest the tyres allow to MORE_STOPS more (up to raceplan.MAX_STOPS)."""
    out = [(fewest, fewest + MORE_STOPS)]
    tyres = _tyre_fewest(s)
    if fewest + MORE_STOPS < tyres <= raceplan.MAX_STOPS:
        out.append((tyres, min(tyres + MORE_STOPS, raceplan.MAX_STOPS)))
    return out


def _needed(s: _Setup, env: dict, fewest: int) -> int:
    """The fewest stops a plan passes every check with (Plan A's): the fewest the fuel needs, or
    more when the tyres need them (see _counts); the fuel's fewest when none does."""
    for low, top in _counts(s, fewest):
        for n in range(low, top + 1):
            shapes, key = _a_shapes(n)
            if any(_work(s, r["laps"], light=True)["ok"] for r in _builds(s, env, shapes, n, key)):
                return n
    return fewest


def plan_race(entry, race_rules, wet_entry=None, tyre_times=None, forecast=None) -> dict:
    """Plan A, B and C for a race. `entry`: the car book entry for the car at the track
    (datarun.read_book's, or CarBook.entry's); `race_rules`: see rules(); `wet_entry`: the car
    book's wet entry for the same car and track, if there is one (the wet fills are then not
    estimates); `tyre_times`: the pit-time learning's tyre times for the class ({"tyres2_s",
    "tyres4_s", "n"}: pitbook.tyre_times), when there are some (see two_tyre_s); `forecast`: the
    game's forecast points for the race (weather.forecast_nodes' form), or None (mark_forecast).

    {"ok": a plan could be made, "why": why not in one line (NO_DATA_WORDS for a car with no 60 or
    90 minute session) or None, "race_laps", "timed", "fewest_stops", "recommended": "A", "B", "C"
    or None, "notes": [lines], "tyre_names": tyre_names(), "wear": "corners", "worst" or None,
    "rules": the rules as taken, "fig": the figures with the multipliers in ({name: number}, and
    "corners": [FL, FR, RL, RR] or None, "fade_measured", "tyres2_s": _plan_fig), "rain_words", "plans": [{"letter", "name", "shape",
    "same_as": the letter it matches or None, "same_words": SAME_WORDS or None, "recommended",
    "vs_best_s", and the plan: "ok", "reasons", "risk", "stop_laps", "tyres" (the corners changed
    at each stop), "start": {"energy_pct", "energy_laps", "fuel_ratio", "fuel_l", "fuel_laps",
    "tyres"}, "stops": [{"n", "lap", "window": [earliest, latest], "energy_pct", "energy_laps",
    "fuel_ratio", "fuel_l" (after the fill), "fuel_laps" (the laps those litres last), "add_l", "arrive_l", "wear": {"FL", "FR", "RL", "RR"}
    or {"worst"} (% worn when you box: for the sums, never shown), "left": the same as whole % left (what every card shows
    and Bernie says: tyreleft.py), "corners", "tyres", "why": why those tyres (_why), "wet": {"energy_pct", "energy_laps",
    "fuel_ratio", "fuel_l", "fuel_laps", "laps", "tyres", "estimate"} or None, "rain": the forecast
    mark of the stint after it (mark_forecast) or None}], "placed": [why each stop is
    on its lap when the tyres placed it, "" else (_place)], "flag": {"lap", "wear", "left", "new": the
    corners new since the last stop, "text": flag_text's line}, "stop_count", "new_tyres_used",
    "tyre_sets_used", "pit_time_s", "track_time_s", "total_s"}], "forecast": weather.forecast_view's
    of the race's forecast, or None}. The start has "rain" too (the stint to the first stop).
    A race with no stop has Plan A only. Never raises."""
    race = rules(race_rules)
    out = {"ok": False, "why": None, "race_laps": None, "timed": None, "fewest_stops": None, "recommended": None,
           "notes": [], "tyre_names": tyre_names(entry, race), "wear": None, "rules": race, "fig": None,
           "rain_words": RAIN_WORDS, "plans": [], "forecast": wx.forecast_view(forecast)}
    try:
        s, why = _setup(entry, race, wet_entry, tyre_times)
        if s is None:
            out["why"] = why
            return out
        out.update(race_laps=s.total, timed=s.timed, notes=_notes(s),
                   wear="corners" if s.corners_known else "worst" if s.car.wear else None, fig=_plan_fig(s))
        env = s.env()
        fewest = raceplan._fewest(s.car, env)
        if fewest is None:
            out["why"] = "The car does not reach the flag on these figures, with any number of stops."
            return out
        out["fewest_stops"] = fewest

        worked: dict = {}

        def work(r) -> dict | None:
            if r is None:
                return None
            key = tuple(r["laps"])
            if key not in worked:
                worked[key] = dict(_work(s, r["laps"]), shape=r["key"])
            return worked[key]

        def layouts(shapes, n: int, key=None) -> list[dict]:
            got = [work(r) for r in _builds(s, env, shapes, n, key)]
            return [g for g in got if g is not None and g.get("stops") is not None]

        def first_ok(pick, low: int, top: int, fixed: int = 0) -> dict | None:
            """The quickest plan with the fewest stops, from `low` to `top`, that passes every
            check, each layout's tyre stops placed for the tyres first (_place; `fixed`: the
            stops before this one stay); with none, the quickest with the fewest stops there is one
            (shown red, with its reasons)."""
            first = None
            for n in range(low, top + 1):
                got = sorted((_place(s, g, fixed) for g in pick(n)), key=lambda g: (not g["ok"], g["total_s"]))
                if not got:
                    continue
                first = first or got[0]
                if got[0]["ok"]:
                    return got[0]
            return first

        # A: full stints, the fewest stops inside the wear limit (more stops than the fuel needs
        # when the tyres need them). B: a light start with A's stops. C: one stop more than A.
        life = raceplan._tyre_life(s.car, env, fewest) if fewest else None
        # (A long race whose tyres need more stops than that: the fewest the tyres allow on, _counts.
        # With none that passes, the red plan with the fewest stops.)
        chosen = {"A": None}
        for low, high in _counts(s, fewest):
            got = first_ok(lambda n: layouts(_a_shapes(n)[0], n, _a_shapes(n)[1]), low, high)
            if got is not None and (chosen["A"] is None or got["ok"]):
                chosen["A"] = got
            if chosen["A"] is not None and chosen["A"]["ok"]:
                break
        a_stops = None if chosen["A"] is None else chosen["A"]["stop_count"]
        top = (a_stops if chosen["A"]["ok"] else fewest) + MORE_STOPS if a_stops is not None else fewest
        if a_stops:
            chosen["B"] = first_ok(lambda n: layouts(("short_first",), n), a_stops, top, fixed=1)
            chosen["C"] = first_ok(lambda n: layouts(("even",), n, "even_more")
                                   + ([work(life)] if life is not None and len(life["laps"]) == n else []),
                                   a_stops + 1, top, fixed=KEEP_ALL)
        made = []
        for letter in LETTERS:
            if chosen.get(letter) is None:
                continue
            plan = mark_forecast(_finish(s, dict(chosen[letter])), forecast, s.total)
            same = next((p["letter"] for p in made if p["stop_laps"] == plan["stop_laps"]
                         and p["tyres"] == plan["tyres"]), None)
            made.append(dict(plan, letter=letter, name=PLAN_NAMES[letter], same_as=same,
                             same_words=SAME_WORDS if same else None))
        if not made:
            out["why"] = "No plan works out on these figures: check the race length and the practice data."
            return out
        best = min(p["total_s"] for p in made)
        good = [p for p in made if p["ok"] and not p["same_as"]]
        rec = min(good, key=lambda p: p["total_s"])["letter"] if good else None
        for p in made:
            p["vs_best_s"] = round(p["total_s"] - best, 1)
            p["recommended"] = p["letter"] == rec
        if rec is None:
            out["notes"].append("No plan passes every check: see the red lines.")
        out.update(ok=True, plans=made, recommended=rec)
        return out
    except (TypeError, ValueError, ArithmeticError, KeyError, AttributeError, IndexError):
        out["why"] = out["why"] or "The plans could not be worked out on these figures."
        return out


# -- the change checker ------------------------------------------------------------------------------

def check(entry, race_rules, *, stop_laps, tyres=None, start_energy_pct=None, start_fuel_l=None,
          wet_entry=None, tyre_times=None, forecast=None) -> dict:
    """A plan as the driver changed it, worked out again and checked: the stops at `stop_laps`, the
    tyres at each (`tyres`: one for each stop, a list of corners changed (["FL", "FR"]), True for
    all four, False or None for none; no list: chosen here), the start energy (or, a car on litres,
    the litres) held when given, else sized for the first stint. `tyre_times` and `forecast`: as
    plan_race's (the stints marked: mark_forecast).

    plan_race's plan with "ok" and "reasons" (one line each, and "ok" False when there are any),
    "fewest_stops" and "why" (None, or why nothing could be worked: no practice data, no race
    length). From the fewest stops the race needs to MORE_STOPS more. Every fill is worked out
    again: the driver never types one. A tyre choice that does not work is refused and said, never
    swapped. Never raises."""
    race = rules(race_rules)
    try:
        s, why = _setup(entry, race, wet_entry, tyre_times)
        if s is None:
            return {"ok": False, "reasons": [why], "why": why}
        fewest = _fewest(s)
        laps = list(stop_laps) if isinstance(stop_laps, (list, tuple)) else None
        if laps is None:
            return {"ok": False, "reasons": ["No box laps given."], "why": None}
        given = {"energy_pct": start_energy_pct, "fuel_l": start_fuel_l} \
            if start_energy_pct is not None or start_fuel_l is not None else None
        got = _work(s, laps, tyres, given)
        if fewest is not None and len(laps) < fewest:
            got["reasons"] = [f"This race needs at least {fewest} {'stop' if fewest == 1 else 'stops'}."] \
                + got.get("reasons", [])
        elif fewest is not None and len(laps) > fewest + MORE_STOPS \
                and len(laps) > _needed(s, s.env(), fewest) + MORE_STOPS:
            most = _needed(s, s.env(), fewest) + MORE_STOPS
            got["reasons"] = [f"At most {most} stops: the fewest the race needs and "
                              f"{MORE_STOPS} more."] + got.get("reasons", [])
        got["ok"] = bool(got.get("ok")) and not got["reasons"]
        if got.get("stops") is not None:
            mark_forecast(_finish(s, got), forecast, s.total)
        return dict(got, fewest_stops=fewest, why=None)
    except (TypeError, ValueError, ArithmeticError, KeyError, AttributeError, IndexError):
        return {"ok": False, "reasons": ["The plan could not be worked out on these figures."], "why": None}


def move_stop(stop_laps, i: int, by: int) -> list[int]:
    """The box laps with stop i moved `by` laps (the - / + on its box lap); check() says whether it
    works."""
    laps = list(stop_laps)
    if 0 <= i < len(laps):
        laps[i] += int(by)
    return laps


def add_stop(entry, race_rules, stop_laps) -> list[int] | None:
    """The box laps with one stop more, every stint about the same length (raceplan's even layout);
    None when there is no such layout, or the plan would have more than MORE_STOPS stops over the
    fewest. The tyres at the new stops are chosen afresh by check() (no list given)."""
    return _restop(entry, race_rules, len(list(stop_laps)) + 1)


def remove_stop(entry, race_rules, stop_laps) -> list[int] | None:
    """The box laps with one stop fewer, laid out evenly; None below the fewest the race needs."""
    return _restop(entry, race_rules, len(list(stop_laps)) - 1)


def _restop(entry, race_rules, n: int) -> list[int] | None:
    race = rules(race_rules)
    try:
        s, _ = _setup(entry, race)
        if s is None or n < 0:
            return None
        env = s.env()
        fewest = raceplan._fewest(s.car, env)
        if fewest is None or n < fewest or (n > fewest + MORE_STOPS and n > _needed(s, env, fewest) + MORE_STOPS):
            return None
        got = raceplan._build(s.car, env, "even", n, key="no_stop" if n == 0 else "even")
        return None if got is None else list(got["laps"])
    except (TypeError, ValueError, ArithmeticError, KeyError, AttributeError, IndexError):
        return None


# -- the words on the cards --------------------------------------------------------------------------

def fuel_text(load: dict | None) -> str:
    """A start or a stop's fuel as the cards show it, in the game's order: "Energy 50% · 10 laps ·
    Ratio 0.92 · 46 L"; a car on litres only: "46 L · 14 laps"."""
    if not isinstance(load, dict):
        return ""
    bits = []
    if load.get("energy_pct") is not None:
        bits.append(f"Energy {load['energy_pct']:.0f}%")
        if load.get("energy_laps") is not None:
            bits.append(f"{math.floor(load['energy_laps'] + 1e-9):.0f} laps")
        if load.get("fuel_ratio") is not None:
            bits.append(f"Ratio {load['fuel_ratio']:.2f}")
        if load.get("fuel_l") is not None:
            bits.append(f"{load['fuel_l']:.0f} L")
    elif load.get("fuel_l") is not None:
        bits.append(f"{load['fuel_l']:.0f} L")
        laps = load.get("fuel_laps") if load.get("fuel_laps") is not None else load.get("laps")
        if laps is not None:
            bits.append(f"{math.floor(laps + 1e-9):.0f} laps")
    return " · ".join(bits)


def wear_text(wear: dict | None) -> str:
    """The tyres when you box, as the cards show them: % LEFT, a new tyre 100% (as the game shows
    tread; `wear` is % worn: tyreleft.py): "Tyres left: FL 59%  FR 57%  RL 70%  RR 69%", or "Tyres
    57% left (worst tyre)"; "" with no wear figure."""
    left = tyreleft.left_view(wear)
    if left is None:
        return ""
    if "worst" in left:
        return "" if left["worst"] is None else f"Tyres {left['worst']}% left (worst tyre)"
    if all(left.get(c) is None for c in WHEELS):
        return ""
    return "Tyres left: " + "  ".join(f"{c} {'-' if left.get(c) is None else str(left[c]) + '%'}" for c in WHEELS)


WET_HEAD = "If wet:"
ESTIMATE_WORDS = "(estimate)"


def wet_text(wet: dict | None, rain: dict | None = None) -> str:
    """A stop's "if wet" fill as the cards show it, in the game's order, marked "(estimate)" unless
    it was worked on wet figures: "If wet: Energy 55% · 11 laps · Ratio 0.92 · 50 L (estimate)"; a
    car on litres only: "If wet: 50 L · 14 laps (estimate)"; "" with none. A stint the game's
    forecast marks (`rain`: the stop's "rain") says so first: "Forecast rain 40% from lap 18. If wet:
    Energy 55% ..." (the mark alone for a car with no wet fill)."""
    mark = wx.rain_text(rain)
    text = fuel_text(wet)
    if not text:
        return mark
    fill = f"{WET_HEAD} {text}" + (f" {ESTIMATE_WORDS}" if wet.get("estimate") is not False else "")
    return f"{mark}. {fill}" if mark else fill


def mark_forecast(plan: dict | None, forecast, total_laps) -> dict | None:
    """`plan` (a plan's card: "start", "stops" with their "lap") with the game's forecast marks put
    in (weather.stint_rain): the start's "rain" for the stint to the first stop, each stop's "rain"
    for the stint after it, to the next stop or the flag at `total_laps`; each None when the forecast
    gives that stint no chance at or above weather.FORECAST_MARK_PCT, every one None with no race
    length. With no forecast at all nothing is put in. Nothing else changes: not a fill, a stop or a
    tyre. The same dict, changed in place. Never raises."""
    if not isinstance(plan, dict) or not wx.forecast_nodes(forecast):
        return plan
    try:
        stops = [s for s in plan.get("stops") or [] if isinstance(s, dict)]
        laps = [s.get("lap") for s in stops]
        marks = wx.stint_rain(forecast, laps, total_laps) \
            if all(isinstance(x, int) and not isinstance(x, bool) for x in laps) else []
        marks = (list(marks) + [None] * (len(stops) + 1))[:len(stops) + 1]
        if isinstance(plan.get("start"), dict):
            plan["start"]["rain"] = marks[0]
        for s, mark in zip(stops, marks[1:]):
            s["rain"] = mark
    except (TypeError, ValueError, ArithmeticError):
        pass
    return plan


def brief_forecast(card: dict | None, forecast) -> dict | None:
    """A race brief (brief()'s) with the game's forecast for the race (`forecast`: its points, or
    None): a copy, its stints marked (mark_forecast, on the brief's race laps) and "forecast":
    weather.forecast_view's. The brief as given when it is not one, or with no forecast. Never raises."""
    if not isinstance(card, dict) or not wx.forecast_nodes(forecast):
        return card
    out = dict(card, start=dict(card["start"]) if isinstance(card.get("start"), dict) else card.get("start"),
               stops=[dict(s) if isinstance(s, dict) else s for s in card.get("stops") or []],
               forecast=wx.forecast_view(forecast))
    return mark_forecast(out, forecast, card.get("race_laps"))


# -- the race brief (Main and Bernie, from a saved plan) ---------------------------------------------

BRIEF_SESSIONS = range(1, 10)   # practice (1 to 4), qualifying (5 to 8) and warm-up (9): never test day or race


def _book_fig(kept) -> dict:
    """A saved plan's figures ({name: number}) as a car book entry's ({name: {"v", "from"}})."""
    kept = kept if isinstance(kept, dict) else {}
    return {name: {"v": v, "from": "game"} for name, v in raceplan.values(kept).items() if v is not None}


def _brief_entry(saved: dict) -> dict:
    """A car book entry made from a saved plan's own figures (they have the race's multipliers in
    already), so the plan is worked out again with nothing but the plan: on any PC, and after the
    practice data it was made from has gone. A fade the practice measured is kept as measured
    ("fade_measured"), so it counts in the tyre choice as it did in the dialog."""
    part = saved.get("plan") if isinstance(saved.get("plan"), dict) else {}
    kept = part.get("fig") if isinstance(part.get("fig"), dict) else {}
    fig = _book_fig(kept)
    corners = kept.get("corners")
    if isinstance(corners, list) and len(corners) == 4 and all(_num(c) is not None for c in corners):
        for name, c in zip(raceplan.CORNER_FIGURES, corners):
            fig[name] = {"v": _num(c), "from": "game"}
    if kept.get("fade_measured") is True and "fade_s_per_lap" in fig:
        fig["fade_s_per_lap"] = dict(fig["fade_s_per_lap"], **{"from": "measured"})
    return {"game": saved.get("game"), "track": saved.get("track"), "car": saved.get("car"), "cls": saved.get("cls"),
            "kind": saved.get("kind"), "sessions": {"60": "plan"}, "fig": fig,
            "tyres": list(saved.get("tyres") or []), "tyre_name": saved.get("tyre_name")}


def _brief_wet_entry(saved: dict) -> dict | None:
    """The car book's wet figures the plan was saved with (its "wet_fig", the multipliers in) as a
    wet entry, so its "if wet" fills are not estimates; None when it kept none."""
    part = saved.get("plan") if isinstance(saved.get("plan"), dict) else {}
    fig = _book_fig(part.get("wet_fig"))
    if not fig:
        return None
    return {"game": saved.get("game"), "track": saved.get("track"), "car": saved.get("car"), "cls": saved.get("cls"),
            "kind": "wet", "sessions": {"60": "plan"}, "fig": fig}


def _brief_tyre_times(saved: dict) -> dict | None:
    """The box time for one or two tyres the plan was made with ("tyres2_s" in its figures), as
    tyre_times; None with none."""
    part = saved.get("plan") if isinstance(saved.get("plan"), dict) else {}
    two = _num((part.get("fig") or {}).get("tyres2_s")) if isinstance(part.get("fig"), dict) else None
    return None if two is None else {"tyres2_s": two}


def _brief_rules(saved: dict) -> dict:
    """The plan's race rules with the multipliers taken as 1: its figures have them in already."""
    return dict(rules(saved.get("rules")), wear_x=1.0, fuel_x=1.0)


def brief(saved) -> dict | None:
    """The race brief for a saved plan (savedplans.clean's form): the plan worked out again on its
    own figures, start load held and tyres as saved, so the fills are those the race calls.

    {"id", "title" (the plan's name), "game", "track", "car", "cls", "kind", "letter", "plan_name",
    "race": {"laps", "minutes"}, "race_laps", "timed", "formation_laps", "ok", "reasons", "wear":
    "corners", "worst" or None, "start": {"energy_pct", "energy_laps", "fuel_ratio", "fuel_l",
    "fuel_laps", "tyres"}, "stops": [{"n", "lap", "window", "energy_pct", "energy_laps",
    "fuel_ratio", "fuel_l", "fuel_laps", "add_l", "wear", "left", "corners", "tyres", "why": why those
    tyres ("" with none), "wet": the "if wet" fill as plan_race gives it, or None}], "stop_laps", "flag": {"lap", "wear",
    "left", "new", "text": as plan_race's} or None}. The wet
    fills are on the wet figures the plan was saved with ("wet_fig"), else estimates. A plan that
    cannot be worked out (no fuel figure kept) still has its box laps and tyres, with no fuel. None
    when it is not a saved plan. Never raises."""
    if not isinstance(saved, dict) or not isinstance(saved.get("plan"), dict):
        return None
    try:
        part = saved["plan"]
        race = _brief_rules(saved)
        entry = _brief_entry(saved)
        names = tyre_names(entry, race)
        laps = [int(x) for x in part.get("stop_laps") or [] if isinstance(x, int) and not isinstance(x, bool)]
        tyres = [list(t) if isinstance(t, (list, tuple)) else [] for t in part.get("tyres") or []]
        tyres = (tyres + [[]] * len(laps))[:len(laps)]
        start = part.get("start") if isinstance(part.get("start"), dict) else {}
        energy = _num(start.get("energy_pct"))
        got = check(entry, race, stop_laps=laps, tyres=tyres, start_energy_pct=energy,
                    start_fuel_l=None if energy is not None else _num(start.get("fuel_l")),
                    wet_entry=_brief_wet_entry(saved), tyre_times=_brief_tyre_times(saved))
        lap_s = _num((entry["fig"].get("lap_s") or {}).get("v"))
        length = raceplan.race_laps(race.get("laps"), race.get("minutes"), lap_s)
        letter = part.get("letter") if part.get("letter") in LETTERS else None
        out = {"id": saved.get("id"), "title": saved.get("name") or "Race plan", "game": saved.get("game"),
               "track": saved.get("track"), "car": saved.get("car"), "cls": saved.get("cls"),
               "kind": saved.get("kind") or "dry", "letter": letter, "plan_name": PLAN_NAMES.get(letter),
               "race": {"laps": race.get("laps"), "minutes": race.get("minutes")},
               "race_laps": None if length is None else length["laps"], "timed": "laps" not in race,
               "formation_laps": race["formation_laps"], "stop_laps": list(laps),
               "ok": bool(got.get("ok")), "reasons": list(got.get("reasons") or [])[:3]}
        corners_known = _corner_rates(entry) is not None
        out["wear"] = "corners" if corners_known else "worst" if (entry["fig"].get("wear_per_lap") or {}).get("v") else None
        if got.get("stops") is not None and isinstance(got.get("start"), dict):
            keep = ("n", "lap", "window", "energy_pct", "energy_laps", "fuel_ratio", "fuel_l", "fuel_laps", "add_l",
                    "wear", "left", "corners", "tyres", "why", "wet")
            out.update(start=dict(got["start"]), stops=[{k: s.get(k) for k in keep} for s in got["stops"]],
                       flag=got.get("flag"))
        else:
            # The plan as saved, words only: its box laps and its tyres, the start load as kept.
            out.update(start=dict({k: start.get(k) for k in raceplan._START},
                                  tyres=tyre_words(OPTIONS[1], names["dry"])),
                       stops=[{"n": i + 1, "lap": lap, "window": None, "energy_pct": None, "energy_laps": None,
                               "fuel_ratio": None, "fuel_l": None, "fuel_laps": None, "add_l": None, "wear": None,
                               "left": None, "corners": [c for c in WHEELS if c in t], "tyres": tyre_words(t, names["dry"]),
                               "why": "", "wet": None}
                              for i, (lap, t) in enumerate(zip(laps, tyres))], flag=None)
        return out
    except (TypeError, ValueError, ArithmeticError, KeyError, AttributeError, IndexError):
        return None


def executed(saved) -> dict | None:
    """A saved plan as the race follows it (raceplan.clean's form, for raceplan.save and the
    engineer's set_baseline): its race length, tyre sets and formation laps, its box laps, new
    tyres or not at each stop ("new_tyres") and the corners each stop changes ("tyre_corners": a
    list for each stop, [] for none, all four for a new set, so "Front Mediums. Keep Rears." is
    called in the race as the brief says it), its start load (as its brief works it out, so the
    race starts from what Bernie said; as saved when it cannot be) and its figures with the
    multipliers in, each corner's wear a lap too ("corner_wear", when the plan has them); with its
    name ("title"), its id ("plan_id"), the conditions it was made for ("kind") and the dry tyre's
    name. None when it is not one."""
    if not isinstance(saved, dict) or not isinstance(saved.get("plan"), dict):
        return None
    part, race = saved["plan"], rules(saved.get("rules"))
    start = part.get("start") if isinstance(part.get("start"), dict) else {}
    worked = (brief(saved) or {}).get("start") or {}
    if worked.get("energy_pct") is not None or worked.get("fuel_l") is not None:
        start = {k: worked.get(k) for k in raceplan._START}
    laps = part.get("stop_laps") or []
    tyres = (list(part.get("tyres") or []) + [[]] * len(laps))[:len(laps)]
    shape = part.get("shape") if part.get("shape") in raceplan.NAMES else ("even" if laps else "no_stop")
    length = {"laps": race["laps"]} if "laps" in race else {"minutes": race.get("minutes")}
    if race.get("tyre_sets") is not None:
        length["tyre_sets"] = race["tyre_sets"]
    length["formation_laps"] = race["formation_laps"]
    fig = {k: v for k, v in raceplan.values(part.get("fig")).items() if v is not None}
    corners = [[c for c in WHEELS if c in (t if isinstance(t, (list, tuple)) else ())] for t in tyres]
    kept = part.get("fig").get("corners") if isinstance(part.get("fig"), dict) else None
    return raceplan.clean({"game": saved.get("game"), "track": saved.get("track"), "car": saved.get("car"),
                           "cls": saved.get("cls"), "race": length, "shape": shape, "stop_laps": list(laps),
                           "new_tyres": [bool(c) for c in corners], "tyre_corners": corners,
                           "corner_wear": kept, "start": start, "fig": fig,
                           "title": saved.get("name"), "plan_id": saved.get("id"), "kind": saved.get("kind"),
                           "tyre_name": saved.get("tyre_name")})


def from_executed(plan) -> dict | None:
    """The race plan as the race follows it (raceplan.clean's form) as a saved plan, for its brief
    when the saved plan it came from is not there any more (or it was saved by an earlier version):
    the corners each stop changes as the plan keeps them ("tyre_corners"; a plan from before: all four
    tyres at a stop that takes a new set, none at the others), and each corner's wear when it keeps
    them ("corner_wear"; else the worst tyre's only)."""
    if not isinstance(plan, dict) or not isinstance(plan.get("stop_laps"), list):
        return None
    race = plan.get("race") if isinstance(plan.get("race"), dict) else {}
    new = list(plan.get("new_tyres") or [])
    given = plan.get("tyre_corners") if isinstance(plan.get("tyre_corners"), list) else None
    tyres = []
    for i, t in enumerate(new):
        c = given[i] if given is not None and i < len(given) else None
        tyres.append([w for w in WHEELS if w in c] if isinstance(c, list) and bool(c) == bool(t)
                     else list(WHEELS) if t else [])
    wear = plan.get("corner_wear")
    return {"id": plan.get("plan_id"), "name": plan.get("title") or plan.get("name"), "game": plan.get("game"),
            "track": plan.get("track"), "car": plan.get("car"), "cls": plan.get("cls"),
            "kind": plan.get("kind") or "dry", "rules": dict(race, dry_tyre=plan.get("tyre_name")),
            "tyre_name": plan.get("tyre_name"), "tyres": [],
            "plan": {"letter": None, "shape": plan.get("shape"), "stop_laps": list(plan["stop_laps"]),
                     "tyres": tyres, "start": plan.get("start"),
                     "fig": dict(plan.get("fig") or {}, corners=list(wear) if isinstance(wear, list) else None)}}
