"""Tyre wear per wheel, laps left on the current set, and sets used.

Tread is "percent remaining": 100 = new. The game reports wear per wheel; it
may not report how many sets are left, so this counts tyre changes itself
(tread jumping back up during a stop) against the allocation you give it: each
wheel whose tread jumps is one new tyre, four to a set, so a stop for the fronts
only ("Front Mediums. Keep Rears.") uses half a set, as the Race Day Brief plans.
When the game itself says which tyres a stop changed (iRacing: `change`, the reader's fittings,
since it measures new tyres only at the next stop), that is counted instead, at once: one set for
the stop, each wheel changed one tyre, whatever the tread did.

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

Wear differs wet and dry (wets on a drying track wear fast; slicks in the wet
wear less), so the rate is kept per condition: the kind of tyre and whether the
track was wet on that lap (`condition`, a key such as "dry-dry", "wet-wet" or
"wet-dry", given by the Engineer: the tyre kind as the lap began and the lap's
mean wetness). The rate used is the current condition's, by the same rule; until
this session has one, earlier sessions' figure for it (`seed`, from the lap logs),
then this session's rate for the same tyres on the other track state. With one
condition all session (every dry race) the rates are exactly as they always were.

After a hit (hits.py: a spin or a crash that took a lump of tread, often more off one corner), the
lap it happened on never counts (the Engineer passes counts=False for it), and the wear may not be
what it was before: a flat-spotted or damaged tyre can wear faster. So from `mark_hit()` on, the
counted laps are also kept in an "after hit" list per wheel and condition, and the rate is
re-measured from them: with MIN_LAPS of them it is theirs alone; with one, the higher of the rate
before and that lap (never more hopeful than before on one lap); with none, the rate before. A new
set ends it. The rates as they were when the hit was marked are kept (`pre_hit_rates`): a new set
wears as the car did before the hit, unless the car is still damaged (the Engineer decides).
`rate_since_hit()` says how many laps the re-measuring rests on while it is still provisional (0 or
1), and None once every wheel's rate rests on MIN_LAPS laps since the hit (or there was no hit).
"""
from __future__ import annotations

import statistics
from collections import deque

from .fuel import UsageTracker
from .weather import compound_category

WHEELS = ("FL", "FR", "RL", "RR")
MIN_LAPS = 2          # sample laps a wear rate has to rest on
WINDOW = 5            # laps kept per condition (as UsageTracker's window)


class TyreTracker:
    def __init__(self, allocation_sets: int | None = None, threshold_pct: float = 25.0):
        self.allocation = allocation_sets      # total sets for the race, None = unlimited/unknown
        self.new_tyres_left: int | None = None # unused single tyres left, when the game itself reports it
        self.threshold = threshold_pct         # tread below this is treated as finished
        self.trackers = [UsageTracker(live_estimate=False) for _ in WHEELS]
        self.sets_used = 1                     # the set the car starts on, and one for each stop that fitted any new tyre
        self.tyres_fitted = 0                  # new tyres fitted since, one by one (a stop for the fronts: 2)
        self.set_laps = 0                      # laps on the current set
        self.tread: list[float] | None = None
        self.last_lap_wear: list[float | None] = [None] * 4
        self._lap: int | None = None
        self._change: dict | None = None       # the game's fittings as last seen ({"n", "wheels"}: iRacing)
        # Per condition key: a window of counted laps' wear for each wheel.
        self.samples: dict[str | None, list[deque]] = {}
        self.condition: str | None = None      # the key of the lap in progress
        self.seeds: dict[str, list[float | None]] = {}   # earlier sessions' wear per lap, per key
        self.seed_words: dict[str, str] = {}     # ... and where each came from ("history", "book")
        self.seed_laps: dict[str, int | None] = {}   # ... and the laps each rests on (None: not known)
        # The game's new tyres per compound ({"Wet": 8}), and the compound names to fit per kind of
        # tyre ({"dry": "Medium", "wet": "Wet"}): set by the Engineer when the game gives them.
        self.new_by_compound: dict[str, int] | None = None
        self.compound_names: dict[str, str | None] = {}
        self.new_offered: list[str] | None = None   # the compounds the game offers new tyres of (LMU)
        # After a hit (mark_hit): the counted laps since, per condition key, for each wheel.
        self.hit_marked = False
        self.after_hit: dict[str | None, list[deque]] = {}
        self._pre_hit: list[float | None] | None = None   # the rates in use when the hit was marked
        self._last_added: list[deque] = []     # the windows the last lap went into (forget_last_lap)
        # Punctures (punctures.PunctureWatch, fed by the Engineer): its state, None when not watched.
        self.puncture: dict | None = None

    def update(self, laps: int, lap_frac: float, tread: list[float] | None, in_pit: bool,
               counts: bool = True, condition: str | None = None, change: dict | None = None) -> None:
        """`counts`: whether the lap in progress may set the wear rate (the engineer's rule).
        `condition`: the key of the lap in progress; a lap is credited to the key given last
        before it was completed. `change`: the game's own count of tyre fittings, {"n": fittings so
        far, "wheels": the four wheels changed in the last} (iRacing's StallTyres), None when the game
        gives none: a new fitting is one set and its wheels, counted at once (another wheel of the
        same fitting one more tyre), and the tread jumping back up is not counted again for it."""
        if tread is None:
            return
        fitted, new_set = self._fitting(change)
        if fitted is None:
            fitted = 0 if self.tread is None else sum(1 for new, old in zip(tread, self.tread) if new > old + 5.0)
            new_set = fitted > 0
        if fitted:
            if new_set:
                self.sets_used += 1
            self.tyres_fitted += fitted
            self.set_laps = 0
            self.hit_marked = False             # a new set: whatever the hit did to the old one is gone
            self.after_hit.clear()
            self._pre_hit = None
        crossed = self._lap is not None and laps != self._lap
        if crossed:
            self.set_laps += 1
        self._lap = laps
        for tr, value in zip(self.trackers, tread):
            tr.update(laps, lap_frac, value, in_pit, counts)
        if crossed:
            self._last_added = []
            for i, tr in enumerate(self.trackers):
                if tr.last_lap_counted and tr.last_lap_used is not None:
                    window = self._window(self.condition)[i]
                    window.append(tr.last_lap_used)
                    self._last_added.append(window)
                    if self.hit_marked:
                        after = self._after(self.condition)[i]
                        after.append(tr.last_lap_used)
                        self._last_added.append(after)
        self.condition = condition
        self.last_lap_wear = [tr.last_lap_used for tr in self.trackers]
        self.tread = list(tread)

    def _fitting(self, change: dict | None) -> tuple[int | None, bool]:
        """(tyres fitted, a new set) from the game's fittings this update; (None, False) with none
        new (the tread jump then decides). The first seen are what was fitted before: not counted."""
        if not isinstance(change, dict) or change.get("n") is None:
            return None, False
        was, self._change = self._change, {"n": change["n"], "wheels": list(change.get("wheels") or [False] * 4)}
        if was is None or self.tread is None:
            return (None, False) if was is None or change["n"] == was["n"] else (0, False)
        if change["n"] != was["n"]:
            return sum(1 for w in self._change["wheels"] if w), True
        more = sum(1 for a, b in zip(self._change["wheels"], was["wheels"]) if a and not b)
        return (more, False) if more else (None, False)

    def _window(self, key: str | None) -> list[deque]:
        if key not in self.samples:
            self.samples[key] = [deque(maxlen=WINDOW) for _ in WHEELS]
        return self.samples[key]

    def _after(self, key: str | None) -> list[deque]:
        if key not in self.after_hit:
            self.after_hit[key] = [deque(maxlen=WINDOW) for _ in WHEELS]
        return self.after_hit[key]

    def mark_hit(self) -> None:
        """A hit took a lump of tread: from now on the rate is re-measured from the laps after it
        (see the module notes). A second hit starts the re-measuring again; the rates before it are
        the ordinary ones (what the counted laps say, without the re-measuring of an earlier hit)."""
        self._pre_hit = self._plain_for(self.condition)
        self.hit_marked = True
        self.after_hit.clear()

    def pre_hit_rates(self) -> list[float | None] | None:
        """The wear per lap per wheel as it was when the hit was marked (None: no hit on this set).
        With no rate then, the ordinary rates now (the counted laps, re-measuring left out)."""
        if not self.hit_marked:
            return None
        if self._pre_hit is not None and any(r is not None for r in self._pre_hit):
            return list(self._pre_hit)
        return self._plain_for(self.condition)

    def _plain_for(self, key: str | None) -> list[float | None]:
        """rates_for's rates for `key` without the re-measuring after a hit."""
        window = self.samples.get(key)
        own = [None] * 4 if window is None else [_rate_of(w) for w in window]
        if any(r is not None for r in own):
            return own
        if key in self.seeds:
            return list(self.seeds[key])
        return own

    def forget_last_lap(self) -> None:
        """Take the lap last completed back out of the wear rates: a hit that began just before the
        line put part of its lump in it (hits.py spans_line)."""
        for window in self._last_added:
            if window:
                window.pop()
        self._last_added = []

    def seed(self, key: str, wear_per_lap: list[float | None] | None, word: str = "history",
             laps: int | None = None) -> None:
        """Earlier sessions' wear per lap for this condition (history.seed; `word` "history"), or a
        practice data run's ("book": the car book), used until this session has a rate of its own
        for it. `laps`: the laps that figure rests on, when known (rate_laps)."""
        if wear_per_lap and any(w is not None for w in wear_per_lap):
            self.seeds[key] = list(wear_per_lap)
            self.seed_words[key] = word
            self.seed_laps[key] = laps if isinstance(laps, int) and not isinstance(laps, bool) and laps > 0 else None

    def rates(self, key: str | None) -> list[float | None]:
        """This session's wear per lap for one condition, per wheel (None: not enough laps)."""
        window = self.samples.get(key)
        rates = [None] * 4 if window is None else [_rate_of(w) for w in window]
        after = self.after_hit.get(key) if self.hit_marked else None
        if after is None:
            return rates
        out: list[float | None] = []
        for rate, laps in zip(rates, after):
            if len(laps) >= MIN_LAPS:
                out.append(_rate_of(laps))          # re-measured since the hit
            elif len(laps) == 1:
                out.append(None if rate is None else max(rate, laps[0]))
            else:
                out.append(rate)
        return out

    def rate_since_hit(self) -> int | None:
        """While the rate after a hit is still provisional, how many laps since the hit it rests on
        (0 until the first, then 1: the fewest of any wheel); None once every wheel's rate rests on
        MIN_LAPS laps or more since the hit, and when there has been no hit on this set."""
        if not self.hit_marked:
            return None
        after = self.after_hit.get(self.condition)
        laps = 0 if after is None else min(len(w) for w in after)
        return None if laps >= MIN_LAPS else laps

    def _current(self) -> tuple[list[float | None], str | None]:
        return self.rates_for(self.condition)

    def rates_for(self, key: str | None) -> tuple[list[float | None], str | None]:
        """The wear per lap to plan on for one condition, per wheel, and where it comes from: this
        session's laps in it, else earlier sessions' (seed), else this session's laps on the same
        tyres on the other track state; ([None] x 4, None) when there is nothing. The plans use the
        current condition's, and after a change of tyre kind the new kind's (crossover.py)."""
        own = self.rates(key)
        if any(r is not None for r in own):
            return own, "laps"
        if key in self.seeds:
            return list(self.seeds[key]), self.seed_words.get(key, "history")
        if key and "-" in key:
            cat, track = key.rsplit("-", 1)
            other = self.rates(f"{cat}-{'dry' if track == 'wet' else 'wet'}")
            if any(r is not None for r in other):
                return other, "other conditions"
        return [None] * 4, None

    def rate_laps(self, key: str | None = None) -> int | None:
        """The laps the wear rate in use (rates_for: for `key`, else the condition now) rests on: this
        session's counted laps in it, the fewest of any wheel with a rate (the laps since a hit once
        the rate is re-measured from them alone); the same for the other track state's laps; a
        stand-in figure's own laps (seed's `laps`, None when not known). None with no rate."""
        key = self.condition if key is None else key
        _rates, src = self.rates_for(key)

        def fewest(windows) -> int | None:
            got = [len(w) for w in windows or () if len(w) >= MIN_LAPS]
            return min(got) if got else None
        if src == "laps":
            after = self.after_hit.get(key) if self.hit_marked else None
            since = fewest(after)
            return since if since is not None and all(len(w) >= MIN_LAPS for w in after) else fewest(self.samples.get(key))
        if src == "other conditions" and key and "-" in key:
            cat, track = key.rsplit("-", 1)
            return fewest(self.samples.get(f"{cat}-{'dry' if track == 'wet' else 'wet'}"))
        if src is not None:
            return self.seed_laps.get(key)
        return None

    @property
    def per_lap(self) -> list[float | None]:
        return self._current()[0]

    @property
    def wear_from(self) -> str | None:
        """Where the rate in use comes from: "laps" (this session, these conditions), "book" (a
        practice data run for this car here: the car book), "history" (earlier sessions in these
        conditions), "other conditions" (this session, the same tyres on the other track state) or
        None (no rate yet)."""
        return self._current()[1]

    @property
    def sets_left(self) -> int | None:
        """Whole new sets left: the game's count of new tyres, four to a set, when it gives one; else
        the allocation less the set the car started on and the tyres fitted since, four to a set (a
        stop for the fronts only is half a set, as the Race Day Brief plans it); None: not limited."""
        if self.new_tyres_left is not None:    # the game's own count beats counting changes
            return self.new_tyres_left // 4
        if self.allocation is None:
            return None
        return max(0, (4 * (self.allocation - 1) - self.tyres_fitted) // 4)

    @property
    def tyres_left(self) -> int | None:
        """New tyres left, one by one: the game's count when it gives one, else the allocation's less
        the set the car started on and the tyres fitted since; None: not limited."""
        if self.new_tyres_left is not None:
            return max(0, int(self.new_tyres_left))
        if self.allocation is None:
            return None
        return max(0, 4 * (self.allocation - 1) - self.tyres_fitted)

    def sets_left_for(self, cat: str) -> int | None:
        """New sets left of one kind of tyre: the game's per-compound count when it gives one; 0 when
        the game lists the compounds it offers new tyres of (`new_offered`, Le Mans Ultimate) and none
        is of this kind; else, for slicks, the count for all tyres (sets_left: the game's single
        total or the --tyre-sets allocation), and for wets and inters None (not known). A total is
        not a count of wets: they are rarely part of the same allocation, and blocking the change on
        it silenced the call for wets once the slicks were used up."""
        name = self.compound_names.get(cat)
        if self.new_by_compound and name in self.new_by_compound:
            return int(self.new_by_compound[name]) // 4
        if self.new_offered is not None and not any(compound_category(n) == cat for n in self.new_offered):
            return 0
        return self.sets_left if cat == "dry" else None

    def worst(self, pct: float | None = None) -> tuple[int, float, float] | None:
        """(wheel index, tread, wear per lap) of the wheel that reaches the threshold (or `pct`) first."""
        if self.tread is None:
            return None
        level = self.threshold if pct is None else pct
        best = None
        for i, (tread, rate) in enumerate(zip(self.tread, self.per_lap)):
            if not rate or rate <= 0:
                continue
            laps = (tread - level) / rate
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
            # Punctured (punctures.py: the game's flat flag, or a tyre losing its air): the corners down,
            # how each was found ("flat" or "pressure"), and the four pressures in kPa last read (None:
            # the game gives none, as iRacing).
            "punctured": list((self.puncture or {}).get("wheels") or []),
            "puncture_by": dict((self.puncture or {}).get("by") or {}),
            "pressure_kpa": (self.puncture or {}).get("pressure_kpa"),
            "worst_wheel": None if w is None else WHEELS[w[0]],
            "laps_left": None if w is None else round(max(0.0, (w[1] - self.threshold) / w[2]), 1),
            "threshold_pct": self.threshold,
            "set_laps": self.set_laps,
            "sets_used": self.sets_used,
            "tyres_fitted": self.tyres_fitted,
            "sets_left": self.sets_left,
            "new_tyres_left": self.new_tyres_left,
            "allocation": self.allocation,
            # The condition the rate is for, where it comes from, the laps it rests on (rate_laps), and
            # every condition's own rates.
            "wear_key": self.condition, "wear_from": self.wear_from, "wear_laps": self.rate_laps(),
            "wear_by_condition": {str(k): [None if r is None else round(r, 2) for r in self.rates(k)]
                                  for k in self.samples},
            # After a hit (hits.py): the laps since it the rate is being re-measured from while that is
            # still provisional (0 or 1; None: no hit on this set, or re-measured on MIN_LAPS laps), and
            # how uneven the set is now (the most worn wheel against the least).
            "rate_since_hit": self.rate_since_hit(),
            "uneven_pct": round(max(self.tread) - min(self.tread), 1),
        }


def _rate(tracker: UsageTracker) -> float | None:
    """Wear per lap for one wheel: nothing from a single lap, the lower of two, then the median."""
    return _rate_of(tracker.samples)


def _rate_of(laps) -> float | None:
    if len(laps) < MIN_LAPS:
        return None
    return min(laps) if len(laps) == MIN_LAPS else statistics.median(laps)
