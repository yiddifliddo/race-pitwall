"""Burn-rate tracking and the pit / fuel-to-finish calculation.

Pure logic with no dependence on where the numbers come from, so it is tested
directly and behaves the same on simulated and real telemetry.
"""
from __future__ import annotations

import math
import statistics
from collections import deque


class UsageTracker:
    """Per-lap consumption of one resource (fuel in litres, energy in %, tyre tread in %).

    A lap is a sample only if it ran from the line to the line with no time in
    the pits and no refill, and the caller says it counts (`counts`: the
    engineer's one rule for a representative lap, so the opening lap of a race
    and the first lap the app sees never set a rate).

    The rate is the median of the last `window` samples, not the mean: with
    three or more samples one freak lap (a crash that eats several % of one
    tyre, a lap spent behind slow traffic) does not move it at all, where a
    mean would carry it for five laps. With two samples the median is their
    mean, and with one it is that lap, so until the third sample a freak lap
    can still show; `samples` says how many laps the figure rests on.

    Before the first sample a tracker made with `live_estimate` (fuel, energy)
    gives a provisional figure from the lap in progress, counted only over
    running the caller calls racing (`racing`: not a formation lap, not under a
    full-course yellow). Once there has been one it is kept until a newer one is
    ready, so the figure does not vanish for the first quarter of each lap.
    Tyres do not: wear comes in lumps, so part of a lap says little about a
    whole one.

    One bad reading of the lap position must not make a lap out of part of one
    (a reader can give 0.0 for one sighting, or show the car over the line one
    sighting before the lap count goes up), so a lap is whole only if it was
    followed from the start of the lap to near its end.
    """

    NEAR_START = 0.05     # a lap first seen later than this is not a whole lap
    NEAR_END = 0.85       # ...nor is one last seen before this
    STILL = 0.02          # how far the car may have got and still count as not having set off

    def __init__(self, window: int = 5, live_estimate: bool = True):
        self.samples: deque[float] = deque(maxlen=window)
        self.count = 0                       # samples taken in all (the window keeps the last few)
        self.last_lap_used: float | None = None
        self.last_lap_counted = False        # the lap last completed was taken as a sample
        self._live = live_estimate
        self._lap: int | None = None
        self._start_amount = 0.0
        self._start_frac = 0.0
        self._dirty = False                  # pit time or a refill: the lap measures nothing
        self._skip = False                   # measured, but not a lap to set the rate from
        self._last_amount = 0.0
        self._frac = 0.0
        self._far = 0.0                      # furthest round this lap the car has been seen
        self._wrapped: tuple | None = None   # the lap as it stood when the car went over the line, count unchanged
        self._live_from = (0.0, 0.0)         # where racing running began on this lap: (lap fraction, amount)
        self._last_rate: float | None = None # the last provisional figure worked out

    def update(self, laps: int, lap_frac: float, amount: float | None, in_pit: bool,
               counts: bool = True, racing: bool = True) -> None:
        if amount is None:
            return
        if self._lap is None:
            self._begin(laps, lap_frac, amount, in_pit, counts)
        elif laps != self._lap:
            if self._wrapped and self._frac < self.NEAR_START:
                self._unwrap()               # the count caught up a moment after the car crossed the line
            self._wrapped = None
            used = self._start_amount - amount
            whole = (not self._dirty and not in_pit and used > 0
                     and self._start_frac < self.NEAR_START and self._frac >= self.NEAR_END)
            self.last_lap_used = used if whole else None
            self.last_lap_counted = whole and not self._skip     # that lap went into the rate
            if whole and not self._skip:
                self.samples.append(used)
                self.count += 1
            self._begin(laps, lap_frac, amount, in_pit, counts)
        elif lap_frac <= self._start_frac and self._far <= self._start_frac + self.STILL:
            # Still standing where the lap began (the grid, or a formation lap the source
            # holds at zero): the lap really starts here, so what was used before this
            # point is not part of it.
            self._begin(laps, lap_frac, amount, in_pit or self._dirty, counts and not self._skip)
        elif lap_frac < self._frac - 0.5:
            # Over the line without the lap count changing: the green flag of a rolling
            # start, and the lap starts here. Or one bad reading; what the lap was is
            # kept, and put back if the next sightings show that is what it was.
            kept = (self._start_amount, self._start_frac, self._dirty, self._skip, self._frac, self._far,
                    self._live_from)
            self._begin(laps, lap_frac, amount, in_pit or self._dirty, counts and not self._skip)
            self._wrapped = kept
        else:
            if self._wrapped and lap_frac > self._frac + 0.5:
                self._unwrap()               # straight back to where it was: that zero was a bad reading
            elif lap_frac >= self.NEAR_START:
                self._wrapped = None         # well into the new lap: it was the start of one
            if in_pit or amount > self._last_amount + 1e-6:
                self._dirty = True
            if not counts:
                self._skip = True
        self._last_amount = amount
        self._frac = lap_frac
        self._far = max(self._far, lap_frac)
        if not racing:
            self._live_from = (lap_frac, amount)     # nothing used so far on this lap was at racing pace
        rate = self._live_rate()
        if rate:
            self._last_rate = rate

    def _begin(self, laps: int, lap_frac: float, amount: float, dirty: bool, counts: bool) -> None:
        self._lap = laps
        self._start_amount = amount
        self._start_frac = self._far = lap_frac
        self._dirty = dirty
        self._skip = not counts
        self._last_amount = amount
        self._live_from = (lap_frac, amount)

    def _unwrap(self) -> None:
        """Take up the lap again as it stood before the lap position went back to zero."""
        (self._start_amount, self._start_frac, self._dirty, self._skip, self._frac, self._far,
         self._live_from) = self._wrapped
        self._wrapped = None

    def _live_rate(self) -> float | None:
        """Use per lap so far on the lap in progress, once a quarter of a lap has been raced."""
        covered = self._frac - self._live_from[0]
        if self._live and self._lap is not None and not self._dirty and covered > 0.25:
            used = self._live_from[1] - self._last_amount
            if used > 0:
                return used / covered
        return None

    @property
    def provisional(self) -> bool:
        return not self.samples

    @property
    def per_lap(self) -> float | None:
        if self.samples:
            return statistics.median(self.samples)
        return self._live_rate() or self._last_rate


def plan(*, time_left_s: float, avg_lap_s: float | None, lap_frac: float,
         fuel_l: float, fuel_per_lap: float | None, capacity_l: float,
         energy_pct: float | None = None, energy_per_lap: float | None = None,
         margin_laps: float = 0.5, laps_after: int | None = None) -> dict:
    """Work out laps left, laps to the finish and what to do about the gap.

    Laps to the finish = the rest of this lap + the whole laps after it.

    `laps_after` is that count of whole laps when the caller has already worked
    it out; the engineer does (see racelength.py: it knows how lap time is
    spread round the lap, where the leader is, and holds the answer steady).
    Without it this falls back to the plain timed-race sum: you finish the lap
    you are on when the clock hits zero, taking distance round the lap as time.
    """
    out: dict = {
        "laps_left": None, "laps_left_fuel": None, "laps_left_energy": None, "limiting": None,
        "laps_to_finish": None, "fuel_to_finish_l": None, "fuel_delta_l": None,
        "margin_laps": None, "status": "unknown", "pit_in_laps": None, "stops_needed": None,
        "fuel_to_add_l": None, "advice": "Collecting data: need one clean lap.",
    }
    if fuel_per_lap and fuel_per_lap > 0:
        out["laps_left_fuel"] = fuel_l / fuel_per_lap
        out["laps_left"], out["limiting"] = out["laps_left_fuel"], "fuel"
    if energy_pct is not None and energy_per_lap and energy_per_lap > 0:
        out["laps_left_energy"] = energy_pct / energy_per_lap
        if out["laps_left"] is None or out["laps_left_energy"] < out["laps_left"]:
            out["laps_left"], out["limiting"] = out["laps_left_energy"], "energy"
    # Without a fuel rate (energy alone can give laps_left) there are no litres to work out.
    if out["laps_left_fuel"] is None or (laps_after is None and not avg_lap_s):
        return out

    rest_of_lap = 1.0 - lap_frac
    if laps_after is None:
        t_rest = rest_of_lap * avg_lap_s
        laps_after = 0 if time_left_s <= t_rest else math.ceil((time_left_s - t_rest) / avg_lap_s)
    to_finish = rest_of_lap + max(0, laps_after)
    out["laps_to_finish"] = to_finish
    out["fuel_to_finish_l"] = to_finish * fuel_per_lap
    out["fuel_delta_l"] = fuel_l - out["fuel_to_finish_l"]
    margin = out["laps_left"] - to_finish
    out["margin_laps"] = margin

    if margin >= margin_laps:
        out.update(status="ok", stops_needed=0,
                   advice=f"No stop needed. {margin:.1f} laps in hand on {out['limiting']}.")
        return out

    out["status"] = "tight" if margin >= 0 else "short"
    # Line crossings (chances to pit) you can still reach on what is in the car.
    reach = out["laps_left"] - rest_of_lap
    pit_in = int(math.floor(reach)) + 1 if reach >= 0 else 0
    out["pit_in_laps"] = pit_in
    full_stint = capacity_l / fuel_per_lap
    if energy_per_lap:
        full_stint = min(full_stint, 100.0 / energy_per_lap)
    laps_before_stop = rest_of_lap + max(0, pit_in - 1)
    laps_after_stop = max(0.0, to_finish - laps_before_stop)
    stops = max(1, math.ceil(laps_after_stop / full_stint)) if laps_after_stop > 0 else 1
    out["stops_needed"] = stops
    fuel_at_stop = max(0.0, fuel_l - laps_before_stop * fuel_per_lap)
    next_stint = min(laps_after_stop + margin_laps, full_stint)   # fill only for the next stint
    add = min(max(0.0, next_stint * fuel_per_lap - fuel_at_stop), capacity_l - fuel_at_stop)
    out["fuel_to_add_l"] = add

    laps_txt = f"{pit_in} lap{'s' if pit_in != 1 else ''}"
    more = f" {stops} stops still needed." if stops > 1 else ""
    if pit_in == 0:
        out["advice"] = f"Will not reach the pits on {out['limiting']}. Save now."
    elif out["status"] == "tight":
        out["advice"] = f"Marginal: {margin:.1f} laps in hand on {out['limiting']}. Save, or pit within {laps_txt}."
    else:
        out["advice"] = f"Pit within {laps_txt} ({out['limiting']} limited).{more}"
    return out
