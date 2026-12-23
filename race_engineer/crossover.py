"""The lap-time crossover: when to box for wets (or inters), and when to box back to slicks.

Lap times decide it, not the wetness alone. Every car in the player's class is watched sector by
sector and lap by lap together with the kind of tyre it is on (compounds.CompoundBook). When cars
in the class are on another kind of tyre than the player's, their times through the SAME sectors
are compared with the times of the cars on the player's kind, over the last two laps or so:

- only ordinary running counts: a sector or lap with any time in the pits (in-laps, out-laps), a
  full-course yellow, a yellow in that sector, a spin or stop, the opening lap, the first lap seen,
  the first sector after an out-lap (the tyres are still coming in), a change of tyres during it,
  an unknown kind of tyre, or a lap whose sectors do not add up to it, is dropped;
- each car's own pace is taken out (`pace`: its laps against the median of the others on the same
  kind of tyre), so one quick car on wets does not read as "wets are quick";
- within each group a sector more than OUTLIER_FRAC either side of the group's median is dropped
  (traffic, a moment, a lock-up; a short cut), and medians are used throughout, never means;
- the two groups are matched in time: the player's kind counts only from when the other kind's
  first sample in the window began (older laps were run in other conditions), as long as that
  leaves enough; each group's window is sized by its own recent lap times, not the dry pace.

A wetter kind of tyre is not looked at on a track drier than CHANGING_WETNESS with no rain (a car
left on wets after a shower is no evidence for wets), and a drier one is looked at in the rain only
while the track dries or class rivals are already on it. Evidence from one car only takes the thin
margin.

The gain per lap of the other kind of tyre is then weighed with the pit plans' own sums (plans.py):
what stopping now for new tyres costs over making the planned stop with new tyres (the change fits
them there anyway; with no stop planned, the whole stop) against what the gain wins over the laps
until the planned stop (or the laps left in these conditions), with a margin. Only once that has
held over several new sectors (or laps) is it a call: "box" (change now), else "next_stop" (fit
them at the stop already planned). On the player's own laps alone, a planned stop that comes before
the hold could finish gets the change on the evidence as it stands, and raining on a very wet track
one new lap is enough. With no rival on the other kind of tyre yet, the player's own laps are
compared with earlier sessions in these conditions, or with their own dry pace, and the evidence
is said to be thin. The same code works both ways (to wets, and back to slicks). On a drying track
with class rivals already gone to slicks, a planned stop that comes before their lap times could
count fits slicks too (thin evidence), rather than the stop going by and a stop of its own later.
The same the other way: raining on a track SWITCHED_MIN_WETNESS wet or more, class rivals already on
wets and the planned stop this lap or next, wets go on at that stop, even when the player's own
laps on slicks (thin) do not yet say so; only the rivals' own lap times can say no. While a race
plan is followed (engineer.py), the plan in force here is the race plan's own stops. When the tyres
on the car will not reach the plan's next stop (or the flag) inside the wear limit at the wear this
set has measured (wets on a drying track wear fast), the stop is needed for tyres anyway: the plan in
force is then that stop for new tyres at the last lap they reach (engineer._crossover), so changing
kind now is weighed against that stop, not against no stop.

The calls name the dry kind by the car's own dry compound (`dry_name`: "Box for Mediums.", "Mediums
4.9 s a lap quicker", as a GT3 in Le Mans Ultimate has Mediums and Wets only); "slicks" only when the
car's dry compound is not known (weather.kind_word).

No forecast is used here (the game's forecast only marks the plans: weather.py): the horizon is the
laps left in the race, cut to a few when the trend runs against the change. Every constant below is a
reasoned guess, named so it can be tuned from the per-lap condition logs once real rain has been
driven in. Not yet checked against rain in either game.
"""
from __future__ import annotations

import math
import statistics
from collections import deque
from dataclasses import dataclass

from .plans import stop_cost_s
from .weather import compound_category, first_up, kind_word
from .weather import band as band_of

# -- the samples --------------------------------------------------------------------------------
KEEP_S = 900.0             # samples kept this long (15 minutes)
WARM_UP_SECTORS = 1        # sectors dropped after an out-lap: the tyres are still coming in (LMU wets want 50 °C)
SUM_TOLERANCE_S = 0.05     # a lap whose sectors do not add up to it within this is a left-over value
PACE_RATIO_LAPS = 10       # each car's pace: the median of its last this many lap ratios ...
MIN_PACE_RATIOS = 2        # ... once it has this many (1.0 until then)
PACE_WINDOW_LAPS = 1.0     # a lap's ratio is against the same kind of tyre's laps ended within this many laps of time
OUTLIER_FRAC = 0.06        # a sample this far either side of its group's median is dropped (sectors are short: harder hit than laps)
OUTLIER_MIN_GROUP = 3      # ... when the group has at least this many
# -- the comparison -----------------------------------------------------------------------------
WINDOW_LAPS = 2.0          # samples that ended within this many laps of time: conditions move, older ones are stale
MAX_WINDOW_LAPS = 3.0      # ... widened to this, while the trend is steady, when the other group is short
MIN_OTHER_SECTORS = 3      # before any gain is reported: this many sectors on the other kind of tyre ...
MIN_OTHER_SECTOR_KINDS = 2 # ... covering at least this many different sectors,
MIN_OTHER_LAPS = 2         # or, laps only (iRacing rivals give no sectors), this many laps
MIN_OWN_SAMPLES = 2        # and this many on the player's kind of tyre
MAD_K = 1.4826             # median absolute deviation to standard deviation
SINGLE_SPREAD = 0.01       # a group of one: the other group's spread, else 1 % of its time
SE_FLOOR_FRAC = 0.002      # no group is taken to be steadier than 0.2 % of its time
# -- the decision -------------------------------------------------------------------------------
CROSS_MARGIN_S = 5.0       # a stop that goes a little wrong: traffic on the out-lap, a slow change
THIN_MARGIN_S = 10.0       # ... when the evidence is thin (own laps, earlier sessions, inferred tyres)
HYST_S = 5.0               # a box call stays until the change is this much worse than nothing
HOLD_SECTORS = 3           # a call holds over this many new sectors on the other kind of tyre ...
HOLD_LAPS = 1              # ... or this many new laps (laps only) ...
THIN_HOLD_LAPS = 2         # ... or this many of the player's own clean laps (thin evidence) ...
HOLD_MIN_S = 15.0          # ... and at least this long. A single sector or lap never makes a call.
FIT_MIN_FRAC = 0.005       # "at the next stop" once the gain (less 2 se) is above 0.5 % of a lap: above the medians' noise
HORIZON_AGAINST_TREND_LAPS = 5   # going to wets while it dries (or slicks while it gets wetter): only this many laps count
CHANGING_WETNESS = 0.05    # conditions are changing (worth watching) from this wetness, or with rain
STALE_LAPS = 1.0           # evidence that has just gone short is used for this many laps of time more
# -- the thin fallback --------------------------------------------------------------------------
FALLBACK_MIN_WETNESS = 0.30    # to wets on own laps only from here (iRacing "Lightly wet"); below, a slow lap is traffic
FALLBACK_MAX_WETNESS = 0.12    # back to slicks on own laps only below this, with no rain
CORROBORATE_WETNESS = 0.50     # raining on a track this wet: one of the player's own laps is enough to hold
DRIZZLE_DRY_WETNESS = 0.30     # in the rain, drier tyres are still looked at on a track drier than this
ASSUMED_WET_DEFICIT = 0.06     # wets run about 6 % off dry pace on a wet track (tune from the logs)
ASSUMED_SLICK_DAMP = 0.30      # slicks on a damp track: 30 % x wetness off dry pace (3.6 % at 0.12)
DRY_REF_LAPS = 5               # the player's dry pace: the median of their last this many dry laps ...
DRY_REF_MAX_WETNESS = 0.05     # ... on slicks with the track drier than this
HISTORY_MIN_LAPS = 3           # earlier sessions count with this many matching clean laps
OWN_RECENT_LAPS = THIN_HOLD_LAPS
OWN_RECENT_WINDOW_LAPS = 5.0   # the player's recent laps: ended within this many of their own laps of time
                               # (room for an in-lap, an out-lap and a warm-up lap between them)
# -- rivals already changed, a stop coming ------------------------------------------------------
SWITCHED_MIN_CARS = 2          # slicks at a planned stop with this many class rivals already on them ...
SWITCHED_MAX_WETNESS = 0.30    # ... on a track no wetter than this, drying, with no rain ...
SWITCHED_FIT_LAPS = 2.0        # ... when the stop is this close: before their lap times could count and hold
SWITCHED_MIN_WETNESS = 0.30    # wets at a planned stop that close with that many rivals on them: raining, this wet

ORDER = ("dry", "inter", "wet")
SECTORS = ("s1", "s2", "s3")
STATUSES = ("none", "watch", "next_stop", "box", "no_sets")


@dataclass
class Sample:
    t: float               # session time it ended
    car: int
    number: str
    kind: str              # "s1" | "s2" | "s3" | "lap"
    secs: float
    cat: str
    src: str               # how the car's tyres are known: "game", "mapped", "inferred", "assumed"
    wetness: float | None


class _Watch:
    """One car's lap in progress."""

    def __init__(self, laps: int, cat: str):
        self.laps = laps
        self.first = True             # the first lap seen: never whole
        self.lap_cat = cat            # the kind of tyre as the lap began
        self.sec_cat = cat            # ... and as the sector in progress began
        self.dirty = [True, True, True]
        self.pit = False              # time in the pits on this lap
        self.n_cur = 0                # sectors of this lap already taken

    def new_lap(self, laps: int, cat: str, missed: bool) -> None:
        warm = self.pit
        self.laps, self.first, self.lap_cat, self.sec_cat = laps, missed, cat, cat
        self.dirty = [missed] * 3
        if warm:                      # the lap after an out-lap: the tyres are still coming in
            for i in range(min(3, WARM_UP_SECTORS)):
                self.dirty[i] = True
        self.pit, self.n_cur = False, 0


def _med(xs):
    return statistics.median(xs) if xs else None


def _mad(xs) -> float:
    m = statistics.median(xs)
    return statistics.median(abs(x - m) for x in xs)


def _var(group: list[float], other: list[float]) -> float:
    """The variance of a group's median, (1.4826 x MAD)^2 / n, with a floor; a group of one takes
    the other group's spread, else 1 % of its time."""
    if not group:
        return 0.0
    m = statistics.median(group)
    if len(group) >= 2:
        sd = MAD_K * _mad(group)
    elif len(other) >= 2:
        sd = MAD_K * _mad(other)
    else:
        sd = MAD_K * SINGLE_SPREAD * m
    sd = max(sd, SE_FLOOR_FRAC * m)
    return sd * sd / len(group)


def _drop_outliers(xs: list[float]) -> list[float]:
    """A sample more than OUTLIER_FRAC either side of its group's median is dropped: a slow one is
    traffic or a moment, a quick one a short cut or a timing glitch."""
    if len(xs) < OUTLIER_MIN_GROUP:
        return xs
    m = statistics.median(xs)
    return [x for x in xs if m * (1.0 - OUTLIER_FRAC) <= x <= m * (1.0 + OUTLIER_FRAC)]


def cat_word(cat: str | None, dry_name: str | None = None) -> str:
    """The kind of tyre as the calls say it: "wets", "Mediums" (the car's dry compound), "slicks"
    only when that is not known (weather.kind_word)."""
    return kind_word(cat, dry_name)


def _cars_words(numbers: list[str]) -> str:
    nums = [f"#{n}" for n in numbers[:4]]
    return ("car " if len(nums) == 1 else "cars ") + ", ".join(nums) + (" …" if len(numbers) > 4 else "")


def _laps_words(n: float) -> str:
    k = max(1, int(round(n)))
    return f"{k} lap{'s' if k != 1 else ''}"


class Crossover:
    """Watches the class's sector and lap times by kind of tyre (note, every update), and says
    whether to change kind of tyre (assess, every update once there are plans)."""

    def __init__(self):
        self.samples: deque[Sample] = deque()
        self._cars: dict[int, _Watch] = {}
        self._ratios: dict[int, deque] = {}
        self._added: dict[tuple[str, str], int] = {}        # (cat, kind) -> samples ever added (for the holds)
        self._own_added = 0                                  # the player's clean laps ever added
        self._dry_laps: deque[float] = deque(maxlen=DRY_REF_LAPS)
        self._t: float | None = None
        self.player_id: int | None = None
        # The decision's own state.
        self.status = "none"
        self.to: str | None = None
        self.episode = 0
        self._ep_to: str | None = None
        self._cat: str | None = None                         # the player's kind of tyre as last seen
        self._in_pit = False
        self._box_since: tuple | None = None                 # (t, counter) when box first became worth it
        self._next_since: tuple | None = None
        self._good: dict | None = None                       # the last evidence that was enough, and when
        self._last: dict | None = None

    # -- the samples ---------------------------------------------------------------------------
    def note(self, now: float, order: list, player, *, fcy: bool = False, yellow_sectors=None,
             stop_kph: float = 0.0, book=None, sector_ends=None, wetness: float | None = None,
             player_away: bool = False) -> None:
        """Every update, after the CompoundBook: each class car's sectors and laps as they are done.
        `player_away`: the player's car is not driven live by the player now (model.not_driven: the
        driver at the monitor, the AI driving it): the sector it is in is not an ordinary one."""
        if self._t is not None and now < self._t - 1.0:          # the clock went back: a restart
            self.__init__()
        self._t = now
        self.player_id = player.id
        ends = list(sector_ends or (1.0 / 3.0, 2.0 / 3.0))[:2]
        while len(ends) < 2:
            ends.append(2.0 / 3.0)
        ys = list(yellow_sectors or [])
        while self.samples and now - self.samples[0].t > KEEP_S:
            self.samples.popleft()
        for c in order:
            if c.cls != player.cls:
                continue
            known = book.get(c.id) if book is not None else None
            cat = known.cat if known else "unknown"
            src = known.src if known else "assumed"
            w = self._cars.get(c.id)
            if w is None:
                w = self._cars[c.id] = _Watch(c.laps, cat)
                w.n_cur = len(c.cur_sectors or ())
            elif c.laps != w.laps:
                self._lap_done(now, c, w, cat, src, wetness)
                w.new_lap(c.laps, cat, missed=c.laps != w.laps + 1 or c.laps < w.laps)
                w.n_cur = min(2, len(c.cur_sectors or ()))   # (a sector already done is not taken: not seen begun)
                if w.n_cur:
                    w.dirty = [True] * 3
            else:
                cur = c.cur_sectors or ()
                while w.n_cur < min(2, len(cur)):
                    self._sector_done(now, c, w, w.n_cur, cur[w.n_cur], cat, src, wetness)
                    w.n_cur += 1
                if len(cur) < w.n_cur:
                    w.n_cur = len(cur)
            idx = 0 if c.lap_frac < ends[0] else 1 if c.lap_frac < ends[1] else 2
            if c.in_pit:
                w.pit = True
                for j in range(idx, 3):                       # the rest of this lap is not ordinary either
                    w.dirty[j] = True
            elif fcy or c.speed_kph < stop_kph or (idx < len(ys) and ys[idx]) or (player_away and c.id == player.id):
                w.dirty[idx] = True
            if getattr(c, "lap_counts", None) is False:       # the game will not count the lap (lapcount.py):
                for j in range(idx, 3):                       # the sector of the cut and the rest are not taken
                    w.dirty[j] = True

    def _sector_done(self, now, c, w: _Watch, k: int, secs, cat, src, wetness) -> None:
        ok = (not w.first and not w.dirty[k] and c.laps >= 1 and cat == w.sec_cat and cat != "unknown"
              and secs is not None and secs > 0 and getattr(c, "lap_counts", None) is not False)
        if ok:
            self._add(Sample(now, c.id, c.number, SECTORS[k], float(secs), cat, src, wetness))
        w.sec_cat = cat

    def _lap_done(self, now, c, w: _Watch, cat, src, wetness) -> None:
        secs = c.last_lap_s
        sectors = c.last_sectors
        whole = c.laps == w.laps + 1
        sums = bool(sectors and secs and abs(sum(sectors) - secs) <= SUM_TOLERANCE_S)
        counted = getattr(c, "last_lap_counts", None) is not False    # (not a lap the game did not count)
        # The sectors of the lap not yet taken (sector 3 always: it comes with the lap).
        for k in range(w.n_cur, 3):
            if whole and sums and counted:
                self._sector_done(now, c, w, k, sectors[k], cat, src, wetness)
        clean = (whole and not w.first and not any(w.dirty) and not w.pit and c.laps >= 2 and secs and secs > 0
                 and cat == w.lap_cat and cat != "unknown" and (sums or not sectors) and counted)
        if not clean:
            return
        others = [s.secs for s in self.samples if s.kind == "lap" and s.cat == cat and s.car != c.id
                  and now - s.t <= PACE_WINDOW_LAPS * secs]
        if len(others) >= 2:
            self._ratios.setdefault(c.id, deque(maxlen=PACE_RATIO_LAPS)).append(secs / statistics.median(others))
        self._add(Sample(now, c.id, c.number, "lap", float(secs), cat, src, wetness))
        if c.id == self.player_id:
            self._own_added += 1
            if cat == "dry" and (wetness or 0.0) < DRY_REF_MAX_WETNESS:
                self._dry_laps.append(float(secs))

    def _add(self, s: Sample) -> None:
        self.samples.append(s)
        key = (s.cat, "lap" if s.kind == "lap" else "sector")
        self._added[key] = self._added.get(key, 0) + 1

    def pace(self, car_id: int) -> float:
        r = self._ratios.get(car_id)
        return statistics.median(r) if r and len(r) >= MIN_PACE_RATIOS else 1.0

    @property
    def dry_ref(self) -> float | None:
        """The player's dry pace this session: the median of their last few dry laps on slicks."""
        return statistics.median(self._dry_laps) if self._dry_laps else None

    def lap_scale(self, now: float, ref_lap: float, cat: str | None = None, car: int | None = None) -> float:
        """How long a lap takes now on this kind of tyre (any kind: None; one car: `car`): the median
        of the last few clean laps of it, never less than `ref_lap` (the dry pace). Slicks in the wet
        are slow, and windows sized by the dry pace held too few of their laps."""
        laps = [s.secs for s in self.samples if s.kind == "lap" and (cat is None or s.cat == cat)
                and (car is None or s.car == car) and now - s.t <= KEEP_S][-6:]
        return max(ref_lap, statistics.median(laps)) if laps else ref_lap

    def own_recent(self, now: float, cat: str, ref_lap: float) -> tuple[float | None, list[float]]:
        """The median of the player's last OWN_RECENT_LAPS clean laps on this kind of tyre, recent ones."""
        span = OWN_RECENT_WINDOW_LAPS * self.lap_scale(now, ref_lap, cat, self.player_id)
        laps = [s.secs for s in self.samples if s.kind == "lap" and s.car == self.player_id and s.cat == cat
                and now - s.t <= span]
        laps = laps[-OWN_RECENT_LAPS:]
        return (statistics.median(laps) if len(laps) >= OWN_RECENT_LAPS else None), laps

    def own_trend(self, now: float, cat: str, ref_lap: float) -> float | None:
        """How much quicker the player's laps on this kind of tyre get each lap (the last three): a
        drying line coming in. None with fewer than three."""
        span = 4.0 * self.lap_scale(now, ref_lap, cat, self.player_id)
        laps = [s.secs for s in self.samples if s.kind == "lap" and s.car == self.player_id and s.cat == cat
                and now - s.t <= span][-3:]
        if len(laps) < 3:
            return None
        return (laps[0] - laps[-1]) / 2.0

    def expected_lap(self, now: float, *, ref_lap: float | None, player_cat: str, to: str,
                     gain: float | None = None, history_lap: float | None = None,
                     history_dry_ref: float | None = None) -> float | None:
        """The player's lap time to expect on `to` after a change to it: what the plans run the laps
        after the change on (how many fit in a timed race), and the lap time to plan on once it is
        made until there is a clean lap on it.

        The crossover's evidence first: the player's recent laps on the tyres now (`ref_lap` without
        them) less the `gain` it measured. Else earlier sessions here on that kind in the wetness of
        now (`history_lap`). Else, for wets or inters, the player's dry pace (this session's, else
        `history_dry_ref`) plus ASSUMED_WET_DEFICIT, and never quicker than that dry pace. Slicks go
        on a track that is drying, and laps on them close on the dry pace within a lap or two: for
        them the dry pace itself when there is one. Quicker means more laps to fuel for, the safe
        way round. None when nothing says, or when the new kind is no quicker than `ref_lap` (then
        the laps are left as they are)."""
        if not ref_lap:
            return None
        dry = self.dry_ref or history_dry_ref
        own, _laps = self.own_recent(now, player_cat, ref_lap)
        measured = (own or ref_lap) - gain if gain is not None else None
        if to == "dry":
            exp = dry or measured or history_lap
        else:
            exp = measured or history_lap or (dry * (1.0 + ASSUMED_WET_DEFICIT) if dry else None)
            if exp and dry:
                exp = max(exp, dry)
        if exp is None or exp <= 0 or exp >= ref_lap:
            return None
        return exp

    # -- the comparison ------------------------------------------------------------------------
    @staticmethod
    def candidates(player_cat: str, trend: str | None, raining: bool, wetness: float | None = None,
                   rivals_on=()) -> list[str]:
        """The other kinds of tyre worth comparing, nearest first. While it rains or gets wetter: the
        wetter ones, and the drier ones after them only in the rain on a track that dries (trend
        drying, or wetter than DRIZZLE_DRY_WETNESS no more) or with class rivals (`rivals_on`, the
        kinds they are on) already on one: a drizzle on a drying track still wants slicks, and the lap
        times decide. Otherwise drier ones first, then wetter ones, as slicks on a very wet track that
        has begun to dry still want wets (and then only a few laps count: HORIZON_AGAINST_TREND_LAPS).
        No wetter kind on a track drier than CHANGING_WETNESS with no rain: nobody needs wets there."""
        if player_cat not in ORDER:
            return []
        i = ORDER.index(player_cat)
        wetter, drier = list(ORDER[i + 1:]), list(reversed(ORDER[:i]))
        if not raining and wetness is not None and wetness < CHANGING_WETNESS:
            wetter = []
        if raining or trend == "wetter":
            drying = trend == "drying" or (wetness is not None and wetness < DRIZZLE_DRY_WETNESS)
            if raining and drier and (drying or any(c in rivals_on for c in drier)):
                return wetter + drier
            return wetter
        return drier + wetter

    def _groups(self, now: float, span: float, cat: str, rivals_only: bool = False,
                since: float | None = None) -> dict[str, list[Sample]]:
        """The samples on one kind of tyre that ended within `span` (and not before `since`), by
        kind; `rivals_only`: not the player's (the other kind's evidence is the rivals': the player's
        own laps on the tyres just taken off say nothing about the call ahead)."""
        out: dict[str, list[Sample]] = {k: [] for k in SECTORS + ("lap",)}
        for s in self.samples:
            if s.cat == cat and now - s.t <= span and not (rivals_only and s.car == self.player_id) \
                    and (since is None or s.t >= since):
                out[s.kind].append(s)
        return out

    def compare(self, now: float, ref_lap: float, player_cat: str, to: str, trend: str | None = None) -> dict:
        """Like for like: the player's kind of tyre (`own`, the player included) against `to`, sector
        by sector where both have sectors, else lap by lap. Each group's window is WINDOW_LAPS of its
        own recent laps (MAX_WINDOW_LAPS while the trend is steady and the other group is short), and
        the player's kind counts from the other kind's first sample on (time-matched) when that
        leaves enough, else from a window as wide as MAX_WINDOW_LAPS."""
        own_lap, other_lap = self.lap_scale(now, ref_lap, player_cat), self.lap_scale(now, ref_lap, to)
        widen = WINDOW_LAPS
        other = self._groups(now, widen * other_lap, to, rivals_only=True)
        if trend == "steady" and sum(len(v) for v in other.values()) < MIN_OTHER_SECTORS:
            widen = MAX_WINDOW_LAPS
            other = self._groups(now, widen * other_lap, to, rivals_only=True)

        def norm(group: list[Sample]) -> list[float]:
            return _drop_outliers([s.secs / self.pace(s.car) for s in group])

        x = {k: norm(v) for k, v in other.items()}
        other_all = [s for v in other.values() for s in v]
        first = min((s.t - s.secs for s in other_all), default=None)     # when the other kind's first sample began
        cars = sorted({s.number for s in other_all}, key=lambda n: (len(n), n))
        sectors_n = sum(len(x[k]) for k in SECTORS)
        kinds = sum(1 for k in SECTORS if x[k])

        def own_groups(span: float, since: float | None):
            o_ = {k: norm(v) for k, v in self._groups(now, span, player_cat, since=since).items()}
            cov = [k for k in SECTORS if o_[k] and x[k]]
            return o_, cov, sum(len(o_[k]) for k in cov)

        def own_ok(o_, cov, n_) -> bool:
            return (n_ >= MIN_OWN_SAMPLES and len(cov) >= min(kinds, MIN_OTHER_SECTOR_KINDS)) if sectors_n else \
                len(o_["lap"]) >= MIN_OWN_SAMPLES
        o, covered, own_n = own_groups(widen * own_lap, first)                  # time-matched
        if not own_ok(o, covered, own_n):
            o, covered, own_n = own_groups(widen * own_lap, None)
        if not own_ok(o, covered, own_n):
            o, covered, own_n = own_groups(MAX_WINDOW_LAPS * own_lap, None)
        out = {"to": to, "gain": None, "se": None, "mode": None, "cars": cars, "sectors": sectors_n,
               "laps": 0.0, "lap_samples": len(x["lap"]), "own": 0, "enough": False,
               "inferred_only": bool(other_all) and all(s.src != "game" for s in other_all),
               "any": bool(other_all), "counter": None}
        if sectors_n >= MIN_OTHER_SECTORS and kinds >= MIN_OTHER_SECTOR_KINDS and own_n >= MIN_OWN_SAMPLES and covered:
            meds_own = {k: statistics.median(o[k]) for k in covered}
            d = sum(meds_own[k] - statistics.median(x[k]) for k in covered)
            scale = 1.0 if len(covered) == 3 else ref_lap / sum(meds_own.values())
            var = sum(_var(o[k], x[k]) + _var(x[k], o[k]) for k in covered) * scale * scale
            out.update(gain=d * scale, se=math.sqrt(var), mode="sectors", laps=sectors_n / 3.0, own=own_n,
                       enough=True, counter=("sector", self._added.get((to, "sector"), 0)))
        elif sectors_n == 0 and len(x["lap"]) >= MIN_OTHER_LAPS and len(o["lap"]) >= MIN_OWN_SAMPLES:
            out.update(gain=statistics.median(o["lap"]) - statistics.median(x["lap"]),
                       se=math.sqrt(_var(o["lap"], x["lap"]) + _var(x["lap"], o["lap"])), mode="laps",
                       laps=float(len(x["lap"])), own=len(o["lap"]), enough=True,
                       counter=("lap", self._added.get((to, "lap"), 0)))
        else:
            out["laps"] = sectors_n / 3.0 if sectors_n else float(len(x["lap"]))
            out["own"] = own_n or len(o["lap"])
        return out

    # -- the decision --------------------------------------------------------------------------
    def assess(self, now: float, *, ref_lap: float | None, player_cat: str, weather=None, plans=None,
               base: dict | None = None, race: dict | None = None, follow=None, in_pit: bool = False, has=None,
               sets_left=None, history_laps=None, history_dry_ref: float | None = None,
               others_on: dict | None = None, available: list | None = None, size=None,
               dry_name: str | None = None) -> dict:
        """The call, every update. `weather`: the WeatherTracker; `plans`: the plans as built without
        any change of tyres, and `base` the one the driver is on (the locked plan, else the one
        recommended; the cheapest when not given); `race`: build_plans' arguments; `follow`:
        plans.follow_plan; `size(to, gain)`: the `change` for build_plans that sizes the laps after a
        change to `to` as the plans will (their lap time, how many fit, their burn), or None, so that
        stopping now and stopping later are weighed on the stops the plans will show; `has(cat)` and
        `sets_left(cat)`: whether the car has that kind of tyre and new sets of it left; `history_laps(cat,
        band)`: history.conditions_laps for this track and class; `others_on`: {cat: [numbers]} of the
        class cars (not the player) on each kind of tyre now; `dry_name`: the game's name of the car's
        dry compound ("Medium"), when known, so the calls say "Mediums" and not "slicks"."""
        has = has or (lambda cat: True)
        sets_left = sets_left or (lambda cat: None)
        others_on = others_on or {}
        w = weather.now if weather is not None else None
        wet = (w.wetness if w is not None else None)
        raining = bool(weather.raining) if weather is not None else False
        trend = weather.trend if weather is not None else None

        # The player changed kind of tyre: a new start for the call. A stop that did not change it
        # keeps the evidence and the holds (the in-lap, the out-lap and the warm-up lap bring none).
        if self._cat is not None and player_cat != self._cat:
            self.episode += 1
            self._ep_to = None
            self._reset()
        self._cat = player_cat
        if in_pit:
            self._in_pit = True
            if self._last is not None:
                return dict(self._last)                     # frozen while in the pits
        elif self._in_pit:
            self._in_pit = False

        out = {"status": "none", "call": None, "fitted": player_cat, "to": None, "to_word": None,
               "gain_s_per_lap": None, "gain_se_s": None, "evidence": None, "thin": False, "cars": [],
               "laps": None, "sectors": None, "horizon_laps": None, "benefit_s": None, "extra_stop_s": None,
               "margin_s": None, "worth_s": None, "text": None, "why": None, "episode": self.episode,
               "menu_warning": None, "locked_stop_lap": None}
        changing = raining or (wet is not None and wet >= CHANGING_WETNESS) or any(
            nums for cat, nums in others_on.items() if cat not in (player_cat, "unknown"))
        rivals_on = {cat for cat, nums in others_on.items() if nums}
        cands = self.candidates(player_cat, trend, raining, wet, rivals_on) if ref_lap else []
        if not cands:
            if changing and player_cat == "unknown":
                out.update(status="watch", text="Watching: your kind of tyre is not known.")
            return self._finish(out)

        # The kind of tyre to compare with: the nearest with enough evidence, else the nearest with any.
        evs = [self.compare(now, ref_lap, player_cat, cat, trend) for cat in cands]
        ev = next((e for e in evs if e["enough"]), None) or next((e for e in evs if e["any"]), None)
        if ev is None:
            on = next((cat for cat in cands if others_on.get(cat)), None)
            to = on or self._default_target(cands, available)
            ev = next(e for e in evs if e["to"] == to)
        to = ev["to"]
        if self.to is not None and to != self.to:
            self._reset()
        self.to = to
        word = cat_word(to, dry_name)
        Word = first_up(word)
        out.update(to=to, to_word=word)
        if not ev["enough"] and self._good is not None and self._good["to"] == to and \
                now - self._good["t"] <= STALE_LAPS * ref_lap and ev["any"]:
            ev = self._good["ev"]                                # just gone short: still the latest word
        gain = se = None
        thin, source, text = False, None, None
        hold_counter = None
        if ev["enough"]:
            if ev is not (self._good or {}).get("ev"):
                self._good = {"to": to, "t": now, "ev": ev}
            gain, se, source = ev["gain"], ev["se"], "rivals"
            thin = ev["inferred_only"]
            hold_counter = ev["counter"]
            quick = f"{Word} {abs(gain):.1f} s a lap {'quicker' if gain >= 0 else 'slower'}"
            text = f"{quick} ({_cars_words(ev['cars'])}, {_laps_words(ev['laps'])})" + \
                (" · inferred" if ev["inferred_only"] else "")
            out.update(cars=list(ev["cars"]), laps=round(ev["laps"], 1), sectors=ev["sectors"])
        else:
            watching = None
            if ev["any"] or others_on.get(to):
                cars = ev["cars"] or list(others_on.get(to) or [])
                seen = (f"{ev['sectors']} sector{'s' if ev['sectors'] != 1 else ''} so far" if ev["sectors"]
                        else f"{ev['lap_samples']} lap{'s' if ev['lap_samples'] != 1 else ''} so far"
                        if ev["lap_samples"] else "no clean lap yet")
                watching = f"Watching: {', '.join('#' + n for n in cars[:4])} on {word}, {seen}"
                out.update(cars=list(cars), sectors=ev["sectors"])
            # No rival evidence on the other kind of tyre yet (nobody on it, or their laps are not clean
            # yet): the player's own laps, against earlier sessions in these conditions, else against
            # their own dry pace.
            own, own_laps = self.own_recent(now, player_cat, ref_lap)
            dry_ref = self.dry_ref or history_dry_ref
            band = band_of(wet) if wet is not None else None
            hist = history_laps(to, band) if (history_laps and band) else None
            hl = (hist or {}).get("laps") or []
            if own is not None and len(hl) >= HISTORY_MIN_LAPS:
                exp = statistics.median([l["lap_time_s"] * (dry_ref / l["session_dry_ref_s"])
                                         if dry_ref and l.get("session_dry_ref_s") else l["lap_time_s"] for l in hl])
                gain, source, thin = own - exp, "history", True
                text = f"{Word} about {abs(gain):.1f} s a lap {'quicker' if gain >= 0 else 'slower'} " \
                       f"(your earlier sessions here). Thin evidence."
            elif own is not None and dry_ref and to in ("wet", "inter") and wet is not None and \
                    wet >= FALLBACK_MIN_WETNESS:
                exp = dry_ref * (1.0 + ASSUMED_WET_DEFICIT)
                gain, source, thin = own - exp, "assumed", True
                text = (f"{Word} likely quicker: {own - dry_ref:.1f} s off your dry pace, track {wet * 100:.0f} % wet."
                        if gain >= 0 else f"{Word} not yet quicker: {own - dry_ref:.1f} s off your dry pace, "
                                          f"track {wet * 100:.0f} % wet.") + " Thin evidence."
            elif own is not None and dry_ref and to == "dry" and wet is not None and wet <= FALLBACK_MAX_WETNESS \
                    and not raining and trend in ("drying", "steady", None):
                exp = dry_ref * (1.0 + ASSUMED_SLICK_DAMP * wet)
                gain, source, thin = own - exp, "assumed", True
                text = (f"{Word} likely quicker: track {wet * 100:.0f} % wet, your laps {own - dry_ref:.1f} s off "
                        f"dry pace." if gain >= 0 else
                        f"{Word} not yet quicker: track {wet * 100:.0f} % wet.")
                step = self.own_trend(now, player_cat, ref_lap)
                if step is not None and step > 0.05:
                    text += f" Your laps {step:.1f} s quicker each lap."
                text += " Thin evidence."
            elif watching:
                text = watching
            elif changing:
                text = ("No dry lap to compare yet." if not dry_ref and own is not None else
                        f"Watching: no car in your class on {word} yet.")
            if gain is not None:
                spread = (max(own_laps) - min(own_laps)) / 2.0 if len(own_laps) >= 2 else SINGLE_SPREAD * own
                se = max(spread, SE_FLOOR_FRAC * own)
                hold_counter = ("own", self._own_added)
                if watching:
                    text += f" {watching}."
        out.update(text=text, evidence=source, thin=thin,
                   gain_s_per_lap=None if gain is None else round(gain, 2),
                   gain_se_s=None if se is None else round(se, 2))
        # Class rivals already gone to drier tyres on a drying track, and the planned stop comes
        # before their lap times could count and hold: the change is fitted at that stop, as with the
        # player's own laps (before_hold below), rather than the stop going by on the old tyres and
        # the change costing a stop of its own a few laps later. Thin evidence. Once called it stays
        # to the stop while the rivals stay on them (the trend may read steady for a moment).
        # The same the other way: raining on a track SWITCHED_MIN_WETNESS wet or more, class rivals
        # already on wetter tyres, and the planned stop this lap or next: the wets go on at that
        # stop rather than it going by on slicks and the change costing a stop of its own.
        switched_on = others_on.get(to) or []
        stop_in = self._stop_in(plans, base, race)
        close = bool(len(switched_on) >= SWITCHED_MIN_CARS and stop_in is not None and stop_in <= SWITCHED_FIT_LAPS
                     and wet is not None)
        drier = ORDER.index(to) < ORDER.index(player_cat)
        switched = close and (
            (drier and not raining and wet <= SWITCHED_MAX_WETNESS and (trend == "drying" or self.status == "next_stop"))
            or (not drier and (raining or self.status == "next_stop") and wet >= SWITCHED_MIN_WETNESS))
        if gain is None:
            self._box_since = self._next_since = None
            if switched:
                out.update(status="next_stop", evidence="switched", thin=True, cars=list(switched_on),
                           text=f"{_cars_words(switched_on).capitalize()} on {word} already, track "
                                f"{wet * 100:.0f} % wet and {'drying' if drier else 'raining'}. No lap times yet. "
                                f"Thin evidence.")
                return self._blocked(out, has, sets_left)
            out["status"] = "watch" if (changing or ev["any"]) else "none"
            return self._blocked(out, has, sets_left)

        # What changing now is worth over the plan in force.
        race = race or {}
        lap_frac = race.get("lap_frac") or 0.0
        cur_lap = race.get("current_lap")
        laps_to_finish = race.get("laps_to_finish")
        worth = benefit = extra = margin = None
        base_stops, to_stop = False, None
        if plans and laps_to_finish is not None and cur_lap is not None:
            horizon = float(laps_to_finish)
            against = (ORDER.index(to) > ORDER.index(player_cat) and trend == "drying") or \
                      (ORDER.index(to) < ORDER.index(player_cat) and trend == "wetter")
            if against:
                horizon = min(horizon, float(HORIZON_AGAINST_TREND_LAPS))
            base = base or min(plans, key=lambda p: p["est_time_cost_s"])
            base_stops = bool(base["stops"])
            base_lap = base["stops"][0]["lap"] if base["stops"] else None
            to_stop = (base_lap - cur_lap + (1.0 - lap_frac)) if base_stops else float(laps_to_finish)
            laps = max(0.0, min(to_stop, horizon))
            # Like with like: stopping now for new tyres against the planned stop with new tyres too
            # (the change fits them there anyway, so the tyre change is no extra cost of stopping
            # now). With no stop planned, the change is a stop of its own, tyres and all. Both stops
            # are sized for the laps after them on the new kind, as the plans size them (`size`):
            # with no gain in it, as the gain is weighed here (`benefit`), not in the plans' costs.
            sized = race
            change = size(to, out["gain_s_per_lap"]) if size else None
            if change and change.get("sets_left") != 0:   # (no set of it left: _blocked says so)
                sized = dict(race, change=dict(change, gain_s_per_lap=0.0, box=False),
                             tyre_sets_left=change.get("sets_left"))
            now_plan = follow(stop_lap=cur_lap, fresh_tyres=True, **sized) if follow else None
            then_plan = base
            if follow and base_lap is not None:
                then_plan = now_plan if base_lap <= cur_lap else \
                    (follow(stop_lap=base_lap, fresh_tyres=True, **sized) or base)
            # The stops only (plans.stop_cost_s), as ever: what a plan loses on track to the fade and the
            # out-lap is left out of plans that change the kind, and the new kind's gain is weighed here.
            extra = (stop_cost_s(now_plan) - stop_cost_s(then_plan)) if now_plan and then_plan else None
            more_stops = bool(now_plan and then_plan and
                              len(now_plan["stops"]) > len(then_plan["stops"]))
            benefit = gain * laps
            # One car's laps are thin too (a short cut, a glitch, a car on a different plan).
            one_car = source == "rivals" and len(ev["cars"]) < 2
            margin = (THIN_MARGIN_S if thin or one_car else CROSS_MARGIN_S) + se * laps
            if extra is not None:
                worth = benefit - extra - margin
                out["why"] = (f"Worth {benefit:.0f} s over {laps:.0f} lap{'s' if round(laps) != 1 else ''} against "
                              f"{max(0.0, extra):.0f} s for {'an extra stop' if more_stops else 'stopping now'} "
                              f"+ {margin:.0f} s margin.")
            out.update(horizon_laps=round(horizon, 1), benefit_s=round(benefit, 1),
                       extra_stop_s=None if extra is None else round(extra, 1), margin_s=round(margin, 1),
                       worth_s=None if worth is None else round(worth, 1))

        raw_box = worth is not None and worth > 0
        raw_next = base_stops and gain - 2.0 * se > FIT_MIN_FRAC * ref_lap
        counter = hold_counter

        def track(since, cond: bool):
            """When the condition began to hold, with the evidence counter then; None when it does not."""
            if not cond:
                return None
            if since is None or since[1] is None or counter is None or since[1][0] != counter[0]:
                return (now, counter)
            return since

        self._box_since = track(self._box_since, raw_box)
        self._next_since = track(self._next_since, raw_next or raw_box)

        # The player's own laps backed up by the weather (raining on a track this wet, going to wetter
        # tyres) or by class rivals already gone to that kind: one new lap is enough.
        corroborated = bool(others_on.get(to)) or (raining and wet is not None and wet >= CORROBORATE_WETNESS
                                                    and ORDER.index(to) > ORDER.index(player_cat))
        own_need = 1 if corroborated else THIN_HOLD_LAPS

        def need_left(since) -> float | None:
            """New sectors or laps still wanted before the call holds (0: held); None: not holding."""
            if since is None or counter is None or since[1] is None:
                return None
            kind, n0 = since[1]
            need = {"sector": HOLD_SECTORS, "lap": HOLD_LAPS, "own": own_need}[kind]
            return max(0, need - (counter[1] - n0))

        def held(since) -> bool:
            """Held for HOLD_MIN_S and over enough new evidence (never a single sector or lap)."""
            return since is not None and now - since[0] >= HOLD_MIN_S and need_left(since) == 0

        # The player's own laps cannot hold before a stop that comes first (the in-lap is no clean lap):
        # the change is fitted there on the evidence as it stands, rather than the stop going by.
        left = need_left(self._next_since)
        before_hold = bool(counter and counter[0] == "own" and base_stops and left is not None and
                           now - self._next_since[0] >= HOLD_MIN_S and to_stop <= left + 1.0)
        if self.status == "box" and worth is not None and worth >= -HYST_S:
            status = "box"
        elif held(self._box_since):
            status = "box"
        elif self.status == "next_stop" and base_stops and gain - se > 0:
            status = "next_stop"
        elif raw_next and (held(self._next_since) or before_hold):
            status = "next_stop"
        elif switched and (gain > 0 or (not drier and source != "rivals")):
            # Rivals on them already, the stop first. To wetter tyres the rivals' change outweighs
            # the player's own laps on the old ones (thin: they read "not yet quicker" on a track
            # that is getting wetter by the minute); only the rivals' own lap times can say no.
            status = "next_stop"
            if gain <= 0:
                out.update(evidence="switched", thin=True, cars=list(switched_on),
                           text=f"{_cars_words(switched_on).capitalize()} on {word} already, track "
                                f"{wet * 100:.0f} % wet and raining. Your own laps say not yet. Thin evidence.")
        else:
            status = "watch" if (changing or ev["any"]) else "none"
        out["status"] = status
        return self._blocked(out, has, sets_left)

    @staticmethod
    def _stop_in(plans, base: dict | None, race: dict | None) -> float | None:
        """Laps to the first stop of the plan in force (`base`, else the cheapest): None with no plans,
        no lap, or no stop planned."""
        race = race or {}
        cur_lap = race.get("current_lap")
        if not plans or cur_lap is None:
            return None
        base = base or min(plans, key=lambda p: p["est_time_cost_s"])
        if not base["stops"]:
            return None
        return base["stops"][0]["lap"] - cur_lap + (1.0 - (race.get("lap_frac") or 0.0))

    @staticmethod
    def _default_target(cands: list[str], available) -> str:
        """With no car on another kind of tyre: wets (or, drying, slicks) unless the car lists inters
        and not those."""
        listed = {compound_category(n) for n in available} if available else None
        prefs = [c for c in cands if c != "inter"] + [c for c in cands if c == "inter"]
        for cat in prefs:
            if listed is None or cat in listed:
                return cat
        return prefs[0]

    def _blocked(self, out: dict, has, sets_left) -> dict:
        to = out["to"]
        if to and out["status"] in ("watch", "next_stop", "box"):
            word = out.get("to_word") or cat_word(to)
            if not has(to):
                out.update(status="no_sets", text=f"No {word} for this car.")
            elif sets_left(to) == 0:
                out.update(status="no_sets", text=f"No new {word} left.")
        return self._finish(out)

    def _finish(self, out: dict) -> dict:
        status = out["status"]
        if status in ("next_stop", "box") and self.status not in ("next_stop", "box") and out["to"] != self._ep_to:
            self.episode += 1
            self._ep_to = out["to"]
        self.status = status
        out["episode"] = self.episode
        out["call"] = "box" if status == "box" else None
        self._last = out
        return dict(out)

    def _reset(self) -> None:
        self.status = "none"
        self._box_since = self._next_since = None
        self._good = None
        self.to = None
