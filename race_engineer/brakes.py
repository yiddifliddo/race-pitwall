"""Brake temperatures: what each brake runs at, and the warning when one is cooking or stone cold.

Le Mans Ultimate gives each wheel's mBrakeTemp, in kelvin (CrewChief V4's LMU mapper takes 273.15 off
it, "reported in Kelvin"); lmu_source.brake_temps gives them in C, FL FR RL RR. Up to 0.7.5 they were
not read at all. iRacing gives no brake temperature (CrewChief's iRacing side says so too: its tyre
monitor skips the brake call there), so nothing is shown or said with it. The simulator gives made-up
ones for the demo, always in the window.

The idea and the kind of figures come from CrewChief V4 (MIT licence: its brake temperature warning
judges each brake's peak over the lap against the lines of the car's brake type, CarData.cs, with the
type per class in carClassData.json). The rules and the code here are this app's own:

- The lines, per class (BRAKE_KINDS, BRAKE_LINES): CrewChief's Iron_Race lines for LMGT3 and for a
  class it does not know (cold under 150 C, cooking from 1000 C), its Ceramic lines for GTE, LMP2,
  LMP3 and Hypercar (Le Mans Ultimate's "Hyper"; iRacing's GTP), cold under 150, cooking from 1200.
  Cooking is CrewChief's top band, well above its "hot" band (800 to 1000 for iron, 950 to 1200 for
  ceramic), so only brakes far over a sound working temperature are called.
- Each lap is judged whole (BrakeLap): seen from its start at the line to its end, out of the pit
  lane all the way and driven live (not at the monitor, not the AI's), or not judged at all. A brake
  is "cooking" when it was at or over the cooking line for COOK_MIN_S of the lap, counted from one
  reading over it to the next (a single reading is never enough); "cold" when its peak over the
  whole lap stayed under the cold line while the car ran above COLD_SPEED_KPH (75 mph) for
  COLD_AT_SPEED_S of that lap (very cold for a long time at speed: a slow lap behind a crash is not
  judged cold); else "ok". Hot but not cooking (CrewChief's "hot" band) is not called.
- Main's tyre panel shows the four brakes now, with the word from the last lap judged and the
  class's lines (radio.py state["radio"]["brakes"]).
- Bernie's warning (radio.py, tag "brakes") goes at the line on the lap just judged, only on a lap
  begun with WARN_AFTER_LAPS (2) laps done in the session, so once a lap at most and never before
  two laps are done; never in the pit lane, never for a lap through the pits, not after the flag;
  and not again for the same brakes in the same state until they are all back in the window. Its
  figures are the lap's peaks: "Front brakes very hot, peak 1050, 1080." or "All four brakes
  cold, peak 120 to 135."

Standard library only. NOT YET SEEN LIVE: the brake temperatures in Le Mans Ultimate (the kelvin
reading is CrewChief's; the figures from the game have not been watched here yet).
"""
from __future__ import annotations

import math
import re

# The lines of each brake type, C: (cold under, cooking from). CrewChief's Iron_Race and Ceramic.
BRAKE_LINES = {"iron": (150.0, 1000.0), "ceramic": (150.0, 1200.0)}
# The brake type of each class, by the start of its name (lower case, letters and figures only), as
# CrewChief's carClassData.json has the Le Mans Ultimate classes. Anything else: "iron" (its default).
BRAKE_KINDS = (("hyper", "ceramic"), ("gtp", "ceramic"), ("lmp2", "ceramic"), ("lmp3", "ceramic"),
               ("lmgte", "ceramic"), ("gte", "ceramic"))
COOK_MIN_S = 1.0          # at or over the cooking line this long over the lap: cooking
COLD_SPEED_KPH = 120.0    # "at speed": above this (75 mph)
COLD_AT_SPEED_S = 30.0    # ... for this long over a lap whose peak stayed under the cold line: cold
WARN_AFTER_LAPS = 2       # the warning only on a lap begun with this many laps done in the session
WARN_KEEP_S = 60.0        # ... and it waits this long for its moment, then is dropped
DT_MAX_S = 1.0            # a gap between readings counts for no more than this
SANE_C = (-50.0, 2000.0)  # a brake reading outside this is not believed

WHEELS = ("front left", "front right", "rear left", "rear right")
STATE_WORDS = {"cooking": "very hot", "cold": "cold"}


def brake_kind(cls: str | None) -> str:
    """The brake type of the player's class: "ceramic" or "iron" (BRAKE_KINDS)."""
    key = re.sub(r"[^a-z0-9]", "", (cls or "").lower())
    return next((kind for start, kind in BRAKE_KINDS if key.startswith(start)), "iron")


def brake_lines(cls: str | None) -> tuple[float, float]:
    """(cold under, cooking from), C, for the player's class."""
    return BRAKE_LINES[brake_kind(cls)]


def four(temps) -> list[float] | None:
    """The four brake temperatures (C) as numbers, or None unless all four are believable."""
    if not isinstance(temps, (list, tuple)) or len(temps) != 4:
        return None
    out = []
    for t in temps:
        if isinstance(t, bool) or not isinstance(t, (int, float)) or not math.isfinite(t):
            return None
        if not SANE_C[0] < t < SANE_C[1]:
            return None
        out.append(float(t))
    return out


class BrakeLap:
    """Each brake over the lap being driven, from one update to the next (see the module notes):
    note() every update, done(lap) at the line for the lap just ended."""

    def __init__(self) -> None:
        self._lap: int | None = None       # the lap being watched (None: not seen yet)
        self._whole = False                # seen from its start, out of the pit lane, driven live
        self._peak: list | None = None
        self._cook_s = [0.0] * 4           # time at or over the cooking line, between readings both over it
        self._over = [False] * 4           # each brake over the cooking line at the last reading
        self._speed_s = 0.0
        self._last_t: float | None = None
        self._done: dict | None = None     # the last lap as it ended, when judged whole

    def note(self, temps, lap: int, in_pit: bool, speed_kph, now: float, cls: str | None = None,
             live: bool = True) -> None:
        """`temps`: the four brakes now (C, or None); `lap`: the lap being driven (laps done + 1);
        `cls`: the player's class (its cooking line); `live`: the car driven live by the player."""
        if lap != self._lap:
            if self._lap is not None and self._whole and self._peak is not None:
                self._done = {"lap": self._lap, "peak": list(self._peak), "cook_s": list(self._cook_s),
                              "speed_s": self._speed_s}
            elif self._lap is not None:
                self._done = None
            # A lap seen from its start: the first one seen is joined part-way through.
            self._whole = self._lap is not None
            self._lap, self._peak, self._cook_s, self._speed_s = lap, None, [0.0] * 4, 0.0
            self._over, self._last_t = [False] * 4, None
        dt = 0.0 if self._last_t is None else max(0.0, min(DT_MAX_S, now - self._last_t))
        self._last_t = now
        if in_pit or not live:
            self._whole = False             # through the pits, or not driven: this lap is not judged
            return
        tp = four(temps)
        if tp is None:
            self._over = [False] * 4
            return
        self._peak = tp if self._peak is None else [max(p, t) for p, t in zip(self._peak, tp)]
        cook = brake_lines(cls)[1]
        over = [t >= cook for t in tp]
        # Only the time from one reading over the line to the next counts: a single reading is not enough.
        self._cook_s = [c + (dt if o and was else 0.0) for c, o, was in zip(self._cook_s, over, self._over)]
        self._over = over
        if isinstance(speed_kph, (int, float)) and math.isfinite(speed_kph) and speed_kph > COLD_SPEED_KPH:
            self._speed_s += dt

    def done(self, lap: int) -> dict | None:
        """Lap `lap` as it ended ({"lap", "peak", "cook_s", "speed_s"}), when it was judged whole."""
        d = self._done
        return d if d is not None and d["lap"] == lap else None


def lap_states(lap: dict | None, cls: str | None) -> list[str] | None:
    """Each brake "cooking", "cold" or "ok" over a whole lap (BrakeLap.done), against the class's
    lines (see the module notes); None for a lap not judged."""
    if not lap:
        return None
    cold, _ = brake_lines(cls)
    at_speed = lap["speed_s"] >= COLD_AT_SPEED_S
    return ["cooking" if c >= COOK_MIN_S else "cold" if at_speed and p < cold else "ok"
            for p, c in zip(lap["peak"], lap["cook_s"])]


def _names(idx: list[int]) -> str:
    if len(idx) == 4:
        return "All four brakes"
    if idx == [0, 1]:
        return "Front brakes"
    if idx == [2, 3]:
        return "Rear brakes"
    if idx == [0, 2]:
        return "Left side brakes"
    if idx == [1, 3]:
        return "Right side brakes"
    names = [WHEELS[i] for i in idx]
    joined = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]
    return joined[0].upper() + joined[1:] + (" brake" if len(idx) == 1 else " brakes")


def warning_words(peak: list, states: list) -> str:
    """ "Front brakes very hot, peak 1050, 1080." (the cooking ones first, then the cold ones;
    "" with all in the window). The figures are the lap's peaks."""
    parts = []
    for st in ("cooking", "cold"):
        idx = [i for i, s in enumerate(states) if s == st]
        if not idx:
            continue
        figs = [round(peak[i]) for i in idx]
        if len(idx) == 4:
            lo, hi = min(figs), max(figs)
            fig = f"{lo}" if lo == hi else f"{lo} to {hi}"
        elif len(idx) == 1:
            fig = f"{figs[0]}"
        else:
            fig = ", ".join(str(f) for f in figs)    # (no "and": "one thousand and fifty and ..." is hard to hear)
        parts.append(f"{_names(idx)} {STATE_WORDS[st]}, peak {fig}.")
    return " ".join(parts)
