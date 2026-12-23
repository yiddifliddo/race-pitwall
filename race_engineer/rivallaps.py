"""Which of another car's laps are its pace: one rule for every keeper of rival laps.

Up to 0.7.5 the app had two rules. The engineer's (the gaps in seconds, the race end, the rejoin)
left out the opening lap, laps through the pits, laps under a full-course yellow and laps on which the
car nearly stopped. The radio's (the stint pace call against the car ahead, "Car #7 ahead is 4 tenths
a lap quicker this stint") kept any lap not ended in the pit lane within 7% of the car's best, so
lap 1 of a race and a slow full-course yellow lap could tip it. RivalLaps holds the one rule now, and
both keep their laps with it (engineer.rival_laps, Radio.rival_laps).

A car's lap counts for its pace only when all of these hold:

- it is not the opening lap of the session (the lap that takes the count to 1: a standing or rolling
  start, or the lap out of the garage), and the car was seen on the lap from one update to the next
  (a count that jumps by more than one, or goes back, is laps missed: none of them counts);
- it has no time in the pit lane (an in-lap, an out-lap, a drive-through), none under a full-course
  yellow (`fcy`: only a game whose yellow slows the field, iRacing's caution; Le Mans Ultimate has
  no safety car and no working full-course yellow, so there it is never set), and the car never
  nearly stopped on it (under `stop_kph` on the track: a spin, a crash);
- it was driven live (`not_live`: the player's car while it is not, model.not_driven);
- the game did not say it does not count (CarSnap.last_lap_counts False: Le Mans Ultimate's
  mCountLapFlag, lapcount.py);
- it is within MARGIN (7%) of the car's own pace: the middle of its last REF_LAPS laps that pass the
  rules above (this one with them) once there are REF_MIN of them, slower or quicker; before that,
  no more than MARGIN slower than its best lap. A lap with a lift for a local yellow, a moment off
  the road or a slow car in the way is left out, and laps that really are slower (rain) soon make
  the middle themselves, so they count again.

A driver change in a car (its driver key changes: pit_detail["driver_key"], else the name, hashed as
stopwatch.driver_key does: compared, never kept) starts that car's laps again: the new driver's pace
is not the old one's. Endurance races in Le Mans Ultimate and iRacing swap drivers at a stop.

The lap time can change after the line (iRacing: the reader's own timing first, the game's figure a
moment later), or come only after it (no time yet at the line): the newer figure replaces the lap's,
judged again; and a lap the game marks not to count after the line is taken out. Standard library only; the app reads the game only.
"""
from __future__ import annotations

import statistics
from collections import deque

from .stopwatch import driver_key

MARGIN = 0.07        # a lap further than this share from the car's pace is not its pace
REF_LAPS = 5         # the car's pace for the margin: the middle of this many of its recent laps ...
REF_MIN = 3          # ... once it has this many (before that: no more than MARGIN over its best)
KEEP = 12            # the laps kept a car (the stint pace call compares 6)
TIMES = 5            # the laps the engineer's figures take (the middle of the last five)
STOP_KPH = 25.0      # under this on the track: the car nearly stopped (incidents.IncidentDetector's)


def _num(v) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and v == v and v > 0 else None


def car_driver(car) -> str | None:
    """The key of the driver in a car now (None: not known): the source's own, else the name's."""
    d = getattr(car, "pit_detail", None)
    key = d.get("driver_key") if isinstance(d, dict) else None
    return key if isinstance(key, str) and key else driver_key(getattr(car, "driver", None))


class _Car:
    """One car's record."""
    __slots__ = ("laps", "spoiled", "time", "done", "driver", "ref", "kept", "restarts")

    def __init__(self, laps: int, spoiled: bool, time: float | None, driver: str | None):
        self.laps = laps                 # its lap count as last seen
        self.spoiled = spoiled           # the lap in progress is no pace lap already
        self.time = time                 # its last lap time as last seen
        self.done: tuple | None = None   # (laps, passed the rules) for the lap completed last
        self.driver = driver
        self.ref: deque = deque(maxlen=REF_LAPS)   # (lap, time): laps that passed the rules, for the margin
        self.kept: list[dict] = []       # {"lap", "lap_time_s", "sectors_s"}: its pace laps, oldest first
        self.restarts = 0                # driver changes seen


class RivalLaps:
    """Every car's pace laps by the one rule (see the module notes). update() every update."""

    def __init__(self, keep: int = KEEP):
        self.keep = keep
        self._cars: dict[int, _Car] = {}

    # -- reading -----------------------------------------------------------------------------------
    def laps(self, car_id) -> list[dict]:
        """The car's pace laps, oldest first ({"lap", "lap_time_s", "sectors_s"}): a copy."""
        rec = self._cars.get(car_id)
        return [dict(x) for x in rec.kept] if rec else []

    def times(self, car_id, n: int = TIMES) -> list[float]:
        """The times of the car's last `n` pace laps, oldest first."""
        rec = self._cars.get(car_id)
        return [x["lap_time_s"] for x in rec.kept[-n:]] if rec and n > 0 else []

    def pace(self, car_id, n: int = TIMES) -> float | None:
        """The middle of the car's last `n` pace laps; None with none."""
        t = self.times(car_id, n)
        return statistics.median(t) if t else None

    def seen(self, car_id) -> bool:
        return car_id in self._cars

    def restarts(self, car_id) -> int:
        """How many times the car's laps were started again for a driver change."""
        rec = self._cars.get(car_id)
        return rec.restarts if rec else 0

    def put(self, car_id, lap_time_s: float, lap: int | None = None, sectors_s=None) -> None:
        """A pace lap for a car as if it had passed the rules (a test's figures). `lap`: its lap number
        (else one on from its newest)."""
        rec = self._cars.get(car_id)
        if rec is None:
            rec = self._cars[car_id] = _Car(lap or 0, False, None, None)
        if lap is None:
            lap = (rec.kept[-1]["lap"] + 1) if rec.kept else rec.laps
        rec.kept.append({"lap": lap, "lap_time_s": float(lap_time_s),
                         "sectors_s": list(sectors_s) if sectors_s else None})
        del rec.kept[:-self.keep]

    # -- every update ------------------------------------------------------------------------------
    def update(self, cars, fcy: bool = False, stop_kph: float = STOP_KPH, not_live=None) -> None:
        """`cars`: every car this update (model.CarSnap). `fcy`: a full-course yellow now
        (model.full_course_yellow). `not_live`: the id of a car not driven live now (the player's, at
        the monitor or with the AI driving it), or None."""
        for c in cars:
            spoiled = bool(c.in_pit or fcy or (c.speed_kph is not None and c.speed_kph < stop_kph)
                           or (not_live is not None and c.id == not_live))
            who = car_driver(c)
            time = _num(c.last_lap_s)
            rec = self._cars.get(c.id)
            swap = False
            if rec is None:
                # First seen part-way round: the lap already done was not seen; the one in progress is
                # judged at its end on what is seen of it.
                self._cars[c.id] = _Car(c.laps, spoiled, time, who)
                continue
            if who is not None:
                if rec.driver is not None and who != rec.driver:
                    rec.kept, rec.ref = [], deque(maxlen=REF_LAPS)    # a new driver: a new pace
                    rec.restarts += 1
                    rec.done = None
                    swap = True                                        # (the swap lap is no lap of either)
                rec.driver = who
            if c.laps != rec.laps:
                whole = c.laps == rec.laps + 1
                # Judged at the line; its time is taken now, or when it comes (none yet at the line:
                # iRacing's reader before its own timing has a crossing to go on, the game a moment late).
                ok = whole and c.laps >= 2 and not rec.spoiled and not spoiled and not swap
                rec.laps, rec.spoiled, rec.time = c.laps, spoiled, time
                rec.done = (c.laps, ok) if whole else None
                if ok and time is not None and getattr(c, "last_lap_counts", None) is not False:
                    self._take(rec, c, time)
                continue
            if spoiled or swap:
                rec.spoiled = True
            # The same lap count: the lap time changed after the line, or the game now says the lap
            # just done does not count. The newer word replaces the lap's.
            changed = time != rec.time
            dropped = getattr(c, "last_lap_counts", None) is False
            if not (changed or dropped) or rec.done is None or rec.done[0] != c.laps:
                rec.time = time
                continue
            rec.time = time
            self._retract(rec, c.laps)
            if rec.done[1] and time is not None and not dropped:
                self._take(rec, c, time)

    def _take(self, rec: _Car, car, time: float) -> None:
        """A lap that passed the rules: kept if it is within the margin of the car's pace."""
        rec.ref.append((car.laps, time))
        ref = [t for _, t in rec.ref]
        if len(ref) >= REF_MIN:
            mid = statistics.median(ref)
            if abs(time - mid) > mid * MARGIN:
                return
        else:
            best = _num(getattr(car, "best_lap_s", None))
            if best is not None and time > best * (1.0 + MARGIN):
                return
        sectors = getattr(car, "last_sectors", None)
        rec.kept.append({"lap": car.laps, "lap_time_s": time, "sectors_s": list(sectors) if sectors else None})
        del rec.kept[:-self.keep]

    @staticmethod
    def _retract(rec: _Car, lap: int) -> None:
        """Take a lap back out (its time was replaced, or the game no longer counts it)."""
        rec.kept = [x for x in rec.kept if x["lap"] != lap]
        kept = [x for x in rec.ref if x[0] != lap]
        rec.ref = deque(kept, maxlen=REF_LAPS)
