"""Punctures: a tyre that has lost its air, corner by corner, from Le Mans Ultimate's telemetry.

The game gives each wheel a flat flag (mFlat) and its pressure (mPressure, kPa). Up to 0.7.5 neither
was read: a tyre counted as failed only when its tread was under 2% (tyres.py), so a puncture with
tread still on it got no call and no stop. The idea, and the 30 kPa line, come from CrewChief V4 (MIT
licence; its LMU mapper reads a flagged wheel as 0 kPa, and its damage reports take a tyre under 30
kPa as a puncture). The rules here are this app's own:

- Flat: the game's flag, at once.
- Down: the pressure under FLAT_KPA (30 kPa, about 4 psi) while another tyre reads a real pressure
  (FLOOR_KPA or more: so a game that gives nothing, four zeros, or a figure in another unit, is never
  a puncture), held for CONFIRM_S.
- Losing air: the tyre has lost LOSS_KPA (30 kPa) more from its own highest since the car left the
  pits than any other tyre has lost from its own, and it reads the lowest of the four, held for
  CONFIRM_S. Tyres heating up all rise (nothing lost); a slow lap or rain cools all four together;
  one tyre heated by a lock-up rises a little and falls back to where it was; two tyres drifting down
  together are not one tyre losing air. None of these is a puncture.

Pressures that are all the same (a game giving one figure for all four) are not read at all. Nothing
is looked for in the pit lane or the garage, nor before the car has been seen on the track: the
highest pressures start again at the pit exit (new tyres go on cold and read lower than the hot
ones taken off). iRacing gives no live tyre pressure and no flat flag (only the cold pressures set
in the garage), so there the watch is given nothing and never finds one.

A puncture stands until the tyre is changed. In the pits: its tread goes up at all (tread only ever
goes down on a tyre: a new one is on), or it is not flat and its pressure has come back (RECOVER_KPA
over the lowest it read with the puncture, and over FLAT_KPA); anywhere, its tread jumping back up
REFIT_JUMP or more (a new tyre, as tyres.py counts one). The pit lane alone, with the tyre still
down, clears nothing.

NOT YET SEEN LIVE: how mFlat and mPressure move on a puncture in Le Mans Ultimate, and what mWear
does to the punctured tyre.
"""
from __future__ import annotations

import math

WHEELS = ("FL", "FR", "RL", "RR")
FLAT_KPA = 30.0       # under this a tyre has no air in it (CrewChief's line)
FLOOR_KPA = 60.0      # ... read only while another tyre reads at least this (a real pressure in kPa)
LOSS_KPA = 30.0       # lost this much more than any other tyre since the pit exit: losing air
RECOVER_KPA = 20.0    # in the pits, back up this much over its lowest: air in it again (a tyre changed)
CONFIRM_S = 2.0       # a pressure rule holds this long (session time) before it is a puncture
REFIT_JUMP = 5.0      # the tread back up this much anywhere: a new tyre (as tyres.py counts one)
REFIT_PIT = 0.2       # ... and in the pits, up this much at all


def _pressures(values) -> list[float] | None:
    """Four pressures in kPa, or None when the source gives no usable set (not four finite numbers,
    every one the same, or none that is a real pressure)."""
    if not isinstance(values, (list, tuple)) or len(values) != 4 or any(isinstance(v, bool) for v in values):
        return None
    try:
        out = [float(v) for v in values]
    except (TypeError, ValueError):
        return None
    if not all(math.isfinite(v) for v in out) or len(set(out)) == 1 or max(out) < FLOOR_KPA:
        return None
    return out


def _flags(values) -> list[bool]:
    """Four flat flags (anything not given: none flat)."""
    if not isinstance(values, (list, tuple)) or len(values) != 4:
        return [False] * 4
    return [v is True or (isinstance(v, int) and not isinstance(v, bool) and v != 0) for v in values]


def _treads(values) -> list[float] | None:
    if not isinstance(values, (list, tuple)) or len(values) != 4:
        return None
    try:
        out = [float(v) for v in values]
    except (TypeError, ValueError):
        return None
    return out if all(math.isfinite(v) for v in out) else None


class PunctureWatch:
    """Fed every update (update()); `punctured` is the corners down now, in FL FR RL RR order."""

    def __init__(self):
        # corner -> {"by": "flat" or "pressure", "at_s", "low": its lowest pressure since, "tread": its
        # tread as found (None: not known)}
        self.out: dict[str, dict] = {}
        self._peak: list[float | None] = [None] * 4    # each tyre's highest since the pit exit
        self._since: list[float | None] = [None] * 4   # when a pressure rule began to hold
        self._tread: list[float] | None = None
        self.pressure: list[float] | None = None       # the last usable set, for the state

    @property
    def punctured(self) -> list[str]:
        return [w for w in WHEELS if w in self.out]

    def update(self, now_s: float, in_pit: bool, flat=None, pressure=None, tread=None) -> list[str]:
        """`flat`: the game's four flat flags (None: not given); `pressure`: four pressures in kPa
        (None: not given); `tread`: the four treads, % left. Returns `punctured`."""
        flags, p, t = _flags(flat), _pressures(pressure), _treads(tread)
        self.pressure = p
        for w in list(self.out):
            i, rec = WHEELS.index(w), self.out[w]
            if p is not None:
                rec["low"] = p[i] if rec["low"] is None else min(rec["low"], p[i])
            if self._changed(i, rec, in_pit, flags, p, t):
                del self.out[w]
        if t is not None:
            self._tread = t
        if in_pit:
            self._peak, self._since = [None] * 4, [None] * 4
            return self.punctured
        if p is not None:
            self._peak = [v if pk is None else max(pk, v) for pk, v in zip(self._peak, p)]
        for i, w in enumerate(WHEELS):
            if w in self.out:
                continue
            by = "flat" if flags[i] else None
            if by is None and p is not None and self._down(i, p):
                if self._since[i] is None:
                    self._since[i] = now_s
                if now_s - self._since[i] >= CONFIRM_S:
                    by = "pressure"
            elif by is None:
                self._since[i] = None
            if by is not None:
                self.out[w] = {"by": by, "at_s": round(now_s, 1), "low": None if p is None else p[i],
                               "tread": None if t is None else t[i]}
                self._since[i] = None
        return self.punctured

    def _down(self, i: int, p: list[float]) -> bool:
        """The pressure rules (the module notes) for tyre i."""
        others = [v for j, v in enumerate(p) if j != i]
        if p[i] < FLAT_KPA and max(others) >= FLOOR_KPA:
            return True
        if any(pk is None for pk in self._peak) or p[i] >= min(others):
            return False
        lost = [pk - v for pk, v in zip(self._peak, p)]
        return lost[i] - max(x for j, x in enumerate(lost) if j != i) >= LOSS_KPA

    def _changed(self, i: int, rec: dict, in_pit: bool, flags: list[bool], p: list[float] | None,
                 t: list[float] | None) -> bool:
        """Tyre i is no longer down: a new tyre on, or air back in it (the module notes)."""
        if t is not None and self._tread is not None and t[i] > self._tread[i] + REFIT_JUMP:
            return True
        if not in_pit:
            return False
        if t is not None and rec["tread"] is not None and t[i] > rec["tread"] + REFIT_PIT:
            return True
        if flags[i]:
            return False
        if p is None:
            return rec["by"] == "flat"           # nothing but the flag to go by, and it is off
        if p[i] < FLAT_KPA:
            return False
        if rec["by"] == "flat" and (rec["low"] is None or rec["low"] >= FLAT_KPA):
            return True                          # found by the flag alone, with air in it: the flag is off
        return rec["low"] is not None and p[i] >= rec["low"] + RECOVER_KPA

    def state(self) -> dict:
        """{"wheels": the corners down, "by": {corner: "flat" or "pressure"}, "pressure_kpa": the four
        pressures last read (None: none given)}."""
        return {"wheels": self.punctured, "by": {w: self.out[w]["by"] for w in self.punctured},
                "pressure_kpa": None if self.pressure is None else [round(v, 1) for v in self.pressure]}
