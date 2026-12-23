"""What the damage costs a lap, and whether repairing it at the next stop pays (Le Mans Ultimate).

Up to 0.7.5 the app knew what a repair adds to the stop (the game's figure, or the seconds a dent
point learnt from earlier stops: the Engineer's state["damage"]) but never what the damage costs on
the track, so every plan repaired the car at its first stop. Le Mans Ultimate's pit menu has a
DAMAGE item ("Do Not Repair", "Repair Body (30s)"): a real choice. One dent that costs a tenth a lap
with 20 laps left loses 2 s against 30 s stood still; bodywork that costs over a second a lap pays
back easily. The rules and the code here are this app's own:

- The pace before the hit: the median of the car's last BEFORE_LAPS clean laps with no damage on it
  and no damage change in them, on these tyres (a stop starts it again: new tyres and a full tank are
  another pace). At least BEFORE_MIN of them, or the cost is not measured ("no_pace").
- A rise in the damage level (the dent total) opens an episode: the next MEASURE_LAPS clean laps
  with no damage change in them are the samples. A lap more than SLOW_SHARE slower than the pace
  before the hit is not a lap at pace (one the lap rules let through): it is not a sample. The cost
  is the median of the samples less the pace before the hit, never below 0.
- A new dent, or any other change in the damage while the car still carries some, starts the
  samples again, against the same pace before the first hit (the repair repairs it all), unless a
  stop came since the hit (then "no_pace": the laps after a stop are on other tyres and fuel). The
  damage going to 0 (the repair) ends the episode. A stop made while the samples are still being
  taken ends the measurement ("pitted") for the same reason.
- Once the cost is known the Engineer asks advise() once, with the repair's seconds (state["damage"]
  ["repair_s"]), the laps after the next stop (the race's laps less the stop's lap) and the laps
  left: the repair pays when the cost times the laps after the stop is more than the repair's
  seconds (the laps before the stop are lost either way). The answer is kept for the episode (said
  once: cost_words, "Damage costs 0.8 a lap. 20 laps after the stop: repair at the stop."), and the
  plans follow it (no repair at the next stop when it does not pay). A new episode asks again.
  Once the car has been in the pits since, the advice says "stop_made": the stop it was about is
  made, so a call not yet said by then is never said (its laps after the stop are that stop's); the
  plans still follow it (fewer laps to go only make a repair pay less).

Only in a race the advice is given; the cost is measured and shown in any session. A wheel or the
bodywork off (lostparts.py) is always repaired at once and is never advised on. iRacing's required
repair is made at any stop, so the game is not asked there (the Engineer feeds this only for Le Mans
Ultimate). Standard library only. NOT YET SEEN LIVE: how much a dent costs in the game.
"""
from __future__ import annotations

from statistics import median

BEFORE_LAPS = 5       # the pace before the hit: the median of up to this many clean laps on an undamaged car
BEFORE_MIN = 2        # ... at least this many, or the cost is not measured
MEASURE_LAPS = 2      # the clean laps after the hit the cost is measured on
SLOW_SHARE = 0.25     # a lap this share slower than the pace before the hit is no lap at pace: not a sample


def _level(v) -> int | None:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v or v < 0:
        return None
    return int(v)


def _laps(n: int) -> str:
    return f"{n} lap" if n == 1 else f"{n} laps"


def cost_text(cost_s: float) -> str:
    """The cost a lap as said: "0.8", "1.2"; "under 0.1" below a tenth."""
    return "under 0.1" if cost_s < 0.05 else f"{cost_s:.1f}"


def cost_words(cost_s: float, laps_after: int, repair: bool) -> str:
    """"Damage costs 0.8 a lap. 20 laps after the stop: repair at the stop." or "... not worth
    repairing.". The laps are those after the next stop: the laps a repair there wins back (the laps
    before it are lost either way), so the sum the driver hears is the sum made."""
    return (f"Damage costs {cost_text(cost_s)} a lap. {_laps(laps_after)} after the stop: "
            + ("repair at the stop." if repair else "not worth repairing."))


class DamageCost:
    """Fed every update (update()) with the damage level and, at the line, the lap just done."""

    def __init__(self) -> None:
        self.n = 0                              # damage episodes this session
        self._pace: list[float] = []            # clean laps on an undamaged car, these tyres, the latest last
        self._level: int | None = None          # the damage level last update
        self._changed = False                   # the damage changed during the lap in progress
        self.ep: dict | None = None             # the episode now (state())

    @property
    def advice(self) -> dict | None:
        """The advice for this episode once given ({"repair", "cost_s", ...}), else None."""
        return (self.ep or {}).get("advice")

    def update(self, level, *, in_pit: bool, lap_done: bool = False, lap_s: float | None = None,
               clean: bool = False) -> None:
        level = _level(level)
        if lap_done:
            self._lap(lap_s, clean, level)
            self._changed = False
        ep = self.ep
        if in_pit:
            self._pace.clear()                  # the laps after a stop are another pace
            if ep is not None:
                ep["stopped"] = True
                if ep["advice"] is not None:
                    ep["advice"]["stop_made"] = True   # the stop it was about: never said after it
                if ep["status"] == "measuring":
                    ep.update(status="pitted", samples=[])
        prev, self._level = self._level, level
        if prev is None or level is None or level == prev:
            return
        self._changed = True
        if level == 0:
            self.ep = None                      # repaired
            return
        # More damage (or any change while there is some): the samples start again.
        self.n += 1
        if ep is not None:
            # The same pace before the first hit, unless a stop came since (other tyres and fuel).
            before = None if ep.get("stopped") else ep["before_s"]
        else:
            before = median(self._pace) if prev == 0 and len(self._pace) >= BEFORE_MIN else None
        self.ep = {"n": self.n, "level": level, "before_s": before, "samples": [], "cost_s": None,
                   "status": "measuring" if before is not None else "no_pace", "advice": None}

    def _lap(self, lap_s, clean: bool, level: int | None) -> None:
        ok = clean and not self._changed and isinstance(lap_s, (int, float)) and lap_s > 0
        if not ok:
            return
        ep = self.ep
        if ep is None:
            if level == 0:
                self._pace = (self._pace + [float(lap_s)])[-BEFORE_LAPS:]
            return
        if ep["status"] != "measuring" or lap_s > ep["before_s"] * (1.0 + SLOW_SHARE):
            return
        ep["samples"].append(float(lap_s))
        if len(ep["samples"]) >= MEASURE_LAPS:
            ep["cost_s"] = round(max(0.0, median(ep["samples"]) - ep["before_s"]), 2)
            ep["status"] = "measured"

    def advise(self, repair_s: float, laps_after: int, laps_left: int) -> dict | None:
        """Once the cost is known, once an episode: whether the repair at the next stop pays. Kept."""
        ep = self.ep
        if ep is None or ep["status"] != "measured" or ep["advice"] is not None:
            return self.advice
        if not repair_s or repair_s < 1 or laps_after < 1 or laps_left < 1:
            return None
        gain = ep["cost_s"] * laps_after
        repair = gain > repair_s
        ep["advice"] = {"repair": repair, "cost_s": ep["cost_s"], "repair_s": round(repair_s, 1),
                        "laps_after": int(laps_after), "laps_left": int(laps_left), "gain_s": round(gain, 1),
                        "words": cost_words(ep["cost_s"], int(laps_after), repair), "stop_made": False}
        return ep["advice"]

    def state(self) -> dict | None:
        """{"n", "status" ("measuring", "measured", "no_pace" or "pitted"), "before_s", "laps" measured,
        "of" (MEASURE_LAPS), "cost_s" (None until measured), "advice" (None until given)}; None with no
        damage episode."""
        ep = self.ep
        if ep is None:
            return None
        return {"n": ep["n"], "status": ep["status"], "before_s": None if ep["before_s"] is None
                else round(ep["before_s"], 3), "laps": len(ep["samples"]), "of": MEASURE_LAPS,
                "cost_s": ep["cost_s"], "advice": None if ep["advice"] is None else dict(ep["advice"])}
