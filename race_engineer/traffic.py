"""Faster cars behind, slower classes ahead, a car of the class lapping you, and blue flags.

In a race with more than one class, cars of a faster class catch the player from behind: a
Hypercar or an LMP2 on a GT3. And a player in a faster class catches the slower ones: the GT3s
ahead of a Hypercar. Traffic.update() is fed every update (the Snapshot, the Engineer's state and
its lap profile) and gives the screens a "traffic" object and the voice a few short calls.

Which classes are faster (faster_classes), best source first, for each other class against the
player's: the game's own class speed (iRacing's CarClassRelSpeed, when the classes differ); the
lap times of this session (the median of each class's best laps, at least 1% quicker); the
game's estimate of each class's lap (iRacing's CarClassEstLapTime, Le Mans Ultimate's
mEstimatedLapTime); and only when there is none of those, the usual order of the class names
(Hypercar and GTP, LMP2, LMP3, GTE, GT3, GT4, TCR). A slower class is one the player's class is
faster than, by the same rules. A car of the player's own class is never called by these steps;
only when it is about to lap the player (below).

A car of the player's own class about to lap the player (a race only): a car of the class at least a
lap up on the player (in laps and lap fraction, as it will be once past: ahead in race distance while
behind on the road), 0.6 to 4 s behind on the road (the gap as for a faster car), running (not in the
pit lane, not out of the race, not stopped), seen there for half a second at least (a lap count that
changes at the line a moment before the lap fraction is not taken for a lap):
    "Class leader behind, car #7, 2 seconds. He's lapping you."   P1 in the class
    "Car #7 behind, a lap up, 2 seconds. He's lapping you."       any other car of the class
(the voice says "car #7" as "car seven", as every other call with a car number). Once per approach
(a new one once the car has gone past, dropped back beyond 6.5 s, or gone into the pit lane) and at
most once per car every 4 minutes. Never with the player in the pit lane, never in practice,
qualifying, warm-up or Lone Qualify, and under the same quiet rules as the faster cars (below). At
the traffic level, after the faster-class rules: not in the same update as a faster car's call or
the blue flag (it waits for the next), held while an urgent line is being said or waits (as the
faster cars' calls), and dropped if not started within 2 s; dropped unsaid by the voice, it is due
again once, if still true. Unlike the faster cars' steps, nothing is counted as said while quiet: a
car still 0.6 to 4 s behind a lap up when the quiet ends (the monitor, an iRacing full-course
yellow) is called then, once. The radio log has its gap, car, laps up and whether it is the class
leader.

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

An urgent line being said or waiting (a box call, Bernie's plan: server.py passes urgent_busy) is
never cut off, so a faster car's call or the blue flag made then would only wait behind it and be
dropped: they are held instead, nothing counted as said (state "behind_wait": "urgent"), and made
once the urgent line is over, at the step the car is at then, if it is still closing (a car that
went from 5 s to 1 s behind meanwhile gets "1 second", never the stale 5 or 3), and the blue flag
if it is still shown. And a call the voice drops unsaid all the same (it went in just before an
urgent line, or waited past its limit: voice_event) is not counted as said: its step, the blue
flag or the slower cars it named are due again, and said at the next update if still true -- once:
the call made for it is a retry, and dropped again it is not due a third time (no loop). The radio
log has a "retry" line for a call due again and a "dropped" line for one that is not.

Slower classes ahead (the idea from CrewChief V4's multi-class warnings, written again here): when
the player is catching cars of a slower class, once per group, as its nearest car comes within
3 s ahead on the road (the time the player needs to reach where it is now, from the player's lap
profile at the player's own lap time) and the player is gaining on it (0.05 s a second or more):
    "GT3 ahead, 3 seconds."               one car
    "GT3s ahead, two cars, 3 seconds."    the slower cars within 2 s beyond the nearest one
    "LMP2 and GT3 ahead, three cars, 3 seconds."   mixed classes, the nearest's first
    "..., they're fighting."              (a race) two of them within 1 s of each other on the road,
                                          on the same lap and next to each other in their class
    "..., their class leader." / "..., one is their class leader."   (a race) P1 in its class
Never for a car stopped (under 11 mph, 18 km/h: CrewChief's 5 m/s), in the pit lane or out of the
race, and never once its nearest car is within 1.5 s (the driver can see it by then). A group is
said once: a call needs a car not already called (each car stays called until it is passed, gone more
than 8 s ahead, stopped or into the pits). Not too often: 45 s at least between two of these
calls, 15 s when the new group has its class leader or a fight in it (a race). In a race not on
the player's first lap (the field is still sorting itself out); in practice and qualifying too,
with no class leader or fight said there. It is the quietest of the traffic calls: said at the
voice's info level (it cuts nothing off, and the faster car behind, the blue flag and the pit
calls go first), worded as it is made and made only when the voice is free (server.py passes
voice_free), not in the radio's pause after its last info call (server.py passes info_spaced:
Radio.spacing), and not while another car is within CLOSE_S on the road or there is a pack
(PACK_CARS within PACK_S), as the radio's own info calls wait (radio.py). An urgent pit call in the
same update takes it back (hold_back): it is made again at the next free moment. While it waits it is worded again
with the gap of that moment; once the nearest car is within 1.5 s it is dropped unsaid. Not in the
same update as a faster car's call or the blue flag. A call not started within 1.5 s is dropped.
The app only reads the game for it, as for everything else.

Nothing is said (the blue flag included) in the pit lane, before and just after a race start (the
formation lap and its first seconds: the sources' "no_racing"), under a full-course yellow, or
once the player's race is over; the steps carry on quietly, so there is no burst of calls after
(a group of slower cars seen then counts as called). In every session (practice
and qualifying too: a faster car on a flying lap is exactly when to know), but never in iRacing's
Lone Qualify (extra["lone_qualify"]: the other cars in the telemetry are on their own track, so
none is followed, shown or called, the blue flag included: quiet "lone qualify"; CrewChief V4 keeps
its multi-class calls out of it too). The screens show the cars behind and ahead whether the calls
are on or off. Standard library only.
"""
from __future__ import annotations

import json
import math
import os
import statistics
from collections import deque
from pathlib import Path

from .lapprofile import LapProfile
from .model import full_course_yellow, session_kind
from .radio import CLOSE_S, PACK_CARS, PACK_S
from .voice import INFO, TRAFFIC, load_settings, number_words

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
# Slower classes ahead.
AHEAD_AT_S = 3.0                 # a group is called as its nearest car comes this close ahead...
AHEAD_MIN_S = 1.5                # ... and never once it is this close (the driver can see it)
AHEAD_GROUP_S = 2.0              # slower cars this far beyond the nearest one are in its group
AHEAD_WATCH_S = 8.0              # slower cars this close ahead are followed (and shown)
AHEAD_MIN_CLOSING = 0.05         # s of gap a second the player must be gaining on the nearest one
FIGHT_S = 1.0                    # two of a group this close on the road, next in their class: fighting
AHEAD_QUIET_S = 45.0             # a new group no sooner than this after the last of these calls...
AHEAD_NEWS_QUIET_S = 15.0        # ... or this, with its class leader or a fight in it (a race)
AHEAD_STALE_S = 1.5              # the call is dropped if not started within this
AHEAD_FROM_LAPS = 1              # in a race, from the player's second lap (this many laps done)
STOPPED_KPH = 18.0               # a car slower than this (5 m/s, as CrewChief) is stopped: never called
# A car of the player's own class about to lap the player (a race only).
LAP_UP_MIN_S = 0.6               # called while 0.6 ...
LAP_UP_MAX_S = 4.0               # ... to 4 s behind on the road
LAP_UP_SEEN_S = 0.5              # seen a lap up behind this long first (not a lap count changing at the line)
LAP_UP_QUIET_S = 240.0           # at most once per car in this long
LAP_UP_STALE_S = 2.0             # the call is dropped if not started within this
# The usual order of the class names, quickest first: used only when the game and the laps say nothing.
NAME_RANK = {"Hypercar": 0, "GTP": 0, "LMP2": 1, "LMP3": 2, "GTE": 3, "LMGT3": 4, "GT3": 4, "GT4": 5, "TCR": 6}
SPOKEN = {"LMGT3": "GT3"}        # what a driver calls it


class TrafficCall(str):
    """One traffic call: its words, how long it may wait before it is dropped, and its tag (a newer
    call with the same tag replaces it while it waits). Said at the traffic level (voice.TRAFFIC),
    the slower classes ahead at the info level (voice.INFO)."""
    urgent = False
    priority = TRAFFIC
    cid = None                                   # its number in the radio log (server.py sets it)

    def __new__(cls, text: str, stale_s: float, tag: str, figures: dict | None = None,
                priority: int = TRAFFIC):
        call = super().__new__(cls, text)
        call.stale_s, call.tag = stale_s, tag
        call.figures = figures                   # what it was made from, for the radio log
        call.priority = priority
        call.undo = None                         # what making it changed (Traffic._rearm)
        call.retry = False                       # made again after the voice dropped the same call
        call.lost_why = None                     # why the voice dropped it (voice_event)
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


def ahead_words(classes: list[str], gap_s: float, leader: bool = False, fighting: bool = False) -> str:
    """The call for a group of slower cars ahead (their classes, nearest first): "GT3 ahead, 3
    seconds.", "GT3s ahead, two cars, 3 seconds, they're fighting, one is their class leader."."""
    names = [SPOKEN.get(n, n) for n in dict.fromkeys(classes)]
    n = len(classes)
    if n == 1:
        who = f"{names[0]} ahead"
    elif len(names) == 1:
        who = f"{names[0]}s ahead, {number_words(n)} cars"
    else:
        who = f"{' and '.join(names[:2])} ahead, {number_words(n)} cars"
    secs = max(1, int(gap_s + 0.5))
    words = f"{who}, {secs} second{'' if secs == 1 else 's'}"
    if fighting and n > 1:
        words += ", they're fighting"
    if leader:
        words += (", their class leader" if n == 1 else ", one is their class leader" if len(names) == 1
                  else ", one is a class leader")
    return words + "."


def lapping_words(number, gap_s: float, leader: bool = False) -> str:
    """A car of the player's own class about to lap the player: "Class leader behind, car #7, 2
    seconds. He's lapping you." (P1 in the class) or "Car #7 behind, a lap up, 2 seconds. He's
    lapping you."; the whole seconds, 1 at least."""
    secs = max(1, int(gap_s + 0.5))
    when = f"{secs} second{'' if secs == 1 else 's'}"
    num = str(number).strip().lstrip("#") if number is not None else ""
    if leader:
        who = f"Class leader behind, car #{num}" if num else "Class leader behind"
        return f"{who}, {when}. He's lapping you."
    who = f"Car #{num} behind" if num else "Car behind"
    return f"{who}, a lap up, {when}. He's lapping you."


def laps_up(c, me, behind: float) -> int:
    """How many laps car `c`, `behind` of a lap behind car `me` on the road, will be up on it once
    past (0: the same lap; from each car's completed laps and lap fraction)."""
    if not (isinstance(c.laps, int) and isinstance(me.laps, int)):
        return 0
    ahead = (c.laps + c.lap_frac) - (me.laps + me.lap_frac)
    return int(round(ahead + behind))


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


def slower_classes(cars, mine: str, extra: dict | None) -> set[str]:
    """The classes `mine` is quicker than: each other class for which faster_classes says `mine`
    is a faster one (the same sources, in the same order)."""
    others = {c.cls for c in cars} - {mine}
    return {cls for cls in others if mine in faster_classes(cars, cls, extra)[0]}


def class_places(cars) -> dict[int, int]:
    """Each running car's place in its class (by its overall place; cars out of the race left out)."""
    by_cls: dict[str, list] = {}
    for c in cars:
        if not c.out and isinstance(c.place, int) and c.place > 0:
            by_cls.setdefault(c.cls, []).append(c)
    return {c.id: i + 1 for group in by_cls.values() for i, c in enumerate(sorted(group, key=lambda c: c.place))}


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
        # The slower classes ahead.
        self._slower: tuple[str, ...] = ()
        self._ahead: dict[int, _Chaser] = {}     # the slower cars followed ahead (their gaps)
        self._ahead_said: set[int] = set()       # ... those already in a call (or seen while quiet)
        self._ahead_last: float | None = None    # session time of the last slower-cars call
        self._ahead_wait: str | None = None      # why a due call waits now (for the screens)
        self._ahead_undo: tuple | None = None    # what making this update's call changed (hold_back)
        self._behind_wait: str | None = None     # why a due faster-car or blue-flag call waits now
        self._sent: deque = deque(maxlen=16)     # the calls handed to the voice lately (voice_event)
        self._unsaid: deque = deque()            # ... those it dropped unsaid, for the next update
        # What a call dropped unsaid made due again (_rearm), so the call made for it is known as a
        # retry: one retry per call, then it is dropped. The faster cars' (chaser, step), the blue
        # flag's count, the slower cars' ids.
        self._retry_steps: list = []
        self._blue_retry: int | None = None
        self._ahead_retry: set[int] = set()
        # The car of the player's own class about to lap the player: each followed one's first sighting
        # a lap up behind and whether this approach was called; when each was last called; the cars due
        # again after the voice dropped their call; why a due one waits now; the cars shown.
        self._lap_cars: dict[int, dict] = {}
        self._lap_said: dict[int, float] = {}
        self._lap_retry: set[int] = set()
        self._lap_wait: str | None = None
        self._lap_shown: list = []
        self.log = None                          # the radio log (server.py): a retry, or not, written there

    def update(self, snap, state: dict | None = None, profile: LapProfile | None = None,
               voice_free: bool = True, info_spaced: bool = False, urgent_busy: bool = False) -> dict:
        """`voice_free`: nothing being said or waiting (server.py); `info_spaced`: the radio's pause after
        its last info call still runs (Radio.spacing). The slower-cars call is made only when the voice
        is free and the pause is over. `urgent_busy`: an urgent line is being said or waits (Speaker.
        urgent_busy): the faster cars' calls and the blue flag are held until it is over."""
        self.calls = []
        self._ahead_undo = None
        self._behind_wait = None
        while self._unsaid:                      # calls the voice dropped unsaid: due again if still true
            self._rearm(self._unsaid.popleft())
        now = snap.elapsed_s
        if self._last_t is not None and now < self._last_t - 1.0:
            self._cars.clear()                   # the session clock went back: a restart
            self._last_call = None
            self._ahead.clear()
            self._ahead_said.clear()
            self._ahead_last = None
            self._lap_cars.clear()
            self._lap_said.clear()
        self._last_t = now
        self._lap_wait = None
        self._lap_shown = []
        me = next((c for c in snap.cars if c.id == snap.player_id), None)
        if me is None:
            return self._state(None, set(), None, [], False, None)
        faster, order_from = faster_classes(snap.cars, me.cls, snap.extra)
        self._faster = tuple(sorted(faster))
        slower = slower_classes(snap.cars, me.cls, snap.extra)
        self._slower = tuple(sorted(slower))
        quiet = self._quiet(snap, state, me)
        extra = snap.extra or {}
        # iRacing's Lone Qualify: the other cars in the telemetry are on their own track, never on the
        # player's (CrewChief V4 keeps its multi-class calls out of it): none followed, shown or called.
        lone = extra.get("lone_qualify") is True
        profile = profile or LapProfile()
        paces = class_paces(snap.cars)
        est = extra.get("class_est_lap_s") if isinstance(extra.get("class_est_lap_s"), dict) else {}
        length = snap.track_length_m if _ok(snap.track_length_m) else None

        tracked = []                             # (gap, closing, car, record), nearest first
        seen = set()
        for c in snap.cars:
            if lone or c.id == me.id or c.cls not in faster:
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

        say = self.calls_on and quiet is None
        if quiet != "finished":
            self._approach(tracked, now, say=say, hold=say and urgent_busy)
        blue = bool(extra.get("blue_flag"))
        self._blue(blue, now, say=say, hold=say and urgent_busy)
        # A car of the player's own class about to lap the player: after the faster-class rules.
        self._lapping(snap, me, profile, paces, est, length, now, say=say, hold=say and urgent_busy)
        ahead = self._follow_ahead(snap, me, set() if lone else slower, profile, paces, est, length, now)
        self._ahead_wait = None
        if quiet != "finished":
            self._ahead_call(snap, me, ahead, profile, paces, est, length, now, quiet, voice_free, info_spaced)
        return self._state(me, faster, order_from, tracked, blue, quiet, ahead)

    # -- the parts --------------------------------------------------------------------------------
    @staticmethod
    def _lap_s(c, paces, est) -> float | None:
        """The car's own lap time for turning distance into time: its last ordinary lap, else its
        best, else its class's pace, else the game's estimate for its class (None: none known)."""
        best, last = c.best_lap_s, c.last_lap_s
        if getattr(c, "last_lap_counts", None) is False:        # a lap the game did not count: a cut
            last = None
        if _ok(last) and (not _ok(best) or last <= best * ORDINARY_LAP):
            return last
        if _ok(best):
            return best
        if _ok(paces.get(c.cls)):
            return paces[c.cls]
        if _ok(est.get(c.cls)):
            return est[c.cls]
        return None

    def _gap(self, c, me, behind: float, profile, paces, est, length) -> float | None:
        """Seconds car `c` needs to reach where car `me` is now, `behind` of a lap ahead of it (see
        the module notes). Called the other way round for the slower cars ahead: the player is `c`."""
        lap_s = self._lap_s(c, paces, est)
        if lap_s is not None:
            return profile.seconds_between(c.lap_frac, me.lap_frac, lap_s)
        if length is None:
            return None
        return behind * length / max(c.speed_kph / 3.6, 15.0) if math.isfinite(c.speed_kph) else None

    def _follow_ahead(self, snap, me, slower, profile, paces, est, length, now) -> list:
        """The slower-class cars ahead within AHEAD_WATCH_S: [(gap, closing, car, record)], nearest
        first. Never a car stopped, in the pit lane or out of the race (nor any while the player is
        in the pit lane); a car no longer followed is no longer called either."""
        out, seen = [], set()
        if slower and not me.in_pit and math.isfinite(me.lap_frac):
            for c in snap.cars:
                if c.id == me.id or c.cls not in slower or c.in_pit or c.out:
                    continue
                if not (math.isfinite(c.lap_frac) and math.isfinite(c.speed_kph)) or c.speed_kph < STOPPED_KPH:
                    continue
                ahead = (c.lap_frac - me.lap_frac) % 1.0
                if ahead > 0.5:
                    continue                     # behind on the road: passed, or never ahead
                gap = self._gap(me, c, ahead, profile, paces, est, length)
                if gap is None or gap > AHEAD_WATCH_S:
                    continue
                rec = self._ahead.get(c.id) or _Chaser()
                if rec.hist and abs(gap - rec.hist[-1][1]) > 3.0:
                    rec = _Chaser()              # a jump: start again
                self._ahead[c.id] = rec
                seen.add(c.id)
                rec.hist.append((now, gap))
                while len(rec.hist) > 2 and now - rec.hist[1][0] >= CLOSING_SPAN_S:
                    rec.hist.popleft()
                out.append((gap, rec.closing(now), c, rec))
        for gone in set(self._ahead) - seen:
            del self._ahead[gone]                # passed, gone away, stopped, in the pits or out
        self._ahead_said &= seen
        out.sort(key=lambda t: t[0])
        return out

    def _ahead_call(self, snap, me, ahead: list, profile, paces, est, length, now, quiet, voice_free,
                    info_spaced=False) -> None:
        """The slower cars ahead: one call per group (see the module notes)."""
        if not ahead:
            return
        gap0, closing0, _lead, _rec = ahead[0]
        if closing0 is None or closing0 < AHEAD_MIN_CLOSING or gap0 < AHEAD_MIN_S:
            return
        if gap0 - closing0 * LEAD_S > AHEAD_AT_S:
            return                               # not there yet
        group = [t for t in ahead if t[0] <= gap0 + AHEAD_GROUP_S]
        ids = {t[2].id for t in group}
        if ids <= self._ahead_said:
            return                               # this group has been called
        race = session_kind(snap.extra) == "Race"
        if not self.calls_on or quiet is not None or (race and (me.laps or 0) < AHEAD_FROM_LAPS):
            self._ahead_said |= ids              # seen while quiet: no call for it after
            return
        if self.calls:
            self._ahead_wait = "traffic"         # a faster car behind or the blue flag goes first
            return
        if not voice_free:
            self._ahead_wait = "voice"
            return
        if info_spaced:
            self._ahead_wait = "radio"           # the radio's pause after its last info call
            return
        if self._crowded(snap, me, ids, profile, paces, est):
            self._ahead_wait = "close"
            return
        leader = fighting = False
        if race:
            places = class_places(snap.cars)
            leader = any(places.get(t[2].id) == 1 for t in group)
            fighting = self._fighting(group, places, profile, paces, est)
        wait = AHEAD_NEWS_QUIET_S if (leader or fighting) else AHEAD_QUIET_S
        if self._ahead_last is not None and now - self._ahead_last < wait:
            self._ahead_wait = "spacing"
            return
        words = ahead_words([t[2].cls for t in group], gap0, leader, fighting)
        self._ahead_undo = (set(self._ahead_said), self._ahead_last, self._last_text)
        call = TrafficCall(words, AHEAD_STALE_S, "slower",
                           {"gap_s": round(gap0, 2), "closing_s_per_s": round(closing0, 3),
                            "cars": [t[2].number for t in group], "leader": leader,
                            "fighting": fighting}, priority=INFO)
        call.undo = ("slower", ids - self._ahead_said, self._ahead_last, now)
        call.retry = bool(ids & self._ahead_retry)   # the same cars again after the voice dropped them
        self._ahead_retry -= ids
        self._ahead_said |= ids
        self._ahead_last = now
        self._last_text = words
        self._add(call)

    def _crowded(self, snap, me, group_ids: set, profile, paces, est) -> bool:
        """Another car (not one of the group) within CLOSE_S of the player on the road, either side,
        or PACK_CARS of them within PACK_S: the radio's info calls wait then, and so does this one."""
        lap_s = self._lap_s(me, paces, est)
        length = snap.track_length_m if _ok(snap.track_length_m) else None
        near = 0
        for c in snap.cars:
            if c.id == me.id or c.id in group_ids or c.in_pit or c.out or not math.isfinite(c.lap_frac):
                continue
            ahead = (c.lap_frac - me.lap_frac) % 1.0
            if lap_s is not None:
                s = (profile.seconds_between(me.lap_frac, c.lap_frac, lap_s) if ahead <= 0.5
                     else profile.seconds_between(c.lap_frac, me.lap_frac, lap_s))
            elif length is not None and math.isfinite(me.speed_kph):
                s = min(ahead, 1.0 - ahead) * length / max(me.speed_kph / 3.6, 15.0)
            else:
                continue
            if s < CLOSE_S:
                return True
            near += s < PACK_S
        return near >= PACK_CARS

    def _fighting(self, group: list, places: dict, profile, paces, est) -> bool:
        """Two of the group within FIGHT_S of each other on the road, of one class, on the same lap
        and next to each other in it (CrewChief's "fighting", in seconds rather than metres)."""
        for i, (g_a, _ca, a, _ra) in enumerate(group):
            for g_b, _cb, b, _rb in group[i + 1:]:
                if a.cls != b.cls or a.id not in places or b.id not in places:
                    continue
                if abs(places[a.id] - places[b.id]) != 1:
                    continue
                if abs((a.laps + a.lap_frac) - (b.laps + b.lap_frac)) >= 0.5:
                    continue                     # a lap apart: one is lapping the other
                lap_s = self._lap_s(a, paces, est)   # `a` is the nearer: behind `b` on the road
                apart = profile.seconds_between(a.lap_frac, b.lap_frac, lap_s) if lap_s else g_b - g_a
                if apart <= FIGHT_S:
                    return True
        return False

    def _lapping(self, snap, me, profile, paces, est, length, now, say: bool, hold: bool = False) -> None:
        """A car of the player's own class at least a lap up, 0.6 to 4 s behind on the road: one call
        per approach, at most once per car every LAP_UP_QUIET_S (see the module notes). `say`: calls
        may be made now; `hold`: an urgent line is being said or waits: the call waits for it, nothing
        counted as said."""
        extra = snap.extra or {}
        race = session_kind(extra) == "Race" and extra.get("lone_qualify") is not True
        seen, due = set(), []
        if race and not me.in_pit and math.isfinite(me.lap_frac):
            places = None
            for c in snap.cars:
                if c.id == me.id or c.cls != me.cls or c.in_pit or c.out:
                    continue
                if not (math.isfinite(c.lap_frac) and math.isfinite(c.speed_kph)) or c.speed_kph < STOPPED_KPH:
                    continue
                behind = (me.lap_frac - c.lap_frac) % 1.0
                if behind > 0.5:
                    continue                     # ahead on the road: gone past, or never behind
                up = laps_up(c, me, behind)
                if up < 1:
                    continue                     # the same lap (or behind on laps): a fight, not a lapping
                gap = self._gap(c, me, behind, profile, paces, est, length)
                if gap is None or gap > RESET_S:
                    continue
                rec = self._lap_cars.get(c.id)
                if rec is None:
                    rec = self._lap_cars[c.id] = {"since": now, "called": False}
                seen.add(c.id)
                if places is None:
                    places = class_places(snap.cars)
                leader = places.get(c.id) == 1
                self._lap_shown.append({"id": c.id, "number": c.number, "gap_s": round(gap, 1),
                                        "laps_up": up, "leader": leader, "called": rec["called"]})
                if rec["called"] or not LAP_UP_MIN_S <= gap <= LAP_UP_MAX_S or now - rec["since"] < LAP_UP_SEEN_S:
                    continue
                last = self._lap_said.get(c.id)
                if last is not None and now - last < LAP_UP_QUIET_S:
                    continue                     # called for this car less than 4 minutes ago
                due.append((gap, c, rec, up, leader))
        for gone in set(self._lap_cars) - seen:
            del self._lap_cars[gone]             # past, dropped back, in the pits, out: a new approach next
        self._lap_retry &= seen
        self._lap_shown.sort(key=lambda d: d["gap_s"])
        if not due or not say:
            return
        if self.calls:
            self._lap_wait = "traffic"           # a faster car's call or the blue flag goes first
            return
        if hold:
            self._lap_wait = "urgent"
            return
        gap, c, rec, up, leader = min(due, key=lambda d: d[0])
        words = lapping_words(c.number, gap, leader)
        before = self._lap_said.get(c.id)
        call = TrafficCall(words, LAP_UP_STALE_S, "lapping",
                           {"gap_s": round(gap, 2), "car": c.number, "laps_up": up, "leader": leader})
        call.undo = ("lapping", c.id, before, now)
        call.retry = c.id in self._lap_retry     # the same car again after the voice dropped it (once)
        self._lap_retry.discard(c.id)
        rec["called"] = True
        self._lap_said[c.id] = now
        self._last_text = words
        for d in self._lap_shown:
            if d["id"] == c.id:
                d["called"] = True
        self._add(call)

    def hold_back(self, why: str = "") -> bool:
        """The slower-cars call made this update must wait after all (an urgent pit call goes in the
        same update: behind it, it would be dropped as stale): taken out of the calls, with what making
        it changed undone, so it is made again, with the gap of that moment, at the next free one.
        False if none was made."""
        undo, self._ahead_undo = self._ahead_undo, None
        if undo is None:
            return False
        self.calls = [c for c in self.calls if c.priority != INFO]
        self._ahead_said, self._ahead_last, self._last_text = undo
        return True

    def _add(self, call: TrafficCall) -> None:
        """A call for the voice this update, kept a while so a drop can be heard (voice_event)."""
        self.calls.append(call)
        self._sent.append(call)

    def voice_event(self, cid, status: str, why: str | None = None) -> None:
        """The voice's report on a line (server.py): a traffic call of this session dropped unsaid --
        waited past its limit (behind an urgent line it could not cut off), or dropped for a new
        session -- is not counted as said: due again at the next update, if still true. One replaced
        by a newer call with the same tag is not (the newer one says it). Called from the voice's
        thread: only noted here, dealt with by update()."""
        if cid is None or status != "dropped" or why == "a newer call came":
            return
        call = next((c for c in list(self._sent) if c.cid == cid), None)
        if call is None or call.undo is None:
            return
        if call.retry:                           # said again once already: dropped, never a loop
            call.undo = None
            self._log("dropped", cid, why=f"lost again: dropped ({why}); said again once at most")
            return
        call.lost_why = why
        self._unsaid.append(call)

    def _log(self, kind: str, cid, **fields) -> None:
        """A line in the radio log (server.py sets it); none in the tests that give none."""
        log = self.log
        if log is not None and cid is not None:
            try:
                log.event(kind, cid, **fields)
            except Exception:                    # noqa: BLE001 - the log must never stop a call
                pass

    def _rearm(self, call: TrafficCall) -> None:
        """A call dropped unsaid: what making it counted as said is undone, unless a later call has
        moved on since (a smaller step called, the blue flag gone, a newer slower-cars call)."""
        undo, call.undo = call.undo, None
        if not undo:
            return
        due = False
        if undo[0] == "approach":
            _kind, step, recs, made, before = undo
            for rec, prev in recs:
                if rec.step == step:
                    rec.step = prev
                    self._retry_steps.append((rec, step))
                    due = True
            if self._last_call == made:
                self._last_call = before
        elif undo[0] == "blue":
            if self._blue_on and self._blue_count == undo[1]:
                self._blue_on = False            # still shown: said again at the next update
                self._blue_retry = self._blue_count
                self._blue_count -= 1
                due = True
        elif undo[0] == "slower":
            _kind, ids, before, made = undo
            if self._ahead_last == made:
                self._ahead_said -= ids
                self._ahead_retry |= ids
                self._ahead_last = before
                due = True
        elif undo[0] == "lapping":
            _kind, cid, before, made = undo
            rec = self._lap_cars.get(cid)
            if rec is not None and rec["called"] and self._lap_said.get(cid) == made:
                rec["called"] = False            # still behind a lap up: said again at the next update
                if before is None:
                    self._lap_said.pop(cid, None)
                else:
                    self._lap_said[cid] = before
                self._lap_retry.add(cid)
                due = True
        what = f"dropped ({call.lost_why})"
        if due:
            self._log("retry", call.cid, why=what, tag=call.tag)
        else:
            self._log("dropped", call.cid, why=f"lost: {what}; a later call has moved on")

    def _approach(self, tracked: list, now: float, say: bool, hold: bool = False) -> None:
        """The 5 / 3 / 1 s calls: at most one a update, for the nearest car at the most urgent step.
        `hold`: an urgent line is being said or waits: a call due now is not made, and nothing is
        counted as said, so it is made once that line is over, at the step of that moment."""
        coming = [t for t in tracked if t[1] is not None and t[1] >= MIN_CLOSING]
        due = []
        for gap, closing, car, rec in coming:
            ahead = gap - closing * LEAD_S       # where the gap will be by the time the words are out
            step = min((s for s in STEPS if ahead <= s), default=None)
            if step is not None and (rec.step is None or step < rec.step):
                due.append((step, gap, car, rec))
        if not due:
            return
        if hold:
            self._behind_wait = "urgent"
            return
        step = min(d[0] for d in due)
        lead = min((d for d in due if d[0] == step), key=lambda d: d[1])
        group = [t for t in coming if lead[1] - 1e-9 <= t[0] <= lead[1] + GROUP_S]
        before = [(rec, rec.step) for _gap, _cl, _car, rec in group]
        for _gap, _cl, _car, rec in group:
            rec.step = step if rec.step is None else min(rec.step, step)
        for s, _gap, _car, rec in due:            # anyone else due waits for its next step, quietly
            rec.step = s if rec.step is None else min(rec.step, s)
        if self._last_call and self._last_call[1] == step and now - self._last_call[0] < SAME_STEP_QUIET_S:
            return                               # "3 seconds" for another car a moment ago
        words = approach_words([t[2].cls for t in group], step)
        last, self._last_call = self._last_call, (now, step)
        if say:
            self._last_text = words
            call = TrafficCall(words, STALE_S[step], "traffic",
                               {"gap_s": round(lead[1], 2), "step_s": step, "cars": [t[2].number for t in group]})
            call.undo = ("approach", step, before, self._last_call, last)
            # The same step for a car the voice dropped it for: a retry (once).
            call.retry = any(r is g[3] and s == step for r, s in self._retry_steps for g in group)
            self._add(call)
        if self._retry_steps:                    # called now (again, or at a nearer step): no longer due
            self._retry_steps = [(r, s) for r, s in self._retry_steps if not any(r is g[3] for g in group)][-16:]

    def _blue(self, blue: bool, now: float, say: bool, hold: bool = False) -> None:
        if blue:
            if not self._blue_on:
                if hold:                         # said once the urgent line is over, if still shown
                    self._behind_wait = "urgent"
                    return
                self._blue_on = True
                self._blue_count += 1
                if say:
                    self._last_text = "Blue flag."
                    call = TrafficCall("Blue flag.", BLUE_STALE_S, "blue")
                    call.undo = ("blue", self._blue_count)
                    call.retry = self._blue_retry == self._blue_count   # the same blue flag again (once)
                    self._add(call)
                self._blue_retry = None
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
        if extra.get("lone_qualify") is True:
            return "lone qualify"                # iRacing: the player alone on the track (no blue flag either)
        if extra.get("no_racing"):
            return "start"
        if full_course_yellow(snap):             # never from the flag: Le Mans Ultimate has none (model.py)
            return "yellow"
        return None

    def _state(self, me, faster, order_from, tracked, blue, quiet, ahead=()) -> dict:
        cars = [{"id": c.id, "number": c.number, "cls": c.cls, "gap_s": round(gap, 1),
                 "closing_s_per_s": None if cl is None else round(cl, 3),
                 "closing": cl is not None and cl >= MIN_CLOSING}
                for gap, cl, c, _rec in tracked if gap <= WATCH_S][:6]
        slower_cars = [{"id": c.id, "number": c.number, "cls": c.cls, "gap_s": round(gap, 1),
                        "closing_s_per_s": None if cl is None else round(cl, 3),
                        "closing": cl is not None and cl >= AHEAD_MIN_CLOSING, "called": c.id in self._ahead_said}
                       for gap, cl, c, _rec in ahead][:6]
        return {
            "slower_classes": sorted(self._slower, key=lambda k: (NAME_RANK.get(k, 9), k)) if me else [],
            "ahead": slower_cars,                # slower-class cars ahead within AHEAD_WATCH_S, nearest first
            "ahead_wait": self._ahead_wait,      # why a due slower-cars call waits now (None: none waits)
            "behind_wait": self._behind_wait,    # why a due faster-car or blue-flag call waits ("urgent")
            # Cars of the player's class a lap up or more, within 6.5 s behind (a race), nearest first.
            "lapping": self._lap_shown[:6] if me else [],
            "lapping_wait": self._lap_wait,      # why a due lapping call waits now ("traffic", "urgent")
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
        for cls in self._slower:                 # the usual slower-cars calls, at 3 seconds
            out += [ahead_words([cls], AHEAD_AT_S), ahead_words([cls, cls], AHEAD_AT_S)]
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
