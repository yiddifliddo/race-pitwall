"""Where the player comes back out after a pit stop: the place, the class place, and the cars
just ahead and just behind, with the gaps in seconds.

Everything is worked in laps of TIME, as the gaps on the timing table are (engineer.py):
whole laps count as whole laps, and the part of a lap is the share of the lap's time used to
get there (the lap profile). A car moves on at its own pace, so T seconds from now a car at x
is at x + T / pace.

The player stops at the end of lap N. It reaches that line (N - x) laps of its own pace from
now, plus the time lost at any stop before it, and then loses this stop's time: the pit lane
loss and the time stationary (the stop's `est_stop_s`). When it leaves the pit lane it is
where it would have been at the line without the stop, so at that moment its place is one
more than the number of cars further on than lap N.

A car on track that is due to stop before then (undercut.due_lap: from its own stints, or for
a car in the player's class with none yet, the player's) is taken to stop at the end of that
lap and lose the pit lane loss plus RIVAL_SERVICE_S. The cars cannot be seen to be on the same
fuel, so cars in a class all running out at about the same lap were otherwise all taken to stay
out, and the place came out several too low. Other cars are taken to stay out (the screens say
"est."), except a car in the pit lane now: its stop is taken to cost the pit lane loss plus RIVAL_SERVICE_S standing, counted from
when it went in (longer if it is still standing in its box when that is up), and it is
counted the same way as the player: as if where it went in, that long later. So a car that
went in just ahead of the player, and has longer still to lose, counts as behind. A car in
there far longer than a stop is taken as parked (in the garage, out of the race) and does
not move.

Gaps follow the app's rule: the time the car BEHIND needs to reach where the car ahead is.
For the car ahead that is the player's own pace, for the car behind its pace.

The cars just ahead and behind are the next places up and down (the race order), not the
nearest cars on the road: a lapped car the player comes out next to is behind it in the race.
"""
from __future__ import annotations

from dataclasses import dataclass

RIVAL_SERVICE_S = 30.0     # assumed time a car in the pit lane now stands in its box
PARKED_S = 120.0           # in the pits this much longer than a stop: parked, not stopping
STANDING_KPH = 5.0         # slower than this in the pit lane: standing in the box


@dataclass(frozen=True)
class Rival:
    """Another car, as the rejoin sums need it."""
    id: int
    number: str
    cls: str
    x: float                  # laps of time done now (in the pit lane: where it went in)
    pace: float               # seconds a lap
    # In the pit lane: seconds from now until it is where it went in, as it would have been
    # without the stop (negative once that is past: it is on its way out). None = on track.
    out_in_s: float | None = None
    parked: bool = False
    # On track and due to stop (undercut.due_lap): seconds from now until it reaches the line
    # at the end of that lap, and what the stop costs it. None = taken to stay out.
    stop_at_s: float | None = None
    stop_s: float = 0.0


def pit_lane_car(*, now_s: float, went_in_s: float, x_in: float, x_now: float, stop_s: float,
                 standing: bool, stood: tuple[float, float] | None = None,
                 stand_s: float = RIVAL_SERVICE_S) -> tuple[float, float | None, bool]:
    """A car in the pit lane now: (x, out_in_s, parked) for Rival. It went in at `went_in_s`
    with `x_in` laps of time done, and a stop costs it `stop_s` in all (pit lane and `stand_s`
    standing). Still `standing` in its box when that time is up, the stop costs at least as long
    as it has taken so far. Driving out again after standing from stood[0] to stood[1], it
    keeps any time it stood beyond `stand_s`."""
    since = now_s - went_in_s
    if since > stop_s + PARKED_S:
        return x_now, None, True
    if standing:
        cost = max(stop_s, since)
    elif stood:
        cost = stop_s + max(0.0, (stood[1] - stood[0]) - stand_s)
    else:
        cost = stop_s
    return x_in, cost - since, False


class Field:
    """The other cars, made once per update; then rejoin() for each stop."""

    def __init__(self, rivals: list[Rival], player_cls: str):
        self.player_cls = player_cls
        # Plain tuples: this runs for every car and every stop of every plan, ten times a second.
        self._cars = [(r.x, r.pace, r.out_in_s or 0.0, r.parked, r.cls == player_cls, r.stop_at_s, r.stop_s, r)
                      for r in rivals]

    def rejoin(self, t_s: float, x: float, pace: float) -> dict:
        """The player is back at `x` laps of time, as it would have been without its stops,
        `t_s` seconds from now (negative: that moment has passed, on the way out of the pit
        lane), lapping in `pace`. Returns the place, the class place and the neighbours,
        overall and in class."""
        place = cplace = 1
        ahead = behind = c_ahead = c_behind = None          # (x at t_s, car)
        for rx, rp, out, parked, same, due_at, due_s, car in self._cars:
            if not parked:
                # A car still in the pit lane at t_s (t_s < out) is that much further behind where
                # it went in: the time it has still to lose, as the player's own stop is counted.
                rx += (t_s - out) / rp
                if due_at is not None and t_s > due_at:
                    rx -= min(due_s, t_s - due_at) / rp       # its own stop, due before then
            if rx > x:
                place += 1
                if ahead is None or rx < ahead[0]:
                    ahead = (rx, car)
                if same:
                    cplace += 1
                    if c_ahead is None or rx < c_ahead[0]:
                        c_ahead = (rx, car)
            else:
                if behind is None or rx > behind[0]:
                    behind = (rx, car)
                if same and (c_behind is None or rx > c_behind[0]):
                    c_behind = (rx, car)
        return {
            "place": place, "class_place": cplace,
            "ahead": _side(ahead, x, pace, True), "behind": _side(behind, x, pace, False),
            "class_ahead": _side(c_ahead, x, pace, True), "class_behind": _side(c_behind, x, pace, False),
        }


def _side(found: tuple[float, Rival] | None, x: float, pace: float, ahead: bool) -> dict | None:
    if found is None:
        return None
    rx, car = found
    # The chasing car's pace: the player's for the car ahead, the other car's for the car behind.
    gap = (rx - x) * pace if ahead else (x - rx) * car.pace
    return {"id": car.id, "number": car.number, "cls": car.cls, "gap_s": round(gap, 1)}
