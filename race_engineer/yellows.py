"""Local yellows ahead: "Yellow in sector two." as the sector the car is in, or the next one, goes yellow.

Le Mans Ultimate has local yellows only: no safety car and no working full-course yellow (lmu_source.py).
Its sector flags (ScoringInfoV01.mSectorFlag, `yellow_sectors`) light a sector with a car stopped or
crawling in it. Up to 0.7.5 they only marked laps (a lap with a yellow in it is not one to measure the
pit lane against) and lit the sector on Main; nothing was said. The idea of calling them comes from
CrewChief V4 (MIT licence: its LMU mapper reads the sector flags in the green phase, and its flags
event names a sector that goes yellow when it is the one the car is in or the next one, not when it is
behind). The rules and the code here are this app's own:

- A sector is "ahead" when the car is in it or it is the next one (sector three's next is sector one).
  The sector the car is in is the game's own sector number for the car where the source gives one
  (Le Mans Ultimate's mSector, extra["player_sector"]: the number the sector ends are learnt by,
  read live), the same sectors as the flags. Without one (the simulator) it comes from the sector
  times of the lap in progress (`cur_sectors`: sector 1 done, sector 2 done), which in Le Mans
  Ultimate are not yet seen live as the game clears them for a new lap.
- A sector ahead that is lit is said once on its way up: "Yellow in sector two." It is said again only
  on a later lap, when the car comes up to it again and it is still lit (or lit again): at most once a
  lap for each sector, and never twice within REPEAT_S (a sector line crossed as the lap count moves on
  is not a new lap). Two sectors ahead lit at once are one call: "Yellow in sectors two and three."
- All three lit at once (game phase 6: the message the game can show after a big pile-up, which slows
  nobody) is "Yellow in all three sectors.", at most once a lap, and while all three stay lit nothing
  is said sector by sector. Never "full course yellow": there is no such thing in this game.
- Nothing when the sector clears ("Clear" is not needed: the light on Main goes out).
- Never in the pit lane, never with the car not driven live (at the monitor, the AI driving), never
  before the race is under way (the formation lap, the first seconds after the green: no_racing), and
  nothing after the flag (pitcalls.py makes no calls then).
- The player's own stop: with the car nearly stopped on the track (under SLOW_KPH: a spin, an off)
  nothing is said, and the sector it stopped in, lit then or within OWN_S of the car getting going
  again (the game may light it a moment after the car has driven off), is taken as lit by the car
  itself and is not said on this lap. Another sector lit then is said once the car is going again.
- Only in a game whose yellows are all local (Le Mans Ultimate, the simulator: extra
  ["full_course_yellow"] None). iRacing has a pace car and full-course cautions, and its
  yellow_sectors are the driver's own flag (the sector the car is in) or the caution, all three:
  none of the above is said there.

iRacing gives no place for a local yellow (only the driver's own flag, shown near the incident), so
there the yellow ahead is worked out from the cars, as CrewChief V4 does with its "improvised incident
calling" (a car stopped ahead within 1000 m, not on ovals, not under a caution) and its reading of
CarIdxTrackSurface (a car not on the track is off the road). The rules and the code are this app's own
(CarsOffAhead, OffAheadWatch):

- A car off the track: CarSnap.off_track True (iRacing's CarIdxTrackSurface OffTrack, as read in
  that update) and slower than OFF_SLOW_KPH (37 mph, 60 km/h: a car running wide at
  speed is not an incident), both for OFF_HOLD_S without a break. Never the player's own car, a car in
  the pit lane or its garage, out of the race, on the approach to the pits, or out of the pit lane less
  than OFF_OUT_OF_PITS_S ago.
- Said once, as it comes within OFF_FAR_M (1000 m) ahead on the road (no more than half a lap), while
  it is still beyond hazards.AHEAD_M (400 m: nearer, the stopped or slow car call says it):
      "Yellow in sector two, car off the track."      "Yellow in sector two, two cars off the track."
  (the sector of the nearest, from the session's sector ends; "Yellow ahead, car off the track."
  without them). A car is said once for each off: again only once it has been back on the track (or
  in the pits) for OFF_BACK_S and goes off again, and never within OFF_REPEAT_S of the last time. A car
  parked off the track lap after lap is said once.
- Never in the pit lane, with the car not driven live, before the race is under way (no_racing), with
  the player slower than OFF_MIN_PLAYER_KPH (its own off), with most of the field slow at once (a
  grid, a stopped session), under a full-course caution (the field is slowed), on an oval (extra
  ["oval"]: CrewChief keeps it off there too), in Lone Qualify (the other cars are on their own track),
  or once the flag is out. A car off the track while nothing may be said counts as said (no burst of
  calls after).
- Only for iRacing (a game with full-course cautions and per-car track surfaces: extra
  ["full_course_yellow"] True or False): Le Mans Ultimate and the simulator are as above.

A yellow is news, never a reason to pit: nothing here touches the plans, the stop or the box calls
(a local yellow slows nobody but the cars passing it, so a stop under one costs what it always does).
The call is urgent (it goes ahead of the info calls, like a pit call) and short, and is dropped
rather than said late (voice.LIVE_STALE_S). Standard library only. NOT YET SEEN LIVE: the call.
"""
from __future__ import annotations

import math

from .hazards import AHEAD_M as OFF_NEAR_M   # nearer than this, the stopped or slow car call (hazards.py) says it

SLOW_KPH = 30.0       # the player's car slower than this on the track: nearly stopped (a spin, an off)
REPEAT_S = 20.0       # a sector (or "all three") is never said twice within this many seconds of session time
OWN_S = 10.0          # a sector lit this soon after the car was nearly stopped in it: lit by the car itself

SECTOR_WORDS = ("one", "two", "three")
ALL_WORDS = "Yellow in all three sectors."

# iRacing: a car off the track ahead (CarsOffAhead, OffAheadWatch)
OFF_FAR_M = 1000.0           # a car off the track this far ahead on the road at most (CrewChief's distance)
OFF_HOLD_S = 1.0             # off the track and slow this long without a break before it counts
OFF_SLOW_KPH = 60.0          # slower than this off the track: an incident, not a car running wide (37 mph)
OFF_BACK_S = 5.0             # back on the track (or in the pits) this long: its next off is a new one
OFF_REPEAT_S = 60.0          # the same car never said again within this
OFF_OUT_OF_PITS_S = 10.0     # a car out of the pit lane this recently is never counted (the pit exit road)
OFF_MIN_PLAYER_KPH = 50.0    # the player slower than this: nothing said (its own off, a crawl)
OFF_FIELD_SLOW_KPH = 60.0    # most of the field under this at once: a grid or a stopped session
COUNT_WORDS = {2: "two", 3: "three", 4: "four"}


def words(sectors: list[int]) -> str:
    """The call for the sectors (1-based, in the order the car comes to them): "Yellow in sector two.",
    "Yellow in sectors two and three."."""
    names = [SECTOR_WORDS[s - 1] for s in sectors]
    if len(names) == 1:
        return f"Yellow in sector {names[0]}."
    return f"Yellow in sectors {' and '.join(names)}."


def yellow_state(yellow_sectors, cur_sectors, laps: int, in_pit: bool, speed_kph, *,
                 local_only: bool, live: bool, racing: bool, game_sector=None) -> dict | None:
    """state["yellow_ahead"]: {"sector": the sector the car is in (1-3), "lit": the sectors lit (1-based),
    "ahead": those of them the car is in or comes to next (in that order), "lap": the laps the car has
    done, "slow": the car nearly stopped on the track, "watch": calls may be made (a game with local
    yellows only, the car driven live, the race under way, not in the pit lane)}. None when the source
    gives no sector flags. `game_sector`: the game's own sector number for the car, 1-3
    (extra["player_sector"]); without one the sector comes from `cur_sectors`."""
    ys = list(yellow_sectors or [])
    if len(ys) != 3:
        return None
    if game_sector in (1, 2, 3) and not isinstance(game_sector, bool):
        cur = game_sector - 1
    else:
        cur = min(2, len(cur_sectors or ()))
    nxt = (cur + 1) % 3
    lit = [i + 1 for i in range(3) if ys[i]]
    ahead = [i + 1 for i in (cur, nxt) if ys[i]]
    speed = speed_kph if isinstance(speed_kph, (int, float)) and not isinstance(speed_kph, bool) else None
    return {"sector": cur + 1, "lit": lit, "ahead": ahead, "lap": max(0, int(laps or 0)),
            "slow": bool(not in_pit and speed is not None and speed < SLOW_KPH),
            "watch": bool(local_only and live and racing and not in_pit)}


class YellowWatch:
    """The calls, from one update to the next (see the module notes). update() gives the words due now,
    or None."""

    def __init__(self) -> None:
        self._said: set[tuple[int, int]] = set()   # (lap the car passes it on, sector 1-3) already said
        self._all_at: int | None = None            # where "all three" was last said, in sectors driven
        self._last: dict[int, float] = {}          # sector 1-3 (0: "all three") -> session time last said
        self._stopped: tuple[float, int, int] | None = None   # (session time, sector, laps) last nearly stopped

    @staticmethod
    def _approach(sector: int, here: int, laps: int) -> int:
        """The lap (in laps done) on which the car next passes `sector` (1-3), from sector `here`."""
        return laps if sector >= here else laps + 1

    def _claim(self, sectors, here: int, laps: int) -> None:
        for s in sectors:
            self._said.add((self._approach(s, here, laps), s))
        if len(self._said) > 12:                   # only the last lap or two matter
            self._said = {k for k in self._said if k[0] >= laps - 1}

    def _recent(self, key: int, now: float) -> bool:
        last = self._last.get(key)
        return last is not None and 0.0 <= now - last < REPEAT_S   # (a clock gone back: a new session)

    def update(self, now: float, ys: dict | None) -> str | None:
        """`now`: session time; `ys`: state["yellow_ahead"] (yellow_state), None when the game gives no
        sector flags."""
        if not ys:
            return None
        here, laps, lit = ys["sector"], ys["lap"], ys.get("lit") or []
        if ys.get("slow"):                         # (noted with no calls due too: a spin in the first seconds)
            self._stopped = (now, here, laps)
        if not ys.get("watch") or ys.get("slow"):  # nearly stopped: nothing said until going again
            return None
        if self._stopped is not None:
            at, s, lap = self._stopped
            if 0.0 <= now - at < OWN_S:
                if s in lit:                       # lit by the car's own stop, most likely (now, or a moment
                    self._claim([s], s, lap)       # after it got going): not said on this lap
            else:
                self._stopped = None
        if len(lit) == 3:
            at = laps * 3 + here - 1
            if (self._all_at is None or at - self._all_at >= 3 or at < self._all_at) and not self._recent(0, now):
                self._all_at = at
                self._claim(lit, here, laps)
                for k in (0, 1, 2, 3):
                    self._last[k] = now
                return ALL_WORDS
            return None
        due = [s for s in ys.get("ahead") or []
               if (self._approach(s, here, laps), s) not in self._said and not self._recent(s, now)]
        if not due:
            return None
        self._claim(due, here, laps)
        for s in due:
            self._last[s] = now
        return words(due)


def _num(x) -> float | None:
    return float(x) if isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) else None


def sector_of(frac, ends) -> int | None:
    """The sector (1-3) a lap fraction is in, from the session's sector ends ([end of sector 1, end of
    sector 2] as lap fractions, extra["sector_ends"]); None without them."""
    f = _num(frac)
    if f is None or not isinstance(ends, (list, tuple)) or len(ends) != 2:
        return None
    b1, b2 = _num(ends[0]), _num(ends[1])
    if b1 is None or b2 is None or not 0.0 < b1 < b2 < 1.0:
        return None
    return 1 if f < b1 else 2 if f < b2 else 3


def off_words(cars: list[dict]) -> str:
    """The call for cars off the track ahead (nearest first): "Yellow in sector two, car off the track.",
    "Yellow in sector two, two cars off the track.", "Yellow ahead, car off the track." (no sector)."""
    sector = cars[0].get("sector") if cars else None
    head = f"Yellow in sector {SECTOR_WORDS[sector - 1]}" if sector in (1, 2, 3) and not isinstance(sector, bool) \
        else "Yellow ahead"
    n = len(cars)
    what = "car off the track" if n <= 1 else f"{COUNT_WORDS[n]} cars off the track" if n in COUNT_WORDS \
        else "cars off the track"
    return f"{head}, {what}."


def off_phrases() -> tuple[str, ...]:
    """Every call off_words can make, for the voice to make beforehand (voice.Speaker.precache): it is
    said at once or not at all."""
    return tuple(off_words([{"sector": sector}] * n) for sector in (None, 1, 2, 3) for n in (1, 2, 3, 4, 5))


class CarsOffAhead:
    """iRacing: the other cars off the track on the road ahead (see the module notes). update() gives
    state["off_ahead"], or None for a game without full-course cautions (Le Mans Ultimate, the simulator)."""

    def __init__(self) -> None:
        self._off_since: dict[int, float] = {}   # car id -> off the track and slow since
        self._episode: dict[int, float] = {}     # car id -> when its present off began (kept until back OFF_BACK_S)
        self._back_since: dict[int, float] = {}  # car id -> back on the track since (its off still kept)
        self._pit_at: dict[int, float] = {}      # car id -> last seen in the pit lane or its garage
        self._last_t: float | None = None

    def update(self, snap, *, live: bool = True, fcy: bool = False) -> dict | None:
        extra = snap.extra or {}
        if not isinstance(extra.get("full_course_yellow"), bool):
            return None                          # local yellows only: the sector flags say it (YellowWatch)
        now = snap.elapsed_s
        if self._last_t is not None and now < self._last_t - 1.0:
            for d in (self._off_since, self._episode, self._back_since, self._pit_at):
                d.clear()                        # the session clock went back: a restart
        self._last_t = now
        me = next((c for c in snap.cars if c.id == snap.player_id), None)
        length = _num(snap.track_length_m)
        cars = []
        for c in snap.cars:
            detail = c.pit_detail or {}
            if c.in_pit or detail.get("garage"):
                self._pit_at[c.id] = now
            if me is None or c.id == me.id:
                continue
            rec = self._judge(c, me, now, length, detail, extra.get("sector_ends"))
            if rec is not None:
                cars.append(rec)
        ids = {c.id for c in snap.cars}
        for d in (self._off_since, self._episode, self._back_since, self._pit_at):
            for gone in set(d) - ids:
                del d[gone]
        cars.sort(key=lambda r: r["dist_m"] if r["dist_m"] is not None else 1e9)
        quiet = self._quiet(snap, me, live, fcy, length)
        if quiet is not None:
            for r in cars:
                r["due"] = False
        return {"watch": quiet is None, "quiet": quiet, "cars": cars}

    def _judge(self, c, me, now: float, length, detail: dict, ends) -> dict | None:
        """One car: its record while it is off the track and slow (held OFF_HOLD_S), else None."""
        speed = _num(c.speed_kph)
        fresh = c.id in self._pit_at and 0.0 <= now - self._pit_at[c.id] < OFF_OUT_OF_PITS_S
        gone = c.in_pit or detail.get("garage") or c.out
        off = (getattr(c, "off_track", None) is True and speed is not None and speed < OFF_SLOW_KPH
               and not gone and not detail.get("approaching_pits") and not fresh and _num(c.lap_frac) is not None)
        if not off:
            self._off_since.pop(c.id, None)
            if c.id in self._episode:
                back = self._back_since.setdefault(c.id, now)
                if gone or now - back >= OFF_BACK_S:
                    self._episode.pop(c.id, None)
                    self._back_since.pop(c.id, None)
            return None
        self._back_since.pop(c.id, None)
        since = self._off_since.setdefault(c.id, now)
        episode = self._episode.setdefault(c.id, since)
        if now - since < OFF_HOLD_S:
            return None
        dist = None
        if length and _num(me.lap_frac) is not None:
            dist = ((c.lap_frac - me.lap_frac) % 1.0) * length
        far = min(OFF_FAR_M, 0.5 * length) if length else 0.0
        return {"id": c.id, "number": c.number, "cls": c.cls, "dist_m": None if dist is None else round(dist),
                "sector": sector_of(c.lap_frac, ends), "speed_kph": round(speed, 1),
                "off_s": round(now - since, 1), "episode": episode,
                "due": dist is not None and OFF_NEAR_M < dist <= far}

    @staticmethod
    def _quiet(snap, me, live: bool, fcy: bool, length) -> str | None:
        """Why nothing is said now (None: the call may be made)."""
        extra = snap.extra or {}
        if me is None or not length:
            return "no car"
        if snap.finished or extra.get("player_finished"):
            return "finished"
        if me.in_pit:
            return "pit"
        if not live:
            return "not driven"
        if extra.get("lone_qualify") is True:
            return "lone qualify"
        if extra.get("oval") is True:
            return "oval"
        if fcy:
            return "caution"
        if extra.get("no_racing"):
            return "start"
        speed = _num(me.speed_kph)
        if speed is None or speed < OFF_MIN_PLAYER_KPH:
            return "slow"
        on_track = [c for c in snap.cars if not c.in_pit]
        slow = sum(1 for c in on_track if (_num(c.speed_kph) or 0.0) < OFF_FIELD_SLOW_KPH)
        if slow >= 3 and slow * 2 > len(on_track):
            return "field slow"
        return None


class OffAheadWatch:
    """iRacing's yellow ahead, from one update to the next (see the module notes). update() gives (words,
    the cars said) due now, or None."""

    def __init__(self) -> None:
        self._said: dict[int, tuple[float, float]] = {}   # car id -> (its off's start, session time said)
        self._last_t: float | None = None

    def update(self, now: float, st: dict | None) -> tuple[str, list[dict]] | None:
        """`now`: session time; `st`: state["off_ahead"] (CarsOffAhead.update), None without it."""
        if self._last_t is not None and now < self._last_t - 1.0:
            self._said.clear()                   # a restart
        self._last_t = now
        if not st:
            return None
        cars = st.get("cars") or []
        if not st.get("watch"):
            for c in cars:                       # seen while nothing may be said: counted as said
                if (self._said.get(c["id"]) or (None,))[0] != c.get("episode"):
                    self._said[c["id"]] = (c["episode"], now)
            return None
        due = [c for c in cars if c.get("due") and self._may(c, now)]
        if not due:
            return None
        for c in due:
            self._said[c["id"]] = (c["episode"], now)
        if len(self._said) > 64:
            self._said = {k: v for k, v in self._said.items() if now - v[1] < 600.0}
        return off_words(due), due

    def _may(self, c: dict, now: float) -> bool:
        last = self._said.get(c["id"])
        if last is None:
            return True
        episode, at = last
        if c.get("episode") == episode:
            return False                         # this off already said (or seen while quiet)
        return now - at >= OFF_REPEAT_S or now < at
