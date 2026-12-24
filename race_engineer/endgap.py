"""Catch or defend at the end: with about three laps to go, whether the class car ahead can be caught
and whether the class car behind can catch the player.

Once a race, with END_LAPS (3) laps to go counting the one in progress (radio.end_laps: in a timed
race only once the app is sure of it, racelength.most), Bernie projects the gap to the class car ahead
and the class car behind to the flag, from how fast it has closed over the last few clean laps, and
says one short line:

    "Car #7 ahead, 2.1 seconds. Closing 0.6 a lap. You'll be on him on the last lap."
    "Car #23 behind, 1.5. He's 0.3 a lap quicker. You'll keep it."
    "Car #7 ahead, 6 seconds. Not catchable."

(the voice says "#7" as "car seven", as every other call with a car number). With a car on both sides
under GAP_MAX_S, the car ahead first, then the car behind, in the one call.

The closing rate. At each crossing of the line the engineer has the change in the gap to the car on
each side over the lap just done (state["rivals"] "closing_s_per_lap": the same car at both
crossings, the gap from the same source, never a lap with a stop in it by either car). A lap counts
here only when it is clean for both cars:
  - the player's lap is a clean lap by the one rule (engineer._mark_lap: no pit lane, no full-course
    yellow, not the opening lap, driven live, a lap the game counts) and none of it was spoiled (a hit,
    a spin or an off, a yellow where the car was: engineer._spoiled_laps), no yellow was lit anywhere on
    the track during it (`yellow`: the other car may have lifted for it), and it was no more than
    PACE_OFF_FRAC slower than the player's own pace (the middle of the player's recent clean laps):
    a lap lost in traffic is not pace;
  - the other car's lap that lies over it (the car ahead: the lap it finished last before the player's
    crossing; the car behind: the next one it finishes) is one of its pace laps by the one rule for
    another car's laps (rivallaps.py) and no more than PACE_OFF_FRAC slower than its own pace. It is
    judged once that lap is done (`rival_lap_ok`); until then the lap waits.
The rate is the middle (median) of the last CLEAN_LAPS such laps (CLEAN_MIN at least, all of them
within the last LOOK_LAPS laps), positive with the gap shrinking. A different car on that side starts
that side again.

The projection: the gap now less the rate times the laps still to drive (the rest of the lap in
progress and the laps after it). A car ahead is caught when that comes to ON_S or less: "You'll be on
him this lap / next lap / on the last lap." (within ON_S already and not pulling away by a tenth a
lap: "You're on him."); else "Not catchable." (with the rate when it is closing
at a tenth a lap or more). A car behind catches the player the same way: "He's 0.6 a lap quicker.
He'll be on you on the last lap."; else "You'll keep it." ("He's 0.3 a lap quicker." or "You're 0.3
a lap quicker." before it, when the rate is a tenth or more either way).

Only a car under GAP_MAX_S (30 s: the end-of-race rule, radio.END_GAP_S) on the same lap: nothing
when neither side has one. A side is left out when its car is in the pit lane or is about to pit
(stops still to make before the flag: the engineer's stops-left sums, pitbook.stops_left), or there
are fewer than CLEAN_MIN clean laps against it. Nothing at all while the player is in the pit lane or
still has a stop to make before the flag, under a full-course yellow (iRacing; Le Mans Ultimate has
none), outside a race, or with fewer than MIN_LAPS_LEFT laps to go (the last lap alone: too late to
be news). Made once a race: as the last laps begin it waits up to SETTLE_S for the car behind's lap
over the line to be judged, then is made; with nothing to say then (no car under GAP_MAX_S, too few
clean laps, the player still to stop) it is tried again while MIN_LAPS_LEFT laps or more are to go,
then let go (state["end_gap"]["why"]). The result is kept RESULT_KEEP_S for the radio to say
(radio.py, tag "endgap": a held info call, said on a straight, never in the pit lane, worded again as
it is said from the gaps of that moment, a side dropped once its car has changed, gone into the pit
lane or is 30 s or more away; with no side left the call is dropped).

Le Mans Ultimate and iRacing alike. Car numbers only, never a driver's name. The design and the figures
are this app's own. Standard library only.
"""
from __future__ import annotations

import math
import statistics
from collections import deque

END_LAPS = 3                 # made with this many laps to go, the one in progress counted ...
MIN_LAPS_LEFT = 2            # ... and never with fewer than this (the last lap alone: too late)
GAP_MAX_S = 30.0             # only a car under this many seconds away (the end-of-race rule)
CLEAN_LAPS = 3               # the closing rate: the middle of the last this many clean laps ...
CLEAN_MIN = 2                # ... once there are this many ...
LOOK_LAPS = 8                # ... all within the last this many laps
PACE_OFF_FRAC = 0.015        # a lap this share slower than the car's own pace: traffic, not pace
ON_S = 0.5                   # a gap projected to this or less: on him (or he is on you)
SAY_RATE_S = 0.1             # a rate said only from a tenth a lap
SETTLE_S = 35.0              # as the last laps begin, wait this long at most for a lap still to be judged
RESULT_KEEP_S = 60.0         # the call kept this long for the radio to say
SIDES = ("ahead", "behind")


def _num(v) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else None


def tenth(x: float) -> float:
    """x to a tenth, halves up (0.25 -> 0.3), as the radio says it."""
    return math.floor(abs(x) * 10 + 0.5) / 10 * (1 if x >= 0 else -1)


def gap_words(gap_s: float) -> str:
    """A gap as said: to a tenth under 10 s ("2.1", "6" for 6.0), whole seconds from 10."""
    g = tenth(gap_s) if gap_s < 9.95 else float(math.floor(gap_s + 0.5))
    return f"{g:.0f}" if g == int(g) else f"{g:.1f}"


def when_words(laps: float, frac: float, laps_left: int) -> str:
    """When a gap is used up `laps` of driving from now, the car `frac` of the way round the lap in
    progress, `laps_left` laps to go counting that one: "this lap", "next lap", "on the last lap"."""
    rest = max(0.0, 1.0 - frac)
    if laps <= rest:
        idx = 1
    else:
        idx = 1 + math.ceil(laps - rest - 1e-9)
    if idx >= laps_left and laps_left > 1:
        return "on the last lap"
    if idx <= 1:
        return "this lap"
    if idx == 2:
        return "next lap"
    return f"in {idx - 1} laps"


def _on(gap_s: float, rate: float, frac: float, laps_left: int) -> bool:
    """The two cars within ON_S of each other by the flag: closing at a tenth a lap or more and the
    gap projected to ON_S or less, or within ON_S already and not pulling apart by a tenth a lap."""
    r = tenth(rate)
    if gap_s <= ON_S:
        return r > -SAY_RATE_S
    return r >= SAY_RATE_S and gap_s - rate * max(0.0, laps_left - frac) <= ON_S


def side_words(side: str, number, gap_s: float, rate: float, frac: float, laps_left: int) -> str:
    """One side's part of the call (see the module notes). `rate`: s a lap, + with the gap shrinking."""
    r = tenth(rate)
    on = _on(gap_s, rate, frac, laps_left)
    when = when_words((gap_s - ON_S) / rate, frac, laps_left) if on and gap_s > ON_S else None
    if side == "ahead":
        head = f"Car #{number} ahead, {gap_words(gap_s)} second{'' if gap_words(gap_s) == '1' else 's'}."
        if on:
            rate_part = f" Closing {r:.1f} a lap." if r >= SAY_RATE_S else ""
            return f"{head}{rate_part} " + (f"You'll be on him {when}." if when else "You're on him.")
        if r >= SAY_RATE_S:
            return f"{head} Closing {r:.1f} a lap. Not catchable."
        return f"{head} Not catchable."
    head = f"Car #{number} behind, {gap_words(gap_s)}."
    if on:
        rate_part = f" He's {r:.1f} a lap quicker." if r >= SAY_RATE_S else ""
        return f"{head}{rate_part} " + (f"He'll be on you {when}." if when else "He's on you.")
    if r >= SAY_RATE_S:
        return f"{head} He's {r:.1f} a lap quicker. You'll keep it."
    if r <= -SAY_RATE_S:
        return f"{head} You're {-r:.1f} a lap quicker. You'll keep it."
    return f"{head} You'll keep it."


def outcome(side: str, gap_s: float, rate: float, frac: float, laps_left: int) -> str:
    """ "catch" (the car ahead caught), "free" (not catchable), "lose" (the car behind on the player by
    the flag), "keep" (the place kept)."""
    on = _on(gap_s, rate, frac, laps_left)
    if side == "ahead":
        return "catch" if on else "free"
    return "lose" if on else "keep"


class _Side:
    """One side's clean laps against one car."""
    __slots__ = ("car", "laps", "pending")

    def __init__(self, car):
        self.car = car
        self.laps: deque = deque(maxlen=CLEAN_LAPS)   # (player lap, closing s a lap) of clean laps
        self.pending: list = []                       # (player lap, closing, the car's lap to judge)


class EndGap:
    """The catch-or-defend call (see the module notes). update() every update in a race; state() for
    state["end_gap"]."""

    def __init__(self) -> None:
        self._sides: dict[str, _Side | None] = {s: None for s in SIDES}
        self._lap_yellow = False
        self._due_at: tuple | None = None     # (laps to go, when they were first seen) as the last laps begin
        self.made = False                 # once a race
        self.result: dict | None = None
        self.why: str | None = None       # why nothing was said, once the moment came and went

    # -- the clean laps ----------------------------------------------------------------------------
    def rate(self, side: str) -> float | None:
        """The closing rate on that side: the middle of its last CLEAN_LAPS clean laps; None with
        fewer than CLEAN_MIN."""
        s = self._sides.get(side)
        if s is None or len(s.laps) < CLEAN_MIN:
            return None
        return statistics.median(c for _, c in s.laps)

    def clean_laps(self, side: str) -> list:
        s = self._sides.get(side)
        return [] if s is None else [list(x) for x in s.laps]

    def _judge(self, s: _Side, lap: int, rival_lap_ok) -> None:
        keep = []
        for p_lap, closing, their in s.pending:
            ok = rival_lap_ok(s.car, their) if rival_lap_ok else True
            if ok is None and lap - p_lap <= 1:
                keep.append((p_lap, closing, their))     # that lap not done yet: wait
            elif ok:
                s.laps.append((p_lap, closing))
        s.pending = keep
        while s.laps and s.laps[0][0] < lap - LOOK_LAPS:
            s.laps.popleft()

    # -- every update ------------------------------------------------------------------------------
    def update(self, now: float, *, sides: dict, crossed: bool, lap: int, lap_clean: bool, yellow: bool,
               laps_left: int | None, frac: float, race: bool, quiet: bool, player_stop: bool,
               rival_lap_ok=None) -> dict | None:
        """`sides`: {"ahead"/"behind": {"id", "number", "gap_s", "laps_apart", "closing_s_per_lap",
        "in_pit", "stop_due", "their_lap"} or None} as they are now (`their_lap`: at a crossing, the
        car's lap that lies over the player's lap just done). `crossed`: the player has just crossed
        the line, `lap` the laps the player has done, `lap_clean` the lap just done clean by the
        player's side of the rule (module notes), `yellow` a yellow lit anywhere now. `laps_left`: the
        laps to go counting the one in progress (radio.end_laps), `frac` how far round it the player
        is. `player_stop`: the player in the pit lane or with a stop still to make before the flag.
        `rival_lap_ok(car id, lap)`: True or False for a car's lap once it is done, None before."""
        if not race:
            self._sides = {s: None for s in SIDES}
            self._lap_yellow = False
            return self._live(now, sides, laps_left, frac, player_stop, race, quiet)
        if crossed:
            clean = bool(lap_clean) and not self._lap_yellow
            self._lap_yellow = bool(yellow)
            for side in SIDES:
                r = sides.get(side) or None
                if not r or r.get("id") is None:
                    self._sides[side] = None
                    continue
                s = self._sides.get(side)
                if s is None or s.car != r["id"]:
                    s = self._sides[side] = _Side(r["id"])
                closing = _num(r.get("closing_s_per_lap"))
                if clean and closing is not None and (r.get("laps_apart") or 0) == 0 and r.get("their_lap") is not None:
                    s.pending.append((lap, closing, r["their_lap"]))
        elif yellow:
            self._lap_yellow = True
        for side in SIDES:
            s = self._sides.get(side)
            r = sides.get(side) or None
            if s is not None and (not r or r.get("id") != s.car):
                if not crossed:
                    self._sides[side] = None          # another car on that side now: start again
                continue
            if s is not None:
                self._judge(s, lap, rival_lap_ok)
        if not self.made:
            self._try(now, sides, laps_left, frac, race, quiet, player_stop)
        return self._live(now, sides, laps_left, frac, player_stop, race, quiet)

    def _try(self, now: float, sides: dict, laps_left, frac: float, race: bool, quiet: bool, player_stop: bool) -> None:
        if laps_left is None or laps_left > END_LAPS:
            self._due_at = None
            return
        if laps_left < MIN_LAPS_LEFT:
            self.made, self.why = True, self.why or "too few laps left"
            return
        if quiet or player_stop:
            return                                  # waits while the last laps last
        if self._due_at is None or self._due_at[0] != laps_left:
            self._due_at = (laps_left, now)
        # The car behind's lap over the line is judged a moment after the player's: wait for it.
        waiting = any(s is not None and s.pending for s in self._sides.values())
        if waiting and now - self._due_at[1] < SETTLE_S:
            return
        parts = self._parts(sides, laps_left, frac)
        if not parts:
            if laps_left > MIN_LAPS_LEFT:
                return                              # nothing to say yet: tried again while the laps allow
            near = [side for side in SIDES if self._near(sides.get(side))]
            self.made, self.why = True, "no car under 30 s" if not near else "no clean laps to go on"
            return
        self.made = True
        self.result = {"id": f"end-{round(now, 1)}", "at_s": round(now, 1), "laps_left": laps_left,
                       "sides": [{"side": p["side"], "id": p["id"], "number": p["number"],
                                  "rate_s": round(p["rate"], 2)} for p in parts]}
        self._word(self.result, parts, laps_left, frac)

    @staticmethod
    def _near(r) -> bool:
        if not r or r.get("in_pit") or (r.get("laps_apart") or 0) != 0:
            return False
        g = _num(r.get("gap_s"))
        return g is not None and 0.0 <= g < GAP_MAX_S

    def _parts(self, sides: dict, laps_left: int, frac: float, fixed: dict | None = None) -> list:
        """The sides to say: a car under GAP_MAX_S on the same lap, not in the pit lane nor about to
        pit, with a closing rate (`fixed`: the rates as made, for the same cars)."""
        out = []
        for side in SIDES:
            r = sides.get(side) or None
            if not self._near(r) or r.get("stop_due"):
                continue
            if fixed is not None:
                f = fixed.get(side)
                if f is None or f["id"] != r.get("id"):
                    continue
                rate = f["rate_s"]
            else:
                rate = self.rate(side)
                s = self._sides.get(side)
                if rate is None or s is None or s.car != r.get("id"):
                    continue
            out.append({"side": side, "id": r["id"], "number": r.get("number"), "gap_s": _num(r["gap_s"]),
                        "rate": rate})
        return out

    @staticmethod
    def _word(res: dict, parts: list, laps_left: int, frac: float) -> None:
        res["words"] = " ".join(side_words(p["side"], p["number"], p["gap_s"], p["rate"], frac, laps_left)
                                for p in parts)
        res["gaps"] = {p["side"]: p["gap_s"] for p in parts}
        res["outcomes"] = {p["side"]: outcome(p["side"], p["gap_s"], p["rate"], frac, laps_left) for p in parts}

    def _live(self, now: float, sides: dict, laps_left, frac: float, player_stop: bool, race: bool,
              quiet: bool) -> dict | None:
        """The call as it stands now, worded from the gaps of this moment: dropped after RESULT_KEEP_S,
        in the pit lane, under a full-course yellow, outside a race, or with no side left."""
        res = self.result
        if res is None:
            return None
        if now - res["at_s"] > RESULT_KEEP_S or not race or quiet or player_stop or not laps_left:
            self.result = None
            return None
        fixed = {s["side"]: s for s in res["sides"]}
        parts = self._parts(sides, laps_left, frac, fixed)
        if not parts:
            self.result = None
            return None
        self._word(res, parts, laps_left, frac)
        return res

    def state(self) -> dict:
        """state["end_gap"]: the call to say ("result": {"id", "words", "sides" [{"side", "id", "number",
        "rate_s"}], "gaps", "outcomes", "laps_left", "at_s"}, or None), each side's closing rate and
        clean laps so far, whether it has been made this race and why nothing was said."""
        return {"result": None if self.result is None else dict(self.result),
                "rates": {s: (None if self.rate(s) is None else round(self.rate(s), 2)) for s in SIDES},
                "clean_laps": {s: len(self.clean_laps(s)) for s in SIDES},
                "made": self.made, "why": self.why}
