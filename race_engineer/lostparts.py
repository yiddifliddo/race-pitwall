"""Lost parts: a wheel off the car, or bodywork off it, from Le Mans Ultimate's telemetry.

The game flags a wheel that has come off (each wheel's mDetached) and a part of the car that has come
off (the car's own mDetached). Up to 0.7.5 neither was read: the damage came only from the dent
total (lmu_source.py, the Engineer's state["damage"]), so a car with a wheel gone could be told
nothing more than a few dents. The idea comes from CrewChief V4 (MIT licence: its LMU mapper takes
a detached part as major damage, a part and a wheel as the car destroyed, and a detached wheel as
damage to that corner's suspension). The rules and the code here are this app's own:

- A wheel flagged off, or the bodywork flagged off: lost at once (the flag is the game's own, so
  there is nothing to hold), and major damage (the Engineer's _damage_state). Only while the car is
  out on the track and driven live by the player: never in the pit lane or the garage, never at the
  monitor or with the AI driving the car (model.not_driven). A replay is never read at all (its
  source waits: lmu_source.REPLAY). A part already off when the driver comes back to the car is
  found then, as it is still flagged.
- It stands until the repair: the flag read off while the car is in the pits. Out on the track a
  flag that has read off for CLEAR_S of driving is let go too, quietly (the game no longer says it
  is off: a reading that was never real). The pit lane alone, with the flag still on, clears
  nothing; neither does a moment at the monitor.
- Each time something more is lost (a wheel, the bodywork) the episode count `n` goes up: the call
  ("You've lost the front left wheel. Box.", "Bodywork off: heavy damage. Box this lap.": pitcalls.py)
  is said once for each.

The repair: with nothing from the game to go by (its pit estimate gives no repair above 0), the
Engineer reckons a lost part as at least LOST_REPAIR_DENTS dent points of repair, whatever the dent
total says, so the stop and the plan carry the repair. The game's own figure, when it gives one,
wins. iRacing gives no such flag: there the watch is given nothing and never finds a part lost.

The app reads only: nothing here touches the car or the pit menu. Standard library only.
NOT YET SEEN LIVE: how mDetached moves in Le Mans Ultimate when a wheel or a part comes off, and
when the repair puts it back.
"""
from __future__ import annotations

WHEELS = ("FL", "FR", "RL", "RR")
WHEEL_WORDS = {"FL": "front left", "FR": "front right", "RL": "rear left", "RR": "rear right"}
CLEAR_S = 10.0            # a flag read off this long out on the track lets the lost part go
LOST_REPAIR_DENTS = 4     # with nothing from the game, a lost part is at least this many dent points of repair


def _flag(v) -> bool:
    return v is True or (isinstance(v, int) and not isinstance(v, bool) and v != 0)


def _wheel_flags(values) -> list[bool] | None:
    """Four wheel flags, or None when the source gives none."""
    if not isinstance(values, (list, tuple)) or len(values) != 4:
        return None
    return [_flag(v) for v in values]


def _body_flag(value) -> bool | None:
    """The car's own flag, or None when the source gives none."""
    if value is None or not isinstance(value, (bool, int)):
        return None
    return _flag(value)


class LostPartWatch:
    """Fed every update (update()); `wheels` the wheels off now, in FL FR RL RR order, and
    `bodywork` the bodywork off."""

    def __init__(self):
        self._wheels: set[str] = set()
        self.bodywork = False
        self.n = 0                                       # episodes: something more lost
        self._off_since: dict[str, float] = {}           # "FL" ... or "body" -> when its flag read off on the track

    @property
    def wheels(self) -> list[str]:
        return [w for w in WHEELS if w in self._wheels]

    @property
    def lost(self) -> bool:
        return bool(self._wheels) or self.bodywork

    def update(self, now_s: float, in_pit: bool, away: str | None, wheels=None, body=None) -> dict | None:
        """`wheels`: the game's four wheel flags (None: not given); `body`: the car's own flag (None:
        not given); `away`: why the car is not driven live by the player now (model.not_driven), or
        None. Returns state()."""
        if away:
            return self.state()                          # not driven live: nothing found, nothing let go
        flags, b = _wheel_flags(wheels), _body_flag(body)
        if flags is None and b is None:
            return self.state()                          # the source gives nothing (iRacing, the simulator)
        now = {w: flags[i] for i, w in enumerate(WHEELS)} if flags is not None else {}
        if b is not None:
            now["body"] = b
        new = False
        for part, on in now.items():
            held = self.bodywork if part == "body" else part in self._wheels
            if on:
                self._off_since.pop(part, None)
                if not held and not in_pit:
                    self._set(part, True)
                    new = True
            elif held:
                if in_pit:
                    self._set(part, False)               # the repair
                else:
                    since = self._off_since.setdefault(part, now_s)
                    if now_s - since >= CLEAR_S:
                        self._set(part, False)
            else:
                self._off_since.pop(part, None)
        if new:
            self.n += 1
        return self.state()

    def _set(self, part: str, on: bool) -> None:
        self._off_since.pop(part, None)
        if part == "body":
            self.bodywork = on
        elif on:
            self._wheels.add(part)
        else:
            self._wheels.discard(part)

    def state(self) -> dict | None:
        """{"wheels": the wheels off, "bodywork": the bodywork off, "n": the episode}; None with
        nothing lost."""
        if not self.lost:
            return None
        return {"wheels": self.wheels, "bodywork": self.bodywork, "n": self.n}


def lost_head(wheels: list[str], bodywork: bool) -> tuple[str, str]:
    """What is lost, as said, and the box words after it: ("You've lost the front left wheel.",
    "Box."), ("Bodywork off: heavy damage.", "Box this lap."); with a wheel and the bodywork off,
    ("You've lost the front left wheel. Bodywork off: heavy damage.", "Box.")."""
    bits = []
    if wheels:
        which = " and ".join(WHEEL_WORDS.get(w, w) for w in wheels)
        bits.append(f"You've lost the {which} wheel{'s' if len(wheels) > 1 else ''}.")
    if bodywork:
        bits.append("Bodywork off: heavy damage.")
    return " ".join(bits), ("Box." if wheels else "Box this lap.")


def lost_words(wheels: list[str], bodywork: bool) -> str:
    """The call on its own: "You've lost the front left wheel. Box.", "Bodywork off: heavy damage.
    Box this lap."."""
    head, box = lost_head(wheels, bodywork)
    return f"{head} {box}"


def lost_text(wheels: list[str], bodywork: bool) -> str:
    """For the headline: "front left wheel lost", "bodywork off, heavy damage", "front left wheel
    lost, bodywork off"."""
    bits = []
    if wheels:
        which = " and ".join(WHEEL_WORDS.get(w, w) for w in wheels)
        bits.append(f"{which} wheel{'s' if len(wheels) > 1 else ''} lost")
    if bodywork:
        bits.append("bodywork off" if wheels else "bodywork off, heavy damage")
    return ", ".join(bits)
