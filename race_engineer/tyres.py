"""Tyre wear per wheel, laps left on the current set, and sets used.

Tread is "percent remaining": 100 = new. The game reports wear per wheel; it
may not report how many sets are left, so this counts tyre changes itself
(tread jumping back up during a stop) against the allocation you give it.

Wear rates come only from completed laps that count as samples (see
fuel.UsageTracker): there is no mid-lap estimate, because one kerb strike or
spin takes several % off a tyre in one go and would read as a tyre about to
wear out. For the same reason one lap is not enough: a lock-up on the first
lap measured would be the whole rate. A wheel has a rate once it has two
sample laps, and with just two it is the LOWER of them (a lump only ever adds
to a lap's wear, so the lower lap is the ordinary one); from three on it is
the median. Until then the rate, the laps left and so any tyre warning are
simply not there yet. A tyre that has failed is another matter: that is read
straight off the tread, at once.
"""
from __future__ import annotations

from .fuel import UsageTracker

WHEELS = ("FL", "FR", "RL", "RR")
MIN_LAPS = 2          # sample laps a wear rate has to rest on


class TyreTracker:
    def __init__(self, allocation_sets: int | None = None, threshold_pct: float = 25.0):
        self.allocation = allocation_sets      # total sets for the race, None = unlimited/unknown
        self.new_tyres_left: int | None = None # unused single tyres left, when the game itself reports it
        self.threshold = threshold_pct         # tread below this is treated as finished
        self.trackers = [UsageTracker(live_estimate=False) for _ in WHEELS]
        self.sets_used = 1                     # the set the car starts on
        self.set_laps = 0                      # laps on the current set
        self.tread: list[float] | None = None
        self.last_lap_wear: list[float | None] = [None] * 4
        self._lap: int | None = None

    def update(self, laps: int, lap_frac: float, tread: list[float] | None, in_pit: bool,
               counts: bool = True) -> None:
        """`counts`: whether the lap in progress may set the wear rate (the engineer's rule)."""
        if tread is None:
            return
        if self.tread is not None and any(new > old + 5.0 for new, old in zip(tread, self.tread)):
            self.sets_used += 1
            self.set_laps = 0
        if self._lap is not None and laps != self._lap:
            self.set_laps += 1
        self._lap = laps
        for tr, value in zip(self.trackers, tread):
            tr.update(laps, lap_frac, value, in_pit, counts)
        self.last_lap_wear = [tr.last_lap_used for tr in self.trackers]
        self.tread = list(tread)

    @property
    def per_lap(self) -> list[float | None]:
        return [_rate(tr) for tr in self.trackers]

    @property
    def sets_left(self) -> int | None:
        if self.new_tyres_left is not None:    # the game's own count beats counting changes
            return self.new_tyres_left // 4
        return None if self.allocation is None else max(0, self.allocation - self.sets_used)

    def worst(self) -> tuple[int, float, float] | None:
        """(wheel index, tread, wear per lap) of the wheel that reaches the threshold first."""
        if self.tread is None:
            return None
        best = None
        for i, (tread, rate) in enumerate(zip(self.tread, self.per_lap)):
            if not rate or rate <= 0:
                continue
            laps = (tread - self.threshold) / rate
            if best is None or laps < best[3]:
                best = (i, tread, rate, laps)
        return None if best is None else best[:3]

    def laps_left(self) -> float | None:
        w = self.worst()
        return None if w is None else max(0.0, (w[1] - self.threshold) / w[2])

    def state(self) -> dict | None:
        if self.tread is None:
            return None
        w = self.worst()
        return {
            "wheels": list(WHEELS),
            "tread_pct": [round(t, 1) for t in self.tread],
            "wear_per_lap": [None if r is None else round(r, 2) for r in self.per_lap],
            # No tread left at all: a puncture or a destroyed tyre, as the game reports it.
            "failed": [WHEELS[i] for i, t in enumerate(self.tread) if t < 2.0],
            "worst_wheel": None if w is None else WHEELS[w[0]],
            "laps_left": None if w is None else round(max(0.0, (w[1] - self.threshold) / w[2]), 1),
            "threshold_pct": self.threshold,
            "set_laps": self.set_laps,
            "sets_used": self.sets_used,
            "sets_left": self.sets_left,
            "new_tyres_left": self.new_tyres_left,
            "allocation": self.allocation,
        }


def _rate(tracker: UsageTracker) -> float | None:
    """Wear per lap for one wheel: nothing from a single lap, the lower of two, then the median."""
    laps = tracker.samples
    if len(laps) < MIN_LAPS:
        return None
    return min(laps) if len(laps) == MIN_LAPS else tracker.per_lap
