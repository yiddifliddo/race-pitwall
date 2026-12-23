"""The pit limiter: a reminder to switch it on at the pit entry, and off again after the pit exit.

Le Mans Ultimate gives the player's car mSpeedLimiter (the limiter switched on), mSpeedLimiterAvailable
(the car has one) and, for the session, mInRealtime (the driver is in the car, not at the monitor);
iRacing gives the limiter as the pit speed limiter bit (0x10) of EngineWarnings. Up to 0.7.5 none of
them was read. The idea comes from CrewChief V4 (MIT licence: its pit stop event says "engage the
limiter" as the car comes into the pit lane with it off, and "disengage the limiter" a couple of
seconds after the pit exit with it still on, no more than once every 30 seconds; its LMU mapper takes
the limiter as not there at the monitor, and its iRacing mapper turns it off on ovals). The rules and
the code here are this app's own:

- "Limiter." at once, on the update the car comes into the pit lane (out of it the update before)
  with the limiter off and the car moving (over MOVING_KPH: a car put back in the garage, or towed,
  is not driving in).
- "Limiter off." EXIT_DELAY_S after the pit exit with the limiter still on: the car out of the pit
  lane all that time and the limiter on all that time (switched off in time, or back into the pit
  lane, and there is nothing to say). On iRacing, not while the car is on the approach to the pits
  (PlayerTrackSurface 2: at some tracks the pit exit runs straight into that zone); it is said once
  the car is past it, if the limiter is still on.
- Each at most once every REPEAT_S (30 s) of session time, each on its own clock. A "Limiter off."
  the 30 s holds back is said once they have passed, if the limiter is still on.
- Never when the car is not being driven live (Le Mans Ultimate: at the monitor, mInRealtime 0, or
  the car not in the player's own hands, mControl not 0; iRacing: not in the car, IsOnTrack 0, and
  a replay is never read at all), never for a car with no limiter (Le Mans Ultimate:
  mSpeedLimiterAvailable 0; iRacing: on an oval, as CrewChief has it, since iRacing does not say
  which cars have one), and nothing after the flag (pitcalls.py makes no calls then).

The app reads only: nothing here touches the car or the pit menu. Both calls are urgent (a pit call:
pitcalls.py) and short, and are dropped rather than said late (voice.LIVE_STALE_S). Main shows the
limiter while the car is in the pit lane (state["limiter"], limiter_state). Standard library only.
NOT YET SEEN LIVE: the limiter fields in either game.
"""
from __future__ import annotations

REPEAT_S = 30.0       # each call at most once in this many seconds of session time
EXIT_DELAY_S = 2.0    # "Limiter off." this long after the pit exit, with the limiter still on
MOVING_KPH = 3.6      # into the pit lane faster than this (1 m/s): driving in, not put there

ON_WORDS = "Limiter."
OFF_WORDS = "Limiter off."


def facts(raw) -> dict | None:
    """The source's limiter (snap.extra["limiter"]) as {"available", "on", "live", "near_pits"}, all
    booleans; None when the source gives none (the simulator gives one too: see simulator.py)."""
    if not isinstance(raw, dict):
        return None
    return {"available": raw.get("available") is True, "on": raw.get("on") is True,
            "live": raw.get("live") is True, "near_pits": raw.get("near_pits") is True}


def limiter_state(raw, in_pit: bool, speed_kph: float | None) -> dict | None:
    """state["limiter"]: the facts (facts()), the car in the pit lane, its speed (km/h, whole), and
    `show`: Main shows the limiter now (in the pit lane, a car with one, driven live). None when the
    source gives no limiter."""
    f = facts(raw)
    if f is None:
        return None
    speed = round(speed_kph) if isinstance(speed_kph, (int, float)) and not isinstance(speed_kph, bool) else None
    return dict(f, in_pit=bool(in_pit), speed_kph=speed, show=bool(in_pit and f["available"] and f["live"]))


class LimiterWatch:
    """The two reminders, from one update to the next (see the module notes). update() gives the
    words due now, or None."""

    def __init__(self) -> None:
        self._was_in_pit: bool | None = None   # the pit lane as last seen (None: not seen yet)
        self._check_at: float | None = None    # "Limiter off." is due at this session time, if still on
        self._said: dict[str, float] = {}      # words -> the session time they were last given

    def _may(self, words: str, now: float) -> bool:
        last = self._said.get(words)
        return last is None or now - last >= REPEAT_S or now < last   # (a clock gone back: a new session)

    def _give(self, words: str, now: float) -> str:
        self._said[words] = now
        return words

    def update(self, now: float, in_pit: bool, lim: dict | None) -> str | None:
        """`now`: session time; `in_pit`: the car in the pit lane; `lim`: state["limiter"] (limiter_state:
        "available", "on", "live", "near_pits", "speed_kph"), None when the game gives none."""
        was, self._was_in_pit = self._was_in_pit, bool(in_pit)
        if not lim or not lim.get("available") or not lim.get("live"):
            self._check_at = None              # not driven live, or no limiter: nothing now, nothing kept
            return None
        if was is None:
            return None                        # the first look: no edge to see
        on = bool(lim.get("on"))
        if not was and in_pit:                 # into the pit lane
            self._check_at = None
            speed = lim.get("speed_kph")
            if not on and isinstance(speed, (int, float)) and speed > MOVING_KPH and self._may(ON_WORDS, now):
                return self._give(ON_WORDS, now)
            return None
        if was and not in_pit:                 # out of the pit lane
            self._check_at = now + EXIT_DELAY_S if on else None
            return None
        if self._check_at is not None:
            if in_pit or not on:
                self._check_at = None          # switched off in time
            elif now >= self._check_at and not lim.get("near_pits") and self._may(OFF_WORDS, now):
                self._check_at = None
                return self._give(OFF_WORDS, now)
        return None
