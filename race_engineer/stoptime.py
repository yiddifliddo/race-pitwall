"""What a pit stop costs: the time stood still, the pit lane, and where the pit lane begins.

The time stood still (Le Mans Ultimate). The game's own estimate of the stop as its pit menu is
set now (/rest/strategy/pitstop-estimate: `total`, and its parts `fuel`, `ve`, `tires`, `damage`,
`driverSwap`) is the time the crew will take, and it is read again every update, in the pit lane
and in the box too (a repair chosen in the box changes the figures at once). game_stop() reads
it: the total without any repair in it (`base_s`: the fuel and energy, the tyres and a driver
swap, as the game sums them) and the repair the game puts in it. The repair itself comes from the
game when it gives one above 0: the estimate's `damage` part, or the pit menu's DAMAGE item when
its text carries the seconds ("Repair Body (30s)"), or, with neither, a total above its parts with
dents on the car (game_stop). In the race this was written from, the app counted 0 s of repair with
3 dents on the car (why is not known: the estimate it read at the pit entry was 18.2 s and held no
repair, and the menu may have read "Do Not Repair" at that moment); the stop stood 51 s and the car
came out ten places lower than said. So with dents on the car (a damage level
above 0), a game figure of 0 or none, or the menu read as "Do Not Repair", is not taken as no
repair: the app's own estimate is used, the dent level times a rate learnt per car class from
earlier stops that repaired the car ((time stood still - the game's figure without the repair) /
dents, from this session's stops and the saved lap logs; RepairRates), else REPAIR_S_PER_DENT,
and it is shown as an estimate. iRacing gives its own real repair figure (PitRepairLeft): that is
used as it is, 0 included (engineer.py).

In the pit lane the time to stand is latched (StandClock): a game figure that counts down as the
crew works (iRacing's repair still to do; perhaps Le Mans Ultimate's fuel part, worked out from the
energy in the car now: not yet seen live) is not taken as a shorter stop; a rise (a repair or tyres
chosen in the box, a bigger fill) is added at once; the repair is kept once counted.

The pit lane (LaneBook): the time the pit lane costs against staying out, measured from the
player's own stops (lane_loss: the in-lap and the out-lap against ordinary laps either side,
less the time stood still), kept per track and car class in the track file (tracks\\<track>.json,
the file the live game's track map is saved in; --tracks moves the folder), and used before the
fixed 32 s of plans.Assumptions. A stop is not measured when its in-lap or out-lap had a full-course
yellow, a hit, a spin or an off (the car nearly stopped on track, or the game's lap-invalid flag),
or a yellow where the car was (engineer.py); once two stops agree (within LANE_AGREE_S), one further
off is not kept, and until two agree the figure is shown as "measured once" (the smallest kept:
anything messy only adds time). With it, the time from the pit entry to the box on those stops
(`to_box_s`), so the lane can be split at the box: while the car stands in its box, the pit lane
still to come after it is the loss less the drive already done (rejoin.player_in_pit). And the
lap fraction at which the pit lane begins (`entry_frac`), from the player's own stops, else from
any car seen going in this session: the calls before a stop are timed from it (pitcalls.py).
LaneBook is the only writer of the `pit_lane` block: it also keeps the other cars' pit lane
samples, tagged by who drove them ("ai", "online"; add_field: `field_s`, `drive_through_s`, and
`results_s` for a later reader of the results files), the last FIELD_KEEP of each, and writes back
every list it loaded, those a later version adds included, so the player's own stop never wipes
them. These samples are kept for the learning to come: the figures above still use the player's
own stops only.

Standard library only. The file is only written for a live game (never the simulator), merged
into what is there (the track map stays), one writer at a time.
"""
from __future__ import annotations

import json
import math
import os
import re
import statistics
import threading
from pathlib import Path

REPAIR_EXCESS_S = 1.0      # a total this far above its parts, dents on the car: the repair is in it (game_stop)
REPAIR_S_PER_DENT = 11.0    # a dent point of damage, until stops that repaired the car say (one live stop: 32.8 s / 3)
REPAIR_RATE_RANGE = (2.0, 40.0)    # a rate outside this, seconds a dent, is not learnt from
REPAIR_KEEP = 8             # the latest rates learnt per class
LANE_KEEP = 5               # the latest pit lane measurements per class (the median is used)
LANE_RANGE = (3.0, 120.0)   # a pit lane loss outside this is not a stop to learn from
LANE_AGREE_S = 4.0          # two measurements this close agree; once two do, one further off is not kept
REPAIR_LOG_FILES = 40       # the most saved lap logs read for the repair rate (the newest first)
ENTRY_FRAC_DEFAULT = 0.95   # where the pit lane begins, as a share of the lap, until it is seen
ENTRY_KEEP = 9
BEFORE_LAPS = 3             # ordinary laps before the stop to compare the in-lap with
AFTER_LAPS = 2              # ... and after it, for the out-lap (a full tank laps slower)


def _num(v) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else None


# -- the game's estimate (Le Mans Ultimate) ---------------------------------------------------------

def menu_repair_text_s(text: str | None) -> float | None:
    """The seconds in a pit-menu setting's text: "Repair Body (30s)" -> 30.0; None without them."""
    m = re.search(r"\(\s*(\d+(?:\.\d+)?)\s*s(?:ec(?:onds?)?)?\s*\)", text or "", re.I)
    if not m:
        return None
    value = float(m.group(1))
    return value if 0 <= value < 3600 else None


def game_stop(extra: dict) -> dict | None:
    """The game's own estimate of the stop as the pit menu is set now, or None when it gives none.

    {"total_s": the game's total, "refuel_s": the fuel or energy (whichever is longer), "tyres_s",
    "swap_s": a driver swap's part, "repair_in_total_s": the repair the total includes (0 when it
    has none), "base_s": the total without that repair}. The parts are None when the estimate does
    not give them. `extra`: the snapshot's extra ("pit_menu_estimate": the estimate's parts; else
    "pit_menu_stop_s", the total; "swap_alongside": whether a swap runs alongside the fuel).

    Whether the total holds the repair: it does when it is as big as the other parts summed with
    the repair (the driver's screen: refuel 18.2 + repair 30.0 = total 48.2; the estimate the app
    read at the pit entry in that race, 16 December 2026, was 18.2 s and held no repair, and whether
    the menu was set to repair at that moment is not known). The repair here is the estimate's
    `damage` part, else (none, or 0) the menu's text, as game_repair_s takes it. With neither, dents
    on the car and the menu not read as "Do Not Repair", a total REPAIR_EXCESS_S or more above the
    other parts holds that much repair (48.2 against 18.2: 30 s), so the app's own dent figure is not
    added to it a second time. The other parts are
    the refuel, the tyres and a driver swap: the swap on top of the refuel, or alongside it (the
    longer of the two) when the game says so (`swap_alongside`); not known, alongside, unless the
    total is exactly the parts on top of each other (then the repair is not in it). With no parts at
    all (a total only), a total as big as the repair is taken to hold it: never counted twice."""
    est = extra.get("pit_menu_estimate") if isinstance(extra.get("pit_menu_estimate"), dict) else {}
    total = _num(est.get("total"))
    if total is None:
        total = _num(extra.get("pit_menu_stop_s"))
    if total is None or not 0 <= total < 3600:
        return None
    fuel, ve, tyres, damage, swap = (_num(est.get(k)) for k in ("fuel", "ve", "tires", "damage", "driverSwap"))
    refuel = max([x for x in (fuel, ve) if x is not None], default=None)
    if (damage is None or damage <= 0) and extra.get("repair_set") is not False:
        # The menu's "Repair Body (30s)", as game_repair_s takes it when the estimate's part is 0 or
        # missing: a total that already holds it is then not given the repair a second time.
        damage = _num(extra.get("pit_menu_repair_s"))
    in_total = 0.0
    parts = not (refuel is None and tyres is None and swap is None)
    side = None
    if parts:
        r, t, w = refuel or 0.0, tyres or 0.0, swap or 0.0
        on_top, along = r + w + t, max(r, w) + t
        known = extra.get("swap_alongside")
        if not w or known is False or (known is None and abs(total - on_top) <= 0.3):
            side = on_top
        else:
            side = along
    if damage is not None and damage > 0:
        if not parts:
            in_total = damage if total >= damage - 0.3 else 0.0
        else:
            in_total = damage if total >= side + damage - 0.3 else 0.0
    elif (parts and extra.get("repair_set") is not False and (_num(extra.get("damage")) or 0) > 0
          and total - side >= REPAIR_EXCESS_S):
        # Dents on the car, no repair seconds from the game, and a total above its parts: the
        # repair is in the total (game_repair_s takes it as the game's repair, "total").
        in_total = total - side
    return {"total_s": round(total, 1), "refuel_s": None if refuel is None else round(refuel, 1),
            "tyres_s": None if tyres is None else round(tyres, 1), "swap_s": None if swap is None else round(swap, 1),
            "repair_in_total_s": round(in_total, 1), "base_s": round(max(0.0, total - in_total), 1)}


def game_repair_s(extra: dict) -> tuple[float | None, str | None]:
    """The repair the game says the next stop makes, above 0: (seconds, where from) -- "estimate" (the
    pit estimate's damage part), "menu" (the seconds in the DAMAGE item's text) or "total" (neither,
    but with dents on the car the estimate's total is above its parts by that much: game_stop);
    (None, None) when it gives none above 0, or the menu is set not to repair."""
    if extra.get("repair_set") is False:
        return None, None
    est = extra.get("pit_menu_estimate") if isinstance(extra.get("pit_menu_estimate"), dict) else {}
    part = _num(est.get("damage"))
    if part is None:
        part = _num(extra.get("pit_repair_s"))
    if part is not None and part > 0:
        return part, "estimate"
    text = _num(extra.get("pit_menu_repair_s"))
    if text is not None and text > 0:
        return text, "menu"
    gs = game_stop(extra)
    if gs is not None and gs["repair_in_total_s"] > 0:
        return gs["repair_in_total_s"], "total"
    return None, None


# -- the time to stand, latched in the pit lane -----------------------------------------------------

WORK_RATE = 1.5       # a live figure falling no faster than this many seconds a second stood: the work being done
WORK_SLACK_S = 0.5    # ... give or take this
WORK_GAP_S = 8.0      # a figure that stood still this long while the car stood is not counting down (a crew may start late)


class StandClock:
    """The time to stand still at the stop under way, in all, from the live figure read every update.

    The game's figures may count down while the crew works: iRacing's PitRepairLeft is the repair
    still to do, and Le Mans Ultimate's estimate is worked out from the energy in the car now. Taken
    as they come, the time still to stand would fall twice as fast as the clock. So the figure is
    latched at the pit entry and then only moved by what the menu changes:
      - the part without the repair (`base`: refuel, tyres, a swap): a rise (tyres added, a bigger
        fill) is added. A fall no faster than the time stood since the figure last changed
        (WORK_RATE, WORK_SLACK_S) is the work being done and leaves the total as it was; a bigger
        fall is the menu set to do less, and is taken off, less the work done meanwhile. A figure
        that has not moved for WORK_GAP_S while the car stood is not one that counts down: a fall
        then is all the menu's;
      - the repair: the most seen in the pit lane. It is not taken off as it runs down, nor when the
        dents go to 0 once it is done.
    A change in where the figure comes from (the game's estimate, the plan) starts the base again.
    Once the car has stood and moves off, the figure is the stop's and is kept as it is (what the
    game says after the stop is about the next one); it goes on only if the car stands again."""

    def __init__(self):
        self.base_s: float | None = None      # the time without the repair, in all
        self.repair_s = 0.0                   # the repair, the most seen
        self.source: str | None = None
        self._last: float | None = None       # the live base as last read
        self._stood = 0.0                     # seconds stood since it last changed
        self._t: float | None = None
        self._stood_at: float | None = None   # first seen standing

    def update(self, now: float, base_live: float, repair_live: float, standing: bool,
               source: str | None = None) -> float:
        """This update's live figures -> the time to stand, in all (base + repair)."""
        if standing and self._stood_at is None:
            self._stood_at = now
        if not standing and self._stood_at is not None and self.base_s is not None:
            self._t = now                     # left the box (or rolling in it): the stop's figure is kept
            return self.base_s + self.repair_s
        if self._t is not None and standing:
            self._stood += max(0.0, now - self._t)
        self._t = now
        if self.base_s is None or source != self.source:
            self.base_s, self.source = base_live, source
        else:
            d = base_live - self._last
            if d > 0:
                self.base_s += d
            elif d < 0:
                if self._stood > WORK_GAP_S:
                    less = -d                                  # a still figure: the menu changed
                elif -d <= WORK_RATE * self._stood + WORK_SLACK_S:
                    less = 0.0                                 # counting down: the work being done
                else:
                    less = -d - self._stood                    # the menu changed as it counted down
                self.base_s = max(0.0, self.base_s - less)
            if d:
                self._stood = 0.0
        self._last = base_live
        self.repair_s = max(self.repair_s, repair_live or 0.0)
        return self.base_s + self.repair_s


# -- the repair rate, learnt per car class ----------------------------------------------------------

def repair_rate(still_s, base_s, dents) -> float | None:
    """Seconds a dent point from one stop that repaired the car: (stood - the game's figure without
    the repair) / dents; None when it cannot be told or is out of REPAIR_RATE_RANGE."""
    still, base, n = _num(still_s), _num(base_s), _num(dents)
    if still is None or base is None or not n or n <= 0:
        return None
    rate = (still - base) / n
    return round(rate, 2) if REPAIR_RATE_RANGE[0] <= rate <= REPAIR_RATE_RANGE[1] else None


def _stop_dents(stop: dict, laps: list[dict]) -> float | None:
    """The damage level before a logged stop: the record's own, else the last incident before it."""
    d = _num(stop.get("damage_before"))
    if d is not None:
        return d
    lap = stop.get("lap")
    seen = None
    for row in laps:
        inc = row.get("incident") if isinstance(row.get("incident"), dict) else None
        if inc and isinstance(row.get("lap"), int) and isinstance(lap, int) and row["lap"] <= lap:
            after = _num(inc.get("damage_after"))
            if after is not None:
                seen = after
    return seen


def log_repair_rates(laps: list[dict]) -> list[float]:
    """The repair rates from one saved session's lap rows: every stop that repaired the car with
    the game's figure for the stop recorded, and no driver change, penalty or part off the car (a
    wheel or the bodywork, "lost_part": lostparts.py) in it."""
    out = []
    for row in laps:
        for stop in row.get("stops") or []:
            if not isinstance(stop, dict) or not stop.get("repaired") or stop.get("driver_change") \
                    or stop.get("penalty_served") or stop.get("entry_seen") is False or stop.get("lost_part"):
                continue                         # (first seen standing in its box: the time stood is not whole)
            base = stop.get("menu_base_s") if stop.get("menu_base_s") is not None else stop.get("menu_still_s")
            rate = repair_rate(stop.get("still_s"), base, _stop_dents(stop, laps))
            if rate is not None:
                out.append(rate)
    return out


class RepairRates:
    """Seconds a dent point of damage takes to repair, per car class: this session's stops first,
    then the saved lap logs of the same game and class.

    The saved logs are read once per class, on a thread of their own (preload(), called as soon as
    the player's class is known), never in the update that needs the figure: that is in a race,
    straight after a hit. The newest files first (by when they were written), REPAIR_LOG_FILES at
    most. Until they are read, this session's stops or REPAIR_S_PER_DENT are used."""

    def __init__(self, log_dir: Path | None = None, game: str | None = None, background: bool = True):
        self.log_dir, self.game = log_dir, game
        self.background = background          # False: read the logs in the call that asks (tests)
        self._session: dict[str, list[float]] = {}
        self._logs: dict[str, list[float]] = {}
        self._reading: set[str] = set()
        self._lock = threading.Lock()

    def learn(self, cls: str, rate: float | None) -> None:
        if rate is not None:
            got = self._session.setdefault(cls, [])
            got.append(rate)
            del got[:-REPAIR_KEEP]

    def preload(self, cls: str | None, game: str | None = None) -> None:
        """Start reading the saved logs for this class (once), in the background."""
        cls = cls or ""
        if game is not None:
            self.game = game
        with self._lock:
            if cls in self._logs or cls in self._reading or not self.log_dir:
                return
            self._reading.add(cls)
        if self.background:
            threading.Thread(target=self._load, args=(cls,), daemon=True, name="repair-rates").start()
        else:
            self._load(cls)

    def rate(self, cls: str | None) -> tuple[float, str]:
        """(seconds a dent, "learnt" or "assumed")."""
        cls = cls or ""
        if not self.background:
            self.preload(cls)
        with self._lock:
            logs = list(self._logs.get(cls) or [])
        rates = (self._session.get(cls) or []) + logs
        if rates:
            return round(statistics.median(rates[:REPAIR_KEEP]), 2), "learnt"
        return REPAIR_S_PER_DENT, "assumed"

    def _load(self, cls: str) -> None:
        found = self._from_logs(cls)
        with self._lock:
            self._logs[cls] = found
            self._reading.discard(cls)

    def _from_logs(self, cls: str) -> list[float]:
        found: list[float] = []
        from . import history                   # (history imports pitlog; read only when wanted)
        try:
            files = []
            for path in Path(self.log_dir).glob("*/*.jsonl"):
                if history._SAFE_FILE.match(path.name):      # lap logs only (not -radio, -stops)
                    try:
                        files.append((path.stat().st_mtime, path))
                    except OSError:
                        pass
        except OSError:
            return found
        files.sort(key=lambda x: x[0], reverse=True)          # the newest first
        for _, path in files[:REPAIR_LOG_FILES]:
            try:
                header, laps = history._read(path)
            except (OSError, ValueError):
                continue
            if header.get("cls") != cls or (self.game and header.get("game") not in (self.game, None)):
                continue
            found.extend(log_repair_rates(laps))
            if len(found) >= REPAIR_KEEP:
                break
        del found[REPAIR_KEEP:]
        return found


# -- the pit lane ----------------------------------------------------------------------------------

def lane_loss(rows: list[dict], stop_lap: int, still_s, spoiled: set | frozenset = frozenset(),
              times: dict | None = None) -> dict | None:
    """The pit lane's loss from one stop: the in-lap (`stop_lap`, the lap the car went in on) and the
    out-lap against ordinary laps either side (the in-lap against up to BEFORE_LAPS clean laps before
    it, the out-lap against up to AFTER_LAPS clean laps after it: a full tank laps slower), less the
    time stood still. `rows`: lap rows as the lap log has them ({"lap", "lap_time_s", "clean",
    "pitted", "time_left_s"}); a lap with no time of its own (the game gives none for an in-lap) is
    timed from `times` ({lap: session time it ended}), else from the clock left between the rows.
    `spoiled`: laps not to use (a full-course yellow or a hit in them). None when it cannot be told.
    Returns {"loss_s", "in_lap_s", "out_lap_s", "before_s", "after_s", "after_laps"}."""
    by = {r["lap"]: r for r in rows if isinstance(r.get("lap"), int)}

    def lap_s(n: int) -> float | None:
        r = by.get(n)
        if r is None:
            return None
        t = _num(r.get("lap_time_s"))
        if t is not None and t > 0:
            return t
        if times and n in times and n - 1 in times:
            return times[n] - times[n - 1]
        prev = by.get(n - 1)
        a, b = (_num(prev.get("time_left_s")) if prev else None), _num(r.get("time_left_s"))
        return a - b if a is not None and b is not None and a - b > 0 else None

    def ordinary(n: int) -> float | None:
        r = by.get(n)
        if not r or not r.get("clean") or r.get("pitted") or n in spoiled:
            return None
        return _num(r.get("lap_time_s"))

    still = _num(still_s)
    if still is None or stop_lap in spoiled or stop_lap + 1 in spoiled:
        return None
    in_lap, out_lap = lap_s(stop_lap), lap_s(stop_lap + 1)
    before = [t for t in (ordinary(n) for n in range(stop_lap - 1, stop_lap - 1 - 2 * BEFORE_LAPS, -1)) if t][:BEFORE_LAPS]
    after = [t for t in (ordinary(n) for n in range(stop_lap + 2, stop_lap + 2 + 2 * AFTER_LAPS)) if t][:AFTER_LAPS]
    if in_lap is None or out_lap is None or not before or not after:
        return None
    b, a = statistics.median(before), statistics.mean(after)
    loss = (in_lap - b) + (out_lap - a) - still
    if not LANE_RANGE[0] <= loss <= LANE_RANGE[1]:
        return None
    return {"loss_s": round(loss, 1), "in_lap_s": round(in_lap, 3), "out_lap_s": round(out_lap, 3),
            "before_s": round(b, 3), "after_s": round(a, 3), "after_laps": len(after)}


def track_file(tracks_dir, track_name: str, game: str | None) -> Path | None:
    """The track's file: tracks\\<track>.json (Le Mans Ultimate's map), tracks\\iracing-<track>.json
    (iRacing's). None for the simulator, or with no folder."""
    if not tracks_dir or game not in ("lmu", "iracing"):
        return None
    slug = "".join(ch.lower() if ch.isalnum() else "-" for ch in track_name).strip("-") or "unknown-track"
    return Path(tracks_dir) / (f"iracing-{slug}.json" if game == "iracing" else f"{slug}.json")


_WRITE_LOCK = threading.Lock()     # the track file has more than one writer (the map, the pit lane)


def merge_write(path: Path, updates: dict) -> bool:
    """Write `updates` into the JSON object in `path`, keeping every other key (a track's map and its
    pit lane share the file). One writer at a time in this app (a lock round the read and the write),
    through a temporary file of its own. False when it cannot be written."""
    with _WRITE_LOCK:
        data = {}
        try:
            old = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(old, dict):
                data = old
        except (OSError, ValueError):
            pass
        data.update(updates)
        tmp = path.with_name(f"{path.name}.{os.getpid()}-{threading.get_ident()}.tmp")
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp.write_text(json.dumps(data), encoding="utf-8")
            tmp.replace(path)
            return True
        except OSError:
            try:
                tmp.unlink()
            except OSError:
                pass
            return False


def _agreed(values: list[float]) -> tuple[float, bool] | None:
    """(the figure, whether two or more agree): the median of the largest group of measurements
    within LANE_AGREE_S of one another, else the smallest. None for none."""
    if not values:
        return None
    best = _agreeing(values)
    if len(best) >= 2:
        return round(statistics.median(best), 1), True
    return round(min(values), 1), False


def _agreeing(values: list[float]) -> list[float]:
    """_agreed's largest group of measurements within LANE_AGREE_S of one another ([] for none)."""
    best: list[float] = []
    for v in values:
        group = [x for x in values if abs(x - v) <= LANE_AGREE_S / 2]
        if len(group) > len(best) or (len(group) == len(best) and statistics.median(group) < statistics.median(best)):
            best = group
    return best


LANE_LISTS = ("loss_s", "to_box_s")          # the player's own measurements, plain seconds
# Other samples of the pit lane's loss, each tagged with where it came from (`src`): other cars'
# live visits ("field_s"), drive-throughs ("drive_through_s") and the game's results files
# ("results_s"). Three or more results-file and drive-through samples that agree give the lane
# before the player has two stops of its own here that agree (LaneBook.learnt).
FIELD_LISTS = {"field": "field_s", "drive_through": "drive_through_s", "results": "results_s"}
FIELD_KEEP = 20                                  # the latest samples kept per list and class
LANE_LEARNT_MIN = 3                              # results-file and drive-through samples that must agree
LANE_SOURCES = ("ai", "online", "own")          # offline AI, online, or the player's own car


def _sample(x) -> dict | None:
    """One tagged sample as saved: {"s": seconds, "src": where from, ...}; None when it is not one."""
    if not isinstance(x, dict) or _num(x.get("s")) is None:
        return None
    return dict(x)


class LaneBook:
    """The pit lane of one track, per car class: its loss and the drive from the pit entry to the
    box, measured from the player's stops; and where the pit lane begins. Loaded from the track file
    when there is one, saved to it after each new measurement (a live game only).

    The only code that writes the track file's `pit_lane` block. It loads, keeps and writes back
    every list in it: the player's own (`loss_s`, `to_box_s`), the tagged samples add_field keeps
    (FIELD_LISTS), and anything a later version adds (kept as it is), so no list is ever wiped
    by a save. Old files (the player's lists only) read as before."""

    def __init__(self, path: Path | None = None):
        self.path = path
        self.by_class: dict[str, dict[str, list]] = {}
        self.entry: list[float] = []             # the player's own entries (saved)
        self.seen_entry: list[float] = []        # any car's, this session (not saved)
        self._other: dict = {}                   # keys of the block this version does not know: kept
        self._raw: dict[str, dict] = {}          # per class, values that could not be read: written back as they were
        self._raw_entry = None                   # entry_frac when it could not be read
        self.read_only = False                   # the file or its block could not be read: never written over
        self.dirty = False                       # samples added with save=False, not yet saved
        if path is not None:
            self._load(path)

    def _load(self, path: Path) -> None:
        """The track file's `pit_lane` block. Each class and each list is read on its own: one that
        cannot be read is kept as it was and written back untouched (a later version's shape, a hand
        edit), never dropped. A file or a block that cannot be read at all: nothing is ever saved."""
        try:
            text = path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return                               # no file yet: the first save makes it
        except OSError:
            self.read_only = True
            return
        try:
            whole = json.loads(text)
        except ValueError:
            self.read_only = True                # not JSON: the file (its map too) is left as it is
            return
        if not isinstance(whole, dict):
            self.read_only = True
            return
        data = whole.get("pit_lane")
        if data is None:
            return
        if not isinstance(data, dict) or not isinstance(data.get("by_class", {}), dict):
            self.read_only = True
            return
        self._other = {k: v for k, v in data.items() if k not in ("by_class", "entry_frac")}
        for cls, d in (data.get("by_class") or {}).items():
            cls = str(cls)
            if not isinstance(d, dict):
                self._raw[cls] = d               # a class that cannot be read: kept whole
                continue
            book: dict[str, list] = {}
            for k, v in d.items():
                try:
                    if k in LANE_LISTS or k in FIELD_LISTS.values():
                        if v is not None and not isinstance(v, list):
                            raise TypeError(k)
                    if k in LANE_LISTS:
                        book[k] = [float(x) for x in v or [] if _num(x) is not None][-LANE_KEEP:]
                    elif k in FIELD_LISTS.values():
                        book[k] = [x for x in (_sample(y) for y in v or []) if x is not None][-FIELD_KEEP:]
                    else:
                        book[k] = v              # a list a later version keeps: written back as it is
                except (TypeError, ValueError, AttributeError):
                    self._raw.setdefault(cls, {})[k] = v
            self.by_class[cls] = book
        try:
            if data.get("entry_frac") is not None and not isinstance(data.get("entry_frac"), list):
                raise TypeError("entry_frac")
            self.entry = [float(x) for x in data.get("entry_frac") or [] if _num(x) is not None][-ENTRY_KEEP:]
        except (TypeError, ValueError, AttributeError):
            self._raw_entry = data.get("entry_frac")

    def loss(self, cls: str | None) -> float | None:
        """The pit lane's loss for the class: the median of the measurements that agree (within
        LANE_AGREE_S); with no two agreeing yet, the smallest (a spin, a slow zone or traffic on the
        in-lap or out-lap only ever adds time). None when none is kept."""
        got = _agreed((self.by_class.get(cls or "") or {}).get("loss_s") or [])
        return None if got is None else got[0]

    def loss_from(self, cls: str | None) -> str | None:
        """"measured" once two stops agree, "measured once" until then; None with none kept."""
        got = _agreed((self.by_class.get(cls or "") or {}).get("loss_s") or [])
        return None if got is None else "measured" if got[1] else "measured once"

    def loss_n(self, cls: str | None) -> int | None:
        """The stops loss() rests on: the ones that agree, else 1 (the smallest); None with none kept.
        (What Claude is told: Engineer._sources.)"""
        values = (self.by_class.get(cls or "") or {}).get("loss_s") or []
        if not values:
            return None
        n = len(_agreeing(values))
        return n if n >= 2 else 1

    def to_box(self, cls: str | None) -> float | None:
        got = (self.by_class.get(cls or "") or {}).get("to_box_s")
        return round(statistics.median(got), 1) if got else None

    def entry_frac(self) -> tuple[float, str]:
        """(where the pit lane begins, "measured" from the player's stops / "game" from other cars
        seen going in / "assumed")."""
        if self.entry:
            return round(statistics.median(self.entry), 4), "measured"
        if self.seen_entry:
            return round(statistics.median(self.seen_entry), 4), "game"
        return ENTRY_FRAC_DEFAULT, "assumed"

    def add_stop(self, cls: str, loss_s: float | None, to_box_s: float | None) -> bool:
        """One stop's pit lane, kept (and saved) unless two kept already agree and it is more than
        LANE_AGREE_S from them: a messy stop the checks before missed. False when not kept."""
        d = self.by_class.setdefault(cls or "", {})
        if loss_s is not None:
            got = _agreed(d.get("loss_s") or [])
            if got is not None and got[1] and abs(float(loss_s) - got[0]) > LANE_AGREE_S:
                return False
        for k, v in (("loss_s", loss_s), ("to_box_s", to_box_s)):
            if v is not None:
                d.setdefault(k, []).append(round(float(v), 1))
                del d[k][:-LANE_KEEP]
        self.save()
        return True

    def add_entry(self, frac: float, own: bool) -> None:
        if not 0.0 <= frac < 1.0:
            return
        got = self.entry if own else self.seen_entry
        got.append(round(frac, 4))
        del got[:-ENTRY_KEEP]
        if own:
            self.save()

    def add_field(self, cls: str | None, kind: str, loss_s, src: str | None, save: bool = True) -> bool:
        """One pit lane sample that is not the player's own measurement: `kind` "field" (another car's
        live visit), "drive_through" or "results" (the game's results file), `src` one of LANE_SOURCES
        (else "unknown"). The latest FIELD_KEEP are kept per class. `save` False: kept, written by the
        next save() or save_if_dirty() (one write a lap, not one a car). False when not a sample."""
        key, v = FIELD_LISTS.get(kind), _num(loss_s)
        if key is None or v is None or not LANE_RANGE[0] <= v <= LANE_RANGE[1]:
            return False
        got = self.by_class.setdefault(cls or "", {}).setdefault(key, [])
        got.append({"s": round(v, 1), "src": src if src in LANE_SOURCES else "unknown"})
        del got[:-FIELD_KEEP]
        self.dirty = True
        if save:
            self.save()
        return True

    def field_samples(self, cls: str | None, kind: str) -> list[tuple[float, str]]:
        """The samples add_field keeps for the class: [(seconds, where from), ...], oldest first."""
        key = FIELD_LISTS.get(kind)
        return [(float(x["s"]), str(x.get("src") or "unknown"))
                for x in (self.by_class.get(cls or "") or {}).get(key) or [] if isinstance(x, dict)]

    def learnt(self, cls: str | None) -> tuple[float, int] | None:
        """The pit lane's loss for the class from the game's results files and drive-throughs (any
        car's): (the middle of the largest group within LANE_AGREE_S of one another, how many), once
        LANE_LEARNT_MIN of them agree; else None. Used when the player has no two stops of its own
        here that agree (engineer._pit_times)."""
        values = [v for kind in ("results", "drive_through") for v, _src in self.field_samples(cls, kind)]
        best: list[float] = []
        for v in values:
            group = [x for x in values if abs(x - v) <= LANE_AGREE_S / 2]
            if len(group) > len(best):
                best = group
        if len(best) < LANE_LEARNT_MIN:
            return None
        return round(statistics.median(best), 1), len(best)

    def save_if_dirty(self) -> None:
        if self.dirty:
            self.save()

    def save(self) -> None:
        self.dirty = False
        if self.path is None or self.read_only:
            return
        by_class: dict = {}
        for cls, raw in self._raw.items():
            if cls not in self.by_class or isinstance(raw, dict):
                by_class[cls] = raw
        for cls, book in self.by_class.items():
            raw = by_class.get(cls)
            by_class[cls] = {**raw, **book} if isinstance(raw, dict) else book
        entry = self.entry if self.entry or self._raw_entry is None else self._raw_entry
        merge_write(self.path, {"pit_lane": {**self._other, "by_class": by_class, "entry_frac": entry}})
