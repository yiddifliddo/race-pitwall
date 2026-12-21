"""Every car's pit stops: timed, recorded with what was seen, and judged (what was each stop for?).

There is one tracker of pit visits, undercut.Stints: it follows each car into and out of the pit
lane and times the visit (lane entry, box arrival, box departure, lane exit, a full-course yellow at
any time in it (only a game that has one reports it: iRacing, never Le Mans Ultimate; model.py), a
local yellow in the entry sector, a garage visit). At lane exit it hands the visit
over; FieldStops adds the evidence below and a provisional verdict at once, and FINAL_AFTER_S later,
once the fuel reading after the stop is in, the final verdict. Stints takes the tyre age only from
the final verdict (Stints.apply_tyres), and again if a later revision changes it.

The evidence, per car (CarSnap.pit_detail, from the source; any of it may be missing):
  - the stand: the time the car stood in its box, plus one scoring step (a stand can only be timed to
    the game's scoring update), or the span of pit state 3 ("stopped") when the game fills it for
    other cars and it is at least DRIVE_THROUGH_S. A drive-through is Stints' call alone (stood still
    under DRIVE_THROUGH_S), so the two never disagree. A visit first seen half-way (a car leaving its
    garage at the start, or in the lane when the app starts) is not timed: not a stop, not written.
    Nor is one of a car standing still in the very update it was first seen in the pit lane (a saved
    race resumed with it in its box, a tow, a reset to the pits: undercut.Stints): `partial` as well,
    with `counted` true because its stint ends there. Its stand and its lane are from when it was
    first seen only, so they are left empty, it is not one of the car's stops here and it is not
    written; what went into the car is not known, so its next fill is not estimated from laps;
  - fuel: Le Mans Ultimate's mFuelFraction (0 to 1 of the tank, "fuel or battery"): before = the last
    reading on track, after = the reading FINAL_AFTER_S after the exit; the fill is the difference.
    Only believed once some other car's reading has been seen to move (`fuel_visible`: a server that
    hides it may send a fixed figure). Hidden: estimated from the laps since its last fill x the
    class's burn (PitModel.burn_frac), and marked as estimated;
  - tyres: compound and wear before and after (the car's telemetry slot, where the game fills it). A
    rise of more than WEAR_RISE in a wheel's wear (1 = new) is a change of that wheel: in the owner's
    results files 145 of 3,712 stops rose by more than 0 but less than 0.05, 20 of them with a change
    of compound (short stints: 0.97 comes back as about 0.995), and wear never rises without a stop
    (18 of 97,136 clean lap pairs rose by more than 0.003). Wear reading all zero: not known;
  - a driver change: the driver key (a short salted hash, made fresh each run: never saved) at the
    entry differs from the one at the exit. Only true or false is stored;
  - a penalty served: the count still to serve dropped during the visit; its kind and seconds from
    the earlier "received" line for that car;
  - damage since the car's last stop: contacts and the largest force naming the car, "new suspension
    / engine damage" lines (the message stream, parsed by slot number, names dropped: lmu_source.py),
    and a rise in dents where the slot is filled. Cleared only once a counted service or garage stop
    is final: a drive-through, a stop-go or a second visit on the same lap cannot repair the car, so
    the damage waits for the stop that can.

The verdict (judge), in order:
  1. Seen: the compound changed, or wear rose (or wear was seen on both sides and did not): tyres seen.
  2. The stand explained: expected stand = base + fill time (+ a driver swap beyond the part hidden
     under the fuel) (+ penalty seconds). With damage (a damage line, a dent rise, or dents seen going
     down: the owner's rule for REPAIR?, contacts alone are not damage), a repair takes the time left
     over first; tyres are then not known unless the leftover is more than the repair estimate plus
     TYRES4_SHARE x a four-tyre change. Otherwise: leftover >= TYRES4_SHARE x four tyres -> 4 tyres
     (guess); TYRES2_SHARE to TYRES4_SHARE -> 2 tyres (guess, "tyres?" until a two-tyre time is
     learnt); below -> tyres kept (guess). A 1 to 15 s stand with no fill and a penalty served: the
     penalty, not service. No pit-time model: not known, never a guess. A car whose dents are not
     shown and that had contact: its tyres are never more than a guess (the time over could be a
     repair the game does not show).
  3. The pace check (lap times after the stop): off, until the results-file checks show it helps.
Each fact says how sure it is: "seen", "strong" (a guess that holds whatever the fill was: a full
tank would not explain the stand, or no fill at all would leave no time for tyres; or, with the fill
seen, a leftover STRONG_MARGIN_S clear of the lines) or "guess", with the why in plain words. A long
fuel-only stand can outlast a short fill with tyres, so the verdict always works from the expected
stand for that car's fill, never from the stand alone. iRacing: other cars' fuel and tyres are not in
the telemetry, fuel and tyres are believed to go on together (PitModel.concurrent), so a long fill
hides the tyres ("not known") and every what-for is a guess, never strong.

The stops file: logs\\<track>\\<stamp>-stops.jsonl (Engineer.session_file(track, "-stops")): a
header ({"type": "stops"}: the game, track, class, race length, `fuel_visible`, which telemetry slots
are filled, which pit states and message lines were seen, the standings' field names, the session's
start, the player's car model, the app version; no names, no paths), then one line per stop with its
final verdict (`final_from_exit` true: no reading was taken after the exit, the slot handed on or the
car gone, so its fill is the estimate, for the learning to come to skip), "seen" lines when more is seen
later, and verdict revisions (later stages). history.py
reads only <date>-<time>.jsonl, so the lap readers skip it. When the app restarts mid-race (or starts
during one), the stops file of a race at the same track written within RESUME_AGE_S is resumed when
its session start is within RESUME_START_S of this one's, or earlier (an offline race paused: the
session clock stops, the wall clock does not) with the same race, a field that fits it, and the file
last written after this session's start as worked out now (an earlier race with the same settings
was not; a pause longer than the race so far gives a new file, the safe way round): its stops are
loaded, a half-written last line is closed off, and it is written on.

Standard library only.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import secrets
import time
from dataclasses import dataclass, field
from pathlib import Path

from .stoptime import REPAIR_S_PER_DENT

WEAR_RISE = 0.005          # a wheel's wear (1 = new) rising more than this: that wheel was changed
DRIVE_THROUGH_S = 1.0      # stood less than this: a drive-through, not a stop
GARAGE_VISIT_S = 300.0     # a visit longer than this is a garage visit
FINAL_AFTER_S = 3.0        # the final verdict this long after the lane exit (the fuel reading after)
TYRES4_SHARE = 0.6         # time left over of at least this share of a four-tyre change: four tyres
TYRES2_SHARE = 0.25        # ... at least this share: two tyres; below: tyres kept
PENALTY_STAND_MAX_S = 15.0 # a stand up to this with no fill and a penalty served: the penalty, not service
NO_FILL = 0.02             # a fill below this share of the tank is none (the reading moves in 1/255 steps)
FUEL_MOVE = 2.0 / 255.0    # another car's reading moving this much: the fuel is shown on this server
FUEL_UNSEEN_S = 180.0      # ... not moved in this long with cars running: taken as hidden
STRONG_MARGIN_S = 3.0      # a guess with the fill seen is strong this far from the lines
REPAIR_MIN_S = 5.0         # damage seen and this much time left over: a repair, probably
COVER_STAND_SHARE = 0.9    # iRacing (fuel and tyres together), the tyres hidden in the fuel time: a car
                           # standing this share of a tyre change counts for the cover (0.7.1's rule, a guess)
RESUME_START_S = 60.0      # a stops file of the same session start (s) within this ...
RESUME_AGE_S = 12 * 3600.0 # ... written within this long is resumed after a restart
FILE_VERSION = 1
STOPS_FILE = re.compile(r"^\d{8}-\d{6}-stops\.jsonl$")
WHEELS = ("FL", "FR", "RL", "RR")

_SALT = secrets.token_bytes(16)    # fresh each run: a driver key means nothing outside it


def driver_key(name: str | None) -> str | None:
    """A short salted hash of a driver's name, to tell a driver change without keeping the name.
    The salt is made fresh each run and never saved, so the key is never written anywhere."""
    if not name:
        return None
    return hashlib.blake2b(str(name).encode("utf-8", "replace"), key=_SALT, digest_size=4).hexdigest()


def _num(v) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else None


def _r(v, nd: int = 1):
    v = _num(v)
    return None if v is None else round(v, nd)


@dataclass(frozen=True)
class PitModel:
    """What standing in the box takes for a class: the starting figures (the game's own pit timing for
    the player's class, plans.Assumptions for the rest), with the figures learnt from past stops put
    in where they are sure enough (pitbook.View.model). `parts` names each learnt figure: (figure,
    "learnt", the stops that carry it, "online" / "ai" / "all" / "drive-throughs")."""
    base_s: float = 8.0                    # the fuel hose on and off: only when fuel goes in
    fuel_tank_s: float | None = None       # seconds to put in a whole tank of fuel (0 to 1)
    energy_tank_s: float | None = None     # ... of virtual energy, alongside the fuel
    tyres4_s: float = 18.0                 # four tyres, on top of the fuel (LMU)
    tyres2_s: float | None = None          # two tyres: None until learnt ("tyres?")
    swap_s: float = 20.0                   # a driver swap ...
    swap_alongside: bool = True            # ... alongside the fuel (the longer of the two), else on top
    burn_frac: float | None = None         # the share of a tank the class uses a lap (hidden fills)
    source: str = "assumed"                # "game", "book" (a practice data run's: the car book), "learnt"
                                           # (the fuel's or the tyres' time learnt) or "assumed"
    concurrent: bool = False               # iRacing: fuel and tyres go on together
    parts: tuple = ()                      # the learnt figures in it (pitbook.View.model)

    def fill_s(self, fill: float | None) -> float:
        """Seconds for a fill of `fill` of the tank (0 for none)."""
        if fill is None or fill < NO_FILL:
            return 0.0
        parts = []
        if self.fuel_tank_s:
            parts.append(self.base_s + fill * self.fuel_tank_s)
        if self.energy_tank_s:
            parts.append(fill * self.energy_tank_s)
        return max(parts) if parts else self.base_s

    def tyres_s(self, tyres: int) -> float:
        if tyres >= 3:
            return self.tyres4_s
        if tyres >= 1:
            return self.tyres2_s if self.tyres2_s else 0.5 * self.tyres4_s
        return 0.0

    def stand(self, fill: float | None, tyres: int = 0, swap: bool = False, penalty_s: float = 0.0) -> float:
        """The expected stand for this service."""
        t = self.fill_s(fill)
        if swap:
            t = max(t, self.swap_s) if self.swap_alongside else t + self.swap_s
        ty = self.tyres_s(tyres)
        t = max(t, ty) if self.concurrent else t + ty
        return t + (penalty_s or 0.0)

    def shown(self) -> dict:
        return {"base_s": self.base_s, "fuel_tank_s": _r(self.fuel_tank_s), "energy_tank_s": _r(self.energy_tank_s),
                "tyres4_s": self.tyres4_s, "tyres2_s": self.tyres2_s, "swap_s": self.swap_s,
                "swap_alongside": self.swap_alongside, "burn_frac": _r(self.burn_frac, 4),
                "from": self.source, "concurrent": self.concurrent,
                # Where each learnt figure came from: {"tyres4": {"from": "learnt", "n": 197, "src": "online"}}.
                "parts": {p[0]: {"from": p[1], "n": p[2], "src": p[3]} for p in self.parts}}


# -- the evidence ---------------------------------------------------------------------------------

def readings(car, fuel_ok: bool = True) -> dict:
    """What the source shows of a car now (CarSnap.pit_detail), checked: a value that is not a sensible
    number is None. `fuel_ok` False: the fuel is not believed (hidden on this server)."""
    d = car.pit_detail if isinstance(getattr(car, "pit_detail", None), dict) else {}
    fuel = _num(d.get("fuel"))
    if fuel is not None and not 0.0 <= fuel <= 1.0001:
        fuel = None
    wear = d.get("wear")
    if not (isinstance(wear, (list, tuple)) and len(wear) == 4 and all(_num(w) is not None for w in wear)
            and any(float(w) > 0 for w in wear)):
        wear = None
    dents = d.get("dents")
    dents = int(dents) if isinstance(dents, int) and not isinstance(dents, bool) and dents >= 0 else None
    pens = d.get("penalties")
    pens = int(pens) if isinstance(pens, int) and not isinstance(pens, bool) and pens >= 0 else None
    state = d.get("pit_state")
    state = int(state) if isinstance(state, int) and not isinstance(state, bool) else None
    key = d.get("driver_key") if isinstance(d.get("driver_key"), str) else driver_key(getattr(car, "driver", None))
    return {"fuel": min(1.0, fuel) if fuel is not None and fuel_ok else None, "fuel_raw": fuel,
            "wear": [round(float(w), 4) for w in wear] if wear else None, "dents": dents, "penalties": pens,
            "pit_state": state, "garage": bool(d.get("garage")), "driver": key,
            "compound": getattr(car, "compound", None), "compound_from": getattr(car, "compound_from", None),
            "control": d.get("control") if d.get("control") in ("ai", "online", "player") else None,
            "model": d.get("model") if isinstance(d.get("model"), str) else None, "slot": bool(d.get("slot"))}


def _axles(compound: str) -> tuple[str, str]:
    """('Medium', 'Wet') from 'Medium / Wet' (front / rear); ('Medium', 'Medium') from 'Medium'."""
    parts = [p.strip().lower() for p in str(compound).split("/")]
    return (parts[0], parts[-1]) if parts else ("", "")


def _side(changed: list[bool]) -> str | None:
    """Which pair of wheels (FL FR RL RR) two changed wheels are: front, rear, left or right."""
    return {(1, 1, 0, 0): "front", (0, 0, 1, 1): "rear", (1, 0, 1, 0): "left", (0, 1, 0, 1): "right"}.get(
        tuple(int(x) for x in changed))


def tyres_seen(rec: dict) -> tuple[int | None, str | None, str | None]:
    """Tyres seen at a stop: (wheels changed, the pair for two, the why), or (None, None, None) when not
    seen (no wear both sides, no compound from the game both sides)."""
    wb, wa = rec.get("wear_before"), rec.get("wear_after")
    cb, ca = rec.get("compound_before"), rec.get("compound_after")
    by_compound = None
    if cb and ca and rec.get("compound_seen"):
        (fb, rb), (fa, ra) = _axles(cb), _axles(ca)
        changed = [fb != fa, rb != ra]
        if any(changed):
            by_compound = (2 * sum(changed), None if all(changed) else "front" if changed[0] else "rear",
                           f"compound changed ({cb} to {ca})")
    if wb and wa:
        rose = [a - b > WEAR_RISE for b, a in zip(wb, wa)]
        n = sum(rose)
        if by_compound and n < by_compound[0]:
            return by_compound                       # a change of compound with a small rise: changed
        if n == 0:
            return 0, None, "wear did not rise: tyres kept"
        if n == 2:
            side = _side(rose)
            return 2, side, f"wear rose on two wheels ({side or 'not a pair'})"
        return n, None, "wear rose on all four wheels" if n == 4 else f"wear rose on {n} wheels"
    return by_compound if by_compound else (None, None, None)


def _pct(fill: float) -> str:
    return f"{round(fill * 100):d}%"


def judge(rec: dict, model: PitModel | None, final: bool = False) -> dict:
    """What a stop was for, from its record (see the module notes): {"status", "kind" ("service",
    "drive-through", "penalty", "garage"), "tyres" (4, 3, 2, 0 = kept, None = not known),
    "tyres_how", "side", "fuel" (the fill, 0 to 1), "fuel_how" ("seen", "estimated"), "repair"
    ({"how", "s"}), "swap" ("seen"), "penalty" ({"how", "kind", "s"}), "expected_s", "leftover_s",
    "model_from", "why"}. Pure: the same record always gives the same verdict."""
    why: list[str] = []
    out = {"status": "final" if final else "provisional", "kind": "service", "tyres": None, "tyres_how": None,
           "side": None, "fuel": None, "fuel_how": None, "repair": None, "swap": None, "penalty": None,
           "expected_s": None, "leftover_s": None, "model_from": model.source if model else None, "why": why}
    stand = _num(rec.get("stand_s"))
    if rec.get("partial"):
        out["kind"] = "partial"
        why.append("first seen standing in its box (a race resumed, a tow or a reset to the pits): not timed "
                   "from its pit entry, so what was done is not known" if rec.get("counted") else
                   "first seen in the pit lane or its garage: the visit was not timed, not a stop")
        return out
    if rec.get("garage"):
        out["kind"] = "garage"
        why.append("went to the garage: what was done is not known")
        return out
    if stand is None:
        why.append("not timed")
        return out
    if stand < DRIVE_THROUGH_S:
        out.update(kind="drive-through", tyres=0, tyres_how="seen")
        why.append("drove through without stopping")
        return out
    why.append(f"stood {stand:.0f} s")
    swap = rec.get("driver_change") is True
    if swap:
        out["swap"] = "seen"
        why.append("driver change seen")
    pen = rec.get("penalty") if isinstance(rec.get("penalty"), dict) else None
    pen_s = (_num(pen.get("s")) or 0.0) if pen else 0.0
    if pen:
        out["penalty"] = {"how": "seen", "kind": pen.get("kind"), "s": pen.get("s")}
        why.append(f"served a penalty{' (' + pen['kind'] + ')' if pen.get('kind') else ''}")
    # The fill: seen (both readings believed), else estimated from its laps since the last fill.
    fill = fill_how = None
    fb, fa = _num(rec.get("fuel_before")), _num(rec.get("fuel_after"))
    if fb is not None and fa is not None:
        fill, fill_how = max(0.0, round(fa - fb, 3)), "seen"
    elif _num(rec.get("fill_est")) is not None:
        fill, fill_how = round(float(rec["fill_est"]), 3), "estimated"
    out["fuel"], out["fuel_how"] = fill, fill_how
    seen_n, side, seen_why = tyres_seen(rec)
    dmg = rec.get("damage") if isinstance(rec.get("damage"), dict) else {}
    db, da = rec.get("dents_before"), rec.get("dents_after")
    repaired = isinstance(db, int) and isinstance(da, int) and da < db
    rise = dmg.get("dent_rise") if isinstance(dmg.get("dent_rise"), int) else None
    damage = repaired or bool(dmg.get("lines")) or bool(rise)
    if repaired:
        out["repair"] = {"how": "seen", "s": None}
        why.append(f"dents went from {db} to {da}: repaired")

    # A penalty served on a short stand with no fill: the penalty, not service.
    if pen and stand <= PENALTY_STAND_MAX_S and not swap and (fill is None or fill_how != "seen" or fill < NO_FILL):
        out["kind"] = "penalty"
        if seen_n is not None:
            out.update(tyres=seen_n, tyres_how="seen", side=side)
            why.append(seen_why)
        elif model is not None:
            out["tyres"] = 0
            out["tyres_how"] = "strong" if stand - pen_s < TYRES2_SHARE * model.tyres4_s else "guess"
            why.append("a stop-go, not a service: tyres kept")
        return out

    if seen_n is not None:
        out.update(tyres=seen_n, tyres_how="seen", side=side)
        why.append(seen_why)
    if model is None:
        if seen_n is None:
            why.append("no pit-time figures yet: tyres not known")
        return out
    if fill is None:
        if seen_n is None:
            why.append("no fuel reading and no estimate: tyres not known")
        return out
    tyres_in = seen_n or 0
    expected = model.stand(fill, tyres=tyres_in, swap=swap, penalty_s=pen_s)
    left = stand - expected
    out["expected_s"], out["leftover_s"] = round(expected, 1), round(left, 1)
    words = (f"a fill of {_pct(fill)} takes about {model.fill_s(fill):.0f} s" if fill_how == "seen"
             else f"an estimated fill of about {_pct(fill)} takes about {model.fill_s(fill):.0f} s")
    if fill < NO_FILL:
        words = "no fuel went in" if fill_how == "seen" else "probably no fuel"
    why.append(words)
    t4 = model.tyres4_s

    if damage:
        rep_est = rise * REPAIR_S_PER_DENT if rise else None
        if out["repair"] is None and left > 1.0:
            out["repair"] = {"how": "strong" if left >= REPAIR_MIN_S else "guess", "s": round(left, 1)}
        elif out["repair"] is not None:
            out["repair"]["s"] = round(max(0.0, left), 1)
        if seen_n is None:
            if rep_est is not None and left > rep_est + TYRES4_SHARE * t4:
                out.update(tyres=4, tyres_how="guess")
                why.append(f"{left:.0f} s over: more than a repair of about {rep_est:.0f} s, so probably 4 tyres too")
            else:
                why.append(f"damage seen: the {max(0.0, left):.0f} s over went on the repair; tyres not known")
        elif left > 1.0:
            why.append(f"{left:.0f} s over: the repair, probably")
        return out
    if seen_n is not None:
        return out

    need = t4
    if model.concurrent:
        fuel_t = model.fill_s(fill)
        if fuel_t >= t4 * (1.0 - TYRES2_SHARE):
            why.append("tyres go on while the fuel goes in: hidden inside the fuel time, not known")
            return out
        need = t4 - fuel_t                           # what tyres would add beyond the fuel
    if left >= TYRES4_SHARE * need:
        tyres = 4
        why.append(f"{left:.0f} s over: probably 4 tyres")
    elif left >= TYRES2_SHARE * need:
        tyres = 2
        why.append(f"{left:.0f} s over: perhaps 2 tyres" + ("" if model.tyres2_s else " (tyres?)"))
    else:
        tyres = 0
        why.append("so tyres probably kept" if left < 0.5 * TYRES2_SHARE * need
                   else f"only {left:.0f} s over: tyres probably kept")
    how = "guess"
    if not model.concurrent:
        if fill_how == "seen":
            lines = (TYRES2_SHARE * need, TYRES4_SHARE * need)
            if min(abs(left - x) for x in lines) >= STRONG_MARGIN_S:
                how = "strong"
        else:
            # The fill was estimated: strong only if it holds whatever the fill was.
            if tyres == 4 and stand - model.stand(1.0, swap=swap, penalty_s=pen_s) >= TYRES4_SHARE * need:
                how = "strong"                       # even a full tank leaves time for tyres
            elif tyres == 0 and stand - model.stand(0.0, swap=swap, penalty_s=pen_s) < TYRES2_SHARE * need:
                how = "strong"                       # even no fuel at all leaves no time for tyres
    if how == "strong" and tyres >= 2 and not isinstance(db, int) and (dmg.get("contacts") or dmg.get("max_force")):
        # Its dents are not shown and it had contact: the time over could be a repair the game does
        # not show. Still tyres (no REPAIR? without a damage line or a dent rise), but only a guess.
        how = "guess"
        why.append("damage is not shown for this car and it had contact: the time over could be a repair")
    out.update(tyres=tyres, tyres_how=how)
    return out


def tyre_words(v: dict | None) -> str | None:
    """The verdict's tyres for a chip: "4 TYRES", "2 TYRES LEFT", "KEPT", "TYRES?" (None: nothing)."""
    if not v or v.get("kind") in ("drive-through",):
        return None
    t = v.get("tyres")
    if t is None:
        return "TYRES?" if v.get("kind") == "service" else None
    if t == 0:
        return "KEPT"
    if t == 2:
        return f"2 TYRES {v['side'].upper()}" if v.get("side") else "2 TYRES"
    return f"{t} TYRES"


def changed_tyres(v: dict | None) -> bool:
    """The verdict says tyres were changed, seen or a strong guess (the cover: a reaction)."""
    return bool(v) and (v.get("tyres") or 0) >= 2 and v.get("tyres_how") in ("seen", "strong")


# -- the field's stops ----------------------------------------------------------------------------

@dataclass
class _Book:
    """One car, as FieldStops follows it."""
    number: str
    cls: str
    from_lap: int | None                   # first seen mid-race: the lap it was first seen on (None: from the start)
    n: int = 0                             # its stops so far (the game's count when first seen mid-race)
    last_fill_lap: int | None = 0          # the lap of its last fill (0: the start; None: not known)
    before: dict = field(default_factory=dict)     # the last readings on track
    visit: dict | None = None              # the evidence of the visit under way
    in_pit: bool = False
    stops: list = field(default_factory=list)
    contacts: int = 0                      # since its last stop
    max_force: float = 0.0
    lines: set = field(default_factory=set)
    dents_ref: int | None = None           # its dents after its last stop (or when first seen)
    pen_kind: str | None = None            # the last penalty given to it, from the message stream
    pen_s: float | None = None
    requested: bool = False                # pit state 1 seen on track since its last visit
    model: str | None = None
    control: str | None = None
    box_react: bool | None = None          # the cover's last answer while it stood in its box this visit
    last_visit: dict | None = None         # its latest visit's record (a partial one too: never a stop)


class FieldStops:
    """Every car's stops this race, with the evidence and the verdicts, and the stops file.

    Each update: observe() (the readings, before Stints.update), stream() (the message stream's
    lines), then add_visit() for each visit Stints hands over, then take_finals() for Stints'
    tyre ages (Engineer.update does this). state() is the summary for the Engineer's state."""

    def __init__(self, game: str | None = None, wall=time.time):
        self.game = game
        self.cars: dict[int, _Book] = {}
        self.stops: list[dict] = []
        self.rev = 0                             # changes when a stop or a verdict changes
        self.seen = {"fuel": None, "wear": False, "compound": False, "dents": False, "slot": False,
                     "pit_states": set(), "lines": set()}
        self.fields: list[str] | None = None     # the game's standings field names (names of drivers never)
        self.path: Path | None = None
        self.info: dict = {}                     # the header's race facts (start())
        self.resumed_from: str | None = None
        self._path_fn = None
        self._header_done = False
        self._seen_written: str | None = None
        self._pending: list[dict] = []
        self._finals: list[dict] = []
        self._restore: dict[int, dict] = {}
        self._wall = wall
        self._fuel_span: dict[int, list[float]] = {}
        self._first_s: float | None = None
        self._step_s: float | None = None
        self._dedupe: set = set()

    # -- the race and its file ---------------------------------------------------------------
    def now_wall(self) -> float:
        """The wall clock (seconds since 1970): time.time(), or the clock a test gives."""
        return self._wall()

    def start(self, info: dict, path_fn=None, folder: Path | None = None, now_s: float | None = None,
              cars=None) -> bool:
        """The race this is: `info` {"game", "track", "class", "race_s", "max_laps", "session_start"
        (wall-clock seconds the session began), "car_model", "app_version"}; `path_fn` makes the new
        stops file's path when the first line is written; `folder` the track's log folder to look in
        for a file to resume; `now_s` the session time now (a file with a stop later than it is
        another session's); `cars` the field now (for a race paused for a while: _resume). True when
        one was resumed."""
        self.info = dict(info)
        self.game = info.get("game", self.game)
        self._path_fn = path_fn
        if folder is not None:
            return self._resume(Path(folder), now_s, cars)
        return False

    def _resume(self, folder: Path, now_s: float | None = None, cars=None) -> bool:
        """A stops file of this very race, picked up again: same game and track, written within
        RESUME_AGE_S, no stop later than the session's clock now, and either its session start within
        RESUME_START_S of this one's, or (an offline race paused: the session clock stops, the wall
        clock does not, so the start worked out now is later) an earlier start with the same class,
        race length and lap limit, the file last written after the start worked out now (an earlier
        race with the same settings was not), and every car in it that is in the field now (same slot,
        same number) with no more stops in the file than the game counts for it and no stop past its
        laps."""
        if not folder.is_dir():
            return False
        now = self._wall()
        start = _num(self.info.get("session_start"))
        try:
            files = sorted((f for f in folder.iterdir() if STOPS_FILE.match(f.name)), reverse=True)
        except OSError:
            return False
        for f in files:
            try:
                mtime = f.stat().st_mtime
                if now - mtime > RESUME_AGE_S:
                    continue
                with f.open(encoding="utf-8") as fh:
                    header = json.loads(fh.readline() or "{}")
            except (OSError, ValueError):
                continue
            if not isinstance(header, dict) or header.get("type") != "stops":
                continue
            if header.get("game") != self.info.get("game") or header.get("track") != self.info.get("track"):
                continue
            their = _num(header.get("session_start"))
            if start is None or their is None:
                continue
            if now_s is not None and _last_out(f) > now_s + 5.0:
                continue                         # a stop later than the session's clock now: another session
            # Paused: the file must have been written after this session's start as worked out now (an
            # earlier race with the same settings was last written before this one began). A pause
            # after its last row longer than the race so far at that row fails this: a new file, the
            # safe way round.
            if abs(their - start) > RESUME_START_S and not (
                    their < start and mtime > start
                    and all(header.get(k) == self.info.get(k) for k in ("class", "race_s", "max_laps"))
                    and _same_field(f, cars)):
                continue
            if not _ends_line(f):
                continue
            self._load(f)
            self.path, self._header_done, self.resumed_from = f, True, f.name
            return True
        return False

    def _load(self, path: Path) -> None:
        """A stops file read back (resume): its stops, what it had seen, each car's count."""
        by_key: dict[tuple, dict] = {}
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                row = json.loads(line)
            except ValueError:
                continue                         # a half-written last line
            if not isinstance(row, dict):
                continue
            kind = row.get("type")
            if kind in ("stops", "seen"):
                self._merge_seen(row)
            elif kind == "stop" and isinstance(row.get("car"), int):
                rec = {k: v for k, v in row.items() if k != "type"}
                rec["resumed"] = True
                self.stops.append(rec)
                by_key[(rec["car"], rec.get("n"), rec.get("lap"))] = rec
            elif kind == "verdict":
                rec = by_key.get((row.get("car"), row.get("n"), row.get("lap")))
                if rec is not None and isinstance(row.get("verdict"), dict):
                    rec["verdict"] = row["verdict"]
        for rec in self.stops:
            # Per slot, the car that held it last: a slot handed on in the file (another number or
            # class) gives back only the later car's stops (the earlier car's stay in the race's list).
            cid = rec["car"]
            r = self._restore.get(cid)
            if r is None or other_car(r.get("number"), r.get("cls"), _Car(rec.get("number"), rec.get("cls"))):
                r = self._restore[cid] = {"number": rec.get("number"), "cls": rec.get("cls"),
                                          "from_lap": rec.get("from_lap"), "stops": []}
            r["stops"].append(rec)
        self.rev += 1

    def _merge_seen(self, row: dict) -> None:
        if row.get("fuel_visible") is not None and self.seen["fuel"] is not True:
            self.seen["fuel"] = row["fuel_visible"]
        for k in ("wear", "compound", "dents", "slot"):
            if (row.get("slots") or {}).get(k):
                self.seen[k] = True
        self.seen["pit_states"] |= {x for x in row.get("pit_states") or [] if isinstance(x, int)}
        self.seen["lines"] |= {x for x in row.get("lines") or [] if isinstance(x, str)}
        if row.get("standings_fields") and not self.fields:
            self.fields = [str(x) for x in row["standings_fields"]]

    def restored_stints(self) -> dict[int, dict]:
        """The stops of a resumed file, for undercut.Stints.restore: {car id: {"number", "first_laps",
        "stops": [lap, ...], "stands": [...], "marks": [(lap, laps at the exit, tyres), ...]}}."""
        out = {}
        for cid, r in self._restore.items():
            stops = [s for s in r["stops"] if not s.get("drive_through") and isinstance(s.get("lap"), int)
                     and s.get("counted", True)]
            out[cid] = {"number": r.get("number"),
                        "first_laps": 0 if r.get("from_lap") is None else max(0, int(r["from_lap"]) - 1),
                        "stops": [s["lap"] for s in stops], "stands": [s.get("stand_raw_s") for s in stops],
                        "marks": [(s["lap"], s.get("laps_out", s["lap"]), (s.get("verdict") or {}).get("tyres"),
                                   (s.get("verdict") or {}).get("side")) for s in stops]}
        return out

    def _seen_row(self) -> dict:
        return {"fuel_visible": self.seen["fuel"],
                "slots": {k: bool(self.seen[k]) for k in ("compound", "wear", "dents", "slot")},
                "pit_states": sorted(self.seen["pit_states"]), "lines": sorted(self.seen["lines"]),
                "standings_fields": self.fields}

    def _write(self, row: dict) -> None:
        if self.path is None and self._path_fn is not None:
            try:
                self.path = self._path_fn()
            except OSError:
                self.path = None
            self._path_fn = None
        if self.path is None:
            return
        try:
            with self.path.open("a", encoding="utf-8") as f:
                seen = self._seen_row()
                stamp = json.dumps(seen, sort_keys=True)
                if not self._header_done:
                    f.write(json.dumps({"type": "stops", "version": FILE_VERSION, **self.info, **seen}) + "\n")
                    self._header_done = True
                elif stamp != self._seen_written:
                    f.write(json.dumps({"type": "seen", **seen}) + "\n")
                self._seen_written = stamp
                f.write(json.dumps(row) + "\n")
        except OSError:
            pass

    # -- each update ---------------------------------------------------------------------------
    def note_fields(self, names) -> None:
        """The game's standings field names (their names only: no values)."""
        if names and not self.fields and isinstance(names, (list, tuple)):
            self.fields = sorted({str(x)[:40] for x in names if isinstance(x, str)})[:80]

    def stream(self, events, now_s: float | None = None) -> None:
        """The message stream's lines, already parsed by slot number with the names dropped
        (lmu_source.parse_stream): {"kind": "contact", "car", "other", "force"} / {"kind": "damage",
        "car", "part"} / {"kind": "penalty", "car", "penalty", "s"}. Deduped by (time, kind, cars)."""
        for e in events or []:
            if not isinstance(e, dict):
                continue
            key = (e.get("et"), e.get("kind"), e.get("car"), e.get("other"), e.get("part"), e.get("force"))
            if e.get("et") is not None:
                if key in self._dedupe:
                    continue
                self._dedupe.add(key)
                if len(self._dedupe) > 2000:
                    self._dedupe.clear()
            kind = e.get("kind")
            if kind in ("contact", "damage", "penalty"):
                self.seen["lines"].add(kind)
            for cid in (e.get("car"), e.get("other")) if kind == "contact" else (e.get("car"),):
                b = self.cars.get(cid) if isinstance(cid, int) else None
                if b is None:
                    continue
                if kind == "contact":
                    b.contacts += 1
                    b.max_force = max(b.max_force, _num(e.get("force")) or 0.0)
                elif kind == "damage" and e.get("part") in ("suspension", "engine"):
                    b.lines.add(e["part"])
                elif kind == "penalty":
                    b.pen_kind, b.pen_s = e.get("penalty"), _num(e.get("s"))

    def _book(self, c) -> _Book:
        b = self.cars.get(c.id)
        if b is not None and other_car(b.number, b.cls, c):
            # The slot handed to another car (online, after a driver left): a book of its own, as for
            # a car first seen mid-race; the old car's stops stay in the race's list and its file.
            b = None
            self._fuel_span.pop(c.id, None)
        if b is None:
            mid = c.laps > 1
            b = _Book(number=str(c.number), cls=c.cls, from_lap=c.laps + 1 if mid else None,
                      n=max(0, int(c.pit_stops or 0)) if mid else 0, last_fill_lap=None if mid else 0)
            # A resumed file's stops for this slot, if its number matches. One that does not is kept
            # and tried again whenever the slot starts a book: on LMU a car whose name has no number
            # shows its slot id until the web API's standings come in, then its real number.
            r = self._restore.get(c.id)
            if r is not None and str(r.get("number")) == str(c.number):
                del self._restore[c.id]
                recs = r["stops"]
                b.from_lap = r.get("from_lap")
                b.stops = recs
                b.n = max([s.get("n") or 0 for s in recs] + [b.n])
                fills = [s["lap"] for s in recs if isinstance(s.get("lap"), int)
                         and (s.get("verdict") or {}).get("kind") == "service"]
                b.last_fill_lap = fills[-1] if fills else (0 if b.from_lap is None else None)
            self.cars[c.id] = b
        return b

    def observe(self, now_s: float, cars, own_id: int | None = None, step_s: float | None = None) -> None:
        """This update's readings of every car: the last ones on track before a visit, the evidence
        during it; and the final verdicts of the stops whose reading after is now due."""
        if self._first_s is None:
            self._first_s = now_s
        if step_s:
            self._step_s = step_s
        any_fuel = False
        for c in cars:
            r = readings(c, fuel_ok=True)
            other = c.id != own_id
            if other:
                if r["fuel_raw"] is not None:
                    any_fuel = True
                    span = self._fuel_span.setdefault(c.id, [r["fuel_raw"], r["fuel_raw"]])
                    span[0], span[1] = min(span[0], r["fuel_raw"]), max(span[1], r["fuel_raw"])
                    if span[1] - span[0] >= FUEL_MOVE:
                        self.seen["fuel"] = True
                if r["wear"]:
                    self.seen["wear"] = True
                if r["compound"] and r["compound_from"] == "game":
                    self.seen["compound"] = True
                if r["slot"]:
                    self.seen["slot"] = True
                    if r["dents"] is not None:
                        self.seen["dents"] = True
                if r["pit_state"] in (1, 3):
                    self.seen["pit_states"].add(r["pit_state"])
            b = self._book(c)
            b.model = r["model"] or b.model
            b.control = r["control"] or b.control
            if not c.in_pit:
                if b.visit is None:
                    for k in ("fuel_raw", "wear", "dents", "penalties", "driver", "compound", "compound_from"):
                        if r[k] is not None:
                            b.before[k] = r[k]
                    if r["dents"] is not None and b.dents_ref is None:
                        b.dents_ref = r["dents"]
                    if r["pit_state"] == 1:
                        b.requested = True
            else:
                v = b.visit
                if v is None:
                    v = b.visit = {"pen_in": b.before.get("penalties"), "driver_in": b.before.get("driver"),
                                   "request": b.requested, "states": set(), "s3": None, "garage": False,
                                   "pen_now": None, "driver_out": None}
                    b.requested = False
                if r["pit_state"] is not None:
                    v["states"].add(r["pit_state"])
                    if r["pit_state"] == 3:
                        v["s3"] = (now_s, now_s) if v["s3"] is None else (v["s3"][0], now_s)
                v["garage"] = v["garage"] or r["garage"]
                if r["penalties"] is not None:
                    v["pen_now"] = r["penalties"]
                if r["driver"]:
                    v["driver_out"] = r["driver"]
            b.in_pit = c.in_pit
        if self.seen["fuel"] is None and len(cars) > 1 and (not any_fuel or now_s - self._first_s > FUEL_UNSEEN_S):
            # No other car's fuel given at all (iRacing), or given but never moving: hidden. (True once
            # any other car's reading moves, whenever that is.)
            self.seen["fuel"] = False
        by_id = {c.id: c for c in cars}
        for rec in list(self._pending):
            if now_s < rec["_due"]:
                continue
            self._pending.remove(rec)
            c = by_id.get(rec["car"])
            if c is not None and not c.in_pit and not other_car(rec.get("number"), rec.get("cls"), c):
                self._after(rec, readings(c))
            else:
                # No reading after (the slot handed to another car since the exit, or the car gone or
                # back in the lane): the readings from the exit are kept, but not its fuel, which can
                # still be the reading from before the stop, so the fill falls back to the estimate.
                # Marked, for the learning to come to skip.
                rec["fuel_after"] = None
                rec["final_from_exit"] = True
            rec["verdict"] = judge(rec, rec.get("_model"), final=True)
            self._finished(rec)

    @property
    def fuel_visible(self) -> bool | None:
        return self.seen["fuel"]

    def _after(self, rec: dict, r: dict) -> None:
        """The readings after the stop (at the exit; again FINAL_AFTER_S later)."""
        if self.seen["fuel"] is True and rec.get("fuel_before") is not None and r["fuel_raw"] is not None:
            rec["fuel_after"] = round(min(1.0, r["fuel_raw"]), 4)
        if r["wear"]:
            rec["wear_after"] = r["wear"]
        if r["compound"]:
            rec["compound_after"] = r["compound"]
            rec["compound_seen"] = bool(rec.get("compound_before")) and r["compound_from"] == "game" \
                and rec.get("_compound_from_before") == "game"
        if r["dents"] is not None:
            rec["dents_after"] = r["dents"]

    def add_visit(self, car, visit: dict, model: PitModel | None, own: bool = False) -> dict:
        """A visit Stints has finished (undercut.Stints.take_visits): the stop record with the evidence
        and a provisional verdict. Returns the record."""
        b = self._book(car)
        ev, b.visit = b.visit or {}, None
        box_react, b.box_react = b.box_react, None
        before = dict(b.before)
        stood = _num(visit.get("stood_s"))
        step = _num(visit.get("step_s")) or self._step_s or 0.0
        lap = visit.get("lap")
        counted = bool(visit.get("counted"))
        partial = bool(visit.get("partial"))
        # A drive-through is decided in one place: Stints' (the time stood still, by speed). The pit
        # state's span is only used for a stop's stand, never to make a stop a drive-through.
        if partial:
            drive = False
        elif counted and "drive_through" in visit:
            drive = bool(visit["drive_through"])
        else:
            drive = stood is not None and stood < DRIVE_THROUGH_S
        stand, stand_from = None, None
        if stood is not None and not partial:
            if drive:
                stand, stand_from = stood, "updates"
            else:
                stand, stand_from = (stood + step if visit.get("box_s") is not None else stood), "updates"
                s3 = ev.get("s3")
                if s3 is not None and visit.get("box_s") is not None and s3[1] - s3[0] >= DRIVE_THROUGH_S:
                    stand, stand_from = s3[1] - s3[0] + step, "pit state"
        if counted and not drive and not partial:
            b.n += 1
        in_s, out_s = _num(visit.get("in_s")), _num(visit.get("out_s"))
        rec = {"car": car.id, "number": str(car.number), "cls": car.cls, "model": b.model, "own": bool(own),
               "control": b.control, "n": b.n, "lap": lap, "laps_out": visit.get("laps_out"), "counted": counted,
               "from_lap": b.from_lap,
               "in_s": _r(in_s), "box_s": _r(visit.get("box_s")), "box_out_s": _r(visit.get("box_out_s")),
               "out_s": _r(out_s), "step_s": _r(step, 2), "stand_s": _r(stand), "stand_from": stand_from,
               "stand_raw_s": _r(stood),
               # (A visit not timed from its entry: `in_s` is only when it was first seen, so no lane.)
               "lane_s": _r(out_s - in_s - (stand or 0.0)) if in_s is not None and out_s is not None
               and not partial else None,
               "lane_loss_s": None,
               "fcy": bool(visit.get("fcy")), "yellow": bool(visit.get("yellow")),
               "garage": bool(visit.get("garage") or ev.get("garage")), "drive_through": drive,
               "partial": partial, "second_visit": not counted and not partial,
               "pit_request_seen": bool(ev.get("request")) if ev else None,
               "pit_states": sorted(ev.get("states") or []),
               "fuel_before": None, "fuel_after": None, "fill_est": None, "fuel_seen": self.seen["fuel"],
               "compound_before": before.get("compound"), "compound_after": None, "compound_seen": False,
               "wear_before": before.get("wear"), "wear_after": None,
               "dents_before": before.get("dents"), "dents_after": None,
               "driver_change": None, "penalty": None, "damage": None, "final_from_exit": False}
        rec["_compound_from_before"] = before.get("compound_from")
        if self.seen["fuel"] is True and before.get("fuel_raw") is not None:
            rec["fuel_before"] = round(min(1.0, before["fuel_raw"]), 4)
        if ev.get("driver_in") and ev.get("driver_out"):
            rec["driver_change"] = ev["driver_in"] != ev["driver_out"]
        if isinstance(ev.get("pen_in"), int) and isinstance(ev.get("pen_now"), int) and ev["pen_now"] < ev["pen_in"]:
            rec["penalty"] = {"kind": b.pen_kind, "s": b.pen_s}
        rise = None
        if isinstance(before.get("dents"), int) and b.dents_ref is not None:
            rise = max(0, before["dents"] - b.dents_ref)
        # The damage since its last stop. Cleared only once a stop that could have repaired it is final
        # (_finished): a drive-through, a stop-go or a second visit on the same lap leaves it.
        rec["damage"] = {"contacts": b.contacts, "max_force": round(b.max_force, 2), "lines": sorted(b.lines),
                         "dent_rise": rise}
        if model is not None and model.burn_frac and b.last_fill_lap is not None and isinstance(lap, int):
            rec["fill_est"] = round(min(1.0, max(0.0, (lap - b.last_fill_lap) * model.burn_frac)), 3)
        self._after(rec, readings(car))
        rec["_model"] = model
        rec["_box_react"] = box_react
        rec["_due"] = (out_s if out_s is not None else 0.0) + FINAL_AFTER_S
        rec["verdict"] = judge(rec, model, final=False)
        b.last_visit = rec
        if partial:
            # First seen in the pit lane or its garage (a car leaving its garage at the start, or any
            # car in the lane when the app starts), or standing still in its box in the update it was
            # first seen there (a race resumed, a tow, a reset: `counted`, its stint ends): not timed,
            # so not a stop. Kept only as its latest visit (the lane's loss goes to it, not to its
            # last stop); not in the stops or the file. At Barcelona such a visit was written as a
            # stop with a 13 s pit lane (the time from first seen to the exit, less the stand).
            rec["verdict"]["status"] = "final"
            if counted:
                # It stood in its box: whether it took fuel is not known, so its next stop's fill is
                # not estimated from its laps since a fill it may no longer be on.
                b.last_fill_lap = None
            return rec
        b.stops.append(rec)
        self.stops.append(rec)
        self._pending.append(rec)
        self.rev += 1
        return rec

    def _finished(self, rec: dict) -> None:
        b = self.cars.get(rec["car"])
        v = rec["verdict"]
        if b is not None and any(s is rec for s in b.stops):     # still its book (not a slot handed on)
            if v.get("kind") == "service" and not rec.get("drive_through") and isinstance(rec.get("lap"), int):
                if v.get("fuel_how") != "seen" or (v.get("fuel") or 0) >= NO_FILL:
                    b.last_fill_lap = rec["lap"]
            if v.get("kind") in ("service", "garage") and rec.get("counted") and not rec.get("drive_through"):
                # A stop that could have repaired the car: the damage it was judged with is cleared
                # (any seen since its exit stays), and its dents after are the new reference.
                d = rec.get("damage") or {}
                b.contacts = max(0, b.contacts - int(d.get("contacts") or 0))
                if not b.contacts:
                    b.max_force = 0.0
                b.lines -= set(d.get("lines") or [])
                if isinstance(rec.get("dents_after"), int):
                    b.dents_ref = rec["dents_after"]
        self._finals.append(rec)
        self.rev += 1
        self._write({"type": "stop", **self.public(rec)})

    @staticmethod
    def public(rec: dict) -> dict:
        """A stop record without the working keys (as written and as sent)."""
        return {k: v for k, v in rec.items() if not k.startswith("_")}

    def set_lane(self, cid: int, loss_s: float | None) -> dict | None:
        """The pit lane's loss for a car's latest stop (Engineer._seen_lane, worked out at the exit)."""
        b = self.cars.get(cid)
        if b is None or b.last_visit is None or loss_s is None:
            return None
        rec = b.last_visit                       # its latest visit: a partial one is never its last stop
        rec["lane_loss_s"] = round(float(loss_s), 1)
        return rec

    def take_finals(self) -> list[dict]:
        """The stops whose final verdict came in since the last call (for Stints.apply_tyres)."""
        out, self._finals = self._finals, []
        return out

    # -- for the cover --------------------------------------------------------------------------
    def likely_fill(self, cid: int, lap: int | None, model: PitModel | None) -> float:
        """The fill a car in its box now is likely taking: its tank topped up (fuel seen: 1 - the reading
        before), else its laps since its last fill x the class's burn, else a full tank."""
        b = self.cars.get(cid)
        if b is None:
            return 1.0
        if self.seen["fuel"] is True and b.before.get("fuel_raw") is not None:
            return max(0.0, 1.0 - b.before["fuel_raw"])
        if model is not None and model.burn_frac and b.last_fill_lap is not None and lap is not None:
            return min(1.0, max(0.0, (lap - b.last_fill_lap) * model.burn_frac))
        return 1.0

    def boxed_for_tyres(self, cid: int, stood_s: float | None, model: PitModel | None, lap: int | None = None) -> bool:
        """A car standing in its box counts as stopping for tyres (the reactive cover) once it has stood
        longer than its expected stand with no tyres (its likely fill, a driver change seen in the box,
        a penalty served, a repair of the dents it gained since its last stop), plus TYRES4_SHARE of a
        four-tyre change. Below that it is in the lane: a splash or a fuel-only stop never counts. A
        damage line since its last stop with no dent count to size the repair, or contact with its
        dents not shown (judge() makes its tyres a guess at most): not counted until its verdict.
        iRacing (fuel and tyres together): what tyres would add beyond the fuel, as judge(); with the
        tyres hidden in the fuel time, COVER_STAND_SHARE of a tyre change (0.7.1's rule, a guess)."""
        if stood_s is None or model is None:
            return False
        b = self.cars.get(cid)
        v = (b.visit if b is not None else None) or {}
        swap = bool(v.get("driver_in") and v.get("driver_out") and v["driver_in"] != v["driver_out"])
        pen_s = 0.0
        if b is not None and isinstance(v.get("pen_in"), int) and isinstance(v.get("pen_now"), int) \
                and v["pen_now"] < v["pen_in"]:
            pen_s = b.pen_s or 0.0
        rise = None
        if b is not None and isinstance(b.before.get("dents"), int) and b.dents_ref is not None:
            rise = max(0, b.before["dents"] - b.dents_ref)
        if b is not None and b.lines and not rise:
            react = False                        # damaged, the repair's size not known: wait for the verdict
        elif b is not None and not model.concurrent and not isinstance(b.before.get("dents"), int) \
                and (b.contacts or b.max_force > 0):
            # Its dents are not shown and it had contact: judge() makes its tyres a guess at most (the
            # time over could be a repair the game does not show), and a guess never counts on LMU.
            react = False
        else:
            fill = self.likely_fill(cid, lap, model)
            repair = rise * REPAIR_S_PER_DENT if rise else 0.0
            t4 = model.tyres4_s
            if model.concurrent:
                fuel_t = model.stand(fill, swap=swap)
                if fuel_t < t4 * (1.0 - TYRES2_SHARE):
                    need = fuel_t + TYRES4_SHARE * (t4 - fuel_t)
                else:
                    need = COVER_STAND_SHARE * t4    # the tyres hidden in the fuel time: 0.7.1's rule
                react = stood_s > need + pen_s + repair
            else:
                react = stood_s > model.stand(fill, swap=swap, penalty_s=pen_s) + repair + TYRES4_SHARE * t4
        if b is not None:
            b.box_react = react
        return react

    def reacted(self, cid: int, lap: int | None) -> bool:
        """After a car's stop on `lap`: whether its final verdict says tyres changed (seen or a strong
        guess). Until the final verdict (the fuel reading after the stop may lag at the exit), tyres
        seen changing, else the answer it had standing in its box. iRacing (guesses only): a guess of
        two or more tyres, or tyres not known with a stand of COVER_STAND_SHARE of a tyre change
        (0.7.1's rule), also counts."""
        b = self.cars.get(cid)
        if b is None:
            return False
        rec = next((s for s in reversed(b.stops) if s.get("lap") == lap and not s.get("drive_through")), None)
        if rec is None:
            return False
        v = rec.get("verdict") or {}
        if v.get("status") != "final":
            # The fill at the exit may be the reading from before the stop: only what was seen (the wear,
            # the compound) counts yet, else the answer it had in its box.
            return (changed_tyres(v) and v.get("tyres_how") == "seen") or bool(rec.get("_box_react"))
        if changed_tyres(v):
            return True
        model = rec.get("_model")
        if (model.concurrent if model is not None else self.game == "iracing") and v.get("kind") == "service":
            if (v.get("tyres") or 0) >= 2:
                return True
            t4 = model.tyres4_s if model is not None else PitModel().tyres4_s
            stand = _num(rec.get("stand_s"))
            return v.get("tyres") is None and not v.get("repair") and stand is not None \
                and stand >= COVER_STAND_SHARE * t4
        return False

    def last_stop(self, cid: int) -> dict | None:
        b = self.cars.get(cid)
        return b.stops[-1] if b and b.stops else None

    # -- the summary ----------------------------------------------------------------------------
    def state(self, cars, stood=None, models: dict | None = None) -> dict:
        """For the Engineer's state["stops"]: per car its count and its last stop in short; how much the
        game shows; the pit models used. No names. `stood`: car id -> seconds stood now in its box."""
        out = {}
        for c in cars:
            b = self.cars.get(c.id)
            if b is None:
                continue
            last = b.stops[-1] if b.stops else None
            row = {"number": b.number, "cls": b.cls, "model": b.model, "stops": b.n, "from_lap": b.from_lap,
                   "in_pit": bool(c.in_pit), "garage": bool(b.visit and b.visit.get("garage")),
                   "stood_s": _r(stood(c.id)) if stood and c.in_pit else None,
                   "last": None if last is None else brief(last)}
            out[str(c.id)] = row
        return {"rev": self.rev, "game": self.game, "fuel_visible": self.seen["fuel"],
                "guesses_only": self.game == "iracing",
                "seen": {"slots": {k: bool(self.seen[k]) for k in ("compound", "wear", "dents")},
                         "pit_states": sorted(self.seen["pit_states"]), "lines": sorted(self.seen["lines"])},
                "resumed": self.resumed_from is not None,
                "models": {k: m.shown() for k, m in (models or {}).items()},
                "cars": out}


def _last_out(path: Path) -> float:
    """The latest lane exit (session time) of the stops in a stops file (0 with none)."""
    last = 0.0
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if isinstance(row, dict) and row.get("type") == "stop":
                last = max(last, _num(row.get("out_s")) or 0.0)
    except OSError:
        pass
    return last


@dataclass
class _Car:
    """A car's number and class from a stops file's line, for other_car()."""
    number: str | None
    cls: str | None


def other_car(number, cls, c) -> bool:
    """A slot now holding another car than the one first seen in it: its number (or class) changed.
    A number or class not given (empty) on either side is not a change."""
    now_n, now_c = str(getattr(c, "number", "") or ""), str(getattr(c, "cls", "") or "")
    return bool((number and now_n and str(number) != now_n) or (cls and now_c and str(cls) != now_c))


def _same_field(path: Path, cars) -> bool:
    """Whether the field now can be the one a stops file was written for (a paused race resumed):
    at least one car in the file is in the field now (same slot, same number), and every such car
    has no more stops in the file than the game counts for it, and none past its laps."""
    if not cars:
        return False
    now = {c.id: c for c in cars}
    seen: dict[int, list] = {}
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if not (isinstance(row, dict) and row.get("type") == "stop" and isinstance(row.get("car"), int)):
                continue
            if row.get("drive_through") or row.get("partial") or not row.get("counted", True):
                continue
            got = seen.get(row["car"])
            if got is None or other_car(got[0], got[3], _Car(row.get("number"), row.get("cls"))):
                got = seen[row["car"]] = [row.get("number"), 0, 0, row.get("cls")]   # the slot's last car
            got[1] = max(got[1], row.get("n") or 0)
            got[2] = max(got[2], row.get("lap") if isinstance(row.get("lap"), int) else 0)
    except OSError:
        return False
    matched = 0
    for cid, (number, n, lap, _cls) in seen.items():
        c = now.get(cid)
        if c is None or str(c.number) != str(number):
            continue
        if n > max(0, int(getattr(c, "pit_stops", 0) or 0)) or lap > c.laps + 1:
            return False
        matched += 1
    return matched > 0


def _ends_line(path: Path) -> bool:
    """A stops file ends with a whole line (an app that stopped mid-write leaves half of one): the
    half line is closed off so the next row is not joined to it. False when it cannot be written."""
    try:
        with path.open("rb+") as f:
            f.seek(0, 2)
            if f.tell() == 0:
                return True
            f.seek(-1, 2)
            if f.read(1) != b"\n":
                f.seek(0, 2)
                f.write(b"\n")
        return True
    except OSError:
        return False


def brief(rec: dict) -> dict:
    """A stop in short, for the state: when, how long, and what for (the why stays in the record)."""
    v = rec.get("verdict") or {}
    return {"n": rec.get("n"), "lap": rec.get("lap"), "stand_s": rec.get("stand_s"),
            "lane_loss_s": rec.get("lane_loss_s"), "kind": v.get("kind"), "status": v.get("status"),
            "tyres": v.get("tyres"), "tyres_how": v.get("tyres_how"), "side": v.get("side"),
            "tyre_words": tyre_words(v), "compound": rec.get("compound_after"),
            "fuel": v.get("fuel"), "fuel_how": v.get("fuel_how"),
            "repair": (v.get("repair") or {}).get("how"), "swap": bool(v.get("swap")),
            "penalty": (v.get("penalty") or {}).get("kind") if v.get("penalty") else None,
            "fcy": rec.get("fcy"), "drive_through": rec.get("drive_through"), "garage": rec.get("garage")}
