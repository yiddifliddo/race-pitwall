"""Race pace and the gap trend: how the driver's pace compares with the fastest car in the class, and
whether the class car ahead or behind is closing.

Race pace. A car's recent race pace is the middle (median) of its last PACE_LAPS laps that count for
pace, once it has PACE_MIN of them: the laps the one rule for another car's laps keeps (rivallaps.py:
no opening lap, none through the pits, under a full-course yellow, nearly stopped on, not driven live,
not counted by the game or, in iRacing, with the car off the track; none far off its pace; a driver
change starts them again). One lap may hide traffic or a lift for a local yellow, and a best lap may
come from low fuel, new tyres or a tow, so neither is a car's race pace. The engineer gives every
timing row its "pace_s", the class cars either side theirs (state["rivals"]), and the race's class
picture (state["class_pace"], class_pace below): the fastest pace in the player's class and how far
the player's own is from it. Main and the timing table show it, Claude's summary and the Ask Bernie
payload carry it, and the radio may say it with the lap call ("Class pace: you're 0.3 off the
fastest.", class_pace_words), at most every CLASS_PACE_EVERY laps.

Gap trend. GapTrend keeps the gap to the class car ahead and behind (the engineer's figure of every
update, state["rivals"]) over the last KEEP_S seconds, one sample every STEP_S. The window slides
with the car: at any point of the lap, what the gap closed over the last lap is the gap one lap of
driving ago (the driver's lap time: the same place on the track) less the gap now, each the mean of
the samples over the SMOOTH_S up to it (the same stretch of road behind each point: the gap now has
no samples after it, so a window round each point would set the two ends a second of road apart,
and a gap that swings at a hairpin would read as closing). Comparing the same place a lap apart leaves out how the gap breathes
round a lap (one car quicker through the slow corners, the other on the straights), which a straight
line fitted to part of a lap would take for closing. It is a trend only when it is steady: every
lap's change ended over the last HOLD_S (judged every HOLD_STEP_S) goes the same way at HALF_SHARE
of MIN_RATE_S_LAP or more, their middle and the one now at MIN_RATE_S_LAP or more. So the first
trend comes a lap, SMOOTH_S and HOLD_S after the car is first followed, and then at any point of a lap, not
only at the line. The samples start again when the car on that
side changes, when the gap's source changes (the game's own against the app's estimate), when the
gap jumps (JUMP_S between two samples: a stop, a reset), when the samples stop for PAUSE_S (the pit
lane, a car a lap away) and when the clock goes back. The radio says a steady trend mid-lap, by its
own quiet rules ("Closing 0.4 a lap on the car ahead, gap 2.1.", radio.py), and not every lap.

The design and the figures are this app's own. Standard library only; the app reads the game only.
"""
from __future__ import annotations

import bisect
import math
import statistics

PACE_LAPS = 5                # a car's race pace: the middle of its last this many laps that count ...
PACE_MIN = 3                 # ... once it has this many
CLASS_PACE_EVERY = 5         # the class pace said with the lap call at most every this many laps ...
CLASS_PACE_SAME_LAPS = 10    # ... and the same words again only after this many
CLASS_PACE_FROM_LAP = 4      # ... from this lap of a race

KEEP_S = 300.0               # the gap kept this long (a trend needs a lap, SMOOTH_S and HOLD_S of it)
STEP_S = 0.5                 # one sample per this
SMOOTH_S = 4.0               # each end of a lap's change: the mean of the samples over this long up to it
MIN_RATE_S_LAP = 0.3         # closing or opening this much a lap or more: worth saying
HOLD_S = 20.0                # ... over every lap ended in the last this long (judged every HOLD_STEP_S) ...
HOLD_STEP_S = 2.0
HALF_SHARE = 0.5             # ... each at least this share of it, the same way, their middle all of it
JUMP_S = 1.0                 # the gap moving this much between two samples: a new figure, start again
PAUSE_S = 5.0                # no sample for this long: start again


def _num(v) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else None


def tenth(x: float) -> float:
    """x to a tenth, halves up (0.25 -> 0.3), as the radio says it."""
    return math.floor(abs(x) * 10 + 0.5) / 10 * (1 if x >= 0 else -1)


def race_pace(times) -> float | None:
    """The middle of the last PACE_LAPS of a car's pace laps (`times`, oldest first); None with fewer
    than PACE_MIN."""
    t = [x for x in (_num(v) for v in times or ()) if x and x > 0][-PACE_LAPS:]
    return round(statistics.median(t), 3) if len(t) >= PACE_MIN else None


def class_pace(rows: list[dict], player_id) -> dict | None:
    """The race pace picture of the player's class from the timing rows (each with "pace_s"): the
    fastest pace among the other cars of the class ("fastest_s", its "fastest_number" and
    "fastest_id"), the player's ("mine_s"), how far the player is off it ("off_s": positive slower,
    negative quicker than every other car), whether the player sets the pace ("setting"), the class
    leader's (the car first in the class: "leader" {"id", "number", "pace_s"}) and how many cars have
    a pace ("cars"). None until the player and one other car of the class have one."""
    me = next((r for r in rows if r.get("id") == player_id), None)
    if me is None:
        return None
    cls = me.get("cls")
    same = [r for r in rows if r.get("cls") == cls]
    mine = _num(me.get("pace_s"))
    others = [r for r in same if r.get("id") != player_id and _num(r.get("pace_s"))]
    if mine is None or not others:
        return None
    best = min(others, key=lambda r: r["pace_s"])
    lead = min(same, key=lambda r: r.get("class_place") or 999)
    off = round(mine - best["pace_s"], 3)
    return {"cls": cls, "mine_s": mine, "fastest_s": best["pace_s"], "fastest_number": best.get("number"),
            "fastest_id": best.get("id"), "off_s": off, "setting": off <= 0,
            "leader": {"id": lead.get("id"), "number": lead.get("number"), "pace_s": _num(lead.get("pace_s"))},
            "cars": len(others) + 1}


def class_pace_words(cp: dict | None) -> str:
    """ "Class pace: you're 0.3 off the fastest.", "Class pace: you're the fastest, by 0.2.", "Class
    pace: level with the fastest." (within a twentieth); "" with no picture."""
    if not cp or _num(cp.get("off_s")) is None:
        return ""
    off = tenth(cp["off_s"])
    if off >= 0.1:
        return f"Class pace: you're {off:.1f} off the fastest."
    if off <= -0.1:
        return f"Class pace: you're the fastest, by {-off:.1f}."
    return "Class pace: level with the fastest."


def _mean_at(times: list, gaps: list, at: float) -> float | None:
    """The mean gap of the samples over the SMOOTH_S up to `at` (never after it: the gap now has no
    samples after it, and both ends of a lap's change must cover the same stretch of road); None
    with none there."""
    lo = bisect.bisect_left(times, at - SMOOTH_S)
    hi = bisect.bisect_right(times, at)
    return statistics.fmean(gaps[lo:hi]) if hi > lo else None


class _Side:
    __slots__ = ("car", "source", "times", "gaps")

    def __init__(self, car, source):
        self.car, self.source = car, source
        self.times: list[float] = []         # sample times, oldest first ...
        self.gaps: list[float] = []          # ... and the gap at each


class GapTrend:
    """The gap to the class car ahead and behind over a sliding window, and its trend (see the module
    notes). note() every update for each side; trend() for what it says now."""

    def __init__(self):
        self._sides: dict[str, _Side] = {}

    def forget(self, side: str | None = None) -> None:
        if side is None:
            self._sides.clear()
        else:
            self._sides.pop(side, None)

    def note(self, side: str, now: float, car, gap_s, source: str | None = None) -> None:
        """One sighting of the gap on `side` ("ahead", "behind") to car `car`, `gap_s` seconds, from
        `source` ("game", "estimate"). A gap of None (none, or not one to follow: the pit lane, a lap
        apart, outside a race) starts that side again."""
        gap = _num(gap_s)
        if gap is None or car is None:
            self._sides.pop(side, None)
            return
        rec = self._sides.get(side)
        if rec is not None and (rec.car != car or rec.source != source):
            rec = None
        elif rec is not None and rec.times:
            t0, g0 = rec.times[-1], rec.gaps[-1]
            if now < t0 or now - t0 > PAUSE_S or abs(gap - g0) > JUMP_S:
                rec = None
            elif now - t0 < STEP_S:
                return                           # (one sample per STEP_S)
        if rec is None:
            rec = self._sides[side] = _Side(car, source)
        rec.times.append(now)
        rec.gaps.append(gap)
        cut = bisect.bisect_left(rec.times, now - KEEP_S)
        if cut:
            del rec.times[:cut], rec.gaps[:cut]

    def change(self, side: str, at: float, lap_s: float) -> float | None:
        """How much the gap on `side` closed over the lap of driving that ended at `at`: the gap a lap
        before (`lap_s` seconds) less the gap at `at`, each the mean of the samples over the SMOOTH_S
        up to it (positive: closing, whichever side). None when the samples do not reach back that far
        (a whole SMOOTH_S before the lap)."""
        rec = self._sides.get(side)
        if rec is None or not rec.times or at - lap_s - SMOOTH_S < rec.times[0] - STEP_S / 2:
            return None
        then, now = _mean_at(rec.times, rec.gaps, at - lap_s), _mean_at(rec.times, rec.gaps, at)
        return None if then is None or now is None else then - now

    def trend(self, side: str, now: float, lap_s: float | None) -> dict | None:
        """The trend on `side` now: {"car", "gap_s", "closing_s_per_lap" (what the gap closed over the
        last lap, positive: closing, whichever side; None until the samples span a lap), "span_s",
        "steady"}; steady only as the module notes say, on the driver's lap `lap_s`. None with no
        samples."""
        rec = self._sides.get(side)
        if rec is None or not rec.times:
            return None
        lap = _num(lap_s)
        span = rec.times[-1] - rec.times[0]
        rate = None if not lap or lap <= 0 else self.change(side, now, lap)
        steady = False
        if rate is not None and abs(rate) >= MIN_RATE_S_LAP and span >= lap + SMOOTH_S + HOLD_S:
            way = 1 if rate > 0 else -1
            seen = [self.change(side, now - k * HOLD_STEP_S, lap) for k in range(int(HOLD_S / HOLD_STEP_S) + 1)]
            steady = all(x is not None and x * way >= MIN_RATE_S_LAP * HALF_SHARE for x in seen) \
                and statistics.median(seen) * way >= MIN_RATE_S_LAP
        return {"car": rec.car, "gap_s": rec.gaps[-1], "closing_s_per_lap": None if rate is None else round(rate, 3),
                "span_s": round(span, 1), "steady": steady}


def trend_words(side: str, closing_s_per_lap: float, gap_s: float | None) -> str:
    """ "Closing 0.4 a lap on the car ahead, gap 2.1.", "The car ahead is pulling away, 0.4 a lap, gap
    2.1.", "The car behind is closing, 0.4 a lap, gap 1.8.", "Pulling away from the car behind, 0.4 a
    lap, gap 1.8." (the gap left out when not known)."""
    rate = tenth(abs(closing_s_per_lap))
    gap = "" if _num(gap_s) is None else f", gap {tenth(gap_s):.1f}"
    if side == "ahead":
        if closing_s_per_lap > 0:
            return f"Closing {rate:.1f} a lap on the car ahead{gap}."
        return f"The car ahead is pulling away, {rate:.1f} a lap{gap}."
    if closing_s_per_lap > 0:
        return f"The car behind is closing, {rate:.1f} a lap{gap}."
    return f"Pulling away from the car behind, {rate:.1f} a lap{gap}."
