"""The pit cycle result: how the stops worked out against a class rival.

Before the stops Bernie can offer the undercut or the cover (undercut.py, engineer._undercut); this is
what she says after them. In a race, when the player and a class rival have both really stopped and
the gap between them has settled after both out-laps, she says once whether the place was kept, won
or lost, the gap now and the net seconds gained or lost over the cycle:

    "Undercut worked. You're ahead of car #23 by 1.8, you gained 4 seconds in the stops."
    "Car #23 got ahead in the stops. 0.9 behind, you lost 2 seconds in the stops."

(the voice says "#23" as "car twenty-three", as every other call with a car number).

The rival is the car the undercut or the cover was about (the attack's target on offer, the car
behind whose undercut risk was shown, or the locked undercut's or cover's car), or the class car
directly ahead or behind as the stops began: the cars of the update just before the first of the two
went into the pit lane. A cycle opens when the first of the two goes in; the gap before is the middle
of the gaps over the BEFORE_S before that, both cars on the track. Then:

  - both must really stop, within MAX_LAPS_APART laps of each other (each stop's lap by its own lap
    count, as stopwatch.py records it): a car still out more than that after the other's stop, and
    the cycle is let go, quietly;
  - each stop a real standstill in the box for service (stopwatch.judge: "service", not a
    drive-through, not a penalty, not a garage visit, not a second visit on the lap). A drive-through,
    a penalty served (the stop's verdict, or for the player a penalty still to serve as it went in,
    or one served during the cycle: penalties.py) or a repair that makes it unfair (the verdict's
    repair seen or a strong guess, or REPAIR_UNFAIR_S or more; for the player a repair of that much
    on the car as it went in, state["damage"]) by either car, and nothing is said;
  - both out-laps done (each car over the line since its pit exit), and then the gap steady over a
    lap: the samples over the last lap of the driver's pace all within SETTLE_BAND_S, a lap of them
    since both out-laps, and the gap at least MIN_GAP_S (a car alongside is no place won or lost
    yet). Traffic or a slow lap moves the gap: it waits, at most GIVE_UP_LAPS laps, then lets it go;
  - either car into the pit lane again, gone, or a lap or more apart, a full-course yellow (iRacing
    only: Le Mans Ultimate has none, model.py), the clock going back: let go.

One result per stop of the player: the undercut's or cover's car first (a cycle on another car waits
while that one is still open), else the nearest car as the stops began. The result is kept
RESULT_KEEP_S for the radio to say (radio.py, tag "cycle": a held info call, said on a straight and
never in the pit lane, worded as it is said from the gap of that moment) and dropped as soon as either
car is in the pit lane or the gap is not known. Words: whether the player stopped first ("Undercut
worked." for a place won), later ("Overcut worked.") or on the same lap ("Place won in the stops.");
"Place kept.", "Car #23 got ahead in the stops.", "Car #23 stayed ahead."; the gap to a tenth; the
net seconds to a tenth under 2, whole from 2, "the stops were even" under EVEN_S.

Le Mans Ultimate and iRacing alike (the stops are timed from every car's speed in both: undercut.Stints).
Car numbers only, never a driver's name. Standard library only.
"""
from __future__ import annotations

import math
import statistics
from collections import deque

MAX_LAPS_APART = 3          # the two stops at most this many laps apart (each car's own lap count)
BEFORE_S = 20.0             # the gap before: the middle of the samples over this long before the first pit entry
BEFORE_MIN = 3              # ... at least this many of them
HIST_S = 60.0               # the gaps kept this long for it
SETTLE_BAND_S = 1.0         # settled: every sample over the last lap within this of each other ...
SETTLE_SHARE = 0.95         # ... a lap of them (this share of the driver's lap) since both out-laps
SETTLE_MIN = 5              # ... and at least this many
MIN_GAP_S = 0.3             # ... and the gap at least this (closer: the place is still being fought)
GIVE_UP_LAPS = 5            # not settled this many laps after both out-laps: let go, nothing said
REPAIR_UNFAIR_S = 5.0       # a repair of this much (or seen) makes the cycle unfair (stopwatch.REPAIR_MIN_S)
RESULT_KEEP_S = 120.0       # the result kept this long for the radio to say
EVEN_S = 0.5                # net seconds under this: "the stops were even"
LAP_S_DEFAULT = 100.0       # the driver's lap when not known yet
CLOCK_BACK_S = 5.0          # the clock going back this far: a restart, everything let go


def _num(v) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else None


def _tenth(x: float) -> float:
    """x to a tenth, halves up, as the radio says it (racepace.tenth)."""
    return math.floor(abs(x) * 10 + 0.5) / 10 * (1 if x >= 0 else -1)


def seconds_words(x: float) -> str:
    """Net seconds: "0.6 seconds", "1.4 seconds" under 2 ("1 second" for 1.0), whole from 2 ("2
    seconds", halves up)."""
    x = abs(x)
    t = _tenth(x)
    if t >= 2.0:
        return f"{math.floor(x + 0.5)} seconds"
    if t == 1.0:
        return "1 second"
    return f"{t:.1f} seconds"


def outcome_of(before: float, now: float) -> str:
    """ "won" (behind before, ahead now), "lost" (the other way), "kept" (ahead both times) or
    "behind" (behind both times). Gaps are + with the player ahead."""
    if before >= 0:
        return "kept" if now > 0 else "lost"
    return "won" if now > 0 else "behind"


def cycle_words(outcome: str, first: str, number, gap_s: float, net_s: float) -> str:
    """The call. `first`: "you" (the player stopped on an earlier lap), "them" or "same"."""
    gap = f"{_tenth(abs(gap_s)):.1f}"
    if abs(net_s) < EVEN_S:
        net = "the stops were even"
    else:
        net = f"you {'gained' if net_s > 0 else 'lost'} {seconds_words(net_s)} in the stops"
    if outcome == "won":
        head = {"you": "Undercut worked.", "them": "Overcut worked."}.get(first, "Place won in the stops.")
        return f"{head} You're ahead of car #{number} by {gap}, {net}."
    if outcome == "kept":
        return f"Place kept. You're ahead of car #{number} by {gap}, {net}."
    if outcome == "lost":
        return f"Car #{number} got ahead in the stops. {gap} behind, {net}."
    return f"Car #{number} stayed ahead. {gap} behind, {net}."


def _unfair(rec: dict | None) -> str | None:
    """Why a stop record makes the cycle unfair, or None (a real stop for service)."""
    if rec is None:
        return None
    v = rec.get("verdict") or {}
    if rec.get("drive_through") or v.get("kind") == "drive-through":
        return "a drive-through"
    if rec.get("garage") or v.get("kind") == "garage":
        return "a garage visit"
    if rec.get("partial") or rec.get("second_visit") or not rec.get("counted"):
        return "a visit that was no stop"
    if v.get("kind") == "penalty" or v.get("penalty"):
        return "a penalty served"
    rep = v.get("repair")
    if isinstance(rep, dict) and (rep.get("how") in ("seen", "strong") or (_num(rep.get("s")) or 0.0) >= REPAIR_UNFAIR_S):
        return "a repair"
    if v.get("kind") not in (None, "service"):
        return "not a service stop"
    return None


def _first_after(recs, t0: float) -> list[dict]:
    """The stop records whose pit entry is at or after `t0` (records keep their times to a tenth)."""
    out = []
    for r in recs or []:
        t = _num(r.get("in_s"))
        if t is not None and t >= t0 - 0.5:
            out.append(r)
    return out


class PitCycle:
    """Follows the stops of the player and the class rivals that matter, and makes the result once
    (see the module notes). update() every update in a race; state() for state["pit_cycle"]."""

    def __init__(self):
        self._hist: dict[int, deque] = {}        # car id -> (time, gap) with both on track (+: player ahead)
        self._cycles: dict[int, dict] = {}       # car id -> the cycle open with it
        self._was_in: dict[int, bool] = {}       # car id -> in the pit lane at the last update
        self._me_in = False
        self._me_entry: dict | None = None       # the player's last pit entry: {"t", "repair_s", "penalty_due"}
        self._cands: set = set()                 # last update's class cars directly ahead and behind ...
        self._targets: set = set()               # ... and the undercut's or cover's cars
        self._done: set = set()                  # the player's stops (pit entry time) given a result
        self._last_t: float | None = None
        self.result: dict | None = None
        self.last: dict | None = None            # the last cycle let go and why (for the screens and the log)
        self.ended: deque = deque(maxlen=20)     # the cycles let go lately, each {"rival", "why", "at_s"}

    def reset(self) -> None:
        self.__init__()

    def watching(self, neighbours=(), targets=()) -> set:
        """The cars whose gap to the player is wanted this update."""
        ids = set(neighbours) | set(targets) | set(self._cycles) | self._cands | self._targets
        if self.result:
            ids.add(self.result["rival"]["id"])
        return ids

    # -- every update ---------------------------------------------------------------------------
    def update(self, now: float, *, me, cars: dict, gaps: dict, stops, lap_s: float | None,
               race: bool = True, quiet: bool = False, own: dict | None = None,
               neighbours=(), targets=()) -> dict | None:
        """`me`: the player's CarSnap; `cars`: the other class cars by id; `gaps`: car id -> the gap
        now in seconds (+: the player ahead; None: not known, or a lap or more apart); `stops`: car
        id -> its stop records (stopwatch.FieldStops); `lap_s`: the driver's lap; `quiet`: a
        full-course yellow; `own`: the player's {"repair_s", "penalty_due", "served_s"};
        `neighbours`: the class cars directly ahead and behind now; `targets`: the undercut's and
        cover's cars now. Returns the result to say (or None)."""
        if not race:
            if self._cycles or self.result:
                self.reset()
            return None
        if self._last_t is not None and now < self._last_t - CLOCK_BACK_S:
            self.reset()
        self._last_t = now
        own = own or {}
        lap = _num(lap_s) or LAP_S_DEFAULT
        for cid, g in gaps.items():
            c = cars.get(cid)
            g = _num(g)
            if c is None or g is None or me.in_pit or c.in_pit:
                continue
            h = self._hist.setdefault(cid, deque())
            h.append((now, g))
            while h and h[0][0] < now - HIST_S:
                h.popleft()
        for cid in [k for k in self._hist if k not in gaps]:
            del self._hist[cid]

        # Into the pit lane: a cycle opens with each car that matters (the cars of the update before).
        entered = bool(me.in_pit) and not self._me_in
        if entered:
            self._me_entry = {"t": now, "repair_s": _num(own.get("repair_s")) or 0.0,
                              "penalty_due": bool(own.get("penalty_due"))}
        if not quiet:
            for cid in sorted(self._cands | self._targets):
                c = cars.get(cid)
                if c is None or cid in self._cycles:
                    continue
                rival_in = bool(c.in_pit) and not self._was_in.get(cid, False)
                if entered or (rival_in and not me.in_pit):
                    self._open(cid, c, now, "you" if entered else "them", cid in self._targets)

        ready = []
        for cid, cyc in list(self._cycles.items()):
            why = self._step(cyc, cars.get(cid), me, gaps.get(cid), stops, now, lap, quiet, own)
            if why == "ready":
                ready.append(cyc)
            elif why:
                self._let_go(cyc, why)
        if ready:
            self._choose(ready, me, now)

        # The result kept for the radio while it still holds, worded from the gap now.
        r = self.result
        if r is not None:
            c = cars.get(r["rival"]["id"])
            g = _num(gaps.get(r["rival"]["id"]))
            if now - r["at_s"] > RESULT_KEEP_S or c is None or c.in_pit or me.in_pit or g is None:
                self.result = None
            elif abs(g) >= MIN_GAP_S:
                self._word(r, g)

        self._me_in = bool(me.in_pit)
        self._was_in = {cid: bool(c.in_pit) for cid, c in cars.items()}
        self._cands = {x for x in neighbours if x is not None}
        self._targets = {x for x in targets if x is not None}
        return self.result

    def _open(self, cid: int, c, now: float, first: str, target: bool) -> None:
        h = [g for t, g in self._hist.get(cid, ()) if now - BEFORE_S <= t < now]
        if len(h) < BEFORE_MIN:
            return                               # no gap to go on before the stops
        self._cycles[cid] = {"rid": cid, "number": str(c.number), "t0": now, "opened_by": first,
                             "before": round(statistics.median(h), 2), "target": target,
                             "settle_from": None, "samples": [], "phase": "stops"}

    def _let_go(self, cyc: dict, why: str) -> None:
        self._cycles.pop(cyc["rid"], None)
        self.last = {"rival": cyc["number"], "why": why}
        self.ended.append(dict(self.last, at_s=self._last_t))

    def _step(self, cyc: dict, c, me, gap, stops, now: float, lap: float, quiet: bool, own: dict) -> str | None:
        """One update of a cycle: None (going on), "ready", or why it is let go."""
        if quiet:
            return "full-course yellow"
        if c is None or getattr(c, "out", None):
            return "the car is gone"
        t0 = cyc["t0"]
        mine = _first_after(stops(me.id), t0)
        theirs = _first_after(stops(c.id), t0)
        for r in mine[:1] + theirs[:1]:
            why = _unfair(r)
            if why:
                return why
        if len(mine) > 1 or len(theirs) > 1:
            return "another stop"
        me_e = self._me_entry if self._me_entry and self._me_entry["t"] >= t0 - 0.5 else None
        if me_e is not None:
            if me_e["penalty_due"]:
                return "a penalty served"
            if me_e["repair_s"] >= REPAIR_UNFAIR_S:
                return "a repair"
        if any(t is not None and t >= t0 - 0.5 for t in (_num(x) for x in own.get("served_s") or ())):
            return "a penalty served"
        m, t = (mine[0] if mine else None), (theirs[0] if theirs else None)
        # Within MAX_LAPS_APART laps: the car still out cannot stop on an earlier lap than the one it
        # last finished (a pit lane just past the line counts its stop on that lap: undercut.Stints).
        for done, other, out_car in ((m, t, c), (t, m, me)):
            if done is not None and other is None and isinstance(done.get("lap"), int) and not out_car.in_pit \
                    and out_car.laps - done["lap"] > MAX_LAPS_APART:
                return f"stops more than {MAX_LAPS_APART} laps apart"
        if m is None or t is None:
            cyc["phase"] = "stops"
            return None
        if isinstance(m.get("lap"), int) and isinstance(t.get("lap"), int) and abs(m["lap"] - t["lap"]) > MAX_LAPS_APART:
            return f"stops more than {MAX_LAPS_APART} laps apart"
        if me.in_pit or c.in_pit:
            return "another stop"
        # Both out-laps done: each car over the line since its pit exit.
        if not (isinstance(m.get("laps_out"), int) and isinstance(t.get("laps_out"), int)
                and me.laps > m["laps_out"] and c.laps > t["laps_out"]):
            cyc["phase"] = "out-laps"
            return None
        if cyc["settle_from"] is None:
            cyc["settle_from"] = now
        cyc["phase"] = "settling"
        g = _num(gap)
        if g is not None:
            cyc["samples"].append((now, g))
        cyc["samples"] = [(ts, x) for ts, x in cyc["samples"] if ts >= now - lap]
        if now - cyc["settle_from"] > GIVE_UP_LAPS * lap:
            return "the gap never settled"
        if ((m.get("verdict") or {}).get("status") != "final" or (t.get("verdict") or {}).get("status") != "final"):
            return None
        win = cyc["samples"]
        if now - cyc["settle_from"] < SETTLE_SHARE * lap or len(win) < SETTLE_MIN or g is None:
            return None
        xs = [x for _, x in win]
        if max(xs) - min(xs) > SETTLE_BAND_S or abs(g) < MIN_GAP_S:
            return None
        cyc["me_rec"], cyc["rv_rec"], cyc["gap"] = m, t, g
        return "ready"

    def _choose(self, ready: list[dict], me, now: float) -> None:
        """One result per stop of the player: the undercut's or cover's car first, else the nearest."""
        for cyc in sorted(ready, key=lambda x: (not x["target"], abs(x["before"]))):
            key = cyc["me_rec"].get("in_s")
            if key in self._done:
                self._let_go(cyc, "said for another car")
                continue
            if not cyc["target"] and any(o["target"] and all(o is not x for x in ready)
                                         for o in self._cycles.values()):
                continue                         # the undercut's or cover's car first, while still open
            self._done.add(key)
            self._cycles.pop(cyc["rid"], None)
            ml, tl = cyc["me_rec"].get("lap"), cyc["rv_rec"].get("lap")
            first = "same" if not (isinstance(ml, int) and isinstance(tl, int)) or ml == tl \
                else "you" if ml < tl else "them"
            r = {"id": f"{key}-{cyc['rid']}", "rival": {"id": cyc["rid"], "number": cyc["number"]},
                 "before_s": cyc["before"], "first": first, "your_lap": ml, "their_lap": tl,
                 "target": cyc["target"], "at_s": round(now, 1)}
            self._word(r, cyc["gap"])
            r["settled_gap_s"] = r["gap_s"]
            self.result = r
            for o in [o for o in ready if o is not cyc]:
                if o["me_rec"].get("in_s") == key:
                    self._let_go(o, "said for another car")
            return

    @staticmethod
    def _word(r: dict, gap: float) -> None:
        net = gap - r["before_s"]
        r.update(gap_s=round(gap, 2), net_s=round(net, 2), outcome=outcome_of(r["before_s"], gap))
        r["words"] = cycle_words(r["outcome"], r["first"], r["rival"]["number"], gap, net)

    def state(self) -> dict:
        """state["pit_cycle"]: the result to say (None: none), the cycles followed, the last let go."""
        return {"result": None if self.result is None else dict(self.result, rival=dict(self.result["rival"])),
                "watching": [{"rival": c["number"], "phase": c["phase"], "before_s": c["before"],
                              "opened_by": c["opened_by"], "target": c["target"]} for c in self._cycles.values()],
                "last": self.last}
