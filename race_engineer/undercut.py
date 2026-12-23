"""Tyre fade, the rivals' next stops, and the undercut.

Tyre fade is how much slower a car laps for each lap its tyres have done. It is measured from
clean laps on the current set (the player) or in the current stint (other cars), with the fuel
burn taken out: a car gets lighter as it burns fuel, and that hides some of the fade. The line
through lap time against tyre age is the Theil-Sen line (the middle of the slopes between every
pair of laps), so one slow lap in traffic does not tilt it; its uncertainty comes from how far
the laps sit from the line. At least MIN_LAPS clean laps are needed to show it, OFFER_MIN_LAPS
before an undercut is offered on it.

The fuel effect (seconds a lap per litre on board) is measured from the player's laps when the
data can show it: within one set of tyres, fuel and tyre age only move apart when fuel goes in
at a stop that keeps the tyres. Otherwise FUEL_S_PER_L is assumed (give or take FUEL_SE_ASSUMED).

The other cars' stops (Stints, rival_stop). Each pit visit is timed: the lane entry, how long the
car stood still in its box, the lane exit, a full-course yellow at any time in it, a local yellow in
the entry sector, a garage visit. A visit with no standing is a drive-through: not a stop (its stint
and tyre age go on). Any other stop ends the stint (a new load of fuel); what it did to the tyres is
the final verdict's (stopwatch.py: the visit is handed over at the lane exit, judged from the fuel,
tyres, damage, swap and penalty evidence against the expected stand, and the tyre age is set from
the final verdict three seconds later, and again if a revision changes it: apply_tyres). Without
the session time (no timing at all) a stop is taken as one that changed the tyres, as before. When a
car is next due in:
  - from its own stints (the middle of its stint lengths, the longer of two): "its stints"; a
    single stint shorter than EARLY_STINT_SHARE of the middle of the class's first stops (this
    session's once usable, else earlier races here's), or with neither known of the player's laps
    on a tank (an early stop), is not used. At Barcelona every car of the class stopped on laps 16
    to 19 on a 32-lap tank: tyre stints, each car's own guide to its next stop. A single stint has
    no spread of its own: its range is as wide as the class's stints (or first stops) go;
  - a car with none of its own: the class's stops this session (the middle of the first stops of
    the class's cars seen from the start, or of their stints between two stops), once
    CLASS_MIN_CARS cars have them and at least as many have made that stop as are still out on it
    (before then only the early stoppers are in): "class". The player's own stops and stops under
    a full-course yellow are not the class's (Stints.update(own_id=...); a yellow stop's stand is);
  - else earlier races at this track in this class (history.py, the lap logs, only races of this
    length and tank: history.class_stops; for the player's class dropped when they stop later than
    a tank goes: check_history): "history" (also when the car is already past the latest of the
    class's first stops so far: the early ones). A stop lap from here alone is less sure: its range
    is HIST_DUE_SLACK_LAPS wider each way in the rejoin, and "ahead of #n" is never said on it;
  - else not known (None): no undercut or cover is offered against it, and the rejoin sums take
    it to stay out -- but no further than a tank goes for a car of the player's class seen since
    its last fill (tank_stop; engineer._rejoin_field), as not known once a car of the class has
    stopped early this session (early_stops). The player's own plan is never used for another car: at Barcelona every AI car
    stopped on laps 16 to 19 while the player's long plan said 32.
Each comes with the range seen (the shortest and longest), and the time the car is expected to
stand: the middle of its own stands, else of the class's this session, else of earlier races here,
else RIVAL_SERVICE_S
(assumed, give or take STAND_SE_ASSUMED). The same model is used for the undercut, the cover and
where the player comes out (rejoin.py, engineer.py).

The undercut: pitting k laps before the car ahead is due, the player runs those k laps on new
tyres while it runs on its old ones. Against stopping on the same lap as them, that gains

    k x (your fade x your tyre age at the stop - fuel effect x litres added) - cold tyres
      - (your stop - their stop)   [the lane and the time stood: your repair, a swap, a bigger fill]
      - what the earlier stop costs later in the race (more fuel at a later stop, an extra stop)

and the undercut works if that beats the gap to them at their stop (their own fade included),
with UNDERCUT_MARGIN_S to spare, at the low end of both (a t-quantile of the fade's uncertainty,
with the fuel effect's, the cold tyres' and their stand's). It is the classic sum (their
worn-tyre lap against your new-tyre lap, k times, less the out-lap and the difference in the
stops) arranged so that the car ahead's fade sits in the gap. The cover is the same sum from the
car behind's side: its fade, its fuel and its own stop against yours, judged at the cover's own
lap with the uncertainty of both. A car behind counts as boxed for the reactive cover only once it
has stood longer than its expected stand with no tyres for its likely fill (and any dent repair,
swap or penalty seen) plus 0.6 of a four-tyre change (stopwatch.FieldStops.boxed_for_tyres; iRacing
its own rule); after it leaves, only when its final verdict says tyres changed, seen or a strong
guess (stopwatch.FieldStops.reacted). A drive-through, a stop-go, a splash or a fuel-only stop is
never one.

A locked undercut or cover is checked again on every update (engineer._recheck_locked): called
off when its car has stood in its box first, or (an undercut) when the middle of its gain stays
short of the gap for UC_OFF_HOLD_S; the call-off stays on the screens UC_OFF_SHOW_S. A box lap is
offered only with ENTRY_MARGIN_S still to go to its pit entry.
"""
from __future__ import annotations

import math
import statistics
from dataclasses import dataclass, field

from .rejoin import RIVAL_SERVICE_S       # the assumed stand of a car with no stops seen
from .rejoin import after_phrase, entry_seen, place_phrase
from .stopwatch import other_car     # a slot handed to another car: the same test as FieldStops

MIN_LAPS = 5               # clean laps on a set before its fade is shown
OFFER_MIN_LAPS = 8         # ... and before an undercut is offered on it (5 laps gave the wrong sign)
FUEL_S_PER_L = 0.02        # assumed: lap time per litre on board (about 0.03 s a kg)
FUEL_SE_ASSUMED = 0.01     # give or take, when assumed (s a lap per litre)
FUEL_SE_MEASURED = 0.005   # ... when measured from the player's laps
COLD_TYRE_S = 1.5          # assumed: what the out-lap loses on cold new tyres, beyond the pit lane
COLD_SE_ASSUMED = 1.0      # give or take, when assumed
UNDERCUT_MARGIN_S = 1.0    # the undercut must beat the gap by this much to be offered
HOLD_S = 0.5               # an offer on screen stays until it is this much worse (no flicker)
HOLD_SHARE = 0.3           # an offer is held back while its gain's uncertainty is more than this share of it
MAX_EARLY_LAPS = 3         # pit at most this many laps before the car ahead is due
OFFER_HORIZON_LAPS = 3     # an undercut or cover is offered only for a stop at most this many laps away
SLOW_LAP = 1.04            # a lap this much slower than the stint's middle one is not a pace lap
FUEL_C_RANGE = (0.005, 0.08)   # a measured fuel effect outside this is noise: keep the assumption
TOP_LAPS = 30              # laps kept per stint for the fit (the most recent)
CLASS_MIN_CARS = 2         # the class's stops say when a car is due once this many cars have them
DRIVE_THROUGH_S = 1.0      # a pit visit standing less than this is a drive-through: not a stop
TYRE_CHANGE_S = 18.0       # four tyres (plans.Assumptions.tyre_change_s)
GARAGE_VISIT_S = 300.0     # a pit visit longer than this is a garage visit
STAND_SE_ASSUMED = 10.0    # give or take, when assumed
STAND_SE_MIN = 2.0         # the least uncertainty of a stand taken from stops seen
ENTRY_MARGIN_S = 8.0       # a box lap is offered only with at least this long to its pit entry (read, press, turn in)
FRESH_MAX_SHARE = 0.15     # new tyres are taken as at most this share of a lap quicker (a sanity cap)
REACH_MARGIN_S = 15.0      # the cover looks at class cars behind within one pit stop plus this
UC_OFF_HOLD_S = 5.0        # a locked undercut whose gain (its middle) stays short of the gap this long is called off
UC_OFF_SHOW_S = 8.0        # the call-off stays on the screens this long after the lock has gone back to the plan
EARLY_STINT_SHARE = 0.75   # a car's only stint shorter than this share of the player's tank: an early stop, no guide
HIST_DUE_SLACK_LAPS = 3    # a stop lap from earlier races only: its range is this many laps wider each way
HIST_LAPS_SLACK = 1        # earlier races' stop laps later than the player's own range on a tank plus this
                           # are from another kind of race (another fuel rate): not used
# One-sided 90% points of Student's t, by degrees of freedom (the low end of a gain).
_T90 = ((1, 3.078), (2, 1.886), (3, 1.638), (4, 1.533), (5, 1.476), (6, 1.440), (7, 1.415), (8, 1.397),
        (9, 1.383), (10, 1.372), (12, 1.356), (15, 1.341), (20, 1.325), (30, 1.310))


def t90(df: int) -> float:
    """The one-sided 90% point of Student's t with `df` degrees of freedom (1.282 for many)."""
    got = _T90[0][1]
    for d, t in _T90:
        if df >= d:
            got = t                      # between two rows: the smaller df's (the wider) point
    return got if df <= 30 else 1.282


def fit_line(xs: list[float], ys: list[float]) -> tuple[float, float, float] | None:
    """The Theil-Sen line through the points: (slope, intercept, standard error of the slope).
    The error is the usual one for a line, from the scatter of the points about it (the far-off
    laps are already left out by pace_laps). None with fewer than three points or two distinct x."""
    n = len(xs)
    slopes = [(ys[j] - ys[i]) / (xs[j] - xs[i]) for i in range(n) for j in range(i + 1, n) if xs[j] != xs[i]]
    if not slopes or n < 3:
        return None
    b = statistics.median(slopes)
    a = statistics.median(y - b * x for x, y in zip(xs, ys))
    sigma = math.sqrt(sum((y - a - b * x) ** 2 for x, y in zip(xs, ys)) / (n - 2))
    mx = sum(xs) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    return b, a, (sigma / math.sqrt(sxx) if sxx > 0 else float("inf"))


def pace_laps(laps: list[tuple]) -> list[tuple]:
    """Leave out laps far slower than the stint's middle one (traffic, a mistake)."""
    if not laps:
        return []
    mid = statistics.median(t for _, t, *_ in laps)
    return [lap for lap in laps if lap[1] <= mid * SLOW_LAP]


def fit_fade(laps: list[tuple], fuel_s_per_l: float, burn_l: float | None = None) -> dict | None:
    """Tyre fade from clean laps of one set: `laps` is [(tyre age, lap time, fuel on board mid-lap
    or None), ...]. With the fuel known on every lap its effect is taken off each lap; without it
    (another car) the fuel is taken to fall by `burn_l` a lap. Returns {s_per_lap, se, laps,
    intercept, slope, fuel_corrected} or None with too few laps. The lap time at a tyre age is
    intercept + slope x age, plus fuel_s_per_l x the fuel on board when `fuel_corrected` (then
    slope is the fade itself; otherwise it is the fade less the fuel burnt a lap)."""
    laps = pace_laps(laps[-TOP_LAPS:])
    if len(laps) < MIN_LAPS:
        return None
    ages = [float(a) for a, *_ in laps]
    corrected = all(len(x) > 2 and x[2] is not None for x in laps)
    if corrected:
        fit = fit_line(ages, [t - fuel_s_per_l * f for _, t, f in laps])
    else:
        fit = fit_line(ages, [t for _, t, *_ in laps])
    if fit is None:
        return None
    fade = fit[0] if corrected else fit[0] + fuel_s_per_l * (burn_l or 0.0)
    return {"s_per_lap": fade, "se": fit[2], "laps": len(laps), "intercept": fit[1], "slope": fit[0],
            "fuel_corrected": corrected}


def fuel_effect(sets: list[list[tuple]]) -> tuple[float, int] | None:
    """Seconds a lap per litre on board, from the player's clean laps on each set: lap time
    against tyre age and fuel, each set taken on its own (its own starting pace). Only when the
    data can tell the two apart: on one set with no fuel added they move in lockstep, so a set
    with a stop that kept the tyres is needed. Returns (effect, laps used) or None."""
    rows = []
    for laps in sets:
        laps = [x for x in pace_laps(laps) if x[2] is not None]
        if len(laps) < 3:
            continue
        ma = sum(a for a, _, _ in laps) / len(laps)
        mt = sum(t for _, t, _ in laps) / len(laps)
        mf = sum(f for _, _, f in laps) / len(laps)
        rows += [(a - ma, f - mf, t - mt) for a, t, f in laps]
    if len(rows) < 8:
        return None
    saa = sum(a * a for a, _, _ in rows)
    sff = sum(f * f for _, f, _ in rows)
    saf = sum(a * f for a, f, _ in rows)
    if saa <= 0 or sff <= 0 or abs(saf) / math.sqrt(saa * sff) > 0.9:
        return None                               # age and fuel move together: cannot be told apart
    sat = sum(a * t for a, _, t in rows)
    sft = sum(f * t for _, f, t in rows)
    c = (saa * sft - saf * sat) / (saa * sff - saf * saf)
    if not FUEL_C_RANGE[0] <= c <= FUEL_C_RANGE[1]:
        return None
    return c, len(rows)


@dataclass
class CarStint:
    """One car's pit stops and its clean laps in the stint it is on."""
    laps: int                                 # laps completed when last seen
    in_pit: bool
    first_laps: int                           # laps completed when the app first saw it
    spoiled: bool = True                      # the lap in progress is not a pace lap
    start: int = 0                            # laps completed when its tyres were new (tyre age 0)
    stops: list[int] = field(default_factory=list)    # laps it pitted at the end of (drive-throughs not)
    stands: list[float | None] = field(default_factory=list)   # each stop's time stood still (None: not seen)
    # Each stop: the tyres were kept (True), changed (False), or not known yet / not known (None):
    # from the final verdict (apply_tyres), in step with `stands`.
    kept: list[bool | None] = field(default_factory=list)
    clean: list[tuple[int, float]] = field(default_factory=list)   # (tyre age, lap time) this stint
    start0: int = 0                           # `start` as first seen (before any stop)
    # Each stop's tyres: {"lap", "laps" (laps done at the exit), "tyres" ("pending", 4, 3, 2, 0, None =
    # not known), "side"}; the tyre age is worked out again from them whenever one changes.
    marks: list[dict] = field(default_factory=list)
    age_known: bool = True                    # False: its last stop's tyres are not known ("age?")
    number: str | None = None                 # its car number as first seen (a slot handed on: a new car)
    cls: str | None = None                    # its class as first seen (likewise)
    _fit: tuple | None = None                 # (laps fitted, fuel effect, burn, result)
    _visit: dict | None = None                # the pit visit under way: when it went in, stood still
    # The laps in `stops` of the visits whose pit entry was not seen (Stints.update): the car left its
    # box then, so its next stint counts from there, but the stint that ended there is no guide to
    # when it or its class stops (a tow or a reset comes on any lap).
    unseen: set = field(default_factory=set)
    watch: tuple | None = None                # (first, last) session time it was seen on the track (timed callers)

    def lengths(self) -> list[int]:
        """Laps between pit stops (the first counted from the start only if the app saw it; never a
        stint that ended in a visit whose pit entry was not seen)."""
        out, prev = [], (0 if self.first_laps <= 1 else None)
        for s in self.stops:
            if prev is not None and s > prev and s not in self.unseen:
                out.append(s - prev)
            prev = s
        return out

    def between(self) -> list[int]:
        """Laps between two of its stops (never the first stint: that is its first stop's lap; nor a
        stint that ended in a visit whose pit entry was not seen)."""
        return [b - a for a, b in zip(self.stops, self.stops[1:]) if b > a and b not in self.unseen]

    def first_stop(self) -> int | None:
        """The lap of its first stop, when the app saw it from the start (and saw it drive in); else None."""
        if not self.stops or self.first_laps > 1 or self.stops[0] in self.unseen:
            return None
        return self.stops[0]

    def age(self) -> int:
        """Tyre age of the lap in progress (a stop that kept the tyres does not reset it)."""
        return self.laps + 1 - self.start

    def fade(self, fuel_s_per_l: float, burn_l: float | None) -> dict | None:
        key = (len(self.clean), self.clean[-1] if self.clean else None, fuel_s_per_l, burn_l)
        if self._fit is None or self._fit[0] != key:
            self._fit = (key, fit_fade(self.clean, fuel_s_per_l, burn_l))
        return self._fit[1]


class Stints:
    """Every car's stints, from what the source shows: laps, pit lane, lap times, and how long each
    pit visit stood still (`now_s`, the session time: without it a visit is taken as a stop that
    changed the tyres, as before). `events`: (class, "first", lap of a first stop), (class,
    "lengths", a stint's laps) and (class, "stands", seconds stood) for each stop as the car leaves
    the pits, for the lap log (history.py reads them back for later races here).

    A visit whose pit entry was not seen. A car first seen already in the pit lane (leaving its garage
    at the start, or in the lane when the app starts) has no visit to time: `partial`, not counted,
    and its stint goes on as first seen. A car standing still in the very update it is first seen in
    the pit lane did not drive in then either: no car is on the track one update and stopped in its
    box the next. The game resumed a saved race with it in its box (at Barcelona the first update
    said "not in the pits", the second "in the pits" at 0 mph, and it was written down as a stop with
    a 13 s pit lane), it was towed or reset to the pits, or the driver pressed Esc. Nor did a car
    seen in the lane when it had been watched on the track for under two seconds (the same start,
    with the car rolling down the lane). Which visits these are is rejoin.entry_seen's call, the same
    test the engineer and the pit-stop log use. That visit is `partial` too: not timed from its
    entry, so nothing is learnt from it (no stand, no lane, no repair, no stint length or first-stop
    lap for the class or for later races) and it is never a drive-through.

    It is counted only once the car has been seen standing in the pits for DRIVE_THROUGH_S or more
    (from the first update it was seen standing to the last), when the usual rule lets it be: the
    car stood in its box, so whatever brought it there it leaves as a car leaves a stop, with fuel
    and perhaps tyres that nothing seen can tell. Its stint ends on that lap (its next stop, and the
    furthest its tank reaches, count from there), its tyres are "not known" (age 0, flagged "age?")
    and its lap times start again. Not counted, a car towed in on lap 5 would be taken to stop when
    its old stint ran out, laps before it does. Seen standing for less than that (one update, most
    often), it is not a stop at all: `partial`, not counted, and its stint, tyre age and lap times go
    on untouched. iRacing gives a car that drops out of the world for a moment (a connection blink)
    as "in the pits at 0 mph" for one update: counted, a car with a real stop on lap 16 and a blink
    on lap 28 had stops on laps 16 and 28, its tyres "not known", its next stop put 12 laps late, a
    4-lap stint written down for later races when it really stopped on lap 32, and a locked
    undercut on it called off ("they've boxed") for a car that never left the track."""

    def __init__(self):
        self.cars: dict[int, CarStint] = {}
        self.events: list[tuple[str, str, int]] = []
        self.visits: list[tuple] = []            # (car, visit) finished, for stopwatch.FieldStops
        self._own: int | None = None
        self._restore: dict[int, dict] = {}

    def restore(self, saved: dict[int, dict]) -> None:
        """Stops from a resumed stops file (stopwatch.FieldStops.restored_stints), applied to each car as
        it is first seen with a matching number (another number: kept, and tried again when the slot's
        number changes): its stops, stands and tyres, so its stints and tyre age carry on after an app
        restart mid-race."""
        self._restore.update(saved or {})

    def _new(self, c) -> CarStint:
        s = CarStint(laps=c.laps, in_pit=c.in_pit, first_laps=c.laps, start=0 if c.laps <= 1 else c.laps)
        s.start0 = s.start
        s.number = str(c.number) if getattr(c, "number", None) not in (None, "") else None
        s.cls = str(c.cls) if getattr(c, "cls", None) not in (None, "") else None
        # Kept until a car of its number is in the slot (as FieldStops._book): on LMU a car whose name
        # has no number shows its slot id until the web API's standings come in.
        r = self._restore.get(c.id)
        if r is not None and str(r.get("number")) == str(c.number):
            del self._restore[c.id]
        else:
            r = None
        if r is not None and r.get("stops"):
            s.first_laps = int(r.get("first_laps") or 0)
            s.start = s.start0 = 0 if s.first_laps <= 1 else s.first_laps
            s.stops = list(r["stops"])
            s.stands = list(r.get("stands") or [None] * len(s.stops))
            s.marks = [{"lap": lap, "laps": laps, "tyres": "pending" if tyres == "pending" else tyres, "side": side}
                       for lap, laps, tyres, side in r.get("marks") or []]
            _retyre(s)
        return s

    def update(self, cars, fcy: bool, slow_kph: float, now_s: float | None = None,
               tyre_change_s: float = TYRE_CHANGE_S, standing_kph: float = 5.0, own_id: int | None = None,
               yellow_sectors=None, sector_ends=None, step_s: float | None = None) -> None:
        """`own_id`: the player's car: its stops are not events for later races (they say when the
        other cars stop); nor is a stop made under a full-course yellow (`fcy` at its pit entry: a
        yellow that comes out while it is in the lane leaves its stint lengths, but marks the visit).
        `yellow_sectors` and `sector_ends`: for a local yellow in the sector a car went in from;
        `step_s`: the game's scoring step (a stand is timed to it). `tyre_change_s` is not used any
        more (the verdict's PitModel has it): kept for callers."""
        self._own = own_id
        for c in cars:
            s = self.cars.get(c.id)
            if s is not None and other_car(s.number, s.cls, c):
                s = None                         # the slot handed to another car (online): its own stints
            if now_s is not None and not c.in_pit:
                # How long it has been watched on the track (rejoin.entry_seen): first and last time.
                s_watch = s.watch if s is not None else None
                watch = (s_watch[0] if s_watch else now_s, now_s)
            else:
                watch = s.watch if s is not None else None
            if s is None:
                s = self.cars[c.id] = self._new(c)
                s.watch = watch
                continue
            # As engineer._note_car_laps: a lap through the pits, under a full-course yellow, or with
            # the car nearly stopped on track (a spin) is not a pace lap; nor is the opening lap.
            spoiled = c.in_pit or fcy or c.speed_kph < slow_kph
            if c.laps != s.laps:
                if c.laps > s.laps and c.laps >= 2 and c.last_lap_s and not s.spoiled and not spoiled \
                        and getattr(c, "last_lap_counts", None) is not False:      # (nor a lap not counted)
                    s.clean.append((c.laps - s.start, c.last_lap_s))
                    del s.clean[:-TOP_LAPS]
                s.laps, s.spoiled = c.laps, spoiled
            elif spoiled:
                s.spoiled = True
            if c.in_pit and not s.in_pit:
                # Into the pit lane: before the line it is a stop at the end of the lap in progress.
                lap = c.laps + (1 if c.lap_frac > 0.5 else 0)
                counted = lap >= 1 and (not s.stops or lap > s.stops[-1])
                # Standing still already, or watched on the track for a moment only: it did not
                # drive in just now (the class notes). `in_s` is then only when it was first seen;
                # standing, it has been standing since.
                watched = None if s.watch is None else s.watch[1] - s.watch[0]
                unseen = now_s is not None and not entry_seen(c.speed_kph, watched, standing_kph)
                still = unseen and c.speed_kph < standing_kph
                if counted:
                    s.stops.append(lap)
                    if unseen:
                        s.unseen.add(lap)
                s._visit = {"lap": lap, "counted": counted, "first": now_s if still else None,
                            "last": now_s if still else None, "fcy": fcy,
                            "fcy_any": fcy, "in_s": now_s, "unseen": unseen,
                            # (Under a full-course yellow the whole track is lit: that is not a local one.)
                            "yellow": not fcy and _yellow_at(c.lap_frac, yellow_sectors, sector_ends)}
            elif c.in_pit and s._visit is not None:
                v = s._visit
                v["fcy_any"] = v.get("fcy_any") or fcy   # a yellow at any time in the visit (the record)
                if now_s is not None and c.speed_kph < standing_kph:
                    v["first"] = now_s if v["first"] is None else v["first"]
                    v["last"] = now_s
            elif s.in_pit and not c.in_pit:
                self._left(s, c, now_s, step_s)
            s.in_pit, s.watch = c.in_pit, watch

    def _left(self, s: CarStint, c, now_s: float | None, step_s: float | None = None) -> None:
        """Back out of the pit lane: the visit is handed over (`visits`, for stopwatch.FieldStops). A
        drive-through (no standing) is not a stop. Any other stop ends the stint; its tyres wait for
        the final verdict (apply_tyres), unless there is no timing at all (then new tyres, as before)."""
        # First seen in the pit lane, or its pit entry not seen (standing in its box in the update it
        # was first seen there, or watched on the track for a moment only): not timed from its entry
        # (the class notes).
        unseen = bool(s._visit and s._visit.get("unseen"))
        partial = s._visit is None or unseen
        v, s._visit = s._visit or {"lap": None, "counted": False, "first": None, "last": None, "fcy": False}, None
        stood = None
        if now_s is not None:
            stood = 0.0 if v["first"] is None else v["last"] - v["first"]
        in_s = v.get("in_s")
        if unseen and v["counted"] and (stood is None or stood < DRIVE_THROUGH_S):
            # Its entry not seen, and not seen standing for long enough to be a stop (one update "in
            # the pits at 0 mph": iRacing's car that dropped out of the world for a moment): not a
            # stop and not a drive-through. Its stint, its tyre age and its lap times go on.
            s.stops.pop()
            s.unseen.discard(v["lap"])
            v["counted"] = False
        # (A visit whose entry was not seen is never a drive-through: nothing says it drove through.)
        drive = v["counted"] and not unseen and stood is not None and stood < DRIVE_THROUGH_S
        self.visits.append((c, {
            "lap": v.get("lap"), "counted": v["counted"], "partial": partial, "in_s": in_s,
            "box_s": v["first"], "box_out_s": v["last"], "out_s": now_s, "stood_s": stood, "step_s": step_s,
            "fcy": bool(v.get("fcy_any") or v.get("fcy")), "yellow": bool(v.get("yellow")), "laps_out": c.laps,
            "garage": bool(in_s is not None and now_s is not None and now_s - in_s > GARAGE_VISIT_S),
            "drive_through": drive}))
        if not v["counted"]:
            return
        if drive:
            s.stops.pop()                        # a drive-through: its stint and tyres go on
            return
        if unseen:
            # Its stint ends here, with nothing learnt: the time it stood is from when it was first
            # seen only (None: not seen), its tyres are not known (no verdict will come for a visit
            # that was not timed), and it is no event for the class or for later races.
            s.stands.append(None)
            s.marks.append({"lap": v["lap"], "laps": c.laps, "tyres": None, "side": None})
            _retyre(s)
            s.clean = []
            return
        s.stands.append(None if stood is None else round(stood, 1))
        s.marks.append({"lap": v["lap"], "laps": c.laps, "tyres": 4 if now_s is None else "pending", "side": None})
        _retyre(s)
        s.clean = []                             # a new load of fuel: the lap times start again
        cls = getattr(c, "cls", "")
        if c.id == getattr(self, "_own", None):
            return                               # the player's own stops: not when the other cars stop
        if not v.get("fcy"):                     # boxed under a yellow (at its entry): says nothing of the stints
            if len(s.stops) == 1 and s.first_laps <= 1:
                self.events.append((cls, "first", s.stops[0]))
            elif len(s.stops) >= 2:
                self.events.append((cls, "lengths", s.stops[-1] - s.stops[-2]))
        if stood is not None:
            self.events.append((cls, "stands", round(stood, 1)))

    def take_events(self) -> list[tuple[str, str, int]]:
        out, self.events = self.events, []
        return out

    def take_visits(self) -> list[tuple]:
        """The visits finished since the last call: [(car, visit), ...] (see _left)."""
        out, self.visits = self.visits, []
        return out

    def apply_tyres(self, cid: int, lap: int | None, tyres, side: str | None = None) -> bool:
        """A stop's tyres from its final verdict (or a later revision): 4 or 3 new (tyre age 0), 2 (the
        age halved, the pair kept), 0 kept (the age goes on), None not known (age 0, flagged "age?":
        age_known False). The age is worked out again over every stop. False: no such stop."""
        s = self.cars.get(cid)
        mark = next((m for m in reversed(s.marks) if m["lap"] == lap), None) if s else None
        if mark is None:
            return False
        mark["tyres"], mark["side"] = tyres, side
        _retyre(s)
        return True


def _retyre(s: CarStint) -> None:
    """The tyre age (`start`), `kept` and `age_known` from each stop's tyres, in order."""
    start, known, kept = s.start0, True, []
    for m in s.marks:
        t = m.get("tyres")
        if t == "pending":
            kept.append(None)
        elif t in (3, 4):
            start, known = m["laps"], True
            kept.append(False)
        elif t == 2:
            start = m["laps"] - (m["laps"] - start) // 2      # half the age (the set is half new)
            kept.append(False)
        elif t == 0:
            kept.append(True)
        else:                                    # not known: taken as new (age 0), flagged
            start, known = m["laps"], False
            kept.append(None)
    s.start, s.age_known, s.kept = start, known, kept


def _yellow_at(frac: float, yellow_sectors, sector_ends) -> bool:
    """A local yellow in the sector a car is in (lap fraction `frac`). All three sectors lit is
    still local where the game has no full-course yellow (Le Mans Ultimate): the caller leaves a
    real one out."""
    ys = list(yellow_sectors or [])
    if not ys:
        return False
    ends = sector_ends if sector_ends and len(sector_ends) >= 2 else (1 / 3, 2 / 3)
    i = 0 if frac < ends[0] else 1 if frac < ends[1] else 2
    return i < len(ys) and bool(ys[i])


def class_stops(stints: Stints, ids) -> dict:
    """The stops of a class's cars seen this session (`ids`: the class's cars, not the player):
    {"first": first-stop laps (cars seen from the start), "lengths": stint lengths, "stands": times
    stood still}, each sorted."""
    first, lengths, stands = [], [], []
    first_open = length_open = 0
    for cid in ids:
        st = stints.cars.get(cid)
        if st is None:
            continue
        f = st.first_stop()
        if f is not None:
            first.append(f)
        elif not st.stops and st.first_laps <= 1:
            first_open += 1                      # seen from the start, not stopped yet
        if st.stops:
            length_open += 1                     # a stint since a stop, still running
        # Stints between two stops only: a first stint is a first stop (an early stopper's 9 laps
        # once stood for every car's stint after its stop: a cover was offered on it, and failed).
        lengths += st.between()
        stands += [x for x in st.stands if x is not None]
    return {"first": sorted(first), "lengths": sorted(lengths), "stands": sorted(stands),
            "first_open": first_open, "lengths_open": length_open}


@dataclass(frozen=True)
class RivalStop:
    """When another car is next due to stop, the range of laps seen, where that came from, and
    what its stop is expected to stand. `due` None: not known."""
    due: int | None = None            # the lap it is due to pit at the end of (never before the lap in progress)
    lo: int | None = None             # the earliest it could be, by what was seen (same rule)
    hi: int | None = None             # ... and the latest
    src: str | None = None            # "its stints", "class", "history", or None: not known
    overdue: bool = False             # past even the latest lap seen: when it will stop is not known
    stand_s: float = RIVAL_SERVICE_S  # the time it is expected to stand still
    stand_se: float = STAND_SE_ASSUMED
    stand_from: str = "assumed"       # "its stops", "class", "learnt", "history" or "assumed"
    stand_n: int | None = None        # "learnt": the past stops that carry the figure (pitbook.py)
    # "learnt", at a track with figures of its own: the whole stop (the pit lane and the stand
    # together, as the game's results files timed them). To show only: never in a sum (stop_s).
    total_s: float | None = None

    def stop_s(self, lane_s: float) -> float:
        """What its stop costs in every sum against the player's own (the undercut, the risk from
        behind, the cover, the rejoin field): the pit lane + its stand, with the same lane the
        player's stop is costed with, so the lane cancels out. Never `total_s`: that has the book's
        own lane in it. With a fixed part of 30 s in the book and the player's lane the assumed 32 s
        (and an 8 s base), the very same service would be 10 s shorter for the rival than for the
        player: an undercut not offered, and a cover offered that is not needed."""
        return lane_s + self.stand_s

    def next_lap(self) -> int | None:
        """The lap it is taken to stop at in the rejoin sums: None when not known or overdue."""
        return None if self.due is None or self.overdue else self.due


def _spread(values: list[float]) -> float:
    """How far one stand may be from the middle one: from the middle half of the stands (the
    interquartile range / 1.349, a standard deviation for a normal spread) with four or more, so a
    few fuel-only stops do not swamp it; else half the range. Never below STAND_SE_MIN."""
    if len(values) >= 4:
        q = statistics.quantiles(values, n=4, method="inclusive")
        return max(STAND_SE_MIN, (q[2] - q[0]) / 1.349)
    return max(STAND_SE_MIN, (max(values) - min(values)) / 2.0) if len(values) > 1 else STAND_SE_MIN * 2


def _usable(data: dict, key: str) -> list:
    """The laps of `key` ("first" or "lengths") in class_stops or history.class_stops, when they
    say when the class stops: CLASS_MIN_CARS of them, and (this session's) at least as many cars
    have made that stop as are still out on it. Before then only the early ones are in, and their
    middle is too early: the cars still out stop later, by definition. Else []."""
    got = data.get(key) or []
    return got if len(got) >= CLASS_MIN_CARS and len(got) >= (data.get(key + "_open") or 0) else []


def check_history(hist: dict | None, range_laps: float | None) -> dict | None:
    """Earlier races' stops (history.class_stops), or None when they cannot be this kind of race:
    their first stops (the middle of them) later than the player's own range on a full tank
    (`range_laps`, None: not known yet) plus HIST_LAPS_SLACK. A car of the class cannot run longer
    on a tank than the cars of its class do here: those races ran another fuel rate or length."""
    if not hist or range_laps is None:
        return hist
    firsts = hist.get("first") or []
    if firsts and statistics.median(firsts) > range_laps + HIST_LAPS_SLACK:
        return None
    return hist


def _service_lap(stint: CarStint, due: int | None, now: int) -> int | None:
    """The lap of the stop the stand book is asked about (rival_stop's `learnt`): for a car in the pit
    lane on a counted visit, the stop under way; else its next (None: not known). A car in its box is
    judged on the stand it is making. Asked about its next one, a car on its last stop of a 24-lap
    race (in on lap 13, its next due on lap 26, after the finish) is given no fuel at all: the base
    alone, for a stand that puts in most of a tank, and it is expected out far too early."""
    visit = stint._visit
    if stint.in_pit and visit and visit.get("counted") and visit.get("lap") is not None:
        return visit["lap"]
    return None if due is None else max(due, now)


def rival_stop(stint: CarStint, cls: dict | None, hist: dict | None = None,
               tank_laps: float | None = None, learnt=None) -> RivalStop:
    """The rival-stop model for one car (see the module notes). `cls`: class_stops for its class
    this session; `hist`: the same from earlier races at this track (history.class_stops, through
    check_history), or None; `tank_laps`: the player's laps on a tank, for a car of its class (a
    first stint much shorter is an early stop, whatever else is known). `learnt(stint, lap)`: the
    stand the service at the end of `lap` is expected to take by the stand book's figures (pitbook.py:
    {"stand_s", "se", "n", "total_s"}), or None when they are not sure enough; used when neither
    its own stops nor its class's this session say, before earlier races here and the assumed 30 s.
    The lap is its next stop's, or, for a car in the pit lane now, the lap of the stop under way."""
    cls = cls or {}
    hist = hist or {}
    now = stint.laps + 1
    last = stint.stops[-1] if stint.stops else 0
    own = stint.lengths()
    if len(own) == 1:
        # One stint only, and well short of the first stops the class makes (EARLY_STINT_SHARE of
        # their middle: this session's, else earlier races here), or with neither known, of the
        # player's laps on a tank: an early stop (a splash, damage, a yellow). Its next stint is no
        # guide to the next: taken from the class's stint lengths instead, else not known. When the
        # class's first stops are known they decide: at Barcelona every car of the class stopped on
        # laps 16 to 19 on a 32-lap tank (tyre stints), and each car's own 16-19 laps is its guide.
        firsts = _usable(cls, "first") or _usable(hist, "first")
        if firsts:
            early = own[0] < EARLY_STINT_SHARE * statistics.median(firsts)
        else:
            early = bool(tank_laps) and own[0] < EARLY_STINT_SHARE * tank_laps
        if early:
            own = []
    due = lo = hi = src = None
    if own:
        n, src = statistics.median_high(own), "its stints"
        due, lo, hi = last + n, last + min(own), last + max(own)
        if len(own) == 1:
            # One stint has no spread of its own: its next could be as short or as long as the
            # class's stints go (this session's, else earlier races here). At Barcelona five cars had
            # stopped on lap 16; three of them ran their next stint longer, and were taken to stop on
            # lap 32 with the player, as if sure: it said P16 and the car came out P19.
            pool = (_usable(cls, "lengths") or _usable(cls, "first") or _usable(hist, "lengths")
                    or _usable(hist, "first"))
            if pool:
                lo, hi = last + min(own[0], min(pool)), last + max(own[0], max(pool))
    else:
        # The class's stops this session, else earlier races here. A source this car is already past
        # the latest lap of (the class's first stops so far were only the early ones) gives way to
        # the next; past them all, the first such is kept, as overdue (not known).
        key = "first" if not stint.stops else "lengths"
        for name, data in (("class", cls), ("history", hist)):
            got = _usable(data, key)
            if got:
                n = statistics.median_high(got)
                base = 0 if key == "first" else last
                if due is None or base + max(got) >= now:
                    due, lo, hi, src = base + n, base + min(got), base + max(got), name
                if hi >= now:
                    break
    stand_from, stand, se = "assumed", RIVAL_SERVICE_S, STAND_SE_ASSUMED
    stand_n = total = None
    mine = [x for x in stint.stands if x is not None]
    got = None
    if mine:
        stand_from, stand, se = "its stops", statistics.median(mine), _spread(mine)
    elif len(cls.get("stands") or []) >= CLASS_MIN_CARS:
        stand_from, stand, se = "class", statistics.median(cls["stands"]), _spread(cls["stands"])
    elif learnt is not None and (got := learnt(stint, _service_lap(stint, due, now))) is not None:
        # The stand book (pitbook.py): the fill, the tyres and the swap its next stop is likely to be
        # (in the pit lane now: the stop under way), at what past stops of its class took. Seen today
        # (above) always comes first.
        stand_from, stand, se = "learnt", float(got["stand_s"]), max(STAND_SE_MIN, float(got["se"]))
        stand_n, total = got.get("n"), got.get("total_s")
    elif len(hist.get("stands") or []) >= CLASS_MIN_CARS:
        stand_from, stand, se = "history", statistics.median(hist["stands"]), _spread(hist["stands"])
    if due is None:
        return RivalStop(stand_s=stand, stand_se=se, stand_from=stand_from, stand_n=stand_n, total_s=total)
    overdue = hi < now
    return RivalStop(due=max(due, now), lo=max(lo, now), hi=max(hi, now), src=src, overdue=overdue,
                     stand_s=stand, stand_se=se, stand_from=stand_from, stand_n=stand_n, total_s=total)


def early_stops(cls: dict | None, hist: dict | None, tank_laps: float | None) -> bool:
    """Whether a car of the class has made a first stop this session well short of when the class
    stops (EARLY_STINT_SHARE of the middle of its first stops: this session's once usable, else
    earlier races here's, else of the player's laps on a tank): an early stop (a splash, damage, a
    plan of its own). Once one has, any car's stop could come as early, whatever its earlier races or
    its tank say (the rejoin's range: engineer._rejoin_field)."""
    firsts = (cls or {}).get("first") or []
    ref = _usable(cls or {}, "first") or _usable(hist or {}, "first")
    limit = EARLY_STINT_SHARE * (statistics.median(ref) if ref else (tank_laps or 0.0))
    return any(f < limit for f in firsts)


def tank_stop(stint: CarStint, tank_laps: float | None) -> int | None:
    """The latest lap a car of the player's class can run to before it must stop: its last stop (0:
    seen from the start, which every car begins full) plus the player's laps on a full tank and
    energy (`tank_laps`), whole laps. None when not known (no burn measured yet, or a car first seen
    mid-stint, whose last fill is not known). A bound, not a forecast: it stops then at the latest.
    Used only by the rejoin sums for a car whose next stop is not known (rival_stop), never to offer
    an undercut or a cover on it."""
    if not tank_laps or tank_laps <= 0 or (not stint.stops and stint.first_laps > 1):
        return None
    last = stint.stops[-1] if stint.stops else 0
    return last + int(math.floor(tank_laps + 1e-9))


def due_lap(stint: CarStint, model: RivalStop | None) -> tuple[int | None, str | None]:
    """The lap a car is next due to pit at the end of, and where that came from (RivalStop.src):
    (None, None) when not known. A car past that lap is due on the lap it is on."""
    if model is None or model.due is None:
        return None, None
    return model.due, model.src


def next_stop_lap(stint: CarStint, model: RivalStop | None) -> int | None:
    """As due_lap, but None for a car already past the latest lap it was seen it could be due
    (it has more in hand than the stops seen said: when it will stop is not known)."""
    return None if model is None else model.next_lap()


DUE_WORDS = {"its stints": "from their stints", "class": "est. from the class's stops",
             "history": "est. from earlier races here"}


def due_words(src: str | None) -> str:
    """Where a due lap came from, as the screens say it."""
    return DUE_WORDS.get(src or "", "not known")


def pace_now(adjusted: list[float]) -> tuple[float, float] | None:
    """A car's lap time now from its last few clean laps, each already moved to the lap in
    progress (tyre age and fuel): their middle, and its standard error. None with fewer than 3.
    Used for the gap to the car ahead: two separate 5-lap fade lines, extrapolated, were often
    10 s or more out over a handful of laps."""
    if len(adjusted) < 3:
        return None
    return statistics.median(adjusted), 1.25 * statistics.stdev(adjusted) / math.sqrt(len(adjusted))


def project_gap(gap0: float, back: tuple[float, float], front: tuple[float, float], frac: float,
                cur_lap: int, to_lap: int) -> float:
    """How far the car behind is behind the car ahead (seconds) when both reach the line at the
    end of lap `to_lap`, from `gap0` now, with both running on. Each car is (lap time now, change
    in lap time per lap from here); the rest of the lap in progress (1 - frac) is part of it."""
    d0, dt = back[0] - front[0], back[1] - front[1]
    g = gap0 + (1.0 - frac) * d0
    for i in range(1, to_lap - cur_lap + 1):
        g += d0 + dt * i
    return g


def undercut_gain(*, laps_early: int, fade: float, age_at_stop: int, fuel_s_per_l: float, add_l: float,
                  cold_s: float, extra_cost_s: float, stop_diff_s: float = 0.0) -> float:
    """What pitting `laps_early` laps before the other car gains against pitting on the same lap
    as it: those laps on new tyres instead of the old ones (fade x the old set's age), less the
    weight of the fuel put in for them, less the out-lap on cold tyres, less how much longer this
    car's stop is than the other's (`stop_diff_s`: the lane and the time stood, a repair or a swap
    included), less what the earlier stop costs later in the race (`extra_cost_s`)."""
    return laps_early * (fade * age_at_stop - fuel_s_per_l * add_l) - cold_s - stop_diff_s - extra_cost_s


def gain_se(*, laps_early: int, age_at_stop: int, fade_se: float, fuel_se: float, burn_l: float, add_l: float,
            cold_se: float, stand_se: float) -> float:
    """The uncertainty of undercut_gain (one standard error): the fade's over the laps early; the
    fuel effect's, which moves both the fade measured (burn x age) and the weight of the fuel put
    in; the cold tyres'; and the other car's time stood still."""
    k = laps_early
    return math.sqrt((k * age_at_stop * fade_se) ** 2 + (fuel_se * k * (burn_l * age_at_stop + add_l)) ** 2
                     + cold_se ** 2 + stand_se ** 2)


def gain_range(gain: float, se: float, t: float) -> tuple[float, float]:
    """The gain's low and high end: t standard errors either side."""
    return gain - t * se, gain + t * se


def range_words(lo: float, hi: float) -> str:
    """'10-20 s' (whole seconds; one figure when they round the same; a low end below 0 as 0)."""
    a, b = max(0, int(math.floor(lo + 0.5))), max(0, int(math.floor(hi + 0.5)))
    return f"{a} s" if a == b else f"{a}-{b} s"


def place_words(rejoin: dict | None, multi_class: bool) -> str:
    """'Out P6' ('Out P6 in class' with more than one class; a range or "if the cars ahead stay
    out" when it is not sure: rejoin.place_phrase); '' when not known."""
    return place_phrase(rejoin, multi_class, "Out")


def after_words(after: dict | None, multi_class: bool) -> str:
    """The place once the cars ahead have stopped (engineer._cycle), as an estimate: "about P4 after
    the stops", or "P3 to P6 after the stops" when the stands of the cars still to stop could put it
    two places or more either way (rejoin.after_phrase); '' when not known."""
    return after_phrase(after, multi_class)


def place_of(rejoin: dict | None, multi_class: bool) -> int | None:
    """The place a rejoin says: the class place with more than one class."""
    if not rejoin:
        return None
    return rejoin.get("class_place") if multi_class else rejoin.get("place")
