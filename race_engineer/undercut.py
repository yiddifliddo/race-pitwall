"""Tyre fade, the rivals' next stops, and the undercut.

Tyre fade is how much slower a car laps for each lap its tyres have done. It is measured from
clean laps on the current set (the player) or in the current stint (other cars), with the fuel
burn taken out: a car gets lighter as it burns fuel, and that hides some of the fade. The line
through lap time against tyre age is the Theil-Sen line (the middle of the slopes between every
pair of laps), so one slow lap in traffic does not tilt it; its uncertainty comes from how far
the laps sit from the line. At least MIN_LAPS clean laps are needed.

The fuel effect (seconds a lap per litre on board) is measured from the player's laps when the
data can show it: within one set of tyres, fuel and tyre age only move apart when fuel goes in
at a stop that keeps the tyres. Otherwise FUEL_S_PER_L is assumed.

The undercut: pitting k laps before the car ahead is due, the player runs those k laps on new
tyres while it runs on its old ones. Against stopping on the same lap as them, that gains

    k x (your fade x your tyre age at the stop - fuel effect x litres added) - cold tyres
      - what the earlier stop costs over the race (more fuel, a longer stop, an extra stop)

and the undercut works if that beats the gap to them at their stop (their own fade included),
with UNDERCUT_MARGIN_S to spare. It is the classic sum (their worn-tyre lap against your
new-tyre lap, k times, less the out-lap) arranged so that the car ahead's fade sits in the gap.
"""
from __future__ import annotations

import math
import statistics
from dataclasses import dataclass, field

MIN_LAPS = 5               # clean laps on a set before its fade is trusted
FUEL_S_PER_L = 0.02        # assumed: lap time per litre on board (about 0.03 s a kg)
COLD_TYRE_S = 1.5          # assumed: what the out-lap loses on cold new tyres, beyond the pit lane
UNDERCUT_MARGIN_S = 1.0    # the undercut must beat the gap by this much to be offered
HOLD_S = 0.5               # an offer on screen stays until it is this much worse (no flicker)
MAX_EARLY_LAPS = 3         # pit at most this many laps before the car ahead is due
SLOW_LAP = 1.04            # a lap this much slower than the stint's middle one is not a pace lap
FUEL_C_RANGE = (0.005, 0.08)   # a measured fuel effect outside this is noise: keep the assumption
TOP_LAPS = 30              # laps kept per stint for the fit (the most recent)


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
    start: int = 0                            # laps completed when it left the pits (tyre age 0)
    stops: list[int] = field(default_factory=list)    # laps it pitted at the end of
    clean: list[tuple[int, float]] = field(default_factory=list)   # (tyre age, lap time) this stint
    _fit: tuple | None = None                 # (laps fitted, fuel effect, burn, result)

    def lengths(self) -> list[int]:
        """Laps between pit stops (the first counted from the start only if the app saw it)."""
        out, prev = [], (0 if self.first_laps <= 1 else None)
        for s in self.stops:
            if prev is not None and s > prev:
                out.append(s - prev)
            prev = s
        return out

    def age(self) -> int:
        """Tyre age of the lap in progress (every stop is taken to change tyres)."""
        return self.laps + 1 - self.start

    def fade(self, fuel_s_per_l: float, burn_l: float | None) -> dict | None:
        key = (len(self.clean), self.clean[-1] if self.clean else None, fuel_s_per_l, burn_l)
        if self._fit is None or self._fit[0] != key:
            self._fit = (key, fit_fade(self.clean, fuel_s_per_l, burn_l))
        return self._fit[1]


class Stints:
    """Every car's stints, from what the source shows: laps, pit lane, lap times."""

    def __init__(self):
        self.cars: dict[int, CarStint] = {}

    def update(self, cars, fcy: bool, slow_kph: float) -> None:
        for c in cars:
            s = self.cars.get(c.id)
            if s is None:
                self.cars[c.id] = CarStint(laps=c.laps, in_pit=c.in_pit, first_laps=c.laps,
                                           start=0 if c.laps <= 1 else c.laps)
                continue
            # As engineer._note_car_laps: a lap through the pits, under a full-course yellow, or with
            # the car nearly stopped on track (a spin) is not a pace lap; nor is the opening lap.
            spoiled = c.in_pit or fcy or c.speed_kph < slow_kph
            if c.laps != s.laps:
                if c.laps > s.laps and c.laps >= 2 and c.last_lap_s and not s.spoiled and not spoiled:
                    s.clean.append((c.laps - s.start, c.last_lap_s))
                    del s.clean[:-TOP_LAPS]
                s.laps, s.spoiled = c.laps, spoiled
            elif spoiled:
                s.spoiled = True
            if c.in_pit and not s.in_pit:
                # Into the pit lane: before the line it is a stop at the end of the lap in progress.
                lap = c.laps + (1 if c.lap_frac > 0.5 else 0)
                if lap >= 1 and (not s.stops or lap > s.stops[-1]):
                    s.stops.append(lap)
            elif s.in_pit and not c.in_pit:
                s.start, s.clean = c.laps, []       # back out on new tyres: the out-lap is age 1
            s.in_pit = c.in_pit


def due_lap(stint: CarStint, fallback_len: int | None) -> tuple[int | None, str | None]:
    """The lap a car is next due to pit at the end of, and where that came from: "its stints"
    (the middle of its stint lengths, the longer of two), "your stints" (the player's, for a car
    in the player's class that has none to go on), or (None, None). A car past that lap is due
    on the lap it is on."""
    lengths = stint.lengths()
    if lengths:
        n, src = statistics.median_high(lengths), "its stints"
    elif fallback_len:
        n, src = fallback_len, "your stints"
    else:
        return None, None
    last = stint.stops[-1] if stint.stops else 0
    return max(last + n, stint.laps + 1), src


def next_stop_lap(stint: CarStint, fallback_len: int | None) -> int | None:
    """As due_lap, but None for a car already past the lap it was due (it has more in hand than
    its stints said: when it will stop is not known)."""
    due, _ = due_lap(stint, fallback_len)
    lengths = stint.lengths()
    n = statistics.median_high(lengths) if lengths else fallback_len
    if due is None or (stint.stops[-1] if stint.stops else 0) + n < stint.laps + 1:
        return None
    return due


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
                  cold_s: float, extra_cost_s: float) -> float:
    """What pitting `laps_early` laps before the other car gains against pitting on the same lap
    as it: those laps on new tyres instead of the old ones (fade x the old set's age), less the
    weight of the fuel put in for them, less the out-lap on cold tyres, less what the earlier
    stop costs over the rest of the race (`extra_cost_s`)."""
    return laps_early * (fade * age_at_stop - fuel_s_per_l * add_l) - cold_s - extra_cost_s


def place_words(rejoin: dict | None, multi_class: bool) -> str:
    """'Out P6' ('Out P6 in class' with more than one class); '' when not known."""
    if not rejoin:
        return ""
    return f"Out P{rejoin['class_place']} in class" if multi_class else f"Out P{rejoin['place']}"
