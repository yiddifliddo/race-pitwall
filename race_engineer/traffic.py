"""Faster cars behind, and blue flags.

In a race with more than one class, cars of a faster class catch the player from behind: a
Hypercar or an LMP2 on a GT3. Traffic.update() is fed every update (the Snapshot, the Engineer's
state and its lap profile) and gives the screens a "traffic" object and the voice a few short calls.

Which classes are faster (faster_classes), best source first, for each other class against the
player's: the game's own class speed (iRacing's CarClassRelSpeed, when the classes differ); the
lap times of this session (the median of each class's best laps, at least 1% quicker); the
game's estimate of each class's lap (iRacing's CarClassEstLapTime, Le Mans Ultimate's
mEstimatedLapTime); and only when there is none of those, the usual order of the class names
(Hypercar and GTP, LMP2, LMP3, GTE, GT3, GT4, TCR). A car of the player's own class, or of a
slower one, is never called (same-class leaders lapping the player could be added later).

How far behind: the road distance from the car to the player (round the lap, over the line if
need be, whatever lap either is on), turned into seconds as the rest of the app turns distance
into time: the time that car needs to reach where the player is now, from the player's lap
profile (lapprofile.py) at that car's own lap time (its last ordinary lap, else its best, else
its class's). Before there is any lap time, the distance over the car's speed. How fast it is
closing comes from the change of that gap over the last second and a half.

What is said (traffic level: ahead of gap and sector lines, never cutting off a pit call):
    "Hypercar behind, 5 seconds."   "Hypercar, 3 seconds."   "Hypercar, 1 second."
    "Two Hypercars, 3 seconds."     two or more within 1.5 s of each other, counted
    "Hypercar and LMP2, 3 seconds." mixed classes: each class once, the nearest first
    "Blue flag."                    when the game shows the player a blue flag, once a time
Each step once per approach, at the step the car is at when first seen (a car first seen 2.5 s
behind gets the 3 s call, never a 5 s one), and only while it is closing (at least 0.02 s a
second). Hovering round a step says nothing more. A new approach starts once the car has gone
past, dropped back beyond 6.5 s, or gone into the pit lane. Nothing is said when it goes past
("clear" is left to the game's spotter). A step is said a little early (the gap half a second
from now, at the rate it is closing), and a call not started in time is dropped rather than said
late (5 s: 2 s; 3 s: 1.5 s; 1 s: 0.8 s; blue flag: 3 s). The same step for another car within
2.5 s of the last call is not said again.

Nothing is said (the blue flag included) in the pit lane, before and just after a race start (the
formation lap and its first seconds: the sources' "no_racing"), under a full-course yellow, or
once the player's race is over; the steps carry on quietly, so there is no burst of calls after. In every session (practice
and qualifying too: a faster car on a flying lap is exactly when to know). The screens show the
cars behind whether the calls are on or off. Standard library only.
"""
from __future__ import annotations

import json
import math
import os
import statistics
from collections import deque
from pathlib import Path

from .lapprofile import LapProfile
from .model import full_course_yellow
from .voice import TRAFFIC, load_settings, number_words

STEPS = (5.0, 3.0, 1.0)          # the calls, in seconds behind
WATCH_S = 8.0                    # cars this close are shown
RESET_S = 6.5                    # a car beyond this has dropped back: its next approach starts again
GROUP_S = 1.5                    # cars this close to the nearest one are called with it
LEAD_S = 0.5                     # a step is said when the gap this long from now would be at it
MIN_CLOSING = 0.02               # s of gap a second: slower than this the car is not catching
CLOSING_SPAN_S = 1.5             # the closing rate is taken over this long
SAME_STEP_QUIET_S = 2.5          # the same step for another car this soon after a call is not said
FASTER_BY = 0.01                 # a class whose laps are at least 1% quicker is a faster class
ORDINARY_LAP = 1.07              # a last lap within 7% of the car's best is an ordinary lap
STALE_S = {5.0: 2.0, 3.0: 1.5, 1.0: 0.8}
BLUE_STALE_S = 3.0
BLUE_CLEAR_S = 3.0               # the blue flag must be gone this long before a new one is said
# The usual order of the class names, quickest first: used only when the game and the laps say nothing.
NAME_RANK = {"Hypercar": 0, "GTP": 0, "LMP2": 1, "LMP3": 2, "GTE": 3, "LMGT3": 4, "GT3": 4, "GT4": 5, "TCR": 6}
SPOKEN = {"LMGT3": "GT3"}        # what a driver calls it


class TrafficCall(str):
    """One traffic call: its words, how long it may wait before it is dropped, and its tag (a newer
    call with the same tag replaces it while it waits). Said at the traffic level (voice.TRAFFIC)."""
    urgent = False
    priority = TRAFFIC

    def __new__(cls, text: str, stale_s: float, tag: str, figures: dict | None = None):
        call = super().__new__(cls, text)
        call.stale_s, call.tag = stale_s, tag
        call.figures = figures                   # what it was made from, for the radio log
        return call


def class_word(cls: str, n: int = 1) -> str:
    """"Hypercar", "Two Hypercars"; a name ending in a figure takes "cars": "Two LMP2 cars"."""
    name = SPOKEN.get(cls, cls)
    if n == 1:
        return name
    many = name + " cars" if name[-1:].isdigit() else name + "s"
    return f"{number_words(n).capitalize()} {many}"


def approach_words(classes: list[str], step: float) -> str:
    """The call for a step, for the cars in it (their classes, nearest first)."""
    names = list(dict.fromkeys(classes))
    who = class_word(names[0], len(classes)) if len(names) == 1 else " and ".join(class_word(n) for n in names[:2])
    if step >= 5.0:
        return f"{who} behind, 5 seconds."
    if step >= 3.0:
        return f"{who}, 3 seconds."
    return f"{who}, 1 second."


def _ok(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) and x > 0


def class_paces(cars) -> dict[str, float]:
    """Each class's pace this session: the median of its cars' best laps (classes with none are left out)."""
    laps: dict[str, list[float]] = {}
    for c in cars:
        if _ok(c.best_lap_s):
            laps.setdefault(c.cls, []).append(c.best_lap_s)
    return {cls: statistics.median(v) for cls, v in laps.items()}


def faster_classes(cars, mine: str, extra: dict | None) -> tuple[set[str], str | None]:
    """The classes quicker than `mine`, and where that came from ("game", "laps", "names"; the
    weakest used when there are several), best source first for each class (see the module notes)."""
    extra = extra or {}
    others = {c.cls for c in cars} - {mine}
    if not others:
        return set(), None
    rel = extra.get("class_rel_speed") if isinstance(extra.get("class_rel_speed"), dict) else {}
    est = extra.get("class_est_lap_s") if isinstance(extra.get("class_est_lap_s"), dict) else {}
    paces = class_paces(cars)
    out, used = set(), set()
    for cls in others:
        a, b = rel.get(cls), rel.get(mine)
        if _ok(a) and _ok(b) and a != b:
            verdict, src = a > b, "game"
        elif cls in paces and mine in paces:
            verdict, src = paces[cls] < paces[mine] * (1.0 - FASTER_BY), "laps"
        elif _ok(est.get(cls)) and _ok(est.get(mine)):
            verdict, src = est[cls] < est[mine] * (1.0 - FASTER_BY), "game"
        elif cls in NAME_RANK and mine in NAME_RANK:
            verdict, src = NAME_RANK[cls] < NAME_RANK[mine], "names"
        else:
            continue
        used.add(src)
        if verdict:
            out.add(cls)
    order = ("names", "game", "laps")
    return out, next((s for s in order if s in used), None)


class _Chaser:
    """One faster car behind: its recent gaps, and the step last called on this approach."""

    def __init__(self):
        self.hist: deque = deque()
        self.step: float | None = None

    def closing(self, now: float) -> float | None:
        """Seconds of gap lost a second, over about the last CLOSING_SPAN_S (None: not seen long enough)."""
        if not self.hist:
            return None
        t0, g0 = self.hist[0]
        if now - t0 < 0.5:
            return None
        return (g0 - self.hist[-1][1]) / (now - t0)


class Traffic:
    def __init__(self, calls_on: bool = True):
        self.calls_on = calls_on
        self.calls: list[TrafficCall] = []       # what the last update has to say
        self._cars: dict[int, _Chaser] = {}
        self._last_t: float | None = None
        self._last_call: tuple[float, float] | None = None    # (session time, step) of the last approach call
        self._last_text: str | None = None
        self._blue_on = False
        self._blue_seen = 0.0
        self._blue_count = 0
        self._faster: tuple[str, ...] = ()

    def update(self, snap, state: dict | None = None, profile: LapProfile | None = None) -> dict:
        self.calls = []
        now = snap.elapsed_s
        if self._last_t is not None and now < self._last_t - 1.0:
            self._cars.clear()                   # the session clock went back: a restart
            self._last_call = None
        self._last_t = now
        me = next((c for c in snap.cars if c.id == snap.player_id), None)
        if me is None:
            return self._state(None, set(), None, [], False, None)
        faster, order_from = faster_classes(snap.cars, me.cls, snap.extra)
        self._faster = tuple(sorted(faster))
        quiet = self._quiet(snap, state, me)
        extra = snap.extra or {}
        profile = profile or LapProfile()
        paces = class_paces(snap.cars)
        est = extra.get("class_est_lap_s") if isinstance(extra.get("class_est_lap_s"), dict) else {}
        length = snap.track_length_m if _ok(snap.track_length_m) else None

        tracked = []                             # (gap, closing, car, record), nearest first
        seen = set()
        for c in snap.cars:
            if c.id == me.id or c.cls not in faster:
                continue
            if me.in_pit or c.in_pit or not (math.isfinite(c.lap_frac) and math.isfinite(me.lap_frac)):
                continue                         # an approach ends in the pit lane (the player's or its)
            behind = (me.lap_frac - c.lap_frac) % 1.0
            if behind > 0.5:
                continue                         # ahead on the road: gone past, or never behind
            gap = self._gap(c, me, behind, profile, paces, est, length)
            if gap is None or gap > WATCH_S + 2.0:
                continue
            rec = self._cars.get(c.id) or _Chaser()
            if rec.hist and abs(gap - rec.hist[-1][1]) > 3.0:
                rec = _Chaser()                  # a jump (a reset to the pits, a car put back): start again
            self._cars[c.id] = rec
            seen.add(c.id)
            rec.hist.append((now, gap))
            while len(rec.hist) > 2 and now - rec.hist[1][0] >= CLOSING_SPAN_S:
                rec.hist.popleft()
            if gap > RESET_S:
                rec.step = None                  # dropped back: the next approach is a new one
            tracked.append((gap, rec.closing(now), c, rec))
        for gone in set(self._cars) - seen:
            del self._cars[gone]                 # past, in the pits, or out of the session
        tracked.sort(key=lambda t: t[0])

        if quiet != "finished":
            self._approach(tracked, now, say=self.calls_on and quiet is None)
        blue = bool(extra.get("blue_flag"))
        self._blue(blue, now, say=self.calls_on and quiet is None)
        return self._state(me, faster, order_from, tracked, blue, quiet)

    # -- the parts --------------------------------------------------------------------------------
    def _gap(self, c, me, behind: float, profile, paces, est, length) -> float | None:
        """Seconds the car needs to reach where the player is now (see the module notes)."""
        lap_s = None
        best, last = c.best_lap_s, c.last_lap_s
        if _ok(last) and (not _ok(best) or last <= best * ORDINARY_LAP):
            lap_s = last
        elif _ok(best):
            lap_s = best
        elif _ok(paces.get(c.cls)):
            lap_s = paces[c.cls]
        elif _ok(est.get(c.cls)):
            lap_s = est[c.cls]
        if lap_s is not None:
            return profile.seconds_between(c.lap_frac, me.lap_frac, lap_s)
        if length is None:
            return None
        return behind * length / max(c.speed_kph / 3.6, 15.0) if math.isfinite(c.speed_kph) else None

    def _approach(self, tracked: list, now: float, say: bool) -> None:
        """The 5 / 3 / 1 s calls: at most one a update, for the nearest car at the most urgent step."""
        coming = [t for t in tracked if t[1] is not None and t[1] >= MIN_CLOSING]
        due = []
        for gap, closing, car, rec in coming:
            ahead = gap - closing * LEAD_S       # where the gap will be by the time the words are out
            step = min((s for s in STEPS if ahead <= s), default=None)
            if step is not None and (rec.step is None or step < rec.step):
                due.append((step, gap, car, rec))
        if not due:
            return
        step = min(d[0] for d in due)
        lead = min((d for d in due if d[0] == step), key=lambda d: d[1])
        group = [t for t in coming if lead[1] - 1e-9 <= t[0] <= lead[1] + GROUP_S]
        for _gap, _cl, _car, rec in group:
            rec.step = step if rec.step is None else min(rec.step, step)
        for s, _gap, _car, rec in due:            # anyone else due waits for its next step, quietly
            rec.step = s if rec.step is None else min(rec.step, s)
        if self._last_call and self._last_call[1] == step and now - self._last_call[0] < SAME_STEP_QUIET_S:
            return                               # "3 seconds" for another car a moment ago
        words = approach_words([t[2].cls for t in group], step)
        self._last_call = (now, step)
        if say:
            self._last_text = words
            self.calls.append(TrafficCall(words, STALE_S[step], "traffic",
                                          {"gap_s": round(lead[1], 2), "step_s": step,
                                           "cars": [t[2].number for t in group]}))

    def _blue(self, blue: bool, now: float, say: bool) -> None:
        if blue:
            if not self._blue_on:
                self._blue_on = True
                self._blue_count += 1
                if say:
                    self._last_text = "Blue flag."
                    self.calls.append(TrafficCall("Blue flag.", BLUE_STALE_S, "blue"))
            self._blue_seen = now
        elif self._blue_on and now - self._blue_seen > BLUE_CLEAR_S:
            self._blue_on = False

    @staticmethod
    def _quiet(snap, state: dict | None, me) -> str | None:
        """Why nothing is said now (None: calls may be made)."""
        extra = snap.extra or {}
        player = (state or {}).get("player") or {}
        if snap.finished or extra.get("player_finished") or player.get("finished"):
            return "finished"
        if me.in_pit:
            return "pit"
        if ((state or {}).get("session") or {}).get("in_car") is False:
            return "monitor"                     # the driver at the monitor (Le Mans Ultimate's mInRealtime 0)
        if extra.get("no_racing"):
            return "start"
        if full_course_yellow(snap):             # never from the flag: Le Mans Ultimate has none (model.py)
            return "yellow"
        return None

    def _state(self, me, faster, order_from, tracked, blue, quiet) -> dict:
        cars = [{"id": c.id, "number": c.number, "cls": c.cls, "gap_s": round(gap, 1),
                 "closing_s_per_s": None if cl is None else round(cl, 3),
                 "closing": cl is not None and cl >= MIN_CLOSING}
                for gap, cl, c, _rec in tracked if gap <= WATCH_S][:6]
        return {
            "on": self.calls_on,                 # the spoken calls (the screens show it either way)
            "active": bool(faster),              # a faster class than the player's is in the session
            "cls": me.cls if me else None,
            "faster_classes": sorted(faster, key=lambda k: (NAME_RANK.get(k, 9), k)) if faster else [],
            "order_from": order_from,
            "cars": cars,
            "nearest": next((c for c in cars if c["closing"]), None),
            "blue_flag": blue,
            "blue_count": self._blue_count,
            "quiet": quiet,
            "last_call": self._last_text,
        }

    def phrases(self) -> tuple[str, ...]:
        """Every call worth making beforehand for this session (voice.Speaker.precache)."""
        if not self.calls_on:
            return ()
        out = ["Blue flag."]
        for cls in self._faster:
            for step in STEPS:
                out += [approach_words([cls], step), approach_words([cls, cls], step)]
        return tuple(out)


# -- the saved choice (the Setup page's switch, /setup, or the start window's tick) -------------------

def saved_traffic(path: Path | None) -> bool | None:
    """The traffic calls switched on or off on the Setup page (/setup) or in the start window last time (None: never chosen)."""
    v = load_settings(path).get("traffic_calls")
    return v if isinstance(v, bool) else None


def save_traffic(path: Path | None, on: bool) -> None:
    """Keep the Setup page's (or the start window's) choice for the next start; every other setting is left as it was."""
    if path is None:
        return
    path = Path(path)
    data = load_settings(path)
    data["traffic_calls"] = bool(on)
    if isinstance(data.get("launcher"), dict):   # the start window's tick follows it (launcher.py)
        data["launcher"]["traffic_calls"] = bool(on)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)
