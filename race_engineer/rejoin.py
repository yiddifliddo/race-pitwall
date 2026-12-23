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

A car on track that is due to stop before then (the rival-stop model, undercut.rival_stop: from
its own stints, else the class's stops this session, else earlier races here; never the
player's own plan) is taken to stop at the end of that lap and lose the pit lane loss plus the
time it is expected to stand (its own stands, else the class's, else RIVAL_SERVICE_S). A car
whose next stop is not known, or that is past the latest lap it was seen it could be due, is
taken to stay out (the screens say "est."), but for a car of the player's class seen since its
last fill (or from the start, when every car is full): it can run no further than a tank (the
player's laps on a full tank and energy, undercut.tank_stop), and is taken to stop on that lap at
the latest. Before any car had stopped in a 40-minute race the cars just behind the player were
taken to stay out ("Rejoin P7 if the cars ahead stay out"); they stopped on the player's own lap
as their tanks ran dry, and it came out P3. A tank is the latest it can stop, not when it will: such
a car stays not known ("if the cars ahead stay out": with a field on 14 to 17 lap stints and 32-lap
tanks, "Rejoin P18" said flat came out P11), and is left out of the place after the stops (Field.cycle:
"about P2 after the stops" was the place at the end of the tanks, not after this round of stops).
A car with nothing of its own or its class's to go by, but with stops still to make by the pit book
(pitbook.stops_left on the stint lengths learnt at this track), is taken to stop within those lengths
of its last stop: at the latest of them for the place (a bound, as a tank is), the earliest widening the
range. Taken to stay out, such a car was counted ahead of the player's stop even when it was due in
before it.
Once a car of the class has stopped early this session
(undercut.early_stops) a car whose stop rests on a tank or on earlier races only could do the same:
it is still taken to stop then, but as not known ("if the cars ahead stay out"). Every car on
track is also slower than its pace on the way to its stop, by the same worn-tyre terms as the place
after the stops (Field.set_wear: its pace laps were on a fresher set). A car in the pit lane now: its stop is taken to cost
the pit lane loss plus that stand, counted from when it went in (longer if it is still standing
in its box when that is up), and it is counted the same way as the player: as if where it went
in, that long later. So a car that went in just ahead of the player, and has longer still to
lose, counts as behind. A car in there far longer than a stop is taken as parked (in the garage,
out of the race) and does not move.

The range of the place (Field.rejoin's lo and hi): each car's stop lap is a range (its model's
lo to hi: Rival.stop_lo_s, stop_hi_s) and its stand has a spread (Rival.stand_se). A car is
counted surely ahead (or behind) only when it is so at both ends, RANGE_SLACK_S included; the
others make the range ("Rejoin P6 to P9."). A stop begun by then counts whole at either end (a car
still standing in its box is behind by the time it has still to lose). The player's own stop is not
sure to the second either (own_cost_se: a pit lane loss that is only assumed, never measured at this
track, a time to stand that is a guess): a car within that many seconds of where the player comes
out could be either side too, so the range is wider until the lane is measured. The place itself: a car
whose stop lap is a spread of the stops seen (its own stints, the class's; not a bound such as a
tank or earlier races) counts by the share of those laps that leave it ahead, so the place is the
expected one (at Barcelona five cars that had stopped on lap 16 could stop again on laps 32 to 35;
taking all five to stop on lap 32 said P16, and three ran on: P19). `unknown`: cars of the class counted ahead whose next
stop is not known (taken to stay out) and that a stop would put behind ("Rejoin P7 if the cars
ahead stay out."). place_phrase and after_phrase word them.

After the cycle (Field.cycle): the place once the cars counted ahead of the player as it comes
out, and due to stop before the player's next stop, have made those stops. Every car out of its
stop laps quicker by its own fresh-tyre figure (its fade x the age of the tyres its pace was
measured on) and slower by its fade each lap on the new set (new_pace); every car is slower than
its pace on the way to its own stop (`worn_by_car`), and the player's own stop comes that much
later (`worn_s`). An estimate, as their stops are ("about P4 after the stops"); its range comes
from Field.with_stands (the stands -/+ their spread, the stop laps at the ends of their ranges).
Field.ahead_of says whether one car is ahead at a moment (the undercut's "ahead of #93 once they
have stopped").

Gaps follow the app's rule: the time the car BEHIND needs to reach where the car ahead is.
For the car ahead that is the player's own pace, for the car behind its pace.

The cars just ahead and behind are the next places up and down (the race order), not the
nearest cars on the road: a lapped car the player comes out next to is behind it in the race.

A car due to stop that is still in that stop when the player comes out at the same line is
counted behind it (it comes out later).

The player's own stop under way (player_in_pit, any stop, locked or not): the pit lane is split
at its box. The part after the box is the lane's loss less the usual drive from the pit entry to
the box (measured from the player's stops: stoptime.LaneBook), or this stop's own drive in until
that is measured. On the way to the box the stop costs the lane and the time to stand; standing,
the time since the pit entry, the lane still to come and what is left of the time to stand
(never less than the lane and the time stood so far); leaving, the same with the standing over.
The time to stand is the game's live estimate with the repair (engineer.py), latched in the pit
lane (stoptime.StandClock): a repair chosen in the box changes it at once, and a figure that
counts down as the crew works does not make the stop look shorter. The engineer counts it at the line of the stop's lap, as before
the stop and as the other cars' stops are, so the place does not jump at the pit entry.

A pit visit whose entry was not seen (`entry_seen` False, for the player and for any other car): the
car was first seen already in the pit lane, or standing still in its box in the very update it was
first seen there (the app started, or the game resumed a saved race, with the car in its box; a tow
or a reset to the pits), or first seen in the lane when it had been watched on the track for under
ENTRY_WATCH_S before (the same start, with the car rolling down the lane: the game says "not in
the pits" for the first update). One test says which visits these are (entry_seen below), shared by
the engineer, undercut.Stints and pitlog.py so the three agree. "Went in" is then only when it was
first seen, and where it was then is its box (or part-way down the lane), not the pit entry. The drive in is over and is never charged: from then the stop costs the time
still to stand and the pit lane after the box. That part of the lane is its loss less what the drive
in loses, and the drive in loses the time it takes (stoptime.LaneBook's `to_box_s`) less the time the
same road takes at racing pace (`entry_to_box_s`); with no drive in measured yet, half the lane.
"""
from __future__ import annotations

from dataclasses import dataclass

RIVAL_SERVICE_S = 30.0     # assumed time a car in the pit lane now stands in its box
RANGE_SLACK_S = 0.5        # a car this close to where the player comes out could be either side of it
PARKED_S = 120.0           # in the pits this much longer than a stop: parked, not stopping
STANDING_KPH = 5.0         # slower than this in the pit lane: standing in the box
ENTRY_WATCH_S = 2.0        # a car watched on the track for less than this before it is seen in the pit lane
                           # was not seen to drive in (entry_seen)
# How sure the player's own stop cost is, in seconds either way, by where the pit lane's loss came
# from (engineer._pit_times): the range of the place counts a car that close as either side of the
# player. "assumed" is one figure for every track (32 s; Barcelona's lane cost 29 s, and with 31 cars
# inside 72 s every 2.3 s was a place); "seen" is the middle of three or more other cars' visits this
# session, to the whole second; "measured once" is one stop of the player's own, which a slow in-lap
# or out-lap may have stretched; "learnt" is the middle of other cars' drive-throughs and of the
# game's results files, or the stand book's figure (pitbook.py): other cars' boxes, not the player's
# own, so no surer than "measured once". "book" is the one stop of a practice data run for this car
# here (the car book): as sure as "measured once". Two stops that agree ("measured") or the game's
# own figure: 0.
LANE_SE_S = {"assumed": 6.0, "seen": 2.0, "measured once": 2.0, "learnt": 2.0, "book": 2.0}
STAND_SE_ASSUMED_S = 10.0  # ... and the time to stand when it is a flat guess (no pit menu estimate, no plan)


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
    # The range of its next stop, for the range of the place (Field.rejoin): seconds from now until the
    # line at the end of the earliest and the latest lap it could stop at, and the spread of its stand.
    # None: no range (taken as stop_at_s). `unknown`: its next stop is not known (taken to stay out).
    stop_lo_s: float | None = None
    stop_hi_s: float | None = None
    stand_se: float = 0.0
    unknown: bool = False
    # The range is a bound (earlier races here; a tank: a car of the class with no stop known can run no
    # further), not a spread of the stops seen: the place takes its stop at stop_at_s only, and the
    # range is only for lo and hi (Field._ahead_share).
    bound: bool = False
    # Its only stop known is the latest lap its tank reaches, or the latest of the pit book's learnt
    # stint lengths (a bound, `unknown` too): it is left out of the place after the stops (Field.cycle),
    # which would otherwise wait for it to the end of its tank or of that range.
    tank: bool = False


def entry_seen(speed_kph: float, watched_s: float | None = None, standing_kph: float = STANDING_KPH) -> bool:
    """A car on the track in one update is in the pit lane in the next: was it seen to drive in? The
    one test for the three that follow a car into the pits (engineer._note_pit_lane, undercut.Stints,
    pitlog.PitStopTracker), so they agree on which visits are timed from the pit entry.

    No, when it is standing still already (`speed_kph` under `standing_kph`): no car is on the track
    one update and stopped in its box the next. At Barcelona the game resumed a saved race with the
    car in its box and said "not in the pits" for the first update.
    No, when it had been watched on the track for under ENTRY_WATCH_S (`watched_s`: from the first
    update it was seen on the track to the last before this one; None: not timed, so not judged). The
    same start with the car rolling down the lane, part-way to its box or on its way out: one update
    "on track", then "in the pits" at 37 mph. Where it went in is then not known, and charging the
    whole pit lane again from there was the Barcelona fault over again (80 s where 58 s were left).
    Yes otherwise."""
    if speed_kph < standing_kph:
        return False
    return watched_s is None or watched_s >= ENTRY_WATCH_S


def pit_lane_car(*, now_s: float, went_in_s: float, x_in: float, x_now: float, stop_s: float,
                 standing: bool, stood: tuple[float, float] | None = None,
                 stand_s: float = RIVAL_SERVICE_S, after_s: float | None = 0.0,
                 entry_seen: bool = True) -> tuple[float, float | None, bool]:
    """A car in the pit lane now: (x, out_in_s, parked) for Rival. It went in at `went_in_s`
    with `x_in` laps of time done, and a stop costs it `stop_s` in all (pit lane and `stand_s`
    standing). Still `standing` in its box when that time is up, the stop costs at least as long
    as it has taken so far plus `after_s`, the pit lane still to come after the box (None: the
    lane's loss, `stop_s` - `stand_s`, less this car's own drive to its box). Driving out again
    after standing from stood[0] to stood[1], it keeps any time it stood beyond `stand_s`.

    `entry_seen` False (see the module notes): `went_in_s` and `x_in` are when and where it was first
    seen, and `after_s` is the pit lane's loss after the box (a number). The drive in is not charged.
    From then the stop costs `after_s` and the time still to stand: all of `stand_s` when it was
    seen to drive up to its box and stop; half of it when it was first seen standing (how long it
    had stood by then is not known: any part of the stop could be done). Driving out: the time it
    was seen to stand, and `after_s`. Seen moving and never standing (before its box or past it is
    not known): `after_s` and half of `stand_s`. Before, such a car was charged the whole lane and
    the whole stand from the moment it was first seen, as if it had just driven in."""
    since = now_s - went_in_s
    if since > stop_s + PARKED_S:
        return x_now, None, True
    if not entry_seen:
        after = after_s or 0.0
        if not stood:
            cost = after + stand_s / 2.0
        else:
            drove = stood[0] - went_in_s          # seen driving to its box (0: first seen standing in it)
            left = stand_s if drove > 0.0 else stand_s / 2.0
            done = stood[1] - stood[0]
            cost = drove + (max(left, done) if standing else done) + after
        return x_in, cost - since, False
    if after_s is None:
        after_s = max(0.0, (stop_s - stand_s) - (stood[0] - went_in_s)) if stood else 0.0
    if standing:
        cost = max(stop_s, since + after_s)
    elif stood:
        cost = stop_s + max(0.0, (stood[1] - stood[0]) - stand_s)
    else:
        cost = stop_s
    return x_in, cost - since, False


def after_box_unseen(lane_s: float, to_box_s: float | None, entry_to_box_s: float | None = None) -> float:
    """The pit lane's loss from the box on, for a car counted from its box (its pit entry was not
    seen: the module notes): the whole loss less what the drive in loses, which is the time the
    drive in takes (`to_box_s`) less the time the same road takes at racing pace (`entry_to_box_s`;
    None, or longer than the drive in, which cannot be: taken as 0). With no drive in measured,
    half the lane. Worked by hand: a 32 s lane, 21 s from the pit entry to the box over road that
    takes 5 s at racing pace: the drive in loses 16 s, so 16 s are still to lose after the box (the
    32 - 21 = 11 s of a car counted from the pit entry would be 5 s short)."""
    if to_box_s is None:
        return lane_s / 2.0
    raced = entry_to_box_s if entry_to_box_s is not None and 0.0 <= entry_to_box_s <= to_box_s else 0.0
    return max(0.0, lane_s - (to_box_s - raced))


def player_in_pit(*, now_s: float, went_in_s: float, lane_s: float, stand_s: float, standing: bool,
                  stood: tuple[float, float] | None, to_box_s: float | None, entry_seen: bool = True,
                  entry_to_box_s: float | None = None) -> dict:
    """The player's own stop under way, for any stop (planned, locked or not): what it costs in
    all, and `out_in_s` for Field.rejoin (seconds from now until the car is where it went in, as
    it would have been without the stop). `lane_s`: the pit lane's loss; `stand_s`: the time to
    stand still in all (not what is left of it): the game's estimate, latched in the pit lane so a
    figure counting down as the crew works is not counted twice (stoptime.StandClock), else the
    plan's; `stood`: (first, last) session time seen standing.

    The lane is split at the box: the part still to come after it is the loss less the usual drive
    from the pit entry to the box (`to_box_s`, measured from the player's stops; until it is
    measured, this stop's own drive to the box). On the way to the box the stop costs the lane and
    `stand_s` (more if the drive in has taken longer than usual); standing, the time since the pit
    entry, the lane still to come after the box, and what is left of `stand_s` -- never less than
    the lane and the time stood so far; driving out, the same with the standing over. Phases: "to
    the box", "standing", "leaving".

    `entry_seen` False: the car was first seen already in the pit lane, or standing in its box (the
    app was started, or the game resumed a saved race, with the car in its box), so `went_in_s` is
    when it was first seen, not its pit entry, and `stand_s` is what the game says is left from
    then. The drive in is over and was never timed: it is not charged again. From then the stop
    costs only the standing still to come and the lane after the box. The car is counted from where
    it was first seen (its box), so that part of the lane is the whole loss less what the drive in
    loses: `to_box_s` less `entry_to_box_s`, the time the road from the pit entry to the box takes
    at racing pace (None, or longer than the drive in itself, which cannot be: left out). With no
    drive in measured: half the lane.
    At Barcelona the app was started with the car standing in its box, 17 s in the lead of a field
    of 31 all within 72 s: the whole 32 s lane was charged on top of the 48 s to stand (80 s from
    then, "out P26"); the stop cost 58 s from then and the car came out P9. `known` False: seen
    moving in the lane with no standing seen yet: before its box or after it is not known, so
    there is no place to give."""
    since = now_s - went_in_s
    if not entry_seen:
        after = after_box_unseen(lane_s, to_box_s, entry_to_box_s)
        if stood and standing:
            stood_s = stood[1] - stood[0]
            cost, phase = since + after + max(0.0, stand_s - stood_s), "standing"
        elif stood:
            stood_s = stood[1] - stood[0]
            cost, phase = (stood[1] - went_in_s) + after, "leaving"
        else:
            cost, phase = since + after + stand_s, "to the box"
        return {"cost_s": round(cost, 1), "out_in_s": cost - since, "phase": phase, "after_box_s": round(after, 1),
                "stood_s": round(stood[1] - stood[0], 1) if stood else 0.0, "known": bool(stood)}
    if to_box_s is None and stood:
        to_box_s = stood[0] - went_in_s
    after = max(0.0, lane_s - to_box_s) if to_box_s is not None else lane_s / 2.0
    if stood and standing:
        stood_s = stood[1] - stood[0]
        cost, phase = max(lane_s + max(stand_s, stood_s), since + after + max(0.0, stand_s - stood_s)), "standing"
    elif stood:
        stood_s = stood[1] - stood[0]
        cost, phase = max(lane_s + stood_s, (stood[1] - went_in_s) + after), "leaving"
    else:
        cost, phase = max(lane_s + stand_s, since + after + stand_s), "to the box"
    return {"cost_s": round(cost, 1), "out_in_s": cost - since, "phase": phase, "after_box_s": round(after, 1),
            "stood_s": round(stood[1] - stood[0], 1) if stood else 0.0, "known": True}


class Field:
    """The other cars, made once per update; then rejoin() for each stop."""

    def __init__(self, rivals: list[Rival], player_cls: str):
        self.player_cls = player_cls
        self.multi = any(r.cls != player_cls for r in rivals)
        # Plain tuples: this runs for every car and every stop of every plan, ten times a second.
        self._cars = [(r.x, r.pace, r.out_in_s or 0.0, r.parked, r.cls == player_cls, r.stop_at_s, r.stop_s, r)
                      for r in rivals]
        self._worn: dict = {}
        self._fade: dict = {}
        self.own_se_s = 0.0                      # how sure the player's own stop cost is (own_cost_se)
        self.own_lane_se_s = 0.0                 # ... and the pit lane's share of that (Field.rejoin)

    def set_wear(self, worn_by_car: dict | None, fade_by_car: dict | None) -> None:
        """How much slower each car on track laps now than its pace ({car id: s}: its pace laps were
        on a fresher set), and its fade a lap ({car id: s}) from here to its stop: the same terms as
        Field.cycle's `worn_by_car` and `fade_by_car`, for the place the player comes out in (rejoin).
        A car on worn tyres was placed too far ahead at the exit (1.6 to 1.9 s at Barcelona)."""
        self._worn = dict(worn_by_car or {})
        self._fade = dict(fade_by_car or {})

    def _worn_dx(self, rp: float, due_at: float | None, car: "Rival", t_s: float) -> float:
        """Laps of time a car on track loses by `t_s` against its pace on its worn tyres (set_wear),
        up to its stop: as _x_at's `worn`."""
        w = self._worn.get(car.id)
        if not w or car.out_in_s is not None:
            return 0.0
        pre = t_s if due_at is None else min(t_s, due_at)
        if pre <= 0.0:
            return 0.0
        return pre * (1.0 / new_pace(rp + w, self._fade.get(car.id, 0.0), pre) - 1.0 / rp)

    @staticmethod
    def _x_range(rx: float, rp: float, out: float, parked: bool, due_at: float | None, due_s: float,
                 car: "Rival", t_s: float) -> tuple[float, float]:
        """Where one car could be `t_s` from now, earliest and latest (laps of time): its stop as
        early as its range goes with its longest stand, and as late with its shortest (Field.rejoin)."""
        if parked:
            return rx, rx
        nostop = rx + (t_s - out) / rp
        if due_at is None or car.out_in_s is not None:
            return nostop, nostop
        lo_at = due_at if car.stop_lo_s is None else min(due_at, car.stop_lo_s)
        hi_at = due_at if car.stop_hi_s is None else max(due_at, car.stop_hi_s)
        longest, shortest = due_s + car.stand_se, max(0.0, due_s - car.stand_se)
        # A stop begun by then is counted whole: a car still in it is where it stopped less the time
        # it has still to lose (it comes out that much later), as the player's own stop is counted --
        # not at the line, which put a car still standing in its box within a whisker of the player.
        low = nostop - (longest / rp if t_s > lo_at else 0.0)
        high = nostop - (shortest / rp if t_s > hi_at else 0.0)
        return low, high

    @staticmethod
    def _ahead_share(rx: float, rp: float, out: float, parked: bool, due_at: float | None, due_s: float,
                     car: "Rival", t_s: float, x: float) -> float | None:
        """For a car on track whose stop lap is a spread (stop_lo_s to stop_hi_s, a lap or more apart;
        not a bound): the share of those laps (each lap's line, alike) at which a stop leaves it ahead
        of the player at `x`, `t_s` from now, less 1 if it is counted ahead at its middle lap (due_at)
        and 0 if not: what it adds to the place counted at the middle laps. None: nothing to add."""
        if parked or due_at is None or car.bound or car.out_in_s is not None:
            return None
        lo_at = due_at if car.stop_lo_s is None else min(due_at, car.stop_lo_s)
        hi_at = due_at if car.stop_hi_s is None else max(due_at, car.stop_hi_s)
        n = int(round((hi_at - lo_at) / rp)) + 1
        if n < 2:
            return None
        nostop = rx + (t_s - out) / rp

        def ahead(at: float) -> bool:
            got = nostop
            if t_s > at:
                got -= min(due_s, t_s - at) / rp
                if t_s < at + due_s:
                    got -= 1e-6
            return got > x
        share = sum(ahead(lo_at + i * (hi_at - lo_at) / (n - 1)) for i in range(n)) / n
        return share - (1.0 if ahead(due_at) else 0.0)

    def with_stands(self, models: dict, sign: float, due: str | None = None) -> "Field":
        """The same field with every car on track that is due to stop standing `sign` x its stand's
        spread longer (models: {car id: undercut.RivalStop}, its `stand_se`; never less than the pit
        lane), and with `due` "lo" or "hi" stopping at the earliest or the latest lap of its range
        (Rival.stop_lo_s, stop_hi_s). For the range of the place after the stops: the stands seen
        are not all alike (a fuel-only stop is short), and a stop lap is a lap or two either way."""
        out = Field.__new__(Field)
        out.player_cls, out.multi = self.player_cls, self.multi
        out._worn, out._fade, out.own_se_s = self._worn, self._fade, self.own_se_s
        out.own_lane_se_s = self.own_lane_se_s
        rows = []
        for row in self._cars:
            rx, rp, o, parked, same, due_at, due_s, car = row
            m = models.get(car.id)
            if due_at is not None and m is not None and car.out_in_s is None:
                lane = max(0.0, due_s - m.stand_s)
                due_s = max(lane, due_s + sign * m.stand_se)
                if due == "lo" and car.stop_lo_s is not None:
                    due_at = car.stop_lo_s
                elif due == "hi" and car.stop_hi_s is not None:
                    due_at = car.stop_hi_s
            rows.append((rx, rp, o, parked, same, due_at, due_s, car))
        out._cars = rows
        return out

    def rejoin(self, t_s: float, x: float, pace: float, own_se_s: float | None = None) -> dict:
        """The player is back at `x` laps of time, as it would have been without its stops,
        `t_s` seconds from now (negative: that moment has passed, on the way out of the pit
        lane), lapping in `pace`. Returns the place, the class place and the neighbours,
        overall and in class; with the range of places (`lo`, `hi`, `class_lo`, `class_hi`): a car
        is surely ahead or behind only if it is so however early or late in its range it stops,
        and however long it stands (its stand -/+ its spread), RANGE_SLACK_S included; and
        `unknown`, the class's cars counted ahead whose next stop is not known and that a stop
        would put behind (they are taken to stay out).

        `own_se_s` (None: the field's own, set by the engineer; 0 when the lane is measured and the
        stand is the game's): how many seconds either way the player's own stop cost could be out
        (own_cost_se). A car that close to where the player comes out could be either side of it, so
        it widens `lo` and `hi` only; the place itself is not moved. At Barcelona, with the lane
        only assumed, "Out P26" was said flat with a car every 2.3 s around it.

        The pit lane's share of it (the field's `own_lane_se_s`, set by the engineer) is left out for
        a car on track whose own stop is over by then however late in its range it stops and however
        long it stands: its stop is charged the same pit lane loss as the player's, so if the lane is
        really 3 s shorter both are 3 s earlier and their order is the same. Only the rest (a guessed
        stand, where the box is) widens the range for it. A car that stays out, is in the lane now or
        could still be in its stop gets the whole figure. Without this, ten cars due in a lap before
        the player and out again before it, at a track where the lane is not measured yet (a first
        round of stops), read "P3 to P9" for an error that moves them all alike."""
        own = max(0.0, self.own_se_s if own_se_s is None else own_se_s)
        lane = min(own, max(0.0, self.own_lane_se_s))
        rest = own if not lane else max(0.0, own * own - lane * lane) ** 0.5
        place = cplace = 1
        sure = c_sure = maybe = c_maybe = unknown = 0
        expect = c_expect = 0.0
        ahead = behind = c_ahead = c_behind = None          # (x at t_s, car)
        for rx, rp, out, parked, same, due_at, due_s, car in self._cars:
            if not parked:
                rx += self._worn_dx(rp, due_at, car, t_s)
            lo_x, hi_x = self._x_range(rx, rp, out, parked, due_at, due_s, car, t_s)
            se = own
            if lane and due_at is not None and not parked and car.out_in_s is None:
                hi_at = due_at if car.stop_hi_s is None else max(due_at, car.stop_hi_s)
                if t_s > hi_at + due_s + car.stand_se:
                    se = rest                    # its stop is over by then: the lane's error is in both
            slack = (RANGE_SLACK_S + se) / rp
            if lo_x - slack > x:
                sure += 1
                c_sure += 1 if same else 0
            elif hi_x + slack > x:
                maybe += 1
                c_maybe += 1 if same else 0
            share = self._ahead_share(rx, rp, out, parked, due_at, due_s, car, t_s, x)
            if share is not None:
                expect += share
                c_expect += share if same else 0.0
            if not parked:
                # A car still in the pit lane at t_s (t_s < out) is that much further behind where
                # it went in: the time it has still to lose, as the player's own stop is counted.
                rx += (t_s - out) / rp
                if due_at is not None and t_s > due_at:
                    rx -= min(due_s, t_s - due_at) / rp       # its own stop, due before then
                    if t_s < due_at + due_s:
                        # Still in that stop when the player comes out at the same line: behind.
                        rx -= 1e-6
            if rx > x:
                place += 1
                if ahead is None or rx < ahead[0]:
                    ahead = (rx, car)
                if same:
                    cplace += 1
                    if c_ahead is None or rx < c_ahead[0]:
                        c_ahead = (rx, car)
                if same and car.unknown and rx - (due_s or 0.0) / rp < x:
                    unknown += 1
            else:
                if behind is None or rx > behind[0]:
                    behind = (rx, car)
                if same and (c_behind is None or rx > c_behind[0]):
                    c_behind = (rx, car)
        # A car whose stop lap is a spread (a lap or more either way: its stints, the class's, earlier
        # races) counts by its share of those laps that leave it ahead: the place is the expected
        # one, not the one at the middle lap alone (expect: the cars counted so, against the count).
        if expect:
            place = max(1 + sure, min(1 + sure + maybe, int(place + expect + 0.5)))
            cplace = max(1 + c_sure, min(1 + c_sure + c_maybe, int(cplace + c_expect + 0.5)))
        return {
            "place": place, "class_place": cplace,
            "lo": min(place, 1 + sure), "hi": max(place, 1 + sure + maybe),
            "class_lo": min(cplace, 1 + c_sure), "class_hi": max(cplace, 1 + c_sure + c_maybe),
            "unknown": unknown,
            "ahead": _side(ahead, x, pace, True), "behind": _side(behind, x, pace, False),
            "class_ahead": _side(c_ahead, x, pace, True), "class_behind": _side(c_behind, x, pace, False),
        }

    def _x_at(self, row: tuple, t_s: float, fresh_s: float | dict = 0.0, fade: float | dict = 0.0,
              worn: dict | None = None) -> float:
        """Where one car is `t_s` from now, in laps of time, its own stops counted (as rejoin).
        `fresh_s`: once out of a stop it laps that much quicker (new tyres against the worn ones its
        pace was measured on), and `fade` a lap slower for each lap on them (the new set wears too);
        a dict gives each car's own ({car id: s}; a car not in it: 0). `worn` ({car id: s}): it laps
        that much slower now than its pace (its laps were on a fresher set), and `fade` a lap slower
        again for each lap until its stop (a car that stops late is not as quick to its stop as its
        last five laps)."""
        rx, rp, out, parked, _same, due_at, due_s, car = row
        if isinstance(fresh_s, dict):
            fresh_s = fresh_s.get(car.id, 0.0)
        if isinstance(fade, dict):
            fade = fade.get(car.id, 0.0)
        if parked:
            return rx
        if worn is not None and car.out_in_s is None and car.id in worn:
            pre = t_s if due_at is None else min(t_s, due_at)
            if pre > 0.0:
                rx += pre * (1.0 / new_pace(rp + worn[car.id], fade, pre) - 1.0 / rp)
        rx += (t_s - out) / rp
        done = None
        if car.out_in_s is not None:
            done = out
        elif due_at is not None and t_s > due_at:
            rx -= min(due_s, t_s - due_at) / rp
            if t_s < due_at + due_s:
                rx -= 1e-6
            done = due_at + due_s
        if fresh_s and done is not None and t_s > done and rp > fresh_s:
            rx += (t_s - done) * (1.0 / new_pace(rp - fresh_s, fade, t_s - done) - 1.0 / rp)
        return rx

    def ahead_of(self, car_id: int, t_s: float, x: float, fresh_s: float | dict = 0.0,
                 fade: float | dict = 0.0, worn: dict | None = None) -> bool | None:
        """Whether car `car_id` is ahead of the player at `x` laps of time, `t_s` from now (its own
        stop counted as in rejoin). None when the car is not in the field."""
        for row in self._cars:
            if row[7].id == car_id:
                return self._x_at(row, t_s, fresh_s, fade, worn) > x
        return None

    def places_at(self, t_s: float, x: float, fresh_s: float | dict = 0.0, fade: float | dict = 0.0,
                  worn: dict | None = None) -> dict:
        """The place and class place of the player at `x` laps of time, `t_s` from now, with every
        car that is out of its stop by then lapping `fresh_s` quicker since (as _x_at): for the
        undercut's place once its target has stopped, when the cars on new tyres are quicker."""
        place = cplace = 1
        unknown = c_unknown = 0
        for row in self._cars:
            rx = self._x_at(row, t_s, fresh_s, fade, worn)
            if rx > x:
                place += 1
                cplace += 1 if row[4] else 0
                car = row[7]
                if car.unknown and rx - row[6] / row[1] < x:
                    # Its next stop is not known (taken to stay out): a stop would put it behind.
                    unknown += 1
                    c_unknown += 1 if row[4] else 0
        return {"place": place, "class_place": cplace, "unknown": unknown, "class_unknown": c_unknown}

    def stop_done_s(self, car_id: int) -> float | None:
        """Seconds from now until car `car_id` is out of the stop it is due to make (on track and
        due), or of the one it is making (in the pit lane now); None when neither is known."""
        for rx, rp, out, parked, same, due_at, due_s, car in self._cars:
            if car.id != car_id or parked:
                continue
            if car.out_in_s is not None:
                return max(0.0, out)
            return None if due_at is None else due_at + due_s
        return None

    def cycle(self, t_s: float, x: float, pace: float, until_s: float | None, fresh_s: float = 0.0,
              cold_s: float = 0.0, include: tuple = (), fresh_by_car: dict | None = None,
              fade_s: float = 0.0, fade_by_car: dict | None = None, worn_by_car: dict | None = None,
              worn_s: float = 0.0) -> dict | None:
        """The place once the cars counted ahead of the player when it comes out (`t_s`, at `x`,
        lapping in `pace`) and due to stop before `until_s` (the player's next stop; None: any) have
        made those stops, and any car in `include` (ids) too: the class's cars with more than one
        class, else all. With `fresh_s`, the player (from its own stop, less `cold_s` on the out-lap)
        laps that much quicker (below 0: slower, a stop that kept its worn tyres and took on weight),
        `fade_s` a lap slower for each lap since; and every other car out of its stop by its own
        figures in `fresh_by_car` and `fade_by_car` ({car id: s}; else `fresh_s`) (places_at).
        `worn_by_car`: how much slower each car laps now than its pace, and slower by its fade each
        lap to its stop (_x_at); `worn_s`, the time the player loses the same way before its own
        stop (`t_s` is that much later). An estimate: their stops are the rival-stop model's
        (undercut.py). None when no such car is still to stop."""
        t_s += worn_s
        later = []
        for row in self._cars:
            rx, rp, out, parked, same, due_at, due_s, car = row
            if parked or (self.multi and not same and car.id not in include) or (car.tank and car.id not in include):
                # (A car whose only stop known is its tank's last lap: when it stops is not known, and
                # "about P2 after the stops" at the end of the tanks was heard as after this round of
                # stops, run in P7.)
                continue
            done = max(0.0, out) if car.out_in_s is not None else None if due_at is None else due_at + due_s
            if done is None or done <= t_s:
                continue
            if car.id in include or ((until_s is None or due_at is None or due_at < until_s)
                                     and self._x_at(row, t_s) > x):
                later.append((done, car))
        if not later:
            return None
        done = max(t for t, _ in later) + 0.5
        span = max(0.0, done - t_s - cold_s)
        quick = new_pace(max(0.5 * pace, pace - fresh_s), fade_s, span)
        got = self.places_at(done, x + span / quick, fresh_by_car if fresh_by_car is not None else fresh_s,
                             fade_by_car if fade_by_car is not None else fade_s, worn_by_car)
        return {"place": got["place"], "class_place": got["class_place"], "t_s": round(done, 1),
                "unknown": got["unknown"], "class_unknown": got["class_unknown"],
                "cars": [c.number for _, c in sorted(later, key=lambda z: z[0])], "estimate": True}


def own_cost_se(lane_from: str | None, stand_from: str | None = None, split_s: float = 0.0) -> float:
    """How many seconds either way the player's own stop cost could be out, for the range of the
    place (Field.rejoin's `own_se_s`): from where the pit lane's loss came from (LANE_SE_S: 6 s
    assumed, 2 s seen in other cars' visits, measured once or learnt from past races, 0 measured or
    the game's), the time to stand when it is a flat guess (`stand_from` "assumed":
    STAND_SE_ASSUMED_S; the game's pit
    menu estimate and the plan's own sums: 0), and `split_s`, how unsure the share of the lane
    after the box is when the pit entry was not seen and no drive to the box has been measured (a
    quarter of the lane: the box could be near either end of it). They are separate guesses, so
    they add as squares. 0.0 with the lane measured (or the game's) and the stand from the game or
    the plan: nothing changes then."""
    parts = (LANE_SE_S.get(lane_from or "", 0.0), STAND_SE_ASSUMED_S if stand_from == "assumed" else 0.0,
             max(0.0, split_s))
    return round(sum(p * p for p in parts) ** 0.5, 1)


def place_phrase(r: dict | None, multi_class: bool, lead: str) -> str:
    """Where the car comes out, in the words the calls and the offers use (`lead`: "Rejoin", "Out"):
    "Rejoin P7" when every car is surely ahead or behind; "Rejoin about P7" when one car could be
    either side; "Rejoin P6 to P9" when more could (cars stopping about the same time as the player,
    their stops a lap either way or their stands not all alike: Field.rejoin's range); and "... if
    the cars ahead stay out" when cars of the class counted ahead have no stop known yet (none seen
    this race, no earlier races here): their stops would put them behind. '' when not known."""
    if not r or r.get("place") is None:
        return ""
    mid = r.get("class_place") if multi_class else r.get("place")
    lo, hi = (r.get("class_lo"), r.get("class_hi")) if multi_class else (r.get("lo"), r.get("hi"))
    lo, hi = (mid if lo is None else lo), (mid if hi is None else hi)
    tail = " in class" if multi_class else ""
    if hi - lo >= 2:
        words = f"{lead} P{lo} to P{hi}{tail}"
    elif hi > lo:
        words = f"{lead} about P{mid}{tail}"
    else:
        words = f"{lead} P{mid}{tail}"
    if r.get("unknown"):
        words += " if the cars ahead stay out"
    return words


def after_phrase(after: dict | None, multi_class: bool) -> str:
    """The place once the cars ahead have stopped (Field.cycle, with the range of their stands), as
    an estimate: "about P4 after the stops", or "P3 to P6 after the stops" when the range is two
    places or more (the class place with more than one class: the words before it say "in
    class"); '' when not known."""
    if not after or after.get("place") is None:
        return ""
    mid = after.get("class_place") if multi_class else after.get("place")
    lo, hi = (after.get("class_lo"), after.get("class_hi")) if multi_class else (after.get("lo"), after.get("hi"))
    if lo is None or hi is None or hi - lo <= 1:
        return f"about P{mid} after the stops"
    return f"P{lo} to P{hi} after the stops"


def new_pace(p0: float, fade: float, span_s: float) -> float:
    """The mean lap time over `span_s` seconds on a set that laps in `p0` now and `fade` a lap
    slower for each lap on it: p0 + fade x half the laps run."""
    if not fade or span_s <= 0.0:
        return p0
    return p0 + fade * (span_s / p0) / 2.0


def _side(found: tuple[float, Rival] | None, x: float, pace: float, ahead: bool) -> dict | None:
    if found is None:
        return None
    rx, car = found
    # The chasing car's pace: the player's for the car ahead, the other car's for the car behind.
    gap = (rx - x) * pace if ahead else (x - rx) * car.pace
    return {"id": car.id, "number": car.number, "cls": car.cls, "gap_s": round(gap, 1)}
