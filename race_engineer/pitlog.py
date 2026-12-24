"""The pit-stop log: every stop the player makes, what it did, how long it took against what was
expected, and why a slow one was slow.

Live (`PitStopTracker`, fed every update by engineer.py): from the pit lane entry to its exit, the
time in the lane, the time stood still, the fuel and energy added, which tyres were changed, the
kind of tyre before and after, a driver change, a penalty served, contact in the pit lane and body
damage repaired (Le Mans Ultimate), and what was expected: the plan's estimate for the stop and the
game's pit-menu estimate of the time stood still. The finished stop goes into the lap log on the
next lap row ("stop"), so it is kept with the race.

What was predicted, against what happened (`live`, from engineer.py each update): the game's own
estimate of the stop (Le Mans Ultimate: total, refuel, tyres and the repair) at the pit entry and
each time it changed in the pit lane ("estimates", with "menu_base_s": the game's total without a
repair as held through the stop, stoptime.StandClock: tyres or a bigger fill chosen in the box raise
it, the work being done does not lower it; the repair a dent point takes is learnt against it;
"menu_repair_in_s": the repair the game's total held at the pit entry, 0 when it held none and
the app added its own; "menu_repair_set": the pit menu's DAMAGE item at the pit entry, True set to
repair, False "Do Not Repair", None not read), the damage before and after, the
app's repair figure and where it came from, the rejoin predicted at each point (one lap and half a
lap before the pit entry, then at the pit entry, once stopped and leaving the box: "predicted",
each with the place, the class place, the seconds to it, the plan and whether it was locked), when
the car first and last stood in its box, and the place and class place at the pit exit
("out_place", "out_class_place"). The same moments go to the radio log (take_events()).

Afterwards (`session_stops`, for the review page): the stops of a saved session, from those records,
or worked out from the laps for a log written before they were kept (an old log: "inferred"). The
time a stop lost is the in-lap and out-lap against two ordinary laps of that session.

Why a stop was slow (`reasons`): a stop that repaired the car, where the game's estimate at the pit
entry held no repair and the app added its own, says so and is held against the estimate with the
repair, not the estimate alone. The words follow the pit menu's DAMAGE item as read at the pit
entry (`menu_repair_set`): set to repair, "the pit menu's estimate (18 s) left out the repair (30
s)"; set to "Do Not Repair" (the repair chosen in the box), "repair chosen in the box (30 s)"; not
read (or a record from before it was kept), "the pit menu's estimate (18 s) held no repair (30 s)".
At Barcelona on 16 December 2026 the car stood 51.0 s against an estimate of 18.2 s that held no
repair (whether the menu was set to repair then is not known), and the 33 s was the repair of 3
dents. A record from before menu_repair_in_s was kept is held against the estimate alone, as it was.

A stop whose pit entry was not seen. A car first seen in the pits (the garage at the start, or the
app started with it in the lane) gives no record at all (`_garage`): there is nothing to compare.
A car seen on track and then, in the very next update, standing still in the pit lane did not drive
in then (the game resumed a saved race with it in its box and said "not in the pits" for one update;
a tow; a reset to the pits). Nor did a car seen in the lane, moving, when it had been watched on
the track for under two seconds (the same start with the car rolling down the lane). What it takes
on from then is real, so the stop is kept and shown, with "entry_seen" false: its "in_s", "lane_s"
and "still_s" run only from when it was first seen, and nothing is learnt from it (the pit lane, the
repair a dent takes: engineer.py, stoptime.py). Which stops these are is the rejoin sums' own test
(rejoin.entry_seen: the same speed for standing, the same two seconds), so the two agree.
"""
from __future__ import annotations

import statistics

from .rejoin import entry_seen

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
        self._watch: tuple | None = None      # (first, last) session time the car was seen on the track
        self._events: list[dict] = []         # for the radio log: the estimate, the rejoin, the exit

    def update(self, snap, player, lap: int, expect: dict | None = None,
               penalties_served: int = 0, live: dict | None = None) -> None:
        """`lap`: the lap in progress. `expect`: the stop the plan expected ({"est_stop_s", "plan",
        "add_l", "energy_to_pct", "new_tyres", "repair_s", "stand_from", "locked", "predicted"}),
        from the next stop as last shown. `live`: this update's figures ({"game_stop": the game's
        estimate (stoptime.game_stop), "repair_s", "repair_from": the app's repair, "game_repair_s":
        the game's, "class_place", "rejoin": the stop under way's rejoin (engineer.pit_rejoin),
        "lost_part": a wheel or the bodywork off the car now (lostparts.py)})."""
        live = live or {}
        now = snap.elapsed_s
        dt = 0.0 if self._last_t is None else max(0.0, min(1.0, now - self._last_t))
        self._last_t = now
        x = snap.extra
        if self._garage is None:
            self._garage = bool(player.in_pit)
        if self._garage:
            self._garage = bool(player.in_pit)
            return
        watched = None if self._watch is None else self._watch[1] - self._watch[0]
        if not player.in_pit:
            self._watch = (self._watch[0] if self._watch else now, now)
        if player.in_pit and self._cur is None:
            self._cur = {
                "n": len(self.stops) + 1, "lap": lap, "in_s": round(now, 1),
                "fuel_before": snap.fuel_l, "energy_before": snap.energy_pct,
                "tread_before": list(snap.tyre_tread_pct) if snap.tyre_tread_pct else None,
                # The game's own fittings at the pit entry (iRacing: StallTyres' "tyre_change"), if any.
                "change_before": (x.get("tyre_change") or {}).get("n") if isinstance(x.get("tyre_change"), dict) else None,
                "compound_before": snap.tyre_compound, "still_s": 0.0, "contact": None,
                "damage_before": x.get("damage"), "impact_seen": x.get("impact_s"),
                "driver_before": x.get("driver_name"), "penalties_served_before": penalties_served,
                "expected_s": (expect or {}).get("est_stop_s"), "plan": (expect or {}).get("plan"),
                "expected_take": {k: (expect or {}).get(k) for k in ("add_l", "energy_to_pct", "new_tyres")},
                "menu_still_s": x.get("pit_menu_stop_s"),
                "menu_base_s": (live.get("game_stop") or {}).get("base_s"),
                # The repair the game's total held at the pit entry (0: none, the app adds its own;
                # None: no game estimate). At Barcelona it held none: 18.2 s with a 30 s repair to make.
                "menu_repair_in_s": (live.get("game_stop") or {}).get("repair_in_total_s"),
                # The pit menu's DAMAGE item at the pit entry: True set to repair, False "Do Not
                # Repair", None not read (reasons() words a repair the estimate did not hold by it).
                "menu_repair_set": x.get("repair_set") if isinstance(x.get("repair_set"), bool) else None,
                "repair_s": live.get("repair_s"), "repair_from": live.get("repair_from"),
                "estimates": [], "predicted": [dict(p) for p in (expect or {}).get("predicted") or []],
                "locked": (expect or {}).get("locked"), "box_at_s": None, "box_left_s": None,
                # False: standing still in the very update it was first seen in the pit lane (the game
                # resumed a saved race with the car in its box, a tow or a reset to the pits), or seen
                # in the lane after under two seconds of being watched on the track (the same start,
                # the car rolling down the lane): the drive in was not seen, so the lane and the time
                # stood are from then only, and the stop is not one to learn the pit lane or a repair
                # from (engineer._measure_lane). One test for all (rejoin.entry_seen).
                "entry_seen": entry_seen(player.speed_kph, watched),
                # A wheel or the bodywork off the car at any moment in the pit lane (lostparts.py,
                # engineer.py): its repair is not so many seconds a dent, so no repair rate is learnt
                # from this stop, now or from the saved logs (stoptime.log_repair_rates).
                "lost_part": bool(live.get("lost_part")),
            }
            self._note_estimate(live, now)
            self._predict("pit entry", live, now)
        elif player.in_pit and self._cur is not None:
            c = self._cur
            self._note_estimate(live, now)
            if live.get("lost_part"):
                c["lost_part"] = True
            if live.get("stand_base_s") is not None:
                # The game's figure without the repair as latched in the pit lane (engineer.py): tyres
                # or a bigger fill chosen in the box raise it, the work being done does not lower it.
                c["menu_base_s"] = round(live["stand_base_s"], 1)
            if player.speed_kph < STILL_KPH:
                if c["box_at_s"] is None:
                    c["box_at_s"] = round(now, 1)
                    self._predict("stopped", live, now)
                c["box_left_s"] = round(now, 1)
            elif c["box_at_s"] is not None and not any(p["at"] == "leaving" for p in c["predicted"]):
                self._predict("leaving", live, now)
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
            self._finish(snap, now, penalties_served, player, live)

    def _note_estimate(self, live: dict, now: float) -> None:
        """The game's estimate of the stop, at the pit entry and each time it changes in the pit lane."""
        gs, c = live.get("game_stop"), self._cur
        if gs is None:
            return
        row = {"total_s": gs.get("total_s"), "refuel_s": gs.get("refuel_s"), "tyres_s": gs.get("tyres_s"),
               "repair_s": live.get("game_repair_s")}
        if c["estimates"] and {k: c["estimates"][-1].get(k) for k in row} == row:
            return
        row = {"at_s": round(now - c["in_s"], 1), **row, "app_repair_s": live.get("repair_s"),
               "app_repair_from": live.get("repair_from")}
        c["estimates"].append(row)
        self._events.append({"what": "estimate", "stop": c["n"], **row})

    def _predict(self, at: str, live: dict, now: float) -> None:
        """The rejoin of the stop under way, as worked out at this moment (engineer.pit_rejoin)."""
        pr = live.get("rejoin") or {}
        if pr.get("place") is None:
            return
        row = {"at": at, "session_s": round(now, 1), "place": pr.get("place"), "class_place": pr.get("class_place"),
               "t_s": pr.get("t_s"), "stand_s": pr.get("stand_s"), "stand_from": pr.get("stand_from"),
               "lane_loss_s": pr.get("lane_loss_s"), "repair_s": pr.get("repair_s"), "plan": self._cur.get("plan"),
               "locked": self._cur.get("locked")}
        self._cur["predicted"].append(row)
        self._events.append({"what": "rejoin", "stop": self._cur["n"], **row})

    def take_events(self) -> list[dict]:
        """What happened at the stop since last asked, for the radio log (then forgotten here)."""
        out, self._events = self._events, []
        return out

    def _finish(self, snap, now: float, penalties_served: int, player=None, live: dict | None = None) -> None:
        c, self._cur = self._cur, None
        live = live or {}
        x = snap.extra
        tyres = []
        change = x.get("tyre_change") if isinstance(x.get("tyre_change"), dict) else None
        if change is not None and c.get("change_before") is not None:
            # The game says which tyres it changed (iRacing, inferred in the stall): those, whatever
            # the tread did (a tyre changed after a short stint shows little jump, or none).
            if change.get("n") != c["change_before"]:
                tyres = [w for w, on in zip(WHEELS, change.get("wheels") or []) if on]
        elif c["tread_before"] and snap.tyre_tread_pct:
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
            "menu_still_s": c["menu_still_s"], "menu_base_s": c.get("menu_base_s"),
            "menu_repair_in_s": c.get("menu_repair_in_s"), "menu_repair_set": c.get("menu_repair_set"),
            "damage_before": dmg_before, "damage_after": dmg_after,
            "repair_s": c.get("repair_s"), "repair_from": c.get("repair_from"),
            "estimates": c.get("estimates") or [], "predicted": c.get("predicted") or [],
            "box_at_s": c.get("box_at_s"), "box_left_s": c.get("box_left_s"),
            "entry_seen": c.get("entry_seen", True),
            "lost_part": bool(c.get("lost_part")),
            # Where the car really came out: the place and class place at the pit exit.
            "out_place": getattr(player, "place", None), "out_class_place": live.get("class_place"),
        }
        stop["why"] = reasons(stop)
        self._events.append({"what": "exit", "stop": stop["n"], "place": stop["out_place"],
                             "class_place": stop["out_class_place"], "still_s": stop["still_s"],
                             "lane_s": stop["lane_s"]})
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
    # A repair the game's estimate did not hold (its total held none: menu_repair_in_s 0), which the
    # app added: the stop is held against the estimate with the repair, as the app planned it. Only
    # with the menu read as set to repair did the estimate leave it out; set to "Do Not Repair" at
    # the pit entry the estimate was right for the menu as set, and the repair was chosen in the box.
    # In the Barcelona race of 16 December 2026 the estimate read 18.2 s and held no repair, with 3
    # dents to repair: the car stood 51.0 s, and "33 s longer than the pit menu's estimate" was the repair.
    rep = stop.get("repair_s") or 0.0
    if stop.get("repaired") and rep >= 1 and stop.get("menu_repair_in_s") == 0 and menu:
        was_set = stop.get("menu_repair_set")
        out.append(f"the pit menu's estimate ({menu:.0f} s) left out the repair ({rep:.0f} s)" if was_set is True
                   else f"repair chosen in the box ({rep:.0f} s)" if was_set is False
                   else f"the pit menu's estimate ({menu:.0f} s) held no repair ({rep:.0f} s)")
        base = stop.get("menu_base_s") if stop.get("menu_base_s") is not None else menu
        expect, against = base + rep, "the pit menu's estimate with the repair"
    else:
        expect, against = menu, "the pit menu's estimate"
    if expect and still is not None and still > expect + SLOW_STILL_S:
        out.append(f"stood {still - expect:.0f} s longer than {against}")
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
                                                 "menu_still_s", "menu_base_s", "menu_repair_in_s",
                                                 "menu_repair_set", "damage_before", "damage_after", "repair_s",
                                                 "repair_from", "estimates", "out_place", "out_class_place",
                                                 "lane_loss_s", "entry_seen", "lost_part")})
            # The rejoin predicted before the stop against where the car came out (the review page).
            stop["predicted"] = rec.get("predicted") or []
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
