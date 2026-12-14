"""The pit-stop log: every stop the player makes, what it did, how long it took against what was
expected, and why a slow one was slow.

Live (`PitStopTracker`, fed every update by engineer.py): from the pit lane entry to its exit, the
time in the lane, the time stood still, the fuel and energy added, which tyres were changed, the
kind of tyre before and after, a driver change, a penalty served, contact in the pit lane and body
damage repaired (Le Mans Ultimate), and what was expected: the plan's estimate for the stop and the
game's pit-menu estimate of the time stood still. The finished stop goes into the lap log on the
next lap row ("stop"), so it is kept with the race.

Afterwards (`session_stops`, for the review page): the stops of a saved session, from those records,
or worked out from the laps for a log written before they were kept (an old log: "inferred"). The
time a stop lost is the in-lap and out-lap against two ordinary laps of that session.
"""
from __future__ import annotations

import statistics

STILL_KPH = 3.0             # slower than this in the pit lane counts as stood still
NEW_TYRE_JUMP = 10.0        # tread up by this many points: that tyre was changed
WHEELS = ("FL", "FR", "RL", "RR")
SLOW_STILL_S = 5.0          # stood still this much longer than the game's estimate: say so
SLOW_LOSS_S = 8.0           # a stop that lost this much more than expected, or than the session's others


class PitStopTracker:
    def __init__(self):
        self.stops: list[dict] = []           # every finished stop this session
        self._cur: dict | None = None         # the stop in progress
        self._last_t: float | None = None
        self._unlogged: list[dict] = []       # finished, not yet put in a lap row
        self._garage: bool | None = None      # first seen in the pits (the garage): not a stop

    def update(self, snap, player, lap: int, expect: dict | None = None,
               penalties_served: int = 0) -> None:
        """`lap`: the lap in progress. `expect`: the stop the plan expected ({"est_stop_s", "plan",
        "add_l", "energy_to_pct", "new_tyres"}), from the next stop as last shown."""
        now = snap.elapsed_s
        dt = 0.0 if self._last_t is None else max(0.0, min(1.0, now - self._last_t))
        self._last_t = now
        x = snap.extra
        if self._garage is None:
            self._garage = bool(player.in_pit)
        if self._garage:
            self._garage = bool(player.in_pit)
            return
        if player.in_pit and self._cur is None:
            self._cur = {
                "n": len(self.stops) + 1, "lap": lap, "in_s": round(now, 1),
                "fuel_before": snap.fuel_l, "energy_before": snap.energy_pct,
                "tread_before": list(snap.tyre_tread_pct) if snap.tyre_tread_pct else None,
                "compound_before": snap.tyre_compound, "still_s": 0.0, "contact": None,
                "damage_before": x.get("damage"), "impact_seen": x.get("impact_s"),
                "driver_before": x.get("driver_name"), "penalties_served_before": penalties_served,
                "expected_s": (expect or {}).get("est_stop_s"), "plan": (expect or {}).get("plan"),
                "expected_take": {k: (expect or {}).get(k) for k in ("add_l", "energy_to_pct", "new_tyres")},
                "menu_still_s": x.get("pit_menu_stop_s"),
            }
        elif player.in_pit and self._cur is not None:
            c = self._cur
            if player.speed_kph < STILL_KPH:
                c["still_s"] += dt
            imp = x.get("impact_s")
            if imp is not None and imp != c["impact_seen"] and imp >= c["in_s"] - 1.0:
                c["contact"] = {"at_s": round(imp, 1), "force": x.get("impact_force")}
                c["impact_seen"] = imp
            if x.get("damage") is not None:
                c["damage_last"] = x["damage"]
            if x.get("pit_menu_stop_s") and c["menu_still_s"] is None:
                c["menu_still_s"] = x["pit_menu_stop_s"]
        elif not player.in_pit and self._cur is not None:
            self._finish(snap, now, penalties_served)

    def _finish(self, snap, now: float, penalties_served: int) -> None:
        c, self._cur = self._cur, None
        x = snap.extra
        tyres = []
        if c["tread_before"] and snap.tyre_tread_pct:
            tyres = [w for w, a, b in zip(WHEELS, c["tread_before"], snap.tyre_tread_pct) if b - a >= NEW_TYRE_JUMP]
        fuel = snap.fuel_l - c["fuel_before"]
        energy = None if c["energy_before"] is None or snap.energy_pct is None else snap.energy_pct - c["energy_before"]
        dmg_before = c["damage_before"]
        dmg_after = x.get("damage") if x.get("damage") is not None else c.get("damage_last")
        stop = {
            "n": c["n"], "lap": c["lap"], "in_s": c["in_s"], "out_s": round(now, 1),
            "lane_s": round(now - c["in_s"], 1), "still_s": round(c["still_s"], 1),
            "fuel_added_l": round(max(0.0, fuel), 1), "energy_added_pct": None if energy is None else round(max(0.0, energy), 1),
            "tyres": tyres, "compound_before": c["compound_before"], "compound_after": snap.tyre_compound,
            "driver_change": bool(c["driver_before"] and x.get("driver_name") and c["driver_before"] != x.get("driver_name")),
            "penalty_served": penalties_served > c["penalties_served_before"],
            "contact": c["contact"],
            "repaired": bool(dmg_before and dmg_after is not None and dmg_after < dmg_before),
            "expected_s": c["expected_s"], "plan": c["plan"], "expected_take": c["expected_take"],
            "menu_still_s": c["menu_still_s"],
        }
        stop["why"] = reasons(stop)
        self.stops.append(stop)
        self._unlogged.append(stop)

    def take_for_log(self) -> list[dict]:
        """The stops finished since the last lap row, for the next one (then forgotten here)."""
        out, self._unlogged = self._unlogged, []
        return out

    def state(self) -> dict:
        return {"in_progress": None if self._cur is None else {"n": self._cur["n"], "lap": self._cur["lap"],
                                                                 "still_s": round(self._cur["still_s"], 1)},
                "stops": self.stops[-12:]}


def reasons(stop: dict, loss_s: float | None = None, usual_loss_s: float | None = None) -> list[str]:
    """Plain words on what made a stop take the time it did; [] for an ordinary stop."""
    out = []
    if stop.get("penalty_served"):
        out.append("penalty served" if (stop.get("still_s") or 0) > 1 else "drive-through served")
    if stop.get("contact"):
        out.append("contact in the pit lane")
    if stop.get("repaired"):
        out.append("damage repaired")
    if stop.get("driver_change"):
        out.append("driver change")
    menu, still = stop.get("menu_still_s"), stop.get("still_s")
    if menu and still is not None and still > menu + SLOW_STILL_S:
        out.append(f"stood {still - menu:.0f} s longer than the pit menu's estimate")
    exp = stop.get("expected_s")
    if loss_s is not None and exp and loss_s > exp + SLOW_LOSS_S:
        out.append(f"lost {loss_s - exp:.0f} s more than planned")
    elif loss_s is not None and usual_loss_s and loss_s > usual_loss_s + SLOW_LOSS_S and not exp:
        out.append(f"lost {loss_s - usual_loss_s:.0f} s more than the other stops")
    return out


# -- afterwards: a saved session ---------------------------------------------------------------

def session_stops(laps: list[dict]) -> list[dict]:
    """The stops of a saved session (its lap rows), oldest first. Each: the lap, the time lost (in-lap
    and out-lap against two ordinary laps), the in-lap and out-lap times, what went in (from the
    record, else from the fuel, energy and tyre set either side) and why it was slow. `inferred`:
    worked out from the laps alone (a log from before stops were recorded)."""
    rows = [r for r in laps if isinstance(r.get("lap"), int)]
    clean = [r["lap_time_s"] for r in rows if r.get("clean") and not r.get("pitted")
             and isinstance(r.get("lap_time_s"), (int, float))]
    ref = statistics.median(clean) if clean else None
    fuel_used = [r["fuel_used_l"] for r in rows if r.get("clean") and isinstance(r.get("fuel_used_l"), (int, float))]
    energy_used = [r["energy_used"] for r in rows if r.get("clean") and isinstance(r.get("energy_used"), (int, float))]
    per_fuel = statistics.median(fuel_used) if fuel_used else None
    per_energy = statistics.median(energy_used) if energy_used else None
    recorded = [s for r in rows for s in (r.get("stops") or [])]
    by_lap = {r["lap"]: r for r in rows}
    groups: list[list[dict]] = []
    for r in rows:                             # a stop: the pitted laps in a row (in-lap, out-lap)
        if r.get("pitted") and not (r is rows[0] and r["lap"] <= 1):    # lap 1: the start, not a stop
            if groups and groups[-1][-1]["lap"] == r["lap"] - 1 and len(groups[-1]) < 2:
                groups[-1].append(r)
            else:
                groups.append([r])
    out = []
    for i, g in enumerate(groups):
        first, last = g[0], g[-1]
        times = [r.get("lap_time_s") for r in g]
        loss = None
        if ref and all(isinstance(t, (int, float)) for t in times):
            loss = round(sum(times) - ref * len(g), 1)
        rec = next((s for s in recorded if first["lap"] - 1 <= s.get("lap", -9) <= last["lap"] + 1), None)
        before = by_lap.get(first["lap"] - 1)
        stop = {"n": i + 1, "lap": first["lap"], "laps": [r["lap"] for r in g], "loss_s": loss,
                "in_lap_s": times[0], "out_lap_s": times[-1] if len(g) > 1 else None,
                "out_lap_s1": (last.get("sectors_s") or [None])[0] if len(g) > 1 else None,
                "inferred": rec is None}
        if rec:
            stop.update({k: rec.get(k) for k in ("lane_s", "still_s", "fuel_added_l", "energy_added_pct", "tyres",
                                                 "compound_before", "compound_after", "driver_change",
                                                 "penalty_served", "contact", "repaired", "expected_s", "plan",
                                                 "menu_still_s")})
        else:
            # From the laps: what was in the tank at the line before and after, plus what the laps used.
            if before and isinstance(before.get("fuel_l"), (int, float)) and isinstance(last.get("fuel_l"), (int, float)) \
                    and per_fuel:
                stop["fuel_added_l"] = round(max(0.0, last["fuel_l"] - before["fuel_l"] + per_fuel * len(g)), 1)
            if before and isinstance(before.get("energy_pct"), (int, float)) \
                    and isinstance(last.get("energy_pct"), (int, float)) and per_energy:
                stop["energy_added_pct"] = round(max(0.0, last["energy_pct"] - before["energy_pct"] + per_energy * len(g)), 1)
            if before and isinstance(before.get("tread_pct"), list) and isinstance(last.get("tread_pct"), list):
                stop["tyres"] = [w for w, a, b in zip(WHEELS, before["tread_pct"], last["tread_pct"])
                                 if (b or 0) - (a or 0) >= NEW_TYRE_JUMP]
            stop["penalty_served"] = any(r.get("penalty_served") for r in g)
        out.append(stop)
    def work(s):                               # what a stop did: (energy or fuel added, tyres changed)
        return (s.get("energy_added_pct") if s.get("energy_added_pct") is not None else s.get("fuel_added_l") or 0.0,
                len(s.get("tyres") or []))

    for s in out:
        others = [o["out_lap_s1"] for o in out if o is not s and o.get("out_lap_s1")]
        usual_s1 = statistics.median(others) if others else None
        why = reasons(s, s["loss_s"])
        if s["inferred"] and work(s) == (0.0, 0) and len(s["laps"]) == 1 and s["loss_s"] is not None:
            why.append("no fuel, energy or tyres went in: a drive-through?")
        # Slower than a stop that did as much or more: the time went somewhere else.
        if s["loss_s"] is not None and not any("more than" in w for w in why):
            for o in out:
                if o is not s and o["loss_s"] is not None and s["loss_s"] > o["loss_s"] + SLOW_LOSS_S \
                        and work(o)[0] >= work(s)[0] and work(o)[1] >= work(s)[1] and work(o) != (0.0, 0):
                    why.append(f"lost {s['loss_s'] - o['loss_s']:.0f} s more than stop {o['n']}, which did as much or more")
                    break
        if s.get("out_lap_s1") and usual_s1 and s["out_lap_s1"] > usual_s1 + SLOW_LOSS_S and s["inferred"]:
            # The pit box is in the out-lap's first sector: the time went there, against the other stops'
            # out-laps (an old log does not say why).
            why.append(f"the out-lap's first sector (the pit box) took {s['out_lap_s1'] - usual_s1:.0f} s longer "
                       "than at the other stops")
        s["why"] = why
    return out
