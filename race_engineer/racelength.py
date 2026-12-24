"""How many laps the player's race will run, held steady.

The rule the game applies: a timed race ends when the LEADER first crosses the
line after the clock runs out, and every other car finishes the next time it
crosses the line after that. A race with a lap limit ends the same way when the
leader completes the last lap. So the player's race length depends on where
the leader will be when the clock hits zero, not only on the player.

The answer is a whole number of laps for the player's race (completed + still
to do). Near a boundary (will the line come up just before the clock runs out,
or just after?) the honest answer is "could be either", so the number is held:

- it goes UP as soon as the extra lap is within the band of possible. Planning
  fuel for one lap too many costs a little time; one lap too few ends the race;
- it comes back DOWN only when the extra lap is ruled out by twice the band,
  and has stayed ruled out for a few seconds, so it cannot flick between two
  answers on small changes in the lap time (or for the instant between one
  car crossing the line and the next, when one lap time is new and the other old);
- it is one number for the whole race, the last lap included, so there is no
  stale count left over from the lap before;
- "could be either" is ONE lap of doubt, not two. For a car that is not the
  leader there are two close calls (the leader against the clock, the car
  against the leader's flag). Each is tried on its own; giving both of them a
  lap at once showed a lapped car two laps more than it would run, enough to
  call a stop nobody needed.

The band is 0.08 of a lap, but never more than 2% of the time still to run:
lap after lap the forecast error adds up, close to the end it is small.

`most` is the most laps the race can still run: the forecast with twice the
band (the margin a lower count must clear), never fewer than the held count.
The radio's quiet end of a race goes by it, so in a timed race the last laps
begin only once even that says so.

iRacing's white-flag rule (`white_rule`, a source that sends the white flag):
a timed race ends at the leader's first crossing after the WHITE flag, and
iRacing shows the white flag at a crossing from the leader's predicted lap,
so the race can run a lap past the first crossing after the clock (CrewChief
V4's notes, which add 10 s for it; the rule is not published). So with it:

- the leader is never taken to have finished because the clock ran out: the
  lap the leader is on is the last only once the white flag has been shown,
  and until then at least one more lap follows it;
- the clock is given WHITE_EXTRA_S more in the banded forecasts (the held
  count and `most`, not `plain`), so the extra lap is in the fuel and the
  laps left as soon as it could come;
- once the white flag is out the leader's laps at the flag (`end_laps`) are
  a fact, as a lap limit is: the clock no longer counts (iRacing may set it
  going again at the white flag), and a lower count is taken at once.

A source that does not send the white flag (Le Mans Ultimate, the simulator)
is as before.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

BAND_LAPS = 0.08       # how close to a lap boundary counts as "could be either"
BAND_OF_TIME = 0.02    # ...capped at this share of the time still to run
DOWN_AFTER_S = 5.0     # how long a lower count must stand before it is taken
WHITE_EXTRA_S = 10.0   # iRacing's white-flag rule: this much more clock in the banded forecasts (CrewChief V4's 10 s)


@dataclass
class Runner:
    laps: int          # laps completed
    to_line_s: float   # seconds until it next crosses the line
    lap_s: float       # its lap time from there on


def _slack(lap_s: float, horizon_s: float, bands: float) -> float:
    return bands * min(BAND_LAPS * lap_s, BAND_OF_TIME * max(0.0, horizon_s))


def _laps_after(car: Runner, by_s: float) -> int:
    """Whole laps the car still does after the one it is on, to first cross the line
    `by_s` seconds from now or later."""
    if car.to_line_s >= by_s:
        return 0
    return math.ceil((by_s - car.to_line_s) / car.lap_s)


class RaceLength:
    def __init__(self):
        self.total: int | None = None            # the held answer: laps in the player's race
        self.plain: int | None = None            # the forecast with no band, for checking against
        self._at_zero: tuple | None = None       # who led and on which lap when the clock ran out
        self._flag_out = False                   # the leader has taken the chequered flag
        self._clock_seen = False                 # the clock has been seen with time on it
        self._lower_since: float | None = None   # when a lower count was first on the cards
        self._white = False                      # the race ends by iRacing's white-flag rule (update's white_rule)
        # The clock, not a lap limit, is what ends the race on the latest forecast (True for a race
        # with a clock and no lap limit; False with no clock, or a lap limit the leader reaches first).
        self.clock_binds: bool | None = None
        # The most laps the player's race can still run: the forecast with twice the band of doubt
        # (the margin a lower count must clear to be taken), never fewer than `total`; once the leader
        # has the flag, `total` itself. A lap race the lap limit ends is exact either way. The quiet
        # end of a race (radio.end_laps) goes by it: within the last laps only once even this says so.
        self.most: int | None = None

    @property
    def flag_out(self) -> bool:
        """The leader has taken the flag by this reckoning: `total` is now a fact."""
        return self._flag_out

    @property
    def clock_seen(self) -> bool:
        """The race has (or had) a clock: it has been seen with time on it."""
        return self._clock_seen

    def update(self, *, time_left_s: float | None, me: Runner, leader: Runner | None = None,
               leader_id=None, max_laps: int | None = None, now_s: float | None = None,
               white_rule: bool = False, end_laps: int | None = None) -> int | None:
        """`leader` is None when the player leads. `time_left_s` is None for a race with no
        clock; `max_laps` is the lap limit if there is one. `now_s` is the session time, for
        holding a lower count back a few seconds (without it, it is taken at once).
        `white_rule`: the race ends by iRacing's white-flag rule (see the top of the file);
        `end_laps`: with it, the leader's laps at the flag once the white flag is out (None before).
        Returns the held total."""
        self._white = bool(white_rule)
        known_end = bool(white_rule) and end_laps is not None and end_laps > 0
        if known_end:
            # The white flag is out: the leader's last lap is a fact, the clock no longer counts.
            max_laps = int(end_laps) if not max_laps else min(int(max_laps), int(end_laps))
        # A clock that has run out stays run out, though a source may stop sending it once
        # it has: in a race with a lap limit as well, forgetting it put the total up to the
        # lap limit for the last few seconds of the last lap.
        if time_left_s is not None and time_left_s > 0:
            self._clock_seen = True
        elif time_left_s is None and self._clock_seen:
            time_left_s = 0.0
        if time_left_s is None and not max_laps:
            return self.total
        if known_end:
            time_left_s = None
        lead = leader or me
        self.clock_binds = time_left_s is not None and (
            not max_laps or _laps_after(lead, time_left_s) < max(0, max_laps - lead.laps - 1))
        if not self._flag_out and self._leader_finished(time_left_s, leader or me, leader_id, max_laps):
            # From here it is a fact, not a forecast: the leader is done, and everyone
            # else finishes at the next crossing of the line.
            self._flag_out = True
            self.total = self.plain = me.laps if leader is None else me.laps + 1
        if self._flag_out:
            self.most = self.total
            return self.total
        self.plain = self._forecast(time_left_s, me, leader, max_laps, 0.0)
        likely = self._forecast(time_left_s, me, leader, max_laps, 1.0)
        wide = self._forecast(time_left_s, me, leader, max_laps, 2.0)
        if self.total is None or likely > self.total:
            self.total, self._lower_since = likely, None
            self.most = max(self.total, wide)
            return self.total
        lower = min(self.total, wide)
        if lower == self.total:
            self._lower_since = None
        elif now_s is None or known_end:
            self.total = lower
        else:
            if self._lower_since is None or now_s < self._lower_since:
                self._lower_since = now_s
            if now_s - self._lower_since >= DOWN_AFTER_S:
                self.total, self._lower_since = lower, None
        self.most = max(self.total, wide)
        return self.total

    def _leader_finished(self, time_left_s: float | None, lead: Runner, leader_id, max_laps: int | None) -> bool:
        if max_laps and lead.laps >= max_laps:
            return True
        if time_left_s is None or time_left_s > 0 or self._white:
            return False                         # (iRacing's white-flag rule: never from the clock)
        if self._at_zero is None or self._at_zero[0] != leader_id:
            self._at_zero = (leader_id, lead.laps)
        return lead.laps > self._at_zero[1]      # crossed the line since the clock ran out

    def _forecast(self, time_left_s: float | None, me: Runner, leader: Runner | None,
                  max_laps: int | None, bands: float) -> int:
        """The player's race length if a "too close to call" within `bands` bands goes the
        way of one more lap: the leader's against the clock, or the player's against the
        leader's flag, whichever gives more. Not both at once (see the top of the file).
        By iRacing's white-flag rule the clock has WHITE_EXTRA_S more in a banded forecast, and the
        leader's lap is never the last by the clock (the white flag says so: update's end_laps)."""
        lead = leader or me
        white = self._white

        def laps(lead_bands: float, my_bands: float) -> int:
            after = None if not max_laps else max(0, max_laps - lead.laps - 1)   # by the lap limit
            if time_left_s is not None:
                extra = WHITE_EXTRA_S if white and lead_bands else 0.0
                by_clock = _laps_after(lead, time_left_s + extra + _slack(lead.lap_s, time_left_s, lead_bands))
                if white:
                    by_clock = max(1, by_clock)  # no white flag yet: a lap follows this one
                after = by_clock if after is None else min(after, by_clock)
            if leader is None:
                return me.laps + 1 + after
            flag_s = leader.to_line_s + after * leader.lap_s      # when the leader takes the flag
            mine = me.laps + 1 + _laps_after(me, flag_s + _slack(me.lap_s, flag_s, my_bands))
            # Nobody finishes with more laps than the leader: a car that would get to the
            # line first on the leader's lap would be the leader.
            return max(me.laps + 1, min(mine, leader.laps + 1 + after))

        if leader is None or not bands:
            return laps(bands, 0.0)
        return max(laps(bands, 0.0), laps(0.0, bands))
