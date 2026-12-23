"""Which kind of tyre every car is on: dry (slicks), inter or wet, and how sure that is.

The games do not all say. In order of trust:

1. "game": the game gives the car's compound (the player's car always; Le Mans Ultimate's other
   cars when it fills their telemetry, NOT YET SEEN LIVE; iRacing's cars of the player's model).
2. "mapped": iRacing, a car of another model in the player's class, its compound index read
   through the player's own car's tyre list. Probably right (dry first, Wet last), but a guess.
   (Other classes are not mapped: their tyre lists differ.)
   A car the game named ("game" or "mapped") that goes quiet keeps that name while it stays out;
   once it has been in the pits it is worked out at the pit exit like any other (else "assumed").
3. "inferred": the game says nothing, so it is worked out at the car's pit exit from the track:
   wet enough (or raining and getting wetter) and it went to wets; dry enough after a stop on wets
   and it went back to slicks. After its first clean lap on that set, its lap time is checked
   against the cars whose tyres are known: nearer the other group's time, and the guess is turned
   round (`flipped`).
4. "assumed": first sight of a car the game says nothing about: the player's kind of tyre (most
   races start the whole field on the same), else slicks on a dry track, else unknown.

The thresholds sit either side of the simulator's crossover (about 0.29 wetness) and inside the
range where real teams change. Reasoned guesses, to be tuned once rain has been seen live.
"""
from __future__ import annotations

import statistics
from collections import deque
from dataclasses import dataclass

from .weather import compound_category

INFER_WET_FROM = 0.25      # wetness at the pit exit from which a car is taken to have gone to wets
INFER_DRY_BELOW = 0.20     # ... and below which a car on wets is taken to have gone back to slicks
ASSUME_DRY_BELOW = 0.10    # first sight with no word from the game: slicks on a track drier than this
CHECK_WINDOW_LAPS = 1.5    # the lap-time check compares laps that ended within this many laps of time
CHECK_MIN_CARS = 2         # ... with at least this many cars in each group


@dataclass
class CarCompound:
    cat: str                    # "dry" | "inter" | "wet" | "unknown"
    name: str | None            # the game's name, when it gave one
    src: str                    # "game" | "mapped" | "inferred" | "assumed"
    since_lap: int | None       # the car's lap count when it went onto this kind of tyre
    since_s: float | None       # session time of that
    flipped: bool = False       # an inferred guess turned round by the lap-time check


class CompoundBook:
    """Every car's kind of tyre, kept up to date by the Engineer (update, every poll)."""

    def __init__(self):
        self.cars: dict[int, CarCompound] = {}
        self.changes: list[tuple[float, int, str, str, str]] = []   # (t, car id, from cat, to cat, src)
        self.player_id: int | None = None
        self.player_name: str | None = None
        self.available: list[str] | None = None        # the game's compounds for the player's car
        self.new_by_compound: dict[str, int] | None = None
        self.new_offered: list[str] | None = None      # compounds the game offers new tyres of (LMU)
        self.pit_menu: str | None = None               # the compound set in the pit menu (None: no change)
        self.pit_menu_known = False
        self.pit_menu_mixed = False
        self._pit: dict[int, bool] = {}
        self._cls: dict[int, str] = {}                 # car id -> class
        self._laps: dict[int, list] = {}             # car id -> [laps, spoiled, cat as the lap began]
        self._recent: dict[int, deque] = {}            # car id -> (lap end t, lap s, cat) of its clean laps
        self._check: dict[int, int] = {}               # car id -> laps at its pit exit, until the lap-time check

    # -- the interface the crossover (part 2) uses -----------------------------------------
    def get(self, car_id: int) -> CarCompound | None:
        return self.cars.get(car_id)

    @property
    def player_cat(self) -> str:
        c = self.cars.get(self.player_id) if self.player_id is not None else None
        return c.cat if c else "unknown"

    def has(self, cat: str) -> bool:
        """The player's car has this kind of tyre (True when the game does not list its compounds)."""
        if not self.available:
            return True
        return any(compound_category(n) == cat for n in self.available)

    def name_for(self, cat: str) -> str | None:
        """The game's name for the compound of this kind to fit: "Wet", "Medium"."""
        for n in self.available or ():
            if compound_category(n) == cat:
                return n.strip()
        if cat == "dry":
            return self.player_name.strip() if self.player_name and compound_category(self.player_name) == "dry" \
                else "Medium"
        return {"wet": "Wet"}.get(cat)

    def sets_left(self, cat: str) -> int | None:
        """New sets of this kind left, when the game counts tyres per compound; else None."""
        name = self.name_for(cat)
        if not self.new_by_compound or name is None or name not in self.new_by_compound:
            return None
        return int(self.new_by_compound[name]) // 4

    @property
    def menu_cat(self) -> str | None:
        return compound_category(self.pit_menu) if self.pit_menu else None

    # -- keeping it up to date -------------------------------------------------------------
    def update(self, now: float, order: list, player, weather=None, extra: dict | None = None,
               player_compound: str | None = None, fcy: bool = False, stop_kph: float = 0.0) -> None:
        """`order`: every CarSnap; `player`: the player's CarSnap; `weather`: the WeatherTracker;
        `extra`: the snapshot's extra; `player_compound`: the game's name for the player's tyres."""
        extra = extra or {}
        self.player_id = player.id
        self.player_name = player_compound
        avail = extra.get("compounds_available")
        if avail:
            self.available = [str(n).strip() for n in avail if str(n).strip()]
        by = extra.get("new_tyres_by_compound")
        if isinstance(by, dict) and by:
            self.new_by_compound = {str(k).strip(): int(v) for k, v in by.items()}
        offered = extra.get("compounds_new_offered")
        if offered is not None:
            self.new_offered = list(offered)
        if "pit_menu_tyres" in extra:
            self.pit_menu_known = True
            self.pit_menu = extra.get("pit_menu_tyres")
            self.pit_menu_mixed = bool(extra.get("pit_menu_tyres_mixed"))

        w = weather.now if weather is not None else None
        wet = w.wetness if w is not None else None
        raining = bool(weather.raining) if weather is not None else False
        trend = weather.trend if weather is not None else None
        if player_compound:                            # first, so a car seen for the first time can take it
            self._set(now, player, compound_category(player_compound), player_compound, "game")
        for c in order:
            self._cls[c.id] = c.cls
            self._note_lap(now, c, fcy, stop_kph)
            was_pit = self._pit.get(c.id)
            self._pit[c.id] = c.in_pit
            name, src = None, None
            if c.id == player.id and player_compound:
                name, src = player_compound, "game"
            elif c.compound is not None and c.compound_from in ("game", "mapped"):
                name, src = c.compound, c.compound_from
            have = self.cars.get(c.id)
            if src is not None:
                self._set(now, c, compound_category(name), name, src)
                self._check.pop(c.id, None)
                continue
            if have is None:
                if self.player_cat not in ("unknown",) and c.id != player.id:
                    cat = self.player_cat
                else:
                    cat = "dry" if wet is not None and wet < ASSUME_DRY_BELOW else "unknown"
                self.cars[c.id] = CarCompound(cat, None, "assumed", c.laps, now)
                continue
            out_of_pits = bool(was_pit and not c.in_pit)
            if have.src in ("game", "mapped"):
                if not out_of_pits:
                    continue                          # the game's last word holds while the car stays out
                # The game named this car's tyres before and says nothing now, and it has been in the
                # pits since: the old name is no longer known to be right. Worked out like any car
                # the game says nothing about, else kept as an assumption only.
                have.src = "assumed"
            if out_of_pits:                           # out of the pits: what did it go out on?
                to = None
                if wet is not None and (wet >= INFER_WET_FROM or (raining and trend == "wetter")):
                    to = "wet"
                elif wet is not None and wet <= INFER_DRY_BELOW and not raining and have.cat == "wet":
                    to = "dry"
                if to is not None:
                    self._set(now, c, to, None, "inferred")
                    self._check[c.id] = c.laps
            self._lap_time_check(now, c)

    def _set(self, now: float, car, cat: str, name: str | None, src: str, flipped: bool = False) -> None:
        have = self.cars.get(car.id)
        if have is None:
            self.cars[car.id] = CarCompound(cat, name, src, car.laps, now, flipped)
            return
        if have.cat != cat:
            self.changes.append((now, car.id, have.cat, cat, src))
            del self.changes[:-200]
            have.since_lap, have.since_s = car.laps, now
        have.cat, have.name, have.src, have.flipped = cat, name, src, flipped

    def _note_lap(self, now: float, c, fcy: bool, stop_kph: float) -> None:
        """Each car's clean laps with the kind of tyre it ran them on (by rivallaps.RivalLaps's spoiled-lap rule)."""
        spoiled = c.in_pit or fcy or c.speed_kph < stop_kph
        cur = self.cars.get(c.id)
        cat = cur.cat if cur else "unknown"
        seen = self._laps.get(c.id)
        if seen is None:
            self._laps[c.id] = [c.laps, True, cat]           # the first lap seen is not a whole one
        elif c.laps != seen[0]:
            # (Nor a lap the game did not count: track limits, a cut, CarSnap.last_lap_counts.)
            if c.laps >= 2 and c.last_lap_s and not seen[1] and not spoiled and seen[2] == cat \
                    and getattr(c, "last_lap_counts", None) is not False:
                self._recent.setdefault(c.id, deque(maxlen=5)).append((now, c.last_lap_s, cat))
            seen[:] = [c.laps, spoiled, cat]
        elif spoiled:
            seen[1] = True

    def _lap_time_check(self, now: float, c) -> None:
        """The first clean lap on an inferred set, against the cars whose tyres are known."""
        out_at = self._check.get(c.id)
        have = self.cars.get(c.id)
        if out_at is None or have is None or have.src != "inferred":
            return
        recent = self._recent.get(c.id)
        if c.laps <= out_at or not recent or recent[-1][0] != now:
            return                                            # its first clean lap is not done yet
        del self._check[c.id]
        lap_s, cat = recent[-1][1], have.cat
        groups: dict[str, list[float]] = {}
        for other in self._class_cars(c):
            known = self.cars.get(other)
            laps = self._recent.get(other)
            if not known or known.src == "inferred" or not laps or known.cat in ("unknown",):
                continue
            t_end, secs, on = laps[-1]
            if on == known.cat and now - t_end <= CHECK_WINDOW_LAPS * lap_s:
                groups.setdefault(on, []).append(secs)
        mine = groups.get(cat, [])
        for other_cat, times in groups.items():
            if other_cat == cat or len(times) < CHECK_MIN_CARS or len(mine) < CHECK_MIN_CARS:
                continue
            if abs(lap_s - statistics.median(times)) < abs(lap_s - statistics.median(mine)):
                self._set(now, c, other_cat, None, "inferred", flipped=True)
                return

    def _class_cars(self, car) -> list[int]:
        return [cid for cid, cls in self._cls.items() if cls == car.cls and cid != car.id]

    # -- for the pages ----------------------------------------------------------------------
    def state(self) -> dict:
        return {"player": {"name": self.player_name, "cat": self.player_cat},
                "available": self.available, "new_by_compound": self.new_by_compound,
                "new_offered": self.new_offered,
                "pit_menu": self.pit_menu if self.pit_menu_known else None,
                "pit_menu_cat": self.menu_cat if self.pit_menu_known else None,
                "pit_menu_mixed": self.pit_menu_mixed}
