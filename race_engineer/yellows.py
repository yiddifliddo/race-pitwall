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
  nothing here is said there.

A yellow is news, never a reason to pit: nothing here touches the plans, the stop or the box calls
(a local yellow slows nobody but the cars passing it, so a stop under one costs what it always does).
The call is urgent (it goes ahead of the info calls, like a pit call) and short, and is dropped
rather than said late (voice.LIVE_STALE_S). Standard library only. NOT YET SEEN LIVE: the call.
"""
from __future__ import annotations

SLOW_KPH = 30.0       # the player's car slower than this on the track: nearly stopped (a spin, an off)
REPEAT_S = 20.0       # a sector (or "all three") is never said twice within this many seconds of session time
OWN_S = 10.0          # a sector lit this soon after the car was nearly stopped in it: lit by the car itself

SECTOR_WORDS = ("one", "two", "three")
ALL_WORDS = "Yellow in all three sectors."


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
