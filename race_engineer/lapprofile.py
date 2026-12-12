"""How lap time is spread round the lap.

Distance round the lap is not time: a slow section takes a bigger share of the
lap time than of the lap distance (at Watkins Glen sector 1 is 40% of the
distance but about 35% of the time). Anything that turns a position on the
lap into seconds (how long until the line, the time gap between two cars)
needs this, so it lives on its own and knows nothing about the rest of the app.

    profile = LapProfile()
    profile.note(lap_frac, seconds_into_lap)       # every update, for the car being timed
    profile.lap_done(lap_time_s, counts=True)      # at the line
    profile.time_fraction(0.40)                    # -> 0.35: share of a lap's time used by then
    profile.seconds_between(0.90, 0.10, lap_s)     # -> seconds to drive from 90% round to 10% round

Best source first: the timed car's own recent laps; else the sector split, if
the sector ends and one lap's sector times have been given; else distance is
taken as time, which is what the app did before this existed.

A lap teaches the profile nothing if the car stood still on it (a spin: thirty
seconds at one spot would read as a very slow corner there) or if it was well
off the pace of the laps already kept. The point-by-point median would out-vote
such a lap among three, but not as the first or second lap kept.
"""
from __future__ import annotations

import statistics
from collections import deque


class LapProfile:
    MAX_STILL_S = 2.0     # standing longer than this in one place spoils the lap
    OFF_PACE = 1.07       # a lap this much slower than the quickest kept has a slow stretch in it somewhere

    def __init__(self, bins: int = 64, keep: int = 5, max_gap: float = 0.1):
        self.bins = bins                          # evenly spaced distance points round the lap
        self.max_gap = max_gap                    # a lap with a longer blind stretch than this is not used
        self._laps: deque[list[float]] = deque(maxlen=keep)
        self._times: deque[float] = deque(maxlen=keep)       # the lap times of the laps kept
        self._slow_run = 0                        # laps in a row turned away for being off the pace
        self._moved_at = 0.0                      # seconds into the lap when the car was last seen to move on
        self._table: list[float] | None = None    # time fraction at each of bins + 1 points, 0 to 1
        self._sectors: list[tuple[float, float]] | None = None
        self._cur: list[float | None] = []
        self._prev: tuple[float, float] | None = None
        self._ok = False
        self._reset()

    # -- recording ----------------------------------------------------------
    def _reset(self) -> None:
        self._cur = [None] * (self.bins - 1)      # seconds into the lap at each inside point
        self._prev = (0.0, 0.0)                   # a lap starts at the line at time zero
        self._moved_at = 0.0
        self._ok = True

    def note(self, lap_frac: float, into_lap_s: float | None) -> None:
        """One sighting of the car: how far round the lap, and how long since it crossed the line."""
        if into_lap_s is None or not self._ok:
            return
        f0, t0 = self._prev
        if lap_frac < f0 - 0.005 or into_lap_s < t0 - 0.5 or lap_frac - f0 > self.max_gap:
            self._ok = False      # went backwards, the clock jumped, or too long unseen: learn nothing
            return
        if lap_frac <= f0 or into_lap_s <= t0:    # standing still (or a repeat): only the clock moves
            if into_lap_s - self._moved_at > self.MAX_STILL_S:
                self._ok = False                  # stopped on track: not the shape of a lap
            self._prev = (f0, max(t0, into_lap_s))
            return
        for i in range(int(f0 * self.bins) + 1, int(lap_frac * self.bins) + 1):
            if 1 <= i < self.bins and self._cur[i - 1] is None:
                self._cur[i - 1] = t0 + (into_lap_s - t0) * (i / self.bins - f0) / (lap_frac - f0)
        self._prev = (lap_frac, into_lap_s)
        self._moved_at = into_lap_s

    def lap_done(self, lap_time_s: float | None, counts: bool = True) -> None:
        """The car has crossed the line. `counts` is False for a lap that should not shape the
        profile (an opening lap, a lap through the pits)."""
        f0, t0 = self._prev
        if counts and self._ok and lap_time_s and lap_time_s > 0 and 1.0 - f0 <= self.max_gap \
                and t0 <= lap_time_s + 1.0:
            for i in range(int(f0 * self.bins) + 1, self.bins):      # points after the last sighting
                if self._cur[i - 1] is None:
                    self._cur[i - 1] = t0 + (lap_time_s - t0) * (i / self.bins - f0) / (1.0 - f0)
            fracs = [1.0 if t is None else t / lap_time_s for t in self._cur]
            if None not in self._cur and all(a <= b for a, b in zip([0.0] + fracs, fracs + [1.0])) \
                    and self._on_pace(lap_time_s):
                self._laps.append(fracs)
                self._times.append(lap_time_s)
                # Point by point, the median over the kept laps: one lap with a spin in it
                # then moves nothing, as with the fuel and tyre rates.
                self._table = [0.0] + [statistics.median(col) for col in zip(*self._laps)] + [1.0]
        self._reset()

    def _on_pace(self, lap_time_s: float) -> bool:
        """Whether a lap is near enough the quickest kept to be the same kind of lap. Three slow
        ones in a row are the new normal (rain, say): start again from them."""
        if not self._times or lap_time_s <= min(self._times) * self.OFF_PACE:
            self._slow_run = 0
            return True
        self._slow_run += 1
        if self._slow_run < 3:
            return False
        self._slow_run = 0
        self._laps.clear()
        self._times.clear()
        return True

    def use_sectors(self, sector_ends, sector_times) -> None:
        """Fallback until there is a lap of our own: where sectors 1 and 2 end (as fractions of
        the lap) and the three sector times of one ordinary lap."""
        self._sectors = None
        try:
            e1, e2 = float(sector_ends[0]), float(sector_ends[1])
            s1, s2, s3 = (float(s) for s in sector_times)
        except (TypeError, ValueError, IndexError):
            return
        total = s1 + s2 + s3
        if 0.0 < e1 < e2 < 1.0 and min(s1, s2, s3) > 0:
            self._sectors = [(0.0, 0.0), (e1, s1 / total), (e2, (s1 + s2) / total), (1.0, 1.0)]

    # -- answers ------------------------------------------------------------
    @property
    def source(self) -> str:
        """Where time_fraction() gets its answer: "laps", "sectors" or "distance"."""
        return "laps" if self._table else "sectors" if self._sectors else "distance"

    def time_fraction(self, lap_frac: float) -> float:
        """Share of the lap time (0..1) a car has used when it is `lap_frac` (0..1) round the lap."""
        f = min(1.0, max(0.0, lap_frac))
        if self._table:
            x = f * self.bins
            i = min(self.bins - 1, int(x))
            return self._table[i] + (self._table[i + 1] - self._table[i]) * (x - i)
        if self._sectors:
            for (f0, t0), (f1, t1) in zip(self._sectors, self._sectors[1:]):
                if f <= f1:
                    return t0 + (t1 - t0) * (f - f0) / (f1 - f0)
        return f

    def seconds_to_line(self, lap_frac: float, lap_s: float) -> float:
        """Seconds until a car at `lap_frac` finishes the lap, if the whole lap takes `lap_s`."""
        return (1.0 - self.time_fraction(lap_frac)) * lap_s

    def seconds_between(self, from_frac: float, to_frac: float, lap_s: float) -> float:
        """Seconds to drive forward from one point on the lap to another (over the line if
        `to_frac` is behind `from_frac`), at a lap time of `lap_s`: from 0 up to one lap."""
        share = self.time_fraction(to_frac) - self.time_fraction(from_frac)
        return (share if share >= 0 else share + 1.0) * lap_s
