"""Turns raw telemetry snapshots into everything the second screen shows."""
from __future__ import annotations

import json
import math
import statistics
import time
from collections import deque
from dataclasses import replace
from pathlib import Path

from . import fuel as fuelmod
from . import history
from .incidents import IncidentDetector
from .lapprofile import LapProfile
from .model import CarSnap, Snapshot, SourceNotReady
from .pitcalls import WHEEL_WORDS, next_stop
from .plans import Assumptions, build_plans, follow_plan
from .racelength import RaceLength, Runner
from .strategist import Strategist
from .tyres import TyreTracker

WAITING_FOR_CAR = "Waiting for your car's data"


class Engineer:
    def __init__(self, strategist: Strategist | None = None, log_dir: str | Path | None = "logs",
                 tyre_sets: int | None = None):
        self.tyres = TyreTracker(allocation_sets=tyre_sets)
        self.fuel = fuelmod.UsageTracker()
        self.energy = fuelmod.UsageTracker()
        self.detector = IncidentDetector()
        self.strategist = strategist or Strategist(enabled=False)
        self.profile = LapProfile()              # how the player's lap time is spread round the lap
        self.race_length = RaceLength()          # laps in the player's race, held steady
        self.lap_times: deque[float] = deque(maxlen=5)
        self.lap_log: list[dict] = []
        self._lap: int | None = None
        self._lap_dirty = False                  # the lap in progress is not a representative one
        self._lap_pitted = False
        self._lap_seen_at: float | None = None   # session time the lap in progress was first seen
        self._car_laps: dict[int, list] = {}     # car id -> [laps done, pitted this lap, recent lap times]
        self._history_lap: float | None | bool = False   # lap time from earlier sessions; False = not looked up
        self._flag_laps: int | None = None       # laps the player had done when the chequered flag came out
        self._final: dict | None = None          # the player's numbers as the car finished
        self._best_sectors: dict[int, list[float]] = {}
        # Per side: (car id, gap, closing rate) as the player last crossed the line.
        self._rival_line: dict[str, tuple[int, float | None, float | None]] = {}
        self._rivals: dict[str, dict | None] = {"ahead": None, "behind": None}
        self._trigger: str | None = None
        self._last_flag = "green"
        self._pits_seen: dict[int, int] = {}
        self._log_dir = Path(log_dir) if log_dir else None
        self._log_file: Path | None = None
        # The plan the driver has locked in, and what a simulated driver should do about it.
        self._select: dict | str | None = None   # pending request: the chosen plan, or "" to unlock
        self._shown_plans: list[dict] = []       # what the screen last showed
        self._alt_seen: tuple[str, float] | None = None
        self._locked: dict | None = None
        self._was_in_pit = False
        self._pit_take: dict | None = None
        self._last_take: dict | None = None
        self._last_until: int | None = None
        self._last_guide: dict | None = None     # the guide as last worked out, for when it cannot be
        self._left_pit = False                   # back out of the pits, the plan not yet re-worked
        self.orders: dict | None = None
        self._last_state: dict | None = None     # kept for an update that has no player car in it
        self._fracs: dict[int, float] = {}       # car id -> last lap position that was a number

    def select_plan(self, plan_id: str | None) -> None:
        """Lock plan "A", "B" or "C" (or unlock with None). Safe to call from another thread."""
        if not plan_id:
            self._select = ""
            return
        chosen = next((p for p in self._shown_plans if p["id"] == plan_id), None)
        if chosen:
            self._select = chosen                 # the plan as the driver saw it when they tapped

    # -- main entry ---------------------------------------------------------
    def update(self, snap: Snapshot) -> dict:
        snap = self._finite_fracs(snap)
        player = next((c for c in snap.cars if c.id == snap.player_id), None)
        if player is None:                       # no cars, or not the player's (a source between sessions)
            if self._last_state is None:
                raise SourceNotReady(WAITING_FOR_CAR)
            return dict(self._last_state, waiting=WAITING_FOR_CAR)
        if self._final is None and self._lap is not None and player.laps < self._lap:
            # The lap count went back: one bad sighting (a new session gets a new Engineer). Carry on
            # from the count already seen, or the laps either side of it are logged twice.
            held = replace(player, laps=self._lap)
            snap = replace(snap, cars=[held if c is player else c for c in snap.cars])
            player = held
        order = sorted(snap.cars, key=lambda c: c.place)
        done = self._player_done(snap, player)
        # A full-course yellow, as the pages name it: the yellow flag in every sector at once.
        fcy = bool(snap.extra.get("full_course_yellow")) or (snap.flag == "yellow" and all(snap.yellow_sectors))
        lap_done = None
        if self._final is None:                  # still racing, or flagged and on the way to the line
            lap_done = self._mark_lap(snap, player, fcy)
            counts = not self._lap_dirty
            # Formation running and safety-car running are not racing pace: no provisional figure from them.
            racing = not (fcy or snap.extra.get("no_racing"))
            self.fuel.update(player.laps, player.lap_frac, snap.fuel_l, player.in_pit, counts, racing)
            self.energy.update(player.laps, player.lap_frac, snap.energy_pct, player.in_pit, counts, racing)
            self.tyres.new_tyres_left = snap.extra.get("new_tyres_left")
            self.tyres.update(player.laps, player.lap_frac, snap.tyre_tread_pct, player.in_pit, counts)
            self._time_lap(snap, player, lap_done)
        self.detector.update(snap)
        pit = self._pit_times(snap)
        self._note_car_laps(order, fcy)

        # After the lap bookkeeping, so the first update of a new lap already uses the lap just done.
        ref_lap, ref_from = self._ref_lap(snap, player, order)
        rows = self._rows(order, player, ref_lap)
        me = next(r for r in rows if r["id"] == player.id)
        if self._final is None:                  # after the finish they stay as they were at the line
            self._update_rivals(player, order, ref_lap, crossed=bool(lap_done))
        self._note_events(snap, player, order)
        if lap_done:
            self._log_lap(snap, player, me, lap_done)

        race_laps = None
        if self._final is None and not snap.finished:
            race_laps = self._race_laps(snap, player, order[0], ref_lap)
            # The clock has run out (or the laps are done), the leader has crossed the line
            # since, and the player has no lap left to do: the race is over for this car even
            # if the game's own flag is a moment behind (it showed "lap 25, one lap to go"
            # until the flag caught up). Only in a race, and only on a clock seen running.
            ended = self.race_length.flag_out and (self.race_length.clock_seen or snap.extra.get("max_laps"))
            done = bool(ended and race_laps is not None and race_laps <= player.laps
                        and snap.extra.get("session", 10) >= 10)
        if done and self._final is None:
            # The car has finished: from here the race numbers stay as they were at the line,
            # whatever the car does next (a slowing-down lap, a reset to the garage).
            self._final = {"laps": player.laps, "fuel_l": snap.fuel_l, "energy_pct": snap.energy_pct,
                           "early": self._stopped_early(snap, order[0])}
        final = self._final
        over = snap.finished or bool(final)      # nothing left to plan or to call
        fuel_l = final["fuel_l"] if final else snap.fuel_l
        energy_pct = final["energy_pct"] if final else snap.energy_pct
        if final:
            race_laps, lap_frac, laps_after = final["laps"], 0.0, 0
        elif snap.finished:                      # the flag is out: this lap is the last
            race_laps, lap_frac, laps_after = player.laps + 1, player.lap_frac, 0
        else:
            lap_frac = player.lap_frac
            laps_after = None if race_laps is None else race_laps - player.laps - 1
        plan = fuelmod.plan(
            time_left_s=snap.time_left_s, avg_lap_s=ref_lap, lap_frac=lap_frac,
            fuel_l=fuel_l, fuel_per_lap=self.fuel.per_lap, capacity_l=snap.fuel_capacity_l,
            energy_pct=energy_pct, energy_per_lap=self.energy.per_lap, laps_after=laps_after)
        if final:
            words = (f"Stopped after {final['laps']} laps. Fuel, energy and tyres are as the car stopped."
                     if final["early"] else
                     f"Finished: {final['laps']} laps. Fuel, energy and tyres are as the car crossed the line.")
            plan.update(laps_to_finish=0.0, fuel_to_finish_l=0.0, fuel_delta_l=fuel_l,
                        margin_laps=plan["laps_left"], status="finished", pit_in_laps=None,
                        stops_needed=None, fuel_to_add_l=None, advice=words)
        elif player.in_pit and plan["status"] in ("short", "tight"):
            # Standing in the pit box before the fuel goes in, the sums read "will not reach
            # the pits": true of the numbers, and no use to anyone.
            plan["advice"] = "In the pits."
        worst = self.tyres.worst()
        race = dict(
            current_lap=player.laps + 1, lap_frac=player.lap_frac, laps_to_finish=plan["laps_to_finish"],
            fuel_l=fuel_l, fuel_per_lap=self.fuel.per_lap, capacity_l=snap.fuel_capacity_l,
            energy_pct=energy_pct, energy_per_lap=self.energy.per_lap,
            yellow=fcy,                          # only the whole field slowed makes a stop cheap, not a local yellow
            tyre_tread=worst[1] if worst else None, tyre_rate=worst[2] if worst else None,
            tyre_threshold=self.tyres.threshold, tyre_sets_left=self.tyres.sets_left,
            assume=pit["assume"],
        )
        plans = build_plans(**race) if not over else []
        guide = self._guide(snap, player, plans, race, plan.get("limiting"), over)
        self._shown_plans = plans

        state = {
            "session": {
                "elapsed_s": round(snap.elapsed_s, 1), "time_left_s": round(snap.time_left_s, 1),
                "flag": snap.flag, "yellow_sectors": snap.yellow_sectors, "finished": snap.finished,
                "track": snap.track_name,
            },
            "player": {
                # Once finished, "lap" is the number of laps completed (there is no lap in
                # progress any more); `laps_done` and `finished` say so outright.
                "id": player.id, "lap": final["laps"] if final else player.laps + 1,
                "laps_done": final["laps"] if final else player.laps, "finished": bool(final),
                "stopped_early": bool(final and final["early"]),      # out of the race, not over the line
                "race_laps": race_laps, "place": player.place,
                "class_place": me["class_place"], "cls": player.cls, "in_pit": player.in_pit,
                "fuel_l": round(fuel_l, 1), "fuel_capacity_l": snap.fuel_capacity_l,
                "energy_pct": None if energy_pct is None else round(energy_pct, 1),
                "fuel_per_lap": _r(self.fuel.per_lap, 2), "fuel_last_lap": _r(self.fuel.last_lap_used, 2),
                "energy_per_lap": _r(self.energy.per_lap, 2),
                "burn_provisional": self.fuel.provisional, "burn_laps": len(self.fuel.samples),
                "avg_lap_s": _r(ref_lap, 3), "avg_lap_from": ref_from,
                "last_lap_s": _r(player.last_lap_s, 3), "best_lap_s": _r(player.best_lap_s, 3),
                **{k: _r(v, 2) if isinstance(v, float) else v for k, v in plan.items()},
            },
            "tyres": self.tyres.state(),
            "tyre_compound": snap.tyre_compound,
            "rivals": self._rivals,
            "cars": rows,
            "incidents": self.detector.incidents[-12:],
            "incident_count": len(self.detector.incidents),
            "hot_spots": self.detector.hot_spots()[:3],
            "plans": plans,
            "guide": guide,
            "pit_times": pit["shown"],
        }
        if not over:
            self.strategist.maybe_ask(self.summary(state), plans, self._trigger)
        state["call"] = self.strategist.current(plans)
        state["claude_status"] = self.strategist.status
        state["next_stop"] = next_stop(state)
        # The headline follows the pit screen's big call, in the same order (pit.html drawCall).
        if final:
            state["call"]["headline"] = f"{'Stopped' if final['early'] else 'Finished'}: {final['laps']} laps."
        elif over:
            state["call"]["headline"] = "Chequered flag. Finish this lap."
        elif player.in_pit and not plans:        # no fuel in yet, so nothing to plan from: not "need one clean lap"
            state["call"]["headline"] = "In the pits."
        elif state["tyres"] and state["tyres"]["failed"] and not player.in_pit:
            # Whatever the plan says: the driving screen and the voice say the same.
            gone = [WHEEL_WORDS[w] for w in state["tyres"]["failed"]]
            state["call"]["headline"] = (f"Box this lap: the {' and '.join(gone)} "
                                         f"{'tyre has' if len(gone) == 1 else 'tyres have'} failed.")
        elif state["next_stop"]["phase"] == "box" and state["next_stop"]["laps_until"] is None:
            # The car cannot do another lap, a plan locked or not: not "need one clean lap", nor a plan name.
            state["call"]["headline"] = "BOX NOW"
        self._last_state = state
        return state

    def _finite_fracs(self, snap: Snapshot) -> Snapshot:
        """A lap position that is not a number (NaN, inf) is taken as the car's last good one, else 0.
        It must never reach the sums or the JSON: browsers reject NaN."""
        bad = False
        for c in snap.cars:
            if math.isfinite(c.lap_frac):
                self._fracs[c.id] = c.lap_frac
            else:
                bad = True
        if not bad:
            return snap
        return replace(snap, cars=[c if math.isfinite(c.lap_frac) else replace(c, lap_frac=self._fracs.get(c.id, 0.0))
                                   for c in snap.cars])

    # -- locked plan --------------------------------------------------------
    def _guide(self, snap: Snapshot, player: CarSnap, plans: list[dict], race: dict,
               limiting: str | None, over: bool = False) -> dict | None:
        """Countdown and pit instruction for the plan the driver locked, re-worked every update."""
        if over:
            self._locked = self.orders = self._select = self._last_guide = None
            return None
        if self._select is not None:
            chosen, self._select = self._select, None
            if not chosen:
                self._locked = None
            elif race["fuel_per_lap"]:
                k = 1.0 - chosen["save_pct"] / 100.0
                saving = chosen["save_pct"] > 0
                self._locked = {
                    "key": chosen["key"], "name": chosen["name"],
                    "stop_lap": chosen["stops"][0]["lap"] if chosen["stops"] else None,
                    # Saving is held as a burn-rate target, so it is not asked for twice
                    # once the measured burn rate starts to reflect it.
                    "fuel_target": race["fuel_per_lap"] * k if saving else None,
                    "energy_target": race["energy_per_lap"] * k if saving and race["energy_per_lap"] else None,
                    "fresh_tyres": chosen["key"] == "tyres", "note": None,
                    "for_tyres": bool(chosen.get("for_tyres")),      # "Stop for tyres": stays so after the first stop
                    # How much slower than the best plan it already was when chosen:
                    # only speak up about another plan if things get worse than that.
                    "accepted_gap_s": chosen.get("vs_best_s") or 0.0,
                }
                self._alt_seen = None
                self._pit_take = None
                self._last_guide = None
        entered = player.in_pit and not self._was_in_pit
        if self._was_in_pit and not player.in_pit:
            self._left_pit = True                  # dealt with below, once there are numbers to do it with
        self._was_in_pit = player.in_pit
        lk = self._locked
        if lk is None:
            self.orders = self._pit_take = self._last_take = self._last_until = self._last_guide = None
            self._left_pit = False
            return None

        lap = race["current_lap"]
        save = 0.0
        if lk["fuel_target"] and race["fuel_per_lap"]:
            save = max(0.0, (1.0 - lk["fuel_target"] / race["fuel_per_lap"]) * 100.0)

        def follow(stop_lap: int | None, fresh: bool = False) -> dict | None:
            return follow_plan(stop_lap=stop_lap, save_pct=save, fresh_tyres=fresh,
                               for_tyres=lk["for_tyres"], **race)

        out = {"key": lk["key"], "name": lk["name"], "phase": "run", "headline": "", "sub": "",
               "stop_lap": None, "laps_until": None, "take": None, "then": [], "stop_count": 0,
               "tyre_risk": None, "warning": None, "alt": None,
               "save": None if not lk["fuel_target"] else {
                   "fuel_target": round(lk["fuel_target"], 2), "energy_target": _r(lk["energy_target"], 2),
                   "still_to_find_pct": round(save, 1)}}

        if player.in_pit:
            if self._pit_take is None or entered:
                on_plan = self._last_take is not None and self._last_until is not None and self._last_until <= 0
                early = None if on_plan else follow(lap, lk["fresh_tyres"])
                self._pit_take = self._last_take if on_plan else (
                    early["stops"][0] if early and early["stops"] else self._last_take)
            out.update(phase="pit", headline="In the pits", sub="This stop:", take=self._pit_take, stop_lap=None)
            self.orders = {"stop_lap": lap, "take": self._pit_take, "fuel_target": lk["fuel_target"]}
            self._last_guide = None                # what was shown before the stop is spent
            return out

        if not race["fuel_per_lap"] or race["laps_to_finish"] is None:
            # No burn figure at this moment, so the plan cannot be re-worked. That is not the
            # same as the car being unable to do another lap (it once said "Box now" out loud
            # with a nearly full tank): keep what was last shown, and the orders with it.
            if self._last_guide is None:
                self.orders = None
            return self._last_guide

        if self._left_pit:                         # stop done: the rest of the race is full stints
            self._left_pit = False
            self._pit_take = self._last_take = self._last_until = None
            if lk["key"] == "now" or (lk["key"] == "tyres" and not lk["for_tyres"]):
                lk.update(key="long", name="Run long")
            lk.update(fresh_tyres=False, note=None, accepted_gap_s=0.0)
            after = follow(None)
            lk["stop_lap"] = after["stops"][0]["lap"] if after and after["stops"] else None

        if lk["stop_lap"] is not None and lk["stop_lap"] < lap:
            lk["note"] = f"Missed the stop planned for lap {lk['stop_lap']}."
            lk["stop_lap"] = lap
        out["warning"] = lk["note"]

        live = follow(lk["stop_lap"], lk["fresh_tyres"])
        if live is None:
            latest = follow(None, lk["fresh_tyres"])
            what = limiting or "fuel"
            if latest and latest["stops"]:
                out["warning"] = (f"Cannot reach lap {lk['stop_lap']} on the {what} you have. "
                                  f"Box by the end of lap {latest['stops'][0]['lap']}.")
                live = latest
            else:
                out.update(phase="box", headline="BOX NOW", sub=f"Not enough {what} for another lap.",
                           warning=f"Not enough {what} to complete another lap.")
                self.orders = {"stop_lap": lap, "take": None, "fuel_target": lk["fuel_target"]}
                self._last_guide = out
                return out

        out.update(stop_count=live["stop_count"], tyre_risk=live["tyre_risk"])
        if not live["stops"]:
            out.update(phase="done", headline="No more stops",
                       sub="The fuel lasts, but the tyres go past the wear limit before the finish."
                       if live["tyre_risk"] else
                       # Not "on what you have" while the plan still needs fuel to be saved.
                       f"No stop if you use {lk['fuel_target']:.2f} L a lap or less." if lk["fuel_target"] else
                       "Run to the finish on what you have.")
            self._last_take = self._last_until = None
            self.orders = {"stop_lap": None, "take": None, "fuel_target": lk["fuel_target"]}
        else:
            stop = live["stops"][0]
            until = stop["lap"] - lap
            out.update(
                phase="box" if until <= 0 else "run",
                headline="BOX THIS LAP" if until <= 0 else "Box next lap" if until == 1 else f"Box in {until} laps",
                sub=f"Pit at the end of lap {stop['lap']}.",
                stop_lap=stop["lap"], laps_until=max(0, until), take=stop,
                then=[s["lap"] for s in live["stops"][1:]])
            self._last_take, self._last_until = stop, until
            self.orders = {"stop_lap": stop["lap"], "take": stop, "fuel_target": lk["fuel_target"]}

        # Point out a quicker plan only once it has stayed quicker for a few seconds.
        best = min(plans, key=lambda p: p["est_time_cost_s"]) if plans else None
        gain = live["est_time_cost_s"] - best["est_time_cost_s"] if best else 0.0
        if best and best["key"] != lk["key"] and gain >= lk["accepted_gap_s"] + 10.0:
            if not self._alt_seen or self._alt_seen[0] != best["key"]:
                self._alt_seen = (best["key"], snap.elapsed_s)
            if snap.elapsed_s - self._alt_seen[1] >= 8.0:
                out["alt"] = {"id": best["id"], "name": best["name"], "gain_s": round(gain)}
        else:
            self._alt_seen = None
        self._last_guide = out
        return out

    # -- helpers ------------------------------------------------------------
    @staticmethod
    def _pit_times(snap: Snapshot) -> dict:
        """Pit timing for the plans: the game's own figures when the source has them, else assumptions."""
        a, source = Assumptions(), "assumed"
        given = snap.extra.get("pit_times")
        if given:
            try:
                a, source = replace(a, **given), "game"
            except TypeError:                         # a name plans.py does not know: keep the assumptions
                pass
        menu = snap.extra.get("pit_menu_stop_s")
        # `source` speaks for the fuel, energy and tyre figures. The pit lane loss gets a word
        # of its own: the game does not give it, so it is the app's assumption even when the
        # rest is the game's, unless a source one day sends the figure itself.
        lane_from = "game" if source == "game" and "pit_lane_loss_s" in given else "assumed"
        return {"assume": a, "shown": {
            "source": source, "refuel_l_per_s": a.refuel_l_per_s, "energy_pct_per_s": a.energy_pct_per_s,
            "tyre_change_s": a.tyre_change_s, "stationary_s": a.stationary_s,
            "pit_lane_loss_s": a.pit_lane_loss_s, "pit_lane_loss_source": lane_from,
            "menu_stop_s": None if menu is None else round(menu, 1)}}

    def _stopped_early(self, snap: Snapshot, leader: CarSnap) -> bool:
        """The car's race ended with the race itself still on: it retired or was put out.
        It did not finish, so the pages say "Stopped", not "Finished"."""
        max_laps = snap.extra.get("max_laps")
        if self.race_length.flag_out or (max_laps and leader.laps >= max_laps):
            return False
        clock = snap.extra.get("clock_left_s") if max_laps else snap.time_left_s
        if clock is not None and clock > 5.0:
            return True
        # No clock running: a race to a lap count the leader has not reached, unless it
        # also had a clock and that has run out.
        return bool(max_laps) and not self.race_length.clock_seen

    def _player_done(self, snap: Snapshot, player: CarSnap) -> bool:
        """Whether the player's own race is over.

        `snap.finished` is not quite that: it turns true when the leader takes the flag,
        and a car further back still has its lap to complete. A source that knows says so
        in extra["player_finished"]: once it does, or once the car has crossed the line
        under the flag, the car is done. Being in the pit lane is not being done: a
        car in there when the flag comes out still has the line to cross (it was once
        frozen a lap short, and that last lap never logged). A source with no such
        word (the simulator, where the whole session stops at once) is taken at
        `finished`.
        """
        if self._final is not None:
            return True
        if not snap.finished:
            self._flag_laps = None
            return False
        first = self._flag_laps is None
        if first:
            self._flag_laps = player.laps
        said = snap.extra.get("player_finished")
        if said is None or said or player.laps > self._flag_laps:
            return True
        # The flag and the player's own crossing arriving together: for the LEADER that
        # crossing was the finish. For anyone else it was not (a lapped car just ahead of
        # the leader on the road crosses first and still has a whole lap to drive).
        just_crossed = self._lap is not None and (player.laps != self._lap or (
            self._lap_seen_at is not None and snap.elapsed_s - self._lap_seen_at <= 0.5))
        return first and just_crossed and player.place == 1

    def _mark_lap(self, snap: Snapshot, player: CarSnap, fcy: bool = False) -> dict | None:
        """Lap bookkeeping, done before anything is measured. Returns what is known about the
        lap just completed (None if the car is still on the same lap).

        This holds the one rule for a representative lap, used for lap times, fuel, energy,
        tyre wear and the lap profile alike. A lap does not count if it is the first lap
        the app sees (it may have joined part-way round), the opening lap of a session (a
        standing or rolling start with the formation running, or the lap out of the
        garage), a lap with any time in the pits, or a lap with any of it under a
        full-course yellow (`fcy`): behind the safety car a lap takes twice as long on
        less than half the fuel, and three of those once read as fuel for 59 laps with 24
        in the car.
        """
        done = None
        if self._lap is not None and player.laps != self._lap:
            done = {"clean": not self._lap_dirty and not player.in_pit and player.last_lap_s is not None,
                    "pitted": self._lap_pitted or player.in_pit}
            if done["clean"]:
                self.lap_times.append(player.last_lap_s)
        if self._lap is None or done:
            first_seen = self._lap is None
            self._lap = player.laps
            self._lap_seen_at = None if first_seen else snap.elapsed_s
            self._lap_dirty = first_seen or player.laps == 0 or player.in_pit or fcy
            self._lap_pitted = player.in_pit
        elif player.in_pit:
            self._lap_dirty = self._lap_pitted = True
        elif fcy:
            self._lap_dirty = True
        return done

    def _time_lap(self, snap: Snapshot, player: CarSnap, lap_done: dict | None) -> None:
        """Feed the lap profile: where the player is against the time since the line."""
        if lap_done:
            self.profile.lap_done(player.last_lap_s, counts=lap_done["clean"])
            if lap_done["clean"] and player.last_sectors:    # stand-in until the profile has a lap
                self.profile.use_sectors(snap.extra.get("sector_ends"), player.last_sectors)
        # The game's own time for the start of the lap if it gives one, else when we saw it start.
        started = player.lap_start_s if player.lap_start_s is not None else self._lap_seen_at
        self.profile.note(player.lap_frac, None if started is None else snap.elapsed_s - started)

    def _note_car_laps(self, order: list[CarSnap], fcy: bool = False) -> None:
        """Keep every car's last few ordinary lap times: the leader's decide when the race ends,
        and each car's own turn its distance behind into seconds."""
        for c in order:
            # Not its usual pace: a lap through the pits, a lap behind the safety car, or a
            # lap on which it came nearly to a stop on track (a spin, a crash).
            spoiled = c.in_pit or fcy or c.speed_kph < self.detector.stop_kph
            seen = self._car_laps.get(c.id)
            if seen is None:
                self._car_laps[c.id] = [c.laps, spoiled, deque(maxlen=5)]
            elif c.laps != seen[0]:
                if c.laps >= 2 and c.last_lap_s and not seen[1] and not spoiled:      # nor is the opening lap
                    seen[2].append(c.last_lap_s)
                seen[0], seen[1] = c.laps, spoiled
            elif spoiled:
                seen[1] = True

    def _car_lap(self, car: CarSnap, fallback: float) -> float:
        """The lap time to expect from another car: the middle one of its last five."""
        seen = self._car_laps.get(car.id)
        if seen and seen[2]:
            return statistics.median(seen[2])
        return (car.best_lap_s if car.laps >= 2 else None) or fallback

    # -- gaps between cars ----------------------------------------------------
    # A gap in seconds is how long the car behind needs to reach where the car ahead is
    # now. Distance times the player's lap time is not that: a slow stretch of track is
    # short in metres and long in seconds, and a slower car takes longer over the same
    # road. (In the first race that sum read 66 s for a car that was 76 s behind.)
    def _pace(self, car: CarSnap, fallback: float | None) -> float | None:
        """The lap time that turns how far a car is behind into seconds: its own, as it laps now.

        Its last lap if that was an ordinary one in line with its others; else as _car_lap
        has it (the middle of its last five ordinary laps, else its best); else `fallback`, the
        reference lap; an opening lap only when there is nothing better. None = no lap
        time to go on yet, so the gap is not known.
        """
        seen = self._car_laps.get(car.id)
        usual = statistics.median(seen[2]) if seen and seen[2] else None
        # Only ordinary laps are kept, so the last lap was one if it is the newest of them.
        if usual and car.last_lap_s == seen[2][-1] and car.last_lap_s <= usual * 1.03:
            return car.last_lap_s
        return self._car_lap(car, fallback) or car.best_lap_s or car.last_lap_s

    def _laps_behind(self, ahead: CarSnap, behind: CarSnap) -> float | None:
        """How far one car is behind another, in laps of TIME: whole laps count as whole laps,
        and the part of a lap between them is read off the lap profile (which falls back
        to the sector split, then to distance, until it has a lap to go on)."""
        tf = self.profile.time_fraction
        laps = (ahead.laps + tf(ahead.lap_frac)) - (behind.laps + tf(behind.lap_frac))
        if laps >= 0.0:
            return laps
        # The places say one thing and the road another. A whisker is two cars swapping
        # places; more is an order that was not set on the road (practice, after the flag).
        return 0.0 if laps > -0.02 else None

    def _gap(self, ahead: CarSnap, behind: CarSnap, pace: float | None) -> tuple[int, float | None]:
        """A gap as the timing table shows it: (whole laps down, seconds). The seconds are None
        when the car is laps down, and when the gap is not known: never a made-up 0.0."""
        laps = self._laps_behind(ahead, behind)
        if laps is not None and laps >= 1.0:
            return int(laps), None
        return 0, round(laps * pace, 1) if laps is not None and pace else None

    def _ref_lap(self, snap: Snapshot, player: CarSnap, order: list[CarSnap]) -> tuple[float | None, str | None]:
        """The lap time to plan the rest of the race on, and where it came from.

        In order: the player's own recent representative laps (see below); else what the saved logs
        hold for this track and class; else the fastest lap so far by another car in
        the player's class, if that beats the player's own (on lap 2 of a race that is
        the field's best opening lap: a little slow, but far closer than the player's
        own opening lap, which once made the race look four laps shorter than it was);
        else whatever the player has.
        """
        if self.lap_times:
            # The middle one of the last five, not their mean: one slow lap (a spin, traffic)
            # in a mean made the race look up to three laps shorter for five laps, which is
            # the unsafe way round. With two or four laps to go on, the quicker of the
            # middle pair, for the same reason.
            return statistics.median_low(self.lap_times), "laps"
        if self._history_lap is False:           # looked up once: it cannot change during a session
            self._history_lap = None if not self._log_dir else history.reference_lap(
                self._log_dir, _slug(snap.track_name), player.cls,
                skip_file=self._log_file.name if self._log_file else None)
        if self._history_lap:
            return self._history_lap, "history"
        own = player.best_lap_s or player.last_lap_s
        rivals = [c.best_lap_s for c in order if c.cls == player.cls and c.id != player.id and c.best_lap_s]
        if rivals and (not own or min(rivals) < own):
            return min(rivals), "class"
        return own, "own" if own else None

    def _race_laps(self, snap: Snapshot, player: CarSnap, leader: CarSnap, ref_lap: float | None) -> int | None:
        """Laps in the player's race, completed and still to do (see racelength.py). None until
        there is a lap time to go on."""
        if not ref_lap:
            return None
        max_laps = snap.extra.get("max_laps")
        # With a lap limit the source's time_left_s is worked out from laps: use the clock alone.
        clock = snap.extra.get("clock_left_s") if max_laps else snap.time_left_s
        # A car in the pits is not lapping at its pace, so its time to the line says nothing
        # (the count used to wander down and back up at every stop, the player's or the
        # leader's). Hold it until both are back on track. Once the clock has run out, or
        # the leader has done the laps, the count is a matter of fact and is followed.
        ticking = clock is not None and clock > 0
        racing_on = ticking if not max_laps else (
            leader.laps < max_laps and (ticking or not self.race_length.clock_seen))
        if (player.in_pit or leader.in_pit) and racing_on and self.race_length.total is not None \
                and not self.race_length.flag_out:
            return max(self.race_length.total, player.laps + 1)
        me = Runner(player.laps, self.profile.seconds_to_line(player.lap_frac, ref_lap), ref_lap)
        lead = None
        # Only a race ends on the leader. (A source that does not say is the simulator's race.)
        if leader.id != player.id and snap.extra.get("session", 10) >= 10:
            lap_s = self._car_lap(leader, ref_lap)
            lead = Runner(leader.laps, self.profile.seconds_to_line(leader.lap_frac, lap_s), lap_s)
        return self.race_length.update(time_left_s=clock, me=me, leader=lead, now_s=snap.elapsed_s,
                                       leader_id=leader.id if lead else None, max_laps=max_laps)

    def _rows(self, order: list[CarSnap], player: CarSnap, ref_lap: float | None) -> list[dict]:
        leader = order[0]
        class_count: dict[str, int] = {}
        class_best = {}
        fastest: dict[str, float] = {}           # the quickest lap so far in each class
        for c in order:
            if c.best_lap_s:
                fastest[c.cls] = min(c.best_lap_s, fastest.get(c.cls, c.best_lap_s))
            if c.last_sectors:
                pb = self._best_sectors.setdefault(c.id, list(c.last_sectors))
                for i, s in enumerate(c.last_sectors):
                    pb[i] = min(pb[i], s)
                cb = class_best.setdefault(c.cls, list(pb))
                for i in range(3):
                    cb[i] = min(cb[i], pb[i])
        rows = []
        prev = None
        for c in order:
            class_count[c.cls] = class_count.get(c.cls, 0) + 1
            # Until the car has an ordinary lap of its own: the reference lap, which is for the
            # player's class, or the quickest lap in the car's own class.
            pace = self._pace(c, ref_lap if c.cls == player.cls else fastest.get(c.cls) or ref_lap)
            gap = (0, 0.0) if c is leader else self._gap(leader, c, pace)
            interval = (0, 0.0) if prev is None else self._gap(prev, c, pace)
            flags = None
            if c.last_sectors:
                pb, cb = self._best_sectors[c.id], class_best[c.cls]
                flags = ["best" if s <= cb[i] + 1e-9 else "pb" if s <= pb[i] + 1e-9 else ""
                         for i, s in enumerate(c.last_sectors)]
            rows.append({
                "id": c.id, "place": c.place, "class_place": class_count[c.cls], "cls": c.cls,
                "number": c.number, "driver": c.driver, "laps": c.laps,
                "frac": round(c.lap_frac, 4), "x": round(c.x, 1), "y": round(c.y, 1),
                "speed_kph": round(c.speed_kph), "in_pit": c.in_pit, "pit_stops": c.pit_stops,
                "last_lap_s": _r(c.last_lap_s, 3), "best_lap_s": _r(c.best_lap_s, 3),
                "sectors": None if not c.last_sectors else [round(s, 1) for s in c.last_sectors],
                "sector_flags": flags,
                # Behind the leader, and behind the car one place ahead. The seconds are None
                # (a dash on the screen) when the car is laps down or the gap is not known.
                "gap_laps": gap[0], "gap_s": gap[1], "int_laps": interval[0], "int_s": interval[1],
            })
            prev = c
        return rows

    def _note_events(self, snap: Snapshot, player: CarSnap, order: list[CarSnap]) -> None:
        """Remember the latest thing worth re-asking Claude about."""
        if snap.flag != self._last_flag:
            self._trigger = f"flag changed to {snap.flag} at {snap.elapsed_s:.0f}s"
            self._last_flag = snap.flag
        for c in order:
            seen = self._pits_seen.get(c.id, 0)
            if c.pit_stops != seen:
                self._pits_seen[c.id] = c.pit_stops
                if c.cls == player.cls:
                    who = "player" if c.id == player.id else f"class rival #{c.number}"
                    self._trigger = f"{who} pitted (stop {c.pit_stops})"

    def _log_lap(self, snap: Snapshot, player: CarSnap, me: dict, lap_done: dict) -> None:
        """Record the lap just completed (`lap_done` comes from _mark_lap)."""
        sectors = player.last_sectors
        if sectors and player.last_lap_s and abs(sum(sectors) - player.last_lap_s) > 0.05:
            sectors = None                        # left over from an earlier lap
        entry = {
            "lap": player.laps, "lap_time_s": _r(player.last_lap_s, 3), "clean": lap_done["clean"],
            "sectors_s": None if not sectors else [round(s, 3) for s in sectors],
            "place": player.place, "class_place": me["class_place"],
            "fuel_l": round(snap.fuel_l, 2), "fuel_used_l": _r(self.fuel.last_lap_used, 3),
            "energy_pct": _r(snap.energy_pct, 2), "energy_used": _r(self.energy.last_lap_used, 3),
            "time_left_s": round(snap.time_left_s, 1), "flag": snap.flag,
            "tread_pct": None if self.tyres.tread is None else [round(t, 2) for t in self.tyres.tread],
            "tyre_wear": [_r(w, 3) for w in self.tyres.last_lap_wear],
            "tyre_set": self.tyres.sets_used, "tyre_set_laps": self.tyres.set_laps,
            "compound": snap.tyre_compound, "pitted": lap_done["pitted"],
        }
        self.lap_log.append(entry)
        self._write_log(snap, player, entry)
        self._trigger = f"player completed lap {player.laps}"

    def _write_log(self, snap: Snapshot, player: CarSnap, entry: dict) -> None:
        """One file per session, in a folder per track, so wear can be compared track by track."""
        if not self._log_dir:
            return
        if self._log_file is None:
            folder = self._log_dir / _slug(snap.track_name)
            folder.mkdir(parents=True, exist_ok=True)
            self._log_file = folder / f"{time.strftime('%Y%m%d-%H%M%S')}.jsonl"
            header = {"type": "session", "track": snap.track_name, "cls": player.cls,
                      "started": time.strftime("%Y-%m-%d %H:%M"), "track_length_m": round(snap.track_length_m)}
            self._log_file.write_text(json.dumps(header) + "\n", encoding="utf-8")
        with self._log_file.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry) + "\n")

    def _update_rivals(self, player: CarSnap, order: list[CarSnap], ref_lap: float | None,
                       crossed: bool) -> None:
        """The cars one place ahead and behind in the player's class, as they are right now.

        Who they are and the gaps are worked out afresh on every update: in a charge through
        the field they change many times a lap, and names kept from the last time over the
        line were wrong for most of it. The closing rate cannot be had that way. It is the
        change in the gap from one crossing of the line (`crossed`) to the next against
        the SAME car, so it is None until there have been two, and None again as soon as
        the car on that side is a different one.
        """
        same = [c for c in order if c.cls == player.cls]
        i = same.index(player)
        pairs = {"ahead": same[i - 1] if i > 0 else None,          # leading the class: nobody ahead
                 "behind": same[i + 1] if i + 1 < len(same) else None}
        shown: dict[str, dict | None] = {}
        for side, car in pairs.items():
            if car is None:
                shown[side] = None
                if crossed:
                    self._rival_line.pop(side, None)
                continue
            front, back = (car, player) if side == "ahead" else (player, car)
            laps, pace = self._laps_behind(front, back), self._pace(back, ref_lap)
            gap = laps * pace if laps is not None and pace else None
            at_line = self._rival_line.get(side)
            if crossed:
                same_car = at_line is not None and at_line[0] == car.id
                # Positive = the gap shrank over the lap just done.
                closing = round(at_line[1] - gap, 2) if same_car and None not in (at_line[1], gap) else None
                at_line = self._rival_line[side] = (car.id, gap, closing)
            shown[side] = {"number": car.number, "driver": car.driver, "gap_s": _r(gap, 1),
                           "closing_s_per_lap": at_line[2] if at_line and at_line[0] == car.id else None,
                           "pit_stops": car.pit_stops, "in_pit": car.in_pit}
        self._rivals = shown                     # a new dict each time: the last state sent keeps its own

    def summary(self, state: dict) -> dict:
        """Compact race picture for Claude: enough to judge strategy, nothing else."""
        p = state["player"]
        keep = ("lap", "place", "class_place", "cls", "in_pit", "fuel_l", "fuel_capacity_l", "energy_pct",
                "fuel_per_lap", "energy_per_lap", "burn_provisional", "avg_lap_s", "laps_left",
                "laps_left_fuel", "laps_left_energy", "limiting", "laps_to_finish", "fuel_to_finish_l",
                "margin_laps", "status", "pit_in_laps")
        return {
            "time_left_min": round(state["session"]["time_left_s"] / 60, 1),
            "flag": state["session"]["flag"],
            "yellow_sectors": [i + 1 for i, y in enumerate(state["session"]["yellow_sectors"]) if y],
            "player": {k: p.get(k) for k in keep},
            "tyres": state["tyres"],
            "driver_locked_plan": None if not state.get("guide") else {
                k: state["guide"][k] for k in ("name", "phase", "stop_lap", "laps_until", "warning")},
            "class_rivals": state["rivals"],
            "open_incidents": [{"sector": i["sector"], "car": i["number"], "seconds": i["duration_s"]}
                               for i in state["incidents"] if i["open"]],
            "recent_laps": self.lap_log[-6:],
        }


def _slug(name: str) -> str:
    return "".join(ch.lower() if ch.isalnum() else "-" for ch in name).strip("-") or "unknown-track"


def _r(v: float | None, nd: int) -> float | None:
    return None if v is None else round(v, nd)
