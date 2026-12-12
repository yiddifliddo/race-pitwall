"""The player's own sector times this session: the best in each sector, and when one is beaten.

Game-neutral: every source gives the sectors done so far on the lap in progress
(`CarSnap.cur_sectors`: sectors 1 and 2, as each is done) and the three of the lap just
completed (`CarSnap.last_sectors`, which brings sector 3). Le Mans Ultimate has both from
the game; the iRacing reader times the player's sectors itself; the simulator times its own.

A sector counts (for the best, and for saying a best was beaten) only if none of it was
driven in the pit lane, under a full-course yellow, before the racing started (the grid,
the formation and the first seconds after the green), or on a lap the game says will not
count (Le Mans Ultimate's lap-invalid flag). A time of 0 or less, or under 30% of the
middle of the sector's times so far, is a bad reading and is ignored. The first sector
seen in a session is not counted either: the app did not see all of it.

The first valid time in each sector is not news (there was no best to beat); every later
one that is quicker than the best so far, as said (to a hundredth, halves up), is, and comes
back from update(). A best by less than that is kept as the best but not said. Sector 2 of
the lap in progress is taken only with the same sector 1 as was taken on that lap.
"""
from __future__ import annotations

import math
import statistics

from .pitcalls import _half_up

BOGUS_SHARE = 0.3            # under this share of the sector's middle time: a bad reading
LINE_WAIT_S = 20.0           # how long to wait after the line for the lap's sector times
SAME = 0.002                 # s: two readings of one sector time agree to within this
INVALID_GRACE_S = 1.0        # a lap-invalid flag this soon after the line is the lap before's


class SectorBests:
    def __init__(self):
        self.times: list[list[float]] = [[], [], []]   # every valid time this session, per sector
        self.best: list[float | None] = [None, None, None]
        self.last_new: dict | None = None             # the latest best that beat an earlier one
        self._lap: int | None = None                  # laps completed when the lap in progress began
        self._lap_at = -math.inf                      # session time that lap was seen to begin
        self._got: dict[int, float] = {}              # sector index -> time, on the lap in progress
        self._bad = True                              # the sector in progress is spoiled so far
        self._line: dict | None = None                # the lap just completed, until its sector 3 arrives
        self._taken: tuple | None = None              # the last lap's sector times as taken

    def update(self, *, now: float, laps: int, frac: float, in_pit: bool, spoiled: bool = False,
               lap_invalid: bool = False, cur: tuple | None = None, last: tuple | None = None,
               last_lap: float | None = None, ends: list | None = None,
               lap_start: float | None = None) -> list[dict]:
        """One update of the player's car. `spoiled`: a full-course yellow, or no racing yet.
        Returns the bests beaten by sectors completed in this update (usually none)."""
        events: list[dict] = []
        if lap_invalid and self._lap is not None and laps == self._lap and now - self._lap_at < INVALID_GRACE_S:
            lap_invalid = False                        # the flag of the lap before, not yet cleared by the game
        bad_now = bool(in_pit or spoiled or lap_invalid)
        cur = self._plausible(cur, frac, now, ends, lap_start)
        if self._lap is None:                          # first sight: the sector in progress was not all seen
            self._lap, self._bad = laps, True
            self._got = dict(enumerate(cur))
        elif laps != self._lap:
            if laps == self._lap + 1:
                self._line = {"lap": self._lap, "got": dict(self._got), "bad": self._bad or bool(in_pit),
                              "at": now}
            else:                                      # the count jumped (a reset, the garage): no lap to finish
                self._line = None
            # A lap-invalid flag still up at the line is the old lap's: the new lap starts clean of it.
            fresh = laps == self._lap + 1
            self._lap, self._got, self._lap_at = laps, {}, now
            self._bad = bool(in_pit or spoiled) or not fresh
            cur = ()                                   # whatever is there now is the old lap's
        else:
            self._bad = self._bad or bad_now
        if cur and 0 in self._got and abs(cur[0] - self._got[0]) > SAME:
            # Sector 1 is not the one taken on this lap: the source is showing another lap's
            # times (sectors 1 + 2 of the lap before less this lap's sector 1 is no sector 2).
            cur = ()
        if self._line is not None:
            events += self._finish_line(now, last, last_lap)
        new = [k for k in range(min(2, len(cur))) if k not in self._got]
        if new:
            valid = not (self._bad or bad_now)
            for k in new:                              # sectors done in this update share what spoiled them
                self._got[k] = cur[k]
                ev = self._add(k, cur[k], valid, self._lap, now)
                if ev:
                    events.append(ev)
            self._bad = bad_now
        return events

    def _finish_line(self, now: float, last: tuple | None, last_lap: float | None) -> list[dict]:
        """Sector 3 of the lap just completed (and sectors 1 and 2 if they were not seen), once
        the source's times for that lap are there."""
        line = self._line
        if now - line["at"] > LINE_WAIT_S:
            self._line = None
            return []
        if not last or len(last) != 3 or not last_lap or not all(_number(s) for s in last):
            return []
        last = tuple(float(s) for s in last)
        if abs(sum(last) - last_lap) > 0.05:          # left over from an earlier lap
            return []
        got = line["got"]
        if got:
            if any(abs(last[k] - v) > SAME for k, v in got.items()):
                return []                              # not this lap's yet
        elif self._taken is not None and all(abs(a - b) <= SAME for a, b in zip(last, self._taken)):
            return []                                  # still the lap before's
        self._taken, self._line = last, None
        events = []
        for k in range(3):
            if k not in got:
                ev = self._add(k, last[k], not line["bad"], line["lap"], now)
                if ev:
                    events.append(ev)
        return events

    @staticmethod
    def _plausible(cur: tuple | None, frac: float, now: float, ends: list | None,
                   lap_start: float | None) -> tuple:
        """The sectors done on the lap in progress that can really belong to it: the car is past
        the sector's end, and they fit in the time since the lap began."""
        if not cur:
            return ()
        out = []
        total = 0.0
        for k, s in enumerate(cur[:2]):
            if not _number(s) or s <= 0:
                break
            total += s
            if ends and len(ends) >= 2 and _number(ends[k]) and frac < float(ends[k]) - 0.01:
                break
            if lap_start is not None and total > now - lap_start + 0.5:
                break
            out.append(float(s))
        return tuple(out)

    def _add(self, k: int, t: float, valid: bool, lap: int, now: float) -> dict | None:
        """A sector time done: kept if it counts; a dict if it beat the best so far."""
        if not valid or not _number(t) or t <= 0:
            return None
        times = self.times[k]
        if times and t < BOGUS_SHARE * statistics.median(times):
            return None
        times.append(t)
        # A bad reading that came first (nothing to tell it by then) is left out once others show it.
        floor = BOGUS_SHARE * statistics.median(times)
        before = [x for x in times[:-1] if x >= floor]
        best_before = min(before) if before else None
        self.best[k] = min(x for x in times if x >= floor)
        if best_before is None or t >= best_before - 1e-6:
            return None
        # Said to a hundredth: a best that would sound the same as the one before is kept, not said.
        # The time is rounded once, from the real time (rounding a rounded time can add 0.01).
        said = _half_up(t, "0.01")
        if said >= _half_up(best_before, "0.01"):
            return None
        self.last_new = {"sector": k + 1, "time_s": float(said), "lap": lap + 1, "at_s": round(now, 2),
                         "previous_s": round(best_before, 3)}
        return dict(self.last_new)


def _number(x) -> bool:
    return isinstance(x, (int, float)) and math.isfinite(x)
