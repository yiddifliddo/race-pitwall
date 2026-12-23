"""Laps the game does not count: Le Mans Ultimate's mCountLapFlag for every car.

The game gives each car, in its scoring data, mCountLapFlag: 2 when the lap in progress counts with
its time (rFactor 2's "count lap and time"), 1 when the lap counts but not its time, 0 when neither
counts. It goes below 2 when the game takes the lap's time away: track limits, a cut. Up to 0.7.5 it
was not read at all; the player's lap validity came only from the telemetry's mLapInvalidated, which
says nothing about the other cars. The idea comes from CrewChief V4 (MIT licence: its LMU mapper marks
an opponent's lap invalid when the flag is not 2, and the player's lap invalid when the flag is not 2
on a lap that is not an out-lap or an in-lap, keeping it invalid for the rest of that lap). The rules
and the code here are this app's own:

- Each car's lap in progress is watched from update to update. It is marked not counted when the
  flag, having been seen at 2 on that lap, is then seen below 2, and it stays marked to the line (as
  the game keeps it). A flag below 2 before it has been seen at 2 on the lap says nothing: the value
  can be the lap before's, carried over the line for an update (as the engineer treats the game's
  lap-invalid flag), and an out-lap is below 2 all the way.
- An out-lap (the lap began in the pit lane or the garage) and an in-lap (the car came into the pit
  lane on it) are left aside, as CrewChief does: neither counts for pace anyway, and the flag on them
  is not about track limits.
- At the line the lap just completed gets its verdict (CarSnap.last_lap_counts, kept until the next
  line): False when it was marked not counted, True when the flag was at 2 on it and never dropped,
  None when it is not known (left aside, never seen at 2, laps missed between two updates, another
  game; the first lap seen, not seen from its start, can be known not to count but never to count).
  The lap in progress has CarSnap.lap_counts the same way: False once marked, True while the flag is
  at 2, None otherwise.
- A lap not counted is not used for pace, best laps, comparisons, sector bests, the practice data run
  or the car book (engineer.py and the pace keepers it feeds). Its time stays on the timing screens:
  the game drove it.
- Best laps: if the game's best lap (mBestLapTime) is a lap time this watch saw not counted, the best
  is taken instead from the laps seen counted and the game's best before that one (best_lap). Whether
  the game ever does that is not known; with a best that is a counted lap nothing changes.

NOT YET SEEN LIVE: the flag on a lap with a track-limits penalty or a cut, and which lap it describes
in the update the car crosses the line (the rule above reads it only during the lap). The app reads
only. Standard library only.
"""
from __future__ import annotations

COUNT_LAP_AND_TIME = 2      # the flag's value for a lap that counts with its time
FLAG_VALUES = (0, 1, 2)     # do not count, count the lap but not the time, count lap and time
BEST_TOLERANCE_S = 0.0005   # a best lap this close to a lap seen not counted is that lap
DROPPED_KEEP = 20           # laps not counted remembered a car, for its best lap


class _Lap:
    """One car's lap in progress."""
    __slots__ = ("laps", "clear", "bad", "pit", "whole", "last", "dropped", "own_best", "good_best")

    def __init__(self, laps: int, in_pit: bool):
        self.laps = laps
        self.clear = False          # the flag seen at 2 on this lap
        self.bad = False            # ... and then seen below 2: the lap does not count
        self.pit = in_pit           # in the pit lane or the garage on this lap: an out-lap or an in-lap
        self.whole = False          # seen from its start (the first lap seen is not)
        self.last: bool | None = None          # the verdict on the lap completed before it
        self.dropped: list[float] = []         # lap times seen not counted
        self.own_best: float | None = None     # the quickest lap seen counted
        self.good_best: float | None = None    # the game's best lap last seen that was not a dropped lap


def flag_value(raw) -> int | None:
    """The game's mCountLapFlag as 0, 1 or 2; None for anything else (not read, not a value it gives)."""
    if isinstance(raw, bool):
        return None
    try:
        v = int(raw)
    except (TypeError, ValueError):
        return None
    return v if v in FLAG_VALUES else None


class CountedLaps:
    """Every car's laps the game counts and does not (see the module notes). Fed once an update for
    each car; reset for a new session."""

    def __init__(self):
        self._cars: dict[int, _Lap] = {}

    def reset(self) -> None:
        self._cars.clear()

    def feed(self, car_id: int, laps: int, flag, in_pit: bool, last_lap_s: float | None,
             best_lap_s: float | None) -> tuple[bool | None, bool | None, float | None]:
        """One update of one car: its completed laps, the game's flag now (flag_value), whether it is in
        the pit lane or the garage, and its last and best lap times as the game gives them. Returns
        (lap_counts: the lap in progress, last_lap_counts: the lap completed before it, the best lap
        to use: the game's, or best_lap's when the game's is a lap not counted)."""
        flag = flag_value(flag)
        st = self._cars.get(car_id)
        if st is None:
            st = self._cars[car_id] = _Lap(laps, in_pit)
        elif laps != st.laps:
            verdict = None
            if laps == st.laps + 1 and not st.pit and st.clear and (st.bad or st.whole):
                verdict = not st.bad       # (a lap seen only in part can be known not to count, never to count)
            new = _Lap(laps, in_pit)
            new.whole = laps == st.laps + 1
            new.last, new.dropped, new.own_best, new.good_best = verdict, st.dropped, st.own_best, st.good_best
            if last_lap_s and last_lap_s > 0:
                if verdict is False:
                    new.dropped = (st.dropped + [float(last_lap_s)])[-DROPPED_KEEP:]
                elif verdict is True and (new.own_best is None or last_lap_s < new.own_best):
                    new.own_best = float(last_lap_s)
            st = self._cars[car_id] = new
        if in_pit:
            st.pit = True
        elif flag is not None and not st.pit:
            if flag == COUNT_LAP_AND_TIME:
                st.clear = True
            elif st.clear:
                st.bad = True
        now = None
        if not st.pit and st.clear:
            now = not st.bad
        return now, st.last, self._best(st, best_lap_s)

    @staticmethod
    def _best(st: _Lap, best: float | None) -> float | None:
        """The game's best lap, unless it is a lap seen not counted: then the quicker of the game's
        best before it and the laps seen counted (None when there is neither)."""
        if not best or best <= 0:
            return best
        if not any(abs(best - d) <= BEST_TOLERANCE_S for d in st.dropped):
            st.good_best = best
            return best
        known = [b for b in (st.good_best, st.own_best) if b]
        return min(known) if known else None
