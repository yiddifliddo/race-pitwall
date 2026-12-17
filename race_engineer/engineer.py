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
from .compounds import CompoundBook
from .crossover import Crossover
from .hits import HIT_PCT, HitTracker
from .incidents import IncidentDetector
from .lapprofile import LapProfile
from .model import CarSnap, Snapshot, SourceNotReady
from .pitcalls import WHEEL_WORDS, next_stop
from .plans import TYRE_CHANGE_PCT, Assumptions, build_plans, follow_plan, stint_ratio
from .racelength import RaceLength, Runner
from .rejoin import RIVAL_SERVICE_S, STANDING_KPH, Field, Rival, pit_lane_car
from .penalties import PenaltyTracker
from .pitlog import PitStopTracker
from .sectors import SectorBests
from .strategist import Strategist
from .strategist import pick as strategist_pick
from .tyres import TyreTracker
from .weather import CAT_WORDS, TRACK_WET_FROM, WeatherTracker, band, compound_category
from . import team as teammod
from . import undercut as uc

WAITING_FOR_CAR = "Waiting for your car's data"
# Damage the game gives a level for but no repair time (Le Mans Ultimate's dent severity, 0 to 16):
# the repair is reckoned at this many seconds a point, until the game's own pit estimate says.
REPAIR_S_PER_DENT = 5.0
# A hit that took this much tread off a wheel or more (beyond its wear) marks the tyres: the wear rate
# is measured again from the laps after it (tyres.mark_hit), and the plans are re-checked.
MARK_HIT_PCT = HIT_PCT
# What the plans expected on a kind of tyre a change was planned to is used after the change, until
# the new kind has a clean lap of its own, if the change was planned this recently (the stop, the
# out-lap and the first lap on the new tyres fit well inside it).
EXPECT_KEEP_S = 600.0


class Engineer:
    def __init__(self, strategist: Strategist | None = None, log_dir: str | Path | None = "logs",
                 tyre_sets: int | None = None, team: teammod.Rules | None = None):
        self.tyres = TyreTracker(allocation_sets=tyre_sets)
        # Team races: who is driving and for how long, and the race's driver rules (team.py).
        self.team = teammod.Tracker(team)
        self._swap_hold: tuple[int, str | None] | None = None   # the swap shown for the stop about to be made
        self._swap_expected: str | None = None   # the driver the stop under way should hand over to
        self._team_in_pit = False
        self._team_plan: dict | None = None      # each driver's time on the plan in force, as last shown
        self.fuel = fuelmod.UsageTracker()
        self.energy = fuelmod.UsageTracker()
        # Litres per 1% of energy on each recent lap that set both rates: the fuel ratio a
        # stint needs, for cars whose pit menu fills the tank to energy x ratio.
        self.ratio_laps: deque[float] = deque(maxlen=5)
        self.detector = IncidentDetector()
        # The player's own hits: a spin or a crash that took tread or did damage (hits.py).
        self.hits = HitTracker()
        self._damage: dict | None = None         # the damage and its repair time, as last read
        self._hit_log: dict[int, dict] = {}      # lap -> the "incident" field for its lap-log row
        self._dropped_recheck = False            # the session is over: a waiting re-check was dropped
        self.strategist = strategist or Strategist(enabled=False)
        self.profile = LapProfile()              # how the player's lap time is spread round the lap
        self.race_length = RaceLength()          # laps in the player's race, held steady
        self.lap_times: deque[float] = deque(maxlen=5)
        self._lap_time_cats: deque[str | None] = deque(maxlen=5)   # the kind of tyre each of those was run on
        self.lap_log: list[dict] = []
        self._lap: int | None = None
        self._lap_dirty = False                  # the lap in progress is not a representative one
        self._lap_pitted = False
        self._lap_seen_at: float | None = None   # session time the lap in progress was first seen
        self._car_laps: dict[int, list] = {}     # car id -> [laps done, pitted this lap, recent lap times]
        self._flag_laps: int | None = None       # laps the player had done when the chequered flag came out
        self._final: dict | None = None          # the player's numbers as the car finished
        self._best_sectors: dict[int, list[float]] = {}
        # The player's own valid sector times this session, and the latest best beaten (sectors.py).
        self.sectors = SectorBests()
        self.penalties = PenaltyTracker()        # penalties given to the player, served or cleared
        self.pitstops = PitStopTracker()         # every stop the player makes (pitlog.py)
        self._stop_expect: dict | None = None
        # Per side: (car id, gap, closing rate) as the player last crossed the line.
        self._rival_line: dict[str, tuple[int, float | None, float | None]] = {}
        self._rivals: dict[str, dict | None] = {"ahead": None, "behind": None}
        self._trigger: str | None = None
        self._last_flag = "green"
        self._pits_seen: dict[int, int] = {}
        self._log_dir = Path(log_dir) if log_dir else None
        self._log_file: Path | None = None
        self._log_stamp: str | None = None       # the session's files' name: the lap log, the radio log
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
        # car id -> [session time, laps of time] it went in, + (first, last) time seen standing
        self._pit_in: dict[int, list] = {}
        # Tyre fade, rivals' stints and the undercut (undercut.py).
        self.stints = uc.Stints()                # every car's pit stops and clean laps this stint
        self._set_laps: dict[tuple, list] = {}   # the player's clean laps per set: key -> [(age, lap s, fuel mid-lap)]
        self._uc_set: tuple | None = None        # the player's set (or stint) last seen
        self._uc_in_pit = False
        self._cold: dict | None = None           # the newest set's out-lap, while its cold-tyre cost is measured
        self._cold_samples: deque[float] = deque(maxlen=5)
        self._shown_offers: list[dict] = []      # the undercut and cover plans the screen last showed
        self._uc_shown = None                    # (target id, box lap) of the undercut on screen
        self._walk = None                        # this update's rejoin sums, for the offers' stops
        # The weather and every car's kind of tyre (weather.py, compounds.py).
        self.weather = WeatherTracker()
        self.compounds = CompoundBook()
        self._lap_cat: str | None = None         # the player's kind of tyre as the lap in progress began
        self._done_cat: str | None = None        # ... and as the lap just completed began
        self._lap_name: str | None = None        # the game's name for those tyres as the lap in progress began
        self._done_name: str | None = None       # ... and as the lap just completed began
        # Earlier sessions in these conditions, looked up once a session per (tyre kind, wetness band).
        self._seed: dict[tuple[str, str], dict | None] = {}
        self._history_laps: dict[tuple[str, str | None], float | None] = {}
        # The lap-time crossover between kinds of tyre (crossover.py), and earlier sessions' laps for it.
        self.crossover = Crossover()
        self._xo_history: dict[tuple[str, str], dict | None] = {}
        # After a change of tyre kind the old kind's laps say nothing about the new one: the kind each
        # fuel and energy sample was run on, this session's burn on each kind, and what was expected
        # on the kind a change was planned to ({cat: (session time, lap_s, fuel_per_lap, energy_per_lap)}).
        self._burn_cats: dict[str, deque] = {"fuel": deque(maxlen=self.fuel.samples.maxlen),
                                             "energy": deque(maxlen=self.energy.samples.maxlen)}
        self._burn_seen = {"fuel": 0, "energy": 0}
        self._burn_by_cat: dict[str, dict[str, deque]] = {}
        self._expected: dict[str, tuple] = {}
        self._hist_summary: dict | None = None
        # What has been seen already, for the strategist's triggers: weather episodes, tyre changes, the call.
        self._wx_eps: dict[str, int] = {}
        self._changes_seen = 0
        self._xo_status: tuple | None = None

    def select_plan(self, plan_id: str | None) -> None:
        """Lock plan "A", "B" or "C", or the undercut "U" or cover "D" while on offer (or unlock
        with None). Safe to call from another thread."""
        if not plan_id:
            self._select = ""
            return
        chosen = next((p for p in self._shown_plans + self._shown_offers if p["id"] == plan_id), None)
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
            self.weather.update(snap.elapsed_s, snap.weather, lap_done)
            if lap_done or self._lap_cat is None:
                self._done_cat, self._done_name = self._lap_cat, self._lap_name
                self._lap_cat = compound_category(snap.tyre_compound)
                self._lap_name = snap.tyre_compound
            counts = not self._lap_dirty
            # Formation running and running under a full-course yellow (iRacing: behind the pace car) are
            # not racing pace: no provisional figure from them.
            racing = not (fcy or snap.extra.get("no_racing"))
            self.fuel.update(player.laps, player.lap_frac, snap.fuel_l, player.in_pit, counts, racing)
            self.energy.update(player.laps, player.lap_frac, snap.energy_pct, player.in_pit, counts, racing)
            self._note_burn_cats()
            if lap_done and self.fuel.last_lap_counted and self.energy.last_lap_counted:
                self.ratio_laps.append(self.fuel.last_lap_used / self.energy.last_lap_used)
            self.tyres.new_tyres_left = snap.extra.get("new_tyres_left")
            # The player's own hits, before the tyres: a lap with a hit in it never sets the wear rate.
            self._damage = self._damage_state(snap)
            closed = self.hits.update(snap, player, laps=player.laps, lap_frac=player.lap_frac,
                                      in_pit=player.in_pit, racing=racing, rates=self.tyres.per_lap,
                                      lap_s=self.lap_times[-1] if self.lap_times else None,
                                      now_s=snap.elapsed_s)
            if self.hits.opened_now and self.hits.incident is not None:
                # The plans as they stood before it, so the re-check can say what changed.
                self.hits.incident["stops_before"] = {
                    p.get("key") or p.get("id"): [st["lap"] for st in p.get("stops") or []]
                    for p in self._shown_plans}
            self.tyres.update(player.laps, player.lap_frac, snap.tyre_tread_pct, player.in_pit,
                              counts and not self.hits.lap_hit, condition=self._wear_key())
            if self.hits.opened_now and self.hits.spans_line:
                self.tyres.forget_last_lap()     # part of the lump went into the lap before the line
            if closed is not None:
                self._hit_closed(snap, closed)
            self._time_lap(snap, player, lap_done)
            self.sectors.update(
                now=snap.elapsed_s, laps=player.laps, frac=player.lap_frac, in_pit=player.in_pit,
                spoiled=fcy or bool(snap.extra.get("no_racing")), lap_invalid=bool(snap.extra.get("lap_invalid")),
                cur=player.cur_sectors, last=player.last_sectors, last_lap=player.last_lap_s,
                ends=snap.extra.get("sector_ends"), lap_start=player.lap_start_s)
        else:
            self.weather.update(snap.elapsed_s, snap.weather, None)
        self.detector.update(snap)
        pit = self._pit_times(snap)
        self._note_car_laps(order, fcy)
        self.compounds.update(snap.elapsed_s, order, player, self.weather, snap.extra, snap.tyre_compound,
                              fcy=fcy, stop_kph=self.detector.stop_kph)
        self.stints.update(order, fcy, self.detector.stop_kph)
        if self._final is None:
            # Every class car's sectors and laps with the kind of tyre it ran them on (the crossover).
            self.crossover.note(snap.elapsed_s, order, player, fcy=fcy, yellow_sectors=snap.yellow_sectors,
                                stop_kph=self.detector.stop_kph, book=self.compounds,
                                sector_ends=snap.extra.get("sector_ends"),
                                wetness=snap.weather.wetness if snap.weather is not None else None)
            self._note_player_lap(snap, player, lap_done)
        self._note_pit_lane(snap, order)

        # After the lap bookkeeping, so the first update of a new lap already uses the lap just done.
        ref_lap, ref_from = self._ref_lap(snap, player, order)
        rows = self._rows(order, player, ref_lap)
        me = next(r for r in rows if r["id"] == player.id)
        if self._final is None:                  # after the finish they stay as they were at the line
            self._update_rivals(player, order, ref_lap, crossed=bool(lap_done))
        self._note_events(snap, player, order)
        if lap_done:
            self._log_lap(snap, player, me, lap_done)
        # Penalties: after the lap row, so one given at the line belongs to the lap that begins there.
        self.penalties.update(snap, player, player.laps + 1)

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
        # The session's own burn rates; until there are some, earlier sessions' in these conditions.
        fuel_rate, energy_rate, burn_from = self._burn_rates(snap, player)
        plan = fuelmod.plan(
            time_left_s=snap.time_left_s, avg_lap_s=ref_lap, lap_frac=lap_frac,
            fuel_l=fuel_l, fuel_per_lap=fuel_rate, capacity_l=snap.fuel_capacity_l,
            energy_pct=energy_pct, energy_per_lap=energy_rate, laps_after=laps_after)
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
        self._seed_tyres(snap, player)
        self._tyre_names()
        worst = self.tyres.worst()
        worn = self.tyres.worst(TYRE_CHANGE_PCT)     # the wheel that goes below 45 first (plans.py)
        # A car with virtual energy whose pit menu has no fuel item (Le Mans Ultimate's GT3 and
        # the like): a stop fills the tank to energy target x fuel ratio. Only the game's web API
        # says so (no fuel item, a fuel ratio item); without it the car is planned as before.
        ratio_mode = (energy_pct is not None and snap.extra.get("pit_menu_fuel_item") is False
                      and snap.extra.get("fuel_ratio_set") is not None)
        self._note_team(snap, player, over)
        crew = None if over else self.team.crew(ref_lap, self._swap_hold)
        incident = self.hits.state()
        fresh_rate = self._fresh_rate()
        race = dict(
            current_lap=player.laps + 1, lap_frac=player.lap_frac, laps_to_finish=plan["laps_to_finish"],
            fuel_l=fuel_l, fuel_per_lap=fuel_rate, capacity_l=snap.fuel_capacity_l,
            energy_pct=energy_pct, energy_per_lap=energy_rate,
            yellow=fcy,                          # only the whole field slowed makes a stop cheap, not a local yellow
            tyre_tread=worst[1] if worst else None, tyre_rate=worst[2] if worst else None,
            tyre_threshold=self.tyres.threshold, tyre_sets_left=self.tyres.sets_left,
            tyre_change_tread=worn[1] if worn else None, tyre_change_rate=worn[2] if worn else None,
            assume=pit["assume"],
            fuel_ratio_lap=self._thirstiest_ratio() if ratio_mode else None,
            fuel_ratio_max=snap.extra.get("fuel_ratio_max") if ratio_mode else None,
            crew=crew,                           # team races: driver swaps on the stops (None: one driver)
            # Damage: the repair the next stop has to make (0: none), and after a hit the wear of the
            # fastest-wearing wheel for a new set (None: as usual).
            repair_s=(self._damage or {}).get("repair_s") or 0.0,
            tyre_fresh_rate=fresh_rate,
        )
        plans = build_plans(**race) if not over else []
        # The lap-time crossover: weighed against the plans as they stand, and when it says change
        # tyres (now, or at the next stop) the plans are built again with the change in them. `race`
        # then carries it, so the locked plan and the undercut fit the same tyres.
        xo = None
        if not over:
            xo, plans = self._crossover(snap, player, order, ref_lap, race, plans)
        guide = self._guide(snap, player, plans, race, plan.get("limiting"), over)
        if xo and guide and xo.get("call") == "box" and (guide.get("stop_lap") is None
                                                         or guide["stop_lap"] > race["current_lap"]):
            # A locked plan is the driver's: its countdown stays the one instruction (screen, voice and
            # the stop), and the lap times are said as news, "Wets quicker: locked plan stops lap 13",
            # with the "Box for wets" plan offered to lock instead (guide["alt"]). Never "box" twice.
            xo["call"] = None
            xo["locked_stop_lap"] = guide.get("stop_lap")
        self._walk = None
        if not over:
            guide = self._add_rejoins(snap, order, player, ref_lap, pit["assume"], plans, guide)
        self._shown_plans = plans

        state = {
            "session": {
                "elapsed_s": round(snap.elapsed_s, 1), "time_left_s": round(snap.time_left_s, 1),
                "flag": snap.flag, "yellow_sectors": snap.yellow_sectors, "finished": snap.finished,
                "track": snap.track_name,
                # A race (not practice, qualifying or warm-up). A source that does not say is the simulator's race.
                "race": snap.extra.get("session", 10) >= 10,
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
                "fuel_per_lap": _r(fuel_rate, 2), "fuel_last_lap": _r(self.fuel.last_lap_used, 2),
                "energy_per_lap": _r(energy_rate, 2),
                "burn_provisional": self.fuel.provisional, "burn_laps": len(self.fuel.samples),
                # Where the burn rate comes from: "laps" (this session), "history" (earlier sessions in
                # these conditions, until this session has a whole lap of its own) or None.
                "burn_from": burn_from,
                "avg_lap_s": _r(ref_lap, 3), "avg_lap_from": ref_from,
                "last_lap_s": _r(player.last_lap_s, 3), "best_lap_s": _r(player.best_lap_s, 3),
                # The player's best valid time in each sector this session (sectors.py).
                "best_sectors": [_r(b, 3) for b in self.sectors.best],
                **{k: _r(v, 2) if isinstance(v, float) else v for k, v in plan.items()},
            },
            # The latest sector best beaten this session, for the spoken call: {sector, time_s, lap, at_s}.
            "fastest_sector": None if self.sectors.last_new is None else dict(self.sectors.last_new),
            "tyres": self.tyres.state(),
            # The player's latest hit while it still describes the car (hits.py), and the damage and
            # its repair time (None when the game says nothing about damage).
            "incident": incident,
            "damage": self._damage,
            "tyre_compound": snap.tyre_compound,
            "rivals": self._rivals,
            "cars": rows,
            "incidents": self.detector.incidents[-12:],
            "incident_count": len(self.detector.incidents),
            "hot_spots": self.detector.hot_spots()[:3],
            # Penalties (penalties.py): what is still to serve and every one this session; None when the
            # game does not say (the simulator, unless told to give one).
            "penalty": self.penalties.state(player.laps + 1),
            "plans": plans,
            # The pit window for the next stop (plans.py pit_window): {"from", "to", "stops"}, or None.
            "pit_window": next((p.get("window") for p in plans if p.get("key") == "long"), None),
            "guide": guide,
            "pit_times": pit["shown"],
            # The weather now and its trend (None when the source gives none), the compounds, and the
            # lap-time crossover between them (crossover.py; None after the finish).
            "weather": self.weather.state(),
            "compounds": self.compounds.state(),
            "crossover": xo,
        }
        if over and not self._dropped_recheck:
            # Nothing left to re-check: a re-check still waiting to be sent must not go out later.
            self._dropped_recheck = True
            drop = getattr(self.strategist, "drop_pending", None)
            if drop is not None:
                drop()
        if not over:
            self._note_weather_events(player, xo)
            self._hist_summary = self._history_summary(snap, player, state)
            self.strategist.maybe_ask(self.summary(state), plans, self._trigger)
        state["call"] = self.strategist.current(plans)
        state["claude_status"] = self.strategist.status
        state["next_stop"] = next_stop(state)
        state["player"].update(self._fuel_ratio(snap, ratio_mode, state["next_stop"]["take"], over))
        # The pit-stop log (pitlog.py): what the stop was expected to be is the next stop as shown
        # before the car reached the pit lane.
        if not player.in_pit:
            ns = state["next_stop"]
            take = ns.get("take") or {}
            self._stop_expect = {"est_stop_s": take.get("est_stop_s"), "plan": ns.get("plan_name"),
                                 "add_l": take.get("add_l"), "energy_to_pct": take.get("energy_to_pct"),
                                 "new_tyres": take.get("new_tyres")}
        if self._final is None:
            served = sum(1 for e in self.penalties.events if e["how"] == "served")
            self.pitstops.update(snap, player, player.laps + 1, self._stop_expect, served)
        state["pit_log"] = self.pitstops.state()
        state["team"] = self._team_state(snap, player, state, crew is not None)
        # Offered as plans the driver can lock, never as the recommendation: they are not in `plans`.
        state["undercut"] = None if over else self._undercut(snap, player, order, ref_lap, plans, race, state)
        self._shown_offers = (state["undercut"] or {}).get("plans") or []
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
        elif xo and xo.get("call") == "box" and not player.in_pit:
            # The lap times say the other tyres are quicker by more than the stop costs, and no locked
            # plan says otherwise (see above): the driving screen and the voice say this.
            state["call"]["headline"] = f"BOX FOR {(xo.get('to_word') or 'tyres').upper()}"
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
                    # The undercut and the cover take new tyres at their stop, whatever the fuel says.
                    "fresh_tyres": chosen["key"] == "tyres" or bool(chosen.get("fresh_tyres")), "note": None,
                    "for_tyres": bool(chosen.get("for_tyres")),      # "Stop for tyres": stays so after the first stop
                    # How much slower than the best plan it already was when chosen:
                    # only speak up about another plan if things get worse than that.
                    "accepted_gap_s": max(0.0, chosen.get("vs_best_s") or 0.0),   # (an undercut can be below 0)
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
               "stop_lap": None, "laps_until": None, "take": None, "then": [], "stops": [], "stop_count": 0,
               "tyre_risk": None, "warning": None, "alt": None, "drivers": None, "drivers_note": None,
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
            if lk["key"] in ("now", "undercut", "cover") or (lk["key"] == "tyres" and not lk["for_tyres"]):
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

        out.update(stop_count=live["stop_count"], tyre_risk=live["tyre_risk"],
                   drivers=live.get("drivers"), drivers_note=live.get("drivers_note"))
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
                then=[s["lap"] for s in live["stops"][1:]], stops=live["stops"])
            self._last_take, self._last_until = stop, until
            self.orders = {"stop_lap": stop["lap"], "take": stop, "fuel_target": lk["fuel_target"]}

        # The lap-time crossover says box for the other tyres now, and the locked plan does not stop
        # this lap: the "Box for wets" plan is offered to lock instead, at once (the crossover has held).
        boxed = next((p for p in plans if p.get("crossover_box")), None)
        if boxed and (out["stop_lap"] is None or out["stop_lap"] > lap):
            out["alt"] = {"id": boxed["id"], "name": boxed["name"],
                          "gain_s": round(max(0.0, live["est_time_cost_s"] - boxed["est_time_cost_s"]))}
            self._alt_seen = None
            self._last_guide = out
            return out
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
        # A driver swap: the game's figure once its pit-menu estimate has shown one, else assumed.
        swap = snap.extra.get("driver_swap_s")
        if isinstance(swap, (int, float)) and 0 < swap < 600:
            a = replace(a, driver_swap_s=float(swap))
        along = snap.extra.get("swap_alongside")
        if along is not None:
            a = replace(a, swap_with_fuel=bool(along))
        return {"assume": a, "shown": {
            "source": source, "refuel_l_per_s": a.refuel_l_per_s, "energy_pct_per_s": a.energy_pct_per_s,
            "tyre_change_s": a.tyre_change_s, "stationary_s": a.stationary_s,
            "pit_lane_loss_s": a.pit_lane_loss_s, "pit_lane_loss_source": lane_from,
            "menu_stop_s": None if menu is None else round(menu, 1),
            "driver_swap_s": a.driver_swap_s, "driver_swap_source": "game" if a.driver_swap_s == swap else "assumed",
            "swap_with_fuel": a.swap_with_fuel, "swap_with_fuel_source": "assumed" if along is None else "game"}}

    # -- weather, tyres and earlier sessions --------------------------------------------
    def _band(self) -> str:
        """The wetness band now ("dry" without weather)."""
        w = self.weather.now
        return band(w.wetness if w is not None else None)

    def _wear_key(self) -> str:
        """The tyre-wear condition of the lap in progress: the kind of tyre as it began, and whether
        the track has been wet on it so far ("dry-dry", "wet-wet", "wet-dry" ...)."""
        wet = self.weather.lap_wetness()
        return f"{self._lap_cat or 'unknown'}-{'wet' if wet is not None and wet >= TRACK_WET_FROM else 'dry'}"

    def _history_seed(self, snap: Snapshot, player: CarSnap, cat: str | None = None) -> dict | None:
        """Earlier sessions here, in this class, on this kind of tyre (`cat`, else the one fitted) and in
        this wetness band (history.seed): looked up once a session for each such pair, never at every update."""
        if not self._log_dir:
            return None
        cat = cat or self.compounds.player_cat
        key = ("dry" if cat == "unknown" else cat, self._band())
        if key not in self._seed:
            w = self.weather.now
            game = (w.source if w else None) or snap.extra.get("game")
            try:
                self._seed[key] = history.seed(
                    self._log_dir, _slug(snap.track_name), player.cls, key[0], key[1],
                    track_temp_c=w.track_temp_c if w else None,
                    skip_file=self._log_file.name if self._log_file else None, game=game)
            except OSError:
                self._seed[key] = None
        return self._seed[key]

    def _burn_rates(self, snap: Snapshot, player: CarSnap) -> tuple[float | None, float | None, str | None]:
        """Fuel and energy per lap for the plans, and where the fuel figure comes from. This session's
        own figure as soon as it has one counted lap; until then earlier sessions' in these conditions
        (seeded), and failing those the provisional figure from the lap in progress. After a change of
        kind of tyre, the laps on the kind fitted now (see _burn_on)."""
        fuel = self._burn_on("fuel", self.fuel.per_lap, snap.elapsed_s)
        energy = self._burn_on("energy", self.energy.per_lap, snap.elapsed_s)
        burn_from = "laps" if fuel else None
        if not self.fuel.samples or (snap.energy_pct is not None and not self.energy.samples):
            seed = self._history_seed(snap, player)
            if seed:
                if not self.fuel.samples and seed.get("fuel_per_lap"):
                    fuel, burn_from = seed["fuel_per_lap"], "history"
                if snap.energy_pct is not None and not self.energy.samples and seed.get("energy_per_lap"):
                    energy = seed["energy_per_lap"]
        return fuel, energy, burn_from

    def _seed_tyres(self, snap: Snapshot, player: CarSnap) -> None:
        """No wear rate yet for the condition now: earlier sessions' figure for it, if they have one."""
        key = self.tyres.condition
        if not key or key in self.tyres.seeds or any(r is not None for r in self.tyres.rates(key)):
            return
        seed = self._history_seed(snap, player)
        cat = self.compounds.player_cat
        if seed and key.startswith(("dry" if cat == "unknown" else cat) + "-") \
                and (seed.get("band") != "dry") == key.endswith("-wet"):
            self.tyres.seed(key, seed.get("wear_per_lap"))

    def _tyre_names(self) -> None:
        """The game's per-compound tyre count and the names to fit, for TyreTracker.sets_left_for."""
        book = self.compounds
        self.tyres.new_by_compound = book.new_by_compound
        self.tyres.new_offered = book.new_offered
        self.tyres.compound_names = {cat: book.name_for(cat) for cat in ("dry", "inter", "wet")}

    # -- the lap-time crossover (crossover.py) --------------------------------------------------
    def _crossover(self, snap: Snapshot, player: CarSnap, order: list[CarSnap], ref_lap: float | None,
                   race: dict, plans: list[dict]) -> tuple[dict, list[dict]]:
        """The call between kinds of tyre, and the plans with the change in them when it says change.
        `race` is given the change (and the new sets of that kind) for everything planned after."""
        book = self.compounds
        cat = book.player_cat
        others_on: dict[str, list[str]] = {}
        for c in order:
            known = book.get(c.id) if c.cls == player.cls and c.id != player.id else None
            if known:
                others_on.setdefault(known.cat, []).append(c.number)
        # What changing now is weighed against: the plan the driver is on (the locked one, else the one
        # the calculated ranking recommends: strategist.pick).
        base = None
        lk = self._locked
        if plans and lk and race["fuel_per_lap"]:
            save = max(0.0, (1.0 - lk["fuel_target"] / race["fuel_per_lap"]) * 100.0) if lk["fuel_target"] else 0.0
            base = follow_plan(stop_lap=lk["stop_lap"], save_pct=save, fresh_tyres=lk["fresh_tyres"],
                               for_tyres=lk["for_tyres"], **race)
        if plans and base is None:
            base = strategist_pick(plans)
        sizing: dict = {}

        def size(to: str, gain: float | None) -> dict:
            """The change to `to` as the plans will have it (crossover.assess weighs stopping now on
            it): the lap time expected on the new kind and, in a race the clock ends, how many laps fit
            after the stop at it; its burn; its sets and wear. Worked out once an update for each."""
            key = (to, gain)
            if key not in sizing:
                lap_s = self.crossover.expected_lap(
                    snap.elapsed_s, ref_lap=ref_lap, player_cat=cat, to=to, gain=gain,
                    history_lap=self._history_lap(snap, player, self._band(), to),
                    history_dry_ref=self._dry_reference(snap, player))
                fuel_new, energy_new = self._new_kind_burn(snap, player, to)
                max_laps = snap.extra.get("max_laps")
                # A race with a lap limit is sized on the clock only when the clock ends it first.
                timed = not max_laps or bool(self.race_length.clock_binds)
                sizing[key] = {
                    "to": to, "name": book.name_for(to), "gain_s_per_lap": gain or 0.0,
                    "sets_left": self.tyres.sets_left_for(to), "tyre_rate": self._rate_for(to),
                    "laps_factor": ref_lap / lap_s if lap_s and ref_lap and timed else None,
                    "laps_max": max(0.0, max_laps - player.laps - player.lap_frac) if max_laps and timed else None,
                    "fuel_per_lap": fuel_new, "energy_per_lap": energy_new, "expected_lap_s": lap_s}
            return sizing[key]

        xo = self.crossover.assess(
            snap.elapsed_s, ref_lap=ref_lap, player_cat=cat, weather=self.weather, plans=plans, base=base,
            race=race, follow=follow_plan, in_pit=player.in_pit, has=book.has, sets_left=self.tyres.sets_left_for,
            history_laps=lambda kind, band_: self._xo_history_laps(snap, player, kind, band_),
            history_dry_ref=self._dry_reference(snap, player), others_on=others_on, available=book.available,
            size=size)
        to = xo.get("to")
        if xo["status"] in ("box", "next_stop") and to and to != cat:
            # The laps after the change are on the new kind: its lap time (in a timed race, how many
            # laps fit after the stop) and its burn, the same sizing the call was weighed on, and what
            # is expected is kept for just after the change, until the new kind has laps of its own
            # (_ref_lap, _burn_on).
            change = dict(size(to, xo.get("gain_s_per_lap")))
            lap_s = change.pop("expected_lap_s")
            self._expected[to] = (snap.elapsed_s, lap_s, change["fuel_per_lap"], change["energy_per_lap"])
            change.update(horizon_laps=xo.get("horizon_laps"), box=xo["status"] == "box")
            race["change"] = change
            race["tyre_sets_left"] = change["sets_left"]          # the plans count sets of the kind they fit
            plans = build_plans(**race)
            self._name_plans(plans, xo, race["current_lap"])
            if book.pit_menu_known and not book.pit_menu_mixed and book.menu_cat != to:
                xo["menu_warning"] = f"Pit menu: set New {change['name'] or CAT_WORDS.get(to, to)}"
        return xo, plans

    @staticmethod
    def _name_plans(plans: list[dict], xo: dict, current_lap: int) -> None:
        """Box: the plan that stops this lap (Pit now, or Run long if it stops this lap) becomes "Box for
        wets", the one the call and the voice follow. At the next stop: every plan says so."""
        word = xo.get("to_word") or "tyres"
        if xo["status"] == "box":
            this_lap = [p for p in plans if p["stops"] and p["stops"][0]["lap"] == current_lap]
            target = next((p for p in this_lap if p["key"] == "now"), None) or \
                next((p for p in this_lap if p["key"] == "long"), None)
            if target:
                why = (xo.get("text") or "").rstrip(".")
                target.update(name=f"Box for {word}", idea=(why + ": change now." if why else "Change now."),
                              crossover_box=True)
        else:
            for p in plans:
                p["idea"] = (p["idea"] + f" {word.capitalize()} at the next stop.").strip()

    def _rate_for(self, cat: str) -> float | None:
        """Tyre wear per lap on another kind of tyre in the conditions now (the wheel that wears
        fastest, as all four are new after the change): for the plans after a change of kind."""
        w = self.weather.now
        wet = w.wetness if w is not None else None
        rates, _from = self.tyres.rates_for(f"{cat}-{'wet' if wet is not None and wet >= TRACK_WET_FROM else 'dry'}")
        known = [r for r in rates if r]
        return max(known) if known else None

    def _xo_history_laps(self, snap: Snapshot, player: CarSnap, cat: str, band_: str) -> dict | None:
        """Earlier sessions' clean laps here on this kind of tyre in this wetness band: looked up once
        a session for each pair (history.conditions_laps), for the crossover's thin fallback."""
        if not self._log_dir:
            return None
        key = (cat, band_)
        if key not in self._xo_history:
            try:
                self._xo_history[key] = history.conditions_laps(
                    self._log_dir, _slug(snap.track_name), player.cls, cat, band_,
                    skip_file=self._log_file.name if self._log_file else None)
            except OSError:
                self._xo_history[key] = None
        return self._xo_history[key]

    def _dry_reference(self, snap: Snapshot, player: CarSnap) -> float | None:
        """A dry lap on slicks from earlier sessions here (the crossover's fallback for the player's
        dry pace when this session has no dry lap)."""
        key = ("dry", "dry")
        if key not in self._history_laps:
            self._history_laps[key] = None if not self._log_dir else history.reference_lap(
                self._log_dir, _slug(snap.track_name), player.cls,
                skip_file=self._log_file.name if self._log_file else None, band="dry", cat="dry")
        return self._history_laps[key]

    def _note_weather_events(self, player: CarSnap, xo: dict | None) -> None:
        """The weather, a class rival's change of tyres and the crossover's call: worth asking Claude again."""
        for kind, words in (("rain", "rain started"), ("rain_stop", "rain stopped"), ("drying", "track drying")):
            n = self.weather.episodes.get(kind, 0)
            if n != self._wx_eps.get(kind, 0):
                self._wx_eps[kind] = n
                self._trigger = words
        changes = self.compounds.changes
        if len(changes) < self._changes_seen:
            self._changes_seen = 0
        for _t, car_id, _old, new, _src in changes[self._changes_seen:]:
            if car_id != player.id and self.compounds._cls.get(car_id) == player.cls:
                number = next((r["number"] for r in (self._last_state or {}).get("cars", []) if r["id"] == car_id),
                              str(car_id))
                self._trigger = f"class rival #{number} changed to {CAT_WORDS.get(new, new)}"
        self._changes_seen = len(changes)
        seen = None if not xo else (xo["status"], xo.get("to"), xo.get("episode"))
        if seen != self._xo_status:
            self._xo_status = seen
            if seen and seen[0] in ("box", "next_stop"):
                word = CAT_WORDS.get(seen[1], seen[1])
                self._trigger = f"crossover: box for {word}" if seen[0] == "box" else f"crossover: {word} at the next stop"

    def _history_summary(self, snap: Snapshot, player: CarSnap, state: dict) -> dict | None:
        """Earlier sessions in these conditions, in short, for Claude: what they give and what is used."""
        seed = self._history_seed(snap, player) if self._log_dir else None
        if not seed:
            return None
        p = state["player"]
        used = [what for what, on in (("fuel", p.get("burn_from") == "history"),
                                      ("wear", (state.get("tyres") or {}).get("wear_from") == "history"),
                                      ("lap time", p.get("avg_lap_from") == "history")) if on]
        return {"sessions": seed.get("sessions"), "laps": seed.get("laps"), "band": seed.get("band"),
                "cat": seed.get("cat"), "fuel_per_lap": seed.get("fuel_per_lap"),
                "energy_per_lap": seed.get("energy_per_lap"), "wear_per_lap": seed.get("wear_per_lap"),
                "ref_lap_s": seed.get("lap_s"), "used_for": used}

    # -- team races (team.py) -----------------------------------------------------
    def _note_team(self, snap: Snapshot, player: CarSnap, over: bool) -> None:
        """Who is in the car, and the time each driver has driven. A swap the game does not show
        by name (a team named only on the command line) is taken to be the one the plan asked
        for at the stop just made."""
        if player.in_pit and not self._team_in_pit:
            take = ((self._last_state or {}).get("next_stop") or {}).get("take") or {}
            self._swap_expected = take.get("swap_to")
        self._team_in_pit = player.in_pit
        # Race time counts as driving: not before the start, and not after the car's race is over.
        counting = not over and not snap.extra.get("no_racing") and snap.extra.get("session", 10) >= 10
        self.team.update(elapsed_s=snap.elapsed_s, name=snap.extra.get("driver_name") or player.driver,
                         game_roster=snap.extra.get("team_drivers"), in_pit=player.in_pit, counting=counting,
                         expected=self._swap_expected)
        if not player.in_pit:
            self._swap_expected = None

    def _team_state(self, snap: Snapshot, player: CarSnap, state: dict, planned: bool) -> dict | None:
        """The driver table for the pages: each driver's time so far and on the plan in force (the
        locked plan, else the recommended one), and a check of the pit menu's DRIVER setting."""
        t = self.team
        stop = state["next_stop"]
        take = stop.get("take") if stop.get("phase") in ("run", "box") else None
        # The swap for the stop about to be made is held as shown (see team.Crew.hold).
        if planned and take and stop.get("laps_until") is not None and stop["laps_until"] <= 1:
            self._swap_hold = (take["lap"], take.get("swap_to"))
        elif player.in_pit or (self._swap_hold and self._swap_hold[0] < player.laps + 1):
            self._swap_hold = None
        if not t.is_team:
            return None
        guide = state.get("guide")
        plan = guide if guide and guide.get("drivers") else next(
            (p for p in state["plans"] if p["id"] == stop.get("plan_id")), None) if not guide else None
        if plan and plan.get("drivers"):
            self._team_plan = {"rows": {r["name"]: r for r in plan["drivers"]}, "note": plan.get("drivers_note"),
                               "source": "locked" if guide else "recommended",
                               "id": None if guide else plan["id"], "name": plan["name"]}
        elif not player.in_pit:
            self._team_plan = None               # (in the pits: what was planned going in stays shown)
        if state["player"]["finished"]:
            self._team_plan = None               # the race is over: what was driven is what was planned
        tp = self._team_plan
        rows = []
        for n in t.roster:
            k = n.casefold()
            r = tp["rows"].get(n) if tp else None
            driven = round(t.driven.get(k, 0.0))
            rows.append({"name": n, "driving": k == t.current, "driven_s": driven,
                         "planned_s": driven if state["player"]["finished"] else r["planned_s"] if r else None,
                         "target_s": r["target_s"] if r else None})
        weights, share_note = t.weights()
        menu = snap.extra.get("pit_menu_driver")
        menu_advice = None
        if menu and take and stop.get("laps_until") is not None and stop["laps_until"] <= 3:
            want = take.get("swap_to") or t.name(t.current)
            if want and menu.strip().casefold() != want.casefold():
                menu_advice = (f"Set DRIVER to {want} in the pit menu." if take.get("swap_to") else
                               f"The pit menu has DRIVER set to {menu}: no swap is planned at this stop.")
        return {
            "drivers": rows, "current": t.name(t.current), "current_from": t.current_from,
            "roster_from": t.roster_from, "stint_s": round(t.block_s),
            "max_stint_s": t.rules.max_stint_s, "min_drive_s": t.rules.min_drive_s,
            "share": "set" if weights else "equal",
            "plan": None if not tp else {k: tp[k] for k in ("source", "id", "name")},
            "note": " ".join(x for x in ((tp or {}).get("note"), share_note) if x) or None,
            "menu_driver": menu, "menu_advice": menu_advice,
        }

    def _note_pit_lane(self, snap: Snapshot, order: list[CarSnap]) -> None:
        """When, and how far into the race, each car in the pit lane went in: where it comes out
        depends on it (see rejoin.py)."""
        tf = self.profile.time_fraction
        for c in order:
            if not c.in_pit:
                self._pit_in.pop(c.id, None)
            else:
                if c.id not in self._pit_in:
                    self._pit_in[c.id] = [snap.elapsed_s, c.laps + tf(c.lap_frac), None]
                if c.speed_kph < STANDING_KPH:    # standing in its box: how long (an overrun is kept)
                    seen = self._pit_in[c.id]
                    seen[2] = ((seen[2] or (snap.elapsed_s,))[0], snap.elapsed_s)

    def _rejoin_field(self, snap: Snapshot, order: list[CarSnap], player: CarSnap, ref_lap: float | None,
                      a: Assumptions, plans: list[dict]) -> Field | None:
        """The other cars, for working out where the player comes out after a stop: where each
        is now in laps of time, and its pace (the middle of its last five ordinary laps; else its
        class's pace: the middle of the others' in that class, else the class's best lap, else
        the reference lap). None until there is a reference lap: the player's own pace."""
        if not ref_lap:
            return None
        tf = self.profile.time_fraction
        own: dict[int, float] = {}
        by_cls: dict[str, list[float]] = {}
        best: dict[str, float] = {}
        for c in order:
            seen = self._car_laps.get(c.id)
            if seen and seen[2]:
                own[c.id] = statistics.median(seen[2])
                if c.id != player.id:
                    by_cls.setdefault(c.cls, []).append(own[c.id])
            if c.best_lap_s and c.id != player.id:
                best[c.cls] = min(c.best_lap_s, best.get(c.cls, c.best_lap_s))
        cls_pace = {cls: statistics.median(v) for cls, v in by_cls.items()}
        stop_s = a.pit_lane_loss_s + RIVAL_SERVICE_S
        fallback = self._stint_fallback(player, plans)
        rivals = []
        for c in order:
            if c.id == player.id:
                continue
            pace = own.get(c.id) or cls_pace.get(c.cls) or best.get(c.cls) or ref_lap
            x_now = c.laps + tf(c.lap_frac)
            if c.in_pit and c.id in self._pit_in:
                went_in, x_in, stood = self._pit_in[c.id]
                x, out, parked = pit_lane_car(now_s=snap.elapsed_s, went_in_s=went_in, x_in=x_in,
                                              x_now=x_now, stop_s=stop_s, standing=c.speed_kph < STANDING_KPH,
                                              stood=stood)
                rivals.append(Rival(c.id, c.number, c.cls, x, pace, out, parked))
            else:
                # Due to stop (its own stints, or the player's for a car in its class with none):
                # it is taken to stop at the end of that lap. Past it: not known, so it stays out.
                st = self.stints.cars.get(c.id)
                due = uc.next_stop_lap(st, fallback if c.cls == player.cls else None) if st else None
                at = None if due is None else max(0.0, (due - x_now) * pace)
                rivals.append(Rival(c.id, c.number, c.cls, x_now, pace, stop_at_s=at, stop_s=stop_s))
        return Field(rivals, player.cls)

    def _add_rejoins(self, snap: Snapshot, order: list[CarSnap], player: CarSnap, ref_lap: float | None,
                     a: Assumptions, plans: list[dict], guide: dict | None) -> dict | None:
        """Give every stop of every plan, and of the locked plan, `rejoin`: where the player comes
        out after it (rejoin.py). Worked out afresh on every update; None with no pace yet."""
        field = self._rejoin_field(snap, order, player, ref_lap, a, plans)
        x0, lost0 = player.laps + self.profile.time_fraction(player.lap_frac), 0.0
        if player.in_pit and player.id in self._pit_in:
            # Stopping now: the stop under way ends `lost0` from now, and the car comes out as if
            # where it went in. Its cost is the locked plan's figure for it, else an assumed one.
            went_in, x_in, stood = self._pit_in[player.id]
            take = guide["take"] if guide and guide["phase"] == "pit" and guide["take"] else None
            stop_s = take["est_stop_s"] if take else a.pit_lane_loss_s + RIVAL_SERVICE_S
            x0, lost0, _ = pit_lane_car(now_s=snap.elapsed_s, went_in_s=went_in, x_in=x_in, x_now=x_in,
                                        stop_s=stop_s, standing=player.speed_kph < STANDING_KPH,
                                        stood=stood, stand_s=max(0.0, stop_s - a.pit_lane_loss_s))
            lost0 = lost0 or 0.0                 # (never parked: a stop in the garage is still a stop)
            if take:
                guide["take"] = dict(take, rejoin=field.rejoin(lost0, x0, ref_lap) if field else None)

        def walk(stops: list[dict], save_pct: float) -> None:
            pace = (ref_lap + save_pct * a.save_cost_s_per_pct) if ref_lap else None
            lost = lost0
            for s in stops:
                if field is None:
                    s["rejoin"] = None
                    continue
                # Drive to the line at the end of its lap, after the time lost at the stops before.
                t = max(0.0, s["lap"] - x0) * pace + lost + s["est_stop_s"]
                s["rejoin"] = field.rejoin(t, s["lap"], pace)
                lost += s["est_stop_s"]

        self._walk = walk                        # for the undercut and cover plans, made later
        for p in plans:
            walk(p["stops"], p["save_pct"])
        if guide and guide["phase"] != "pit":
            walk(guide.get("stops") or [], (guide.get("save") or {}).get("still_to_find_pct") or 0.0)
        return guide

    # -- tyre fade and the undercut (undercut.py) -------------------------------
    def _player_set(self, player: CarSnap) -> tuple[tuple, int]:
        """The player's set of tyres (a key) and the laps completed on it. Without tyre data, a
        set is taken to be a stint between pit stops."""
        if self.tyres.tread is not None:
            return ("set", self.tyres.sets_used), self.tyres.set_laps
        s = self.stints.cars.get(player.id)
        return ("stint", len(s.stops) if s else 0), player.laps - (s.start if s else 0)

    def _note_player_lap(self, snap: Snapshot, player: CarSnap, lap_done: dict | None) -> None:
        """Keep the player's clean laps per set with their tyre age and fuel on board (for the
        fade), and watch the out-lap of each new set (for the cost of cold tyres)."""
        key, age = self._player_set(player)
        if key != self._uc_set:
            if self._uc_set is not None and key[0] == "set":       # a new set fitted at a stop
                self._cold = {"key": key, "exit": None, "out": None, "laps": []}
            self._uc_set = key
        cold = self._cold if self._cold and self._cold["key"] == key else None
        if cold and self._uc_in_pit and not player.in_pit and cold["exit"] is None:
            cold["exit"] = player.lap_frac                        # where the pit lane ends
        self._uc_in_pit = player.in_pit
        if not lap_done:
            return
        sectors = player.last_sectors
        if not sectors or not player.last_lap_s or abs(sum(sectors) - player.last_lap_s) > 0.05:
            sectors = None                                         # left over from an earlier lap
        if cold:
            self._cold_lap(snap, player, cold, age, lap_done, sectors)
        if not lap_done["clean"] or not player.last_lap_s:
            return
        used = self.fuel.last_lap_used if self.fuel.last_lap_counted else None
        laps = self._set_laps.setdefault(key, [])
        laps.append((age, player.last_lap_s, None if used is None else snap.fuel_l + used / 2.0))
        del laps[:-uc.TOP_LAPS]

    def _cold_lap(self, snap: Snapshot, player: CarSnap, cold: dict, age: int, lap_done: dict,
                  sectors: tuple | None) -> None:
        """The cost of cold new tyres, when it can be seen: the pit lane must end in sector 1, so
        sectors 2 and 3 of the out-lap are on track. Those two sectors against the same two on
        the next clean laps of the set, scaled up from their share of the lap to the part of the
        out-lap after the pit exit."""
        if age <= 1:                                               # the out-lap
            ends = snap.extra.get("sector_ends") or [1 / 3, 2 / 3]
            if cold["exit"] is not None and cold["exit"] < ends[0] and sectors:
                cold["out"] = sectors[1] + sectors[2]
            else:
                self._cold = None                                  # not to be seen on this set
            return
        if cold["out"] is None:
            self._cold = None
            return
        if lap_done["clean"] and sectors and age <= 4:
            cold["laps"].append((sectors[1] + sectors[2], player.last_lap_s))
        if len(cold["laps"]) >= 2 or age >= 4:
            if len(cold["laps"]) >= 2:
                s23 = statistics.median(s for s, _ in cold["laps"])
                share = s23 / statistics.median(t for _, t in cold["laps"])
                on_track = 1.0 - self.profile.time_fraction(cold["exit"])
                self._cold_samples.append(max(0.0, (cold["out"] - s23) * on_track / share))
            self._cold = None

    def _stint_fallback(self, player: CarSnap, plans: list[dict]) -> int | None:
        """The player's own stint length in laps: a fallback for a car in its class with none of
        its own (undercut.due_lap). Its stints so far, else Run long's first stop."""
        mine_st = self.stints.cars.get(player.id)
        own = mine_st.lengths() if mine_st else []
        if own:
            return statistics.median_high(own)
        long = next((p for p in plans if p.get("key") == "long" and p["stops"]), None)
        start = mine_st.stops[-1] if mine_st and mine_st.stops else 0
        return long["stops"][0]["lap"] - start if long and (start or (mine_st and mine_st.first_laps <= 1)) else None

    def _undercut(self, snap: Snapshot, player: CarSnap, order: list[CarSnap], ref_lap: float | None,
                  plans: list[dict], race: dict, state: dict) -> dict:
        """Tyre fade, the rivals' next stops, the undercut on the class car ahead (or the one
        ahead of that) and the risk of one from the class car behind. The undercut and the
        cover come as plans "U" and "D" the driver can lock; they are never the recommendation."""
        multi = len({c.cls for c in order}) > 1
        fuel_c = uc.fuel_effect(list(self._set_laps.values()))
        c_fuel, fuel_from = (fuel_c[0], "laps") if fuel_c else (uc.FUEL_S_PER_L, "assumed")
        cold, cold_from = ((statistics.median(self._cold_samples), "laps") if self._cold_samples
                           else (uc.COLD_TYRE_S, "assumed"))
        key, done = self._player_set(player)
        mine = self._set_laps.get(key, [])
        burn = race["fuel_per_lap"] or 0.0
        fade = uc.fit_fade(mine, c_fuel)
        out = {"fade": {"s_per_lap": None if not fade else round(fade["s_per_lap"], 3),
                        "se": None if not fade else round(fade["se"], 3),
                        "laps": len(uc.pace_laps(mine)), "needed": uc.MIN_LAPS,
                        "fuel_s_per_l": round(c_fuel, 4), "fuel_from": fuel_from,
                        "cold_tyre_s": round(cold, 1), "cold_from": cold_from},
               "attack": None, "defence": None, "rivals": [], "plans": []}
        stop = state["next_stop"]
        take = stop.get("take")
        if player.in_pit or not stop.get("source") or stop["phase"] in ("pit", "none") or \
                (stop["phase"] == "box" and stop.get("laps_until") is None):
            return out                                   # nothing to plan against right now
        cur, frac = player.laps + 1, self.profile.time_fraction(player.lap_frac)
        same = [c for c in order if c.cls == player.cls]
        i = same.index(player)
        fallback = self._stint_fallback(player, plans)
        fades = {}
        for c in same:
            st = self.stints.cars.get(c.id)
            f = st.fade(c_fuel, burn) if st and c.id != player.id else None
            if f:
                fades[c.id] = f
        pool = [f["s_per_lap"] for f in fades.values()] + ([fade["s_per_lap"]] if fade else [])
        class_fade = statistics.median(pool) if pool else None

        def projection(car: CarSnap) -> tuple[float, float, float, str] | None:
            """(lap time now, change per lap from here, fade, where the fade came from)."""
            st = self.stints.cars.get(car.id)
            f = fades.get(car.id)
            if f:
                return f["intercept"] + f["slope"] * st.age(), f["slope"], f["s_per_lap"], "laps"
            if class_fade is None:
                return None
            trend = class_fade - c_fuel * burn
            recent = st.clean[-5:] if st else []
            if recent:
                now = statistics.median(t for _, t in recent) + trend * (st.age() - statistics.median(a for a, _ in recent))
            else:
                now = self._pace(car, ref_lap)
                if not now:
                    return None
            return now, trend, class_fade, "class"

        me = None
        if fade:
            age_now = done + 1
            fuel_mid = snap.fuel_l + burn * (player.lap_frac - 0.5)
            now = fade["intercept"] + fade["slope"] * age_now + (c_fuel * fuel_mid if fade["fuel_corrected"] else 0.0)
            me = (now, fade["s_per_lap"] - c_fuel * burn)
        for_tyres = bool(self._locked["for_tyres"]) if stop["source"] == "locked" and self._locked else \
            bool(next((p.get("for_tyres") for p in plans if p["id"] == stop.get("plan_id")), False))
        memo: dict = {}

        def follow(stop_lap: int | None, fresh: bool) -> dict | None:
            k = (stop_lap, fresh)
            if k not in memo:
                memo[k] = follow_plan(stop_lap=stop_lap, fresh_tyres=fresh, for_tyres=for_tyres, **race)
            return memo[k]

        rivals = {}
        for side, j in (("ahead", i - 1), ("ahead2", i - 2), ("behind", i + 1)):
            if 0 <= j < len(same):
                car = same[j]
                st = self.stints.cars.get(car.id)
                due, src = uc.due_lap(st, fallback) if st else (None, None)
                proj = projection(car)
                rivals[side] = (car, st, due, proj)
                out["rivals"].append({
                    "side": side, "id": car.id, "number": car.number, "in_pit": car.in_pit,
                    "due_lap": due, "due_from": src, "stops": len(st.stops) if st else 0,
                    "fade_s_per_lap": None if not proj else round(proj[2], 3),
                    "fade_se": round(fades[car.id]["se"], 3) if car.id in fades else None,
                    "fade_from": None if not proj else proj[3]})
        best_cost = min((p["est_time_cost_s"] for p in plans), default=None)
        sets_ok = self.tyres.sets_left is None or self.tyres.sets_left > 0
        offers = []

        def offer(p: dict, plan_id: str, key: str, name: str, fresh: bool) -> dict:
            o = dict(p, id=plan_id, key=key, name=name, fresh_tyres=fresh, stops=[dict(s) for s in p["stops"]],
                     vs_best_s=None if best_cost is None else round(p["est_time_cost_s"] - best_cost, 1))
            if self._walk:
                self._walk(o["stops"], 0.0)
            return o

        # -- the undercut ------------------------------------------------------
        attack = {"target": None, "offered": False, "text": None, "box_lap": None, "laps_early": None,
                  "gain_s": None, "gain_se_s": None, "gap_s": None, "gap_se_s": None, "due_lap": None,
                  "plan_id": None}
        if "ahead" not in rivals:
            attack["text"] = "No undercut: nobody ahead in your class."
        elif not take:
            attack["text"] = "No undercut: no stop planned."
        elif take.get("new_tyres") is None:
            attack["text"] = "No undercut: tyre wear not measured yet."
        elif not take["new_tyres"]:
            attack["text"] = "No undercut: tyres not changed."
        elif not fade or not me:
            attack["text"] = f"Need {uc.MIN_LAPS} clean laps on this set ({out['fade']['laps']} so far)."
        else:
            # For the gap at their stop: both cars' lap time now from their last few clean laps,
            # both carried on at the class's fade (not each car's own 5-lap line, which can be far
            # out when stretched over several laps), with the uncertainty of the two lap times.
            trend = class_fade - c_fuel * burn
            age_now = done + 1
            my_now = uc.pace_now([t + class_fade * (age_now - a) + c_fuel * (fuel_mid - f) if f is not None
                                  else t + trend * (age_now - a) for a, t, f in uc.pace_laps(mine)[-5:]])
            looked = []                                  # (car, due, reason, best) for each car tried
            for side in ("ahead", "ahead2"):
                if side not in rivals:
                    break
                car, st, due, proj = rivals[side]
                n = car.number
                lead = self._laps_behind(car, player)
                pace = self._pace(player, ref_lap)
                why, best, gap, gap_se = None, None, None, 0.0
                if car.in_pit:
                    why = f"No undercut: #{n} is in the pits."
                elif lead is None or lead >= 1.0 or not pace:
                    why = f"No undercut: #{n} is a lap or more ahead." if lead is not None and lead >= 1.0 else \
                        f"No undercut: the gap to #{n} is not known yet."
                elif due is None or proj is None:
                    why = f"No undercut: #{n}'s next stop is not known yet."
                elif due - 1 < cur:
                    why = f"No undercut: #{n} is due to stop now."
                else:
                    ref = follow(due, True)
                    latest = None if ref else follow(None, True)
                    base = ref or latest
                    late = None if ref or not latest or not latest["stops"] else latest["stops"][0]["lap"]
                    their_now = uc.pace_now([t + trend * (st.age() - a) for a, t in uc.pace_laps(st.clean)[-5:]])
                    if my_now and their_now:
                        gap = uc.project_gap(lead * pace, (my_now[0], trend), (their_now[0], trend), frac, cur, due)
                        gap_se = math.hypot(my_now[1], their_now[1]) * ((1.0 - frac) + (due - cur))
                    else:                                # too few laps: their fade lines, as best there is
                        gap, gap_se = uc.project_gap(lead * pace, me, proj[:2], frac, cur, due), 0.0
                    for k in range(1, uc.MAX_EARLY_LAPS + 1):
                        lap = due - k
                        if lap < cur:
                            break
                        if base is None or (late is not None and lap > late):
                            continue
                        p = follow(lap, True)
                        if not p or not p["stops"] or p["stops"][0]["lap"] != lap or not p["stops"][0]["new_tyres"]:
                            continue
                        age_at = done + 1 + (lap - cur)
                        gain = uc.undercut_gain(laps_early=k, fade=fade["s_per_lap"], age_at_stop=age_at,
                                                fuel_s_per_l=c_fuel, add_l=p["stops"][0]["add_l"], cold_s=cold,
                                                extra_cost_s=p["est_time_cost_s"] - base["est_time_cost_s"])
                        if best is None or gain > best[0] + 1e-9:
                            best = (gain, k, lap, p, age_at, p["stop_count"] > base["stop_count"])
                    if best is None:
                        why = (f"No undercut needed: you stop at lap {late}, {due - late} laps before #{n} is due."
                               if late is not None and late < due - uc.MAX_EARLY_LAPS else
                               "No undercut: no earlier stop on new tyres reaches the finish.")
                    elif gap <= 0.0:
                        why = f"No undercut needed: on pace you catch #{n} before their stop on lap {due}."
                    elif best[0] - best[1] * best[4] * fade["se"] <= gap + gap_se + uc.UNDERCUT_MARGIN_S - (
                            uc.HOLD_S if self._uc_shown == (car.id, best[2]) else 0.0):
                        # Offered only if the gain beats the gap even at the low end of the fade
                        # and the high end of the gap. An offer already on screen stays until it
                        # is HOLD_S worse, so it does not flicker on and off at the line.
                        gain, k = best[0], best[1]
                        give = k * best[4] * fade["se"] + gap_se
                        why = ("No undercut: boxing early needs an extra stop." if best[5] else
                               f"No undercut: #{n} will be {gap:.1f} s ahead at their stop on lap {due}. "
                               f"Boxing {k} lap{'s' if k != 1 else ''} early "
                               f"{'gains' if gain >= 0 else 'loses'} about {abs(gain):.1f} s"
                               + (f", give or take {give:.1f} s." if give >= 0.05 else "."))
                looked.append((car, due, why, best, gap, gap_se))
                if why is None:
                    break                                # this one works: offer it
            car, due, why, best, gap, gap_se = next((x for x in looked if x[2] is None), looked[0])
            attack["target"] = {"id": car.id, "number": car.number,
                                "side": "ahead" if car is rivals["ahead"][0] else "ahead2"}
            if best:
                gain, k, lap, p, age_at, _ = best
                attack.update(due_lap=due, box_lap=lap, laps_early=k, gain_s=round(gain, 1), gap_s=round(gap, 1),
                              gain_se_s=round(k * age_at * fade["se"], 1), gap_se_s=round(gap_se, 1))
            if why:
                attack["text"] = why
            else:
                n = car.number
                u = offer(p, "U", "undercut", f"Undercut #{n}", True)
                where = uc.place_words(u["stops"][0].get("rejoin"), multi)
                text = (f"Undercut #{n}: box lap {lap}, {k} lap{'s' if k != 1 else ''} before they're due. "
                        f"Gain about {gain:.1f} s. " +
                        (f"{where}, ahead of #{n} after their stop." if where else f"Ahead of #{n} after their stop."))
                u["idea"] = text
                attack.update(offered=True, text=text, plan_id="U")
                offers.append(u)
        self._uc_shown = (attack["target"]["id"], attack["box_lap"]) if attack["offered"] else None
        out["attack"] = attack

        # -- the risk of being undercut by the class car behind ------------------
        if "behind" in rivals and me and take and stop.get("lap"):
            car, st, due, proj = rivals["behind"]
            n, plan_lap = car.number, stop["lap"]
            lag = self._laps_behind(player, car)
            pace_b = self._pace(car, ref_lap)
            defence = {"rival": {"id": car.id, "number": n}, "risk": False, "text": None, "box_lap": None,
                       "gain_s": None, "gap_s": None, "plan_id": None}
            if (not car.in_pit and lag is not None and lag < 1.0 and pace_b and due is not None and proj
                    and cur <= due < plan_lap and st):
                planned = follow(plan_lap, bool(take.get("new_tyres")))
                cover = follow(due, sets_ok)
                if cover and (not cover["stops"] or cover["stops"][0]["lap"] != due):
                    cover = None
                k = plan_lap - due
                gain = uc.undercut_gain(
                    laps_early=k, fade=proj[2], age_at_stop=due - st.start, fuel_s_per_l=c_fuel,
                    add_l=(cover or {"stops": [take]})["stops"][0]["add_l"], cold_s=cold,
                    extra_cost_s=cover["est_time_cost_s"] - planned["est_time_cost_s"] if cover and planned else 0.0)
                gap = uc.project_gap(lag * pace_b, proj[:2], me, frac, cur, plan_lap)
                defence.update(box_lap=due, gain_s=round(gain, 1), gap_s=round(gap, 1))
                if gain + uc.UNDERCUT_MARGIN_S > gap:
                    text = f"Undercut risk: #{n} could get ahead by boxing lap {due}."
                    if cover:
                        text += f" Cover it: box lap {due}."
                        d = offer(cover, "D", "cover", f"Cover #{n}", sets_ok)
                        d["idea"] = text
                        offers.append(d)
                        defence["plan_id"] = "D"
                    defence.update(risk=True, text=text)
            out["defence"] = defence
        out["plans"] = offers
        return out

    def _thirstiest_ratio(self) -> float | None:
        """Litres per 1% of energy on the thirstiest recent clean lap; before there is one, the
        ratio of the two rates (early estimates included)."""
        if self.ratio_laps:
            return max(self.ratio_laps)
        fpl, epl = self.fuel.per_lap, self.energy.per_lap
        return fpl / epl if fpl and epl else None

    def _fuel_ratio(self, snap: Snapshot, ratio_mode: bool, take: dict | None, over: bool) -> dict:
        """The fuel ratio for the player block: what the laps measure, what the next stint needs,
        what the pit menu is set to, and whether that is enough. All None for a car without it."""
        out = {"ratio_mode": ratio_mode, "ratio_measured": None, "ratio_recommended": None, "ratio_set": None,
               "energy_target_set_pct": None, "ratio_status": None, "ratio_laps_short": None,
               "ratio_extra_l": None, "ratio_capped": None, "ratio_advice": None}
        if not ratio_mode:
            return out
        extra = snap.extra
        set_r = extra.get("fuel_ratio_set")
        out.update(ratio_set=set_r, energy_target_set_pct=extra.get("energy_target_set_pct"))
        fpl, epl, lap_ratio = self.fuel.per_lap, self.energy.per_lap, self._thirstiest_ratio()
        if not fpl or not epl:
            return out
        out["ratio_measured"] = round(statistics.median(self.ratio_laps) if self.ratio_laps else fpl / epl, 3)
        cap = snap.fuel_capacity_l
        stop = take if take and take.get("fuel_ratio") is not None and take.get("energy_to_pct") else None
        energy = stop["energy_to_pct"] if stop else 100      # no stop ahead: what a full stint would need
        need, capped = stint_ratio(energy_to_pct=energy, fuel_per_lap=fpl, energy_per_lap=epl,
                                   lap_ratio=lap_ratio, capacity_l=cap, ratio_max=extra.get("fuel_ratio_max"))
        rec = stop["fuel_ratio"] if stop else need
        out.update(ratio_recommended=rec, ratio_capped=capped)
        if capped:
            out["ratio_advice"] = (f"Fuel ratio {rec:.2f} fills the tank: fuel runs out before energy."
                                   if energy * rec >= cap - 0.5 else    # else it is the top of the menu
                                   f"Even the top fuel ratio, {rec:.2f}, is too low: fuel runs out before energy.")
        if over or set_r is None or stop is None:
            return out                                         # nothing to check it against
        fuel_laps = min(cap, energy * set_r) / fpl
        short = energy / epl - fuel_laps
        extra_l = min(cap, energy * set_r) - min(cap, energy * rec)
        out.update(ratio_laps_short=round(short, 1), ratio_extra_l=round(extra_l, 1))
        if set_r + 0.005 < rec:
            out["ratio_status"] = "low"
            out["ratio_advice"] = (f"Fuel runs out {short:.1f} laps before energy." if short >= 0.05 else
                                   "Fuel only just lasts as long as energy.") + \
                f" Set the fuel ratio to {rec:.2f}."
        elif extra_l >= 2.0:
            out["ratio_status"] = "high"
            out["ratio_advice"] = f"About {extra_l:.0f} L more fuel than needed. A fuel ratio of {rec:.2f} is enough."
        else:
            out["ratio_status"] = "ok"
        return out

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
        full-course yellow (`fcy`; in iRacing, behind the pace car too): under one a lap
        takes twice as long on less than half the fuel, and three of those once read as fuel for 59 laps with 24
        in the car.
        """
        done = None
        if self._lap is not None and player.laps != self._lap:
            done = {"clean": not self._lap_dirty and not player.in_pit and player.last_lap_s is not None,
                    "pitted": self._lap_pitted or player.in_pit}
            if done["clean"]:
                self.lap_times.append(player.last_lap_s)
                self._lap_time_cats.append(self._lap_cat)      # (the kind as that lap began)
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
            # Not its usual pace: a lap through the pits, a lap under a full-course yellow, or a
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

        Only laps on the kind of tyre fitted now count. Just after a change of kind (wets to slicks,
        say), with no clean lap on the new kind yet: the lap time the plans expected on it when the
        change was planned ("expected"), else earlier sessions on it in the wetness of now, else the
        old kind's laps as before.
        """
        cat = self.compounds.player_cat
        if self.lap_times:
            # The middle one of the last five, not their mean: one slow lap (a spin, traffic)
            # in a mean made the race look up to three laps shorter for five laps, which is
            # the unsafe way round. With two or four laps to go on, the quicker of the
            # middle pair, for the same reason.
            laps = self._laps_on(cat, self.lap_times, self._lap_time_cats)
            if laps:
                return statistics.median_low(laps), "laps"
            exp = self._expect(cat, snap.elapsed_s, 1)
            if exp:
                return exp, "expected"
            hist = self._history_lap(snap, player, self._band(), cat)
            if hist:
                return hist, "history"
            return statistics.median_low(self.lap_times), "laps"
        # Earlier sessions in the conditions of now (wetness band, kind of tyre): a wet lap is never
        # the dry reference. Looked up once per conditions: they cannot change during a session.
        hist = self._history_lap(snap, player, self._band(), cat)
        if hist:
            return hist, "history"
        own = player.best_lap_s or player.last_lap_s
        rivals = [c.best_lap_s for c in order if c.cls == player.cls and c.id != player.id and c.best_lap_s]
        if rivals and (not own or min(rivals) < own):
            return min(rivals), "class"
        return own, "own" if own else None

    def _history_lap(self, snap: Snapshot, player: CarSnap, band_: str, cat: str) -> float | None:
        """Earlier sessions' lap time here in this wetness band on this kind of tyre (any kind when not
        known): history.reference_lap, looked up once a session for each pair."""
        key = (band_, None if cat == "unknown" else cat)
        if key not in self._history_laps:
            self._history_laps[key] = None if not self._log_dir else history.reference_lap(
                self._log_dir, _slug(snap.track_name), player.cls,
                skip_file=self._log_file.name if self._log_file else None, band=key[0], cat=key[1])
        return self._history_laps[key]

    @staticmethod
    def _laps_on(cat: str, values, cats) -> list:
        """The values (lap times, fuel or energy per lap) run on this kind of tyre: all of them when the
        kind is not known, and those whose own kind is not known count as this one. In a race on one
        kind of tyre that is every value, as it always was."""
        if cat in (None, "unknown"):
            return list(values)
        return [v for v, c in zip(values, cats) if c in (cat, None, "unknown")]

    def _expect(self, cat: str, now: float, i: int) -> float | None:
        """What the plans expected on this kind of tyre when a change to it was last planned (1: the lap
        time, 2: fuel per lap, 3: energy per lap), if that was within EXPECT_KEEP_S: for the laps just
        after the change, before there is a clean lap on it."""
        seen = self._expected.get(cat)
        if not seen or not 0.0 <= now - seen[0] <= EXPECT_KEEP_S:
            return None
        return seen[i]

    def _note_burn_cats(self) -> None:
        """The kind of tyre each new fuel and energy sample was run on (the kind as the lap began)."""
        for what, tracker in (("fuel", self.fuel), ("energy", self.energy)):
            new = tracker.count - self._burn_seen[what]
            if new <= 0:
                continue
            self._burn_seen[what] = tracker.count
            for used in list(tracker.samples)[-new:]:
                self._burn_cats[what].append(self._done_cat)
                if self._done_cat not in (None, "unknown"):
                    by = self._burn_by_cat.setdefault(self._done_cat, {"fuel": deque(maxlen=5),
                                                                       "energy": deque(maxlen=5)})
                    by[what].append(used)

    def _burn_on(self, what: str, rate: float | None, now: float) -> float | None:
        """Fuel or energy per lap on the kind of tyre fitted now: `rate` (the tracker's figure) unless its
        laps include another kind (a change of kind in the last few laps); then this kind's laps among
        them, else what the plans expected on it at the change, else `rate`."""
        tracker = self.fuel if what == "fuel" else self.energy
        cat = self.compounds.player_cat
        cats = self._burn_cats[what]
        if cat in (None, "unknown") or all(c in (cat, None, "unknown") for c in cats):
            return rate
        same = self._laps_on(cat, tracker.samples, cats)
        if same:
            return statistics.median(same)
        return self._expect(cat, now, 2 if what == "fuel" else 3) or rate

    def _new_kind_burn(self, snap: Snapshot, player: CarSnap, cat: str) -> tuple[float | None, float | None]:
        """Fuel and energy per lap to plan the laps after a change to this kind of tyre on: this session's
        clean laps on it, else earlier sessions on it in the wetness of now; None for what neither has."""
        by = self._burn_by_cat.get(cat) or {}
        fuel = statistics.median(by["fuel"]) if by.get("fuel") else None
        energy = statistics.median(by["energy"]) if by.get("energy") else None
        if fuel is None or (energy is None and snap.energy_pct is not None):
            seed = self._history_seed(snap, player, cat)
            if seed:
                fuel = fuel or seed.get("fuel_per_lap")
                energy = energy or seed.get("energy_per_lap")
        return fuel, (energy if snap.energy_pct is not None else None)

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
            tyre = self.compounds.get(c.id)
            rows.append({
                # The kind of tyre ("dry", "inter", "wet", "unknown"), the game's name for it, how it
                # is known ("game", "mapped", "inferred", "assumed") and the lap it went onto it.
                "compound": tyre.cat if tyre else None, "compound_name": tyre.name if tyre else None,
                "compound_from": tyre.src if tyre else None, "compound_since_lap": tyre.since_lap if tyre else None,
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

    @staticmethod
    def _damage_state(snap: Snapshot) -> dict | None:
        """The car's damage and what repairing it adds to the next stop, or None when there is no
        damage: no damage level (or level 0), no repair time above 0 and no optional repair above 0
        (a clean car, whatever the game sends). The repair time is 0 when the pit menu is set not to
        repair; else the game's own figure whenever it gives one, 0 included ("game": 0 is nothing
        to repair); else, with no figure from the game, REPAIR_S_PER_DENT a point of damage
        ("estimate"); else 0."""
        x = snap.extra
        level = _num(x.get("damage"))
        given = _num(x.get("pit_repair_s"))
        optional = _num(x.get("pit_opt_repair_s"))
        if (level or 0) <= 0 and (given or 0) <= 0 and (optional or 0) <= 0:
            return None
        repair_set = x.get("repair_set")
        repair_set = repair_set if isinstance(repair_set, bool) else None
        if repair_set is False:
            repair, source = 0.0, None
        elif given is not None:
            repair, source = max(0.0, float(given)), "game"
        elif level is not None and level > 0:
            repair, source = REPAIR_S_PER_DENT * level, "estimate"
        else:
            repair, source = 0.0, None
        return {"level": None if level is None else int(level), "repair_s": round(repair, 1),
                "repair_from": source, "repair_set": repair_set, "optional_s": optional}

    def _fresh_rate(self) -> float | None:
        """After a hit that took tread (tyres.hit_marked): the wear per lap a new set is planned at,
        the fastest-wearing wheel's. A new set wears as the car did before the hit (the rates when
        it was marked), unless the car stays damaged on it (a damage level above 0 and the pit menu
        set not to repair, so the stop that fits it does not repair the car): then as the car wears
        now, the raised rate after the hit. None (the plans as usual) with no such hit on this set, or no rate."""
        if not self.tyres.hit_marked:
            return None
        dmg = self._damage or {}
        damaged = (dmg.get("level") or 0) > 0 and dmg.get("repair_set") is False
        rates = self.tyres.per_lap if damaged else self.tyres.pre_hit_rates()
        known = [r for r in rates or [] if r]
        return max(known) if known else None

    def _hit_closed(self, snap: Snapshot, rec: dict) -> None:
        """A hit has settled: re-measure the wear from here (if it took tread), note it on its lap,
        and ask Claude to re-check the plans if the hit changed what they rest on: tread taken
        (MARK_HIT_PCT or more off a wheel), damage, a repair of a second or more to make, or a spin
        or contact. Not for a few incident points and nothing else, not with fewer than two plans to
        choose from, and not once the session is over."""
        lost = rec.get("lost_pct")
        took_tread = lost is not None and max(lost) >= MARK_HIT_PCT
        if took_tread:
            self.tyres.mark_hit()
        field = {"n": rec["n"], "kind": rec["kind"], "lost_pct": lost,
                 "damage_before": rec.get("damage_before"), "damage_after": rec.get("damage_after")}
        logged = next((e for e in reversed(self.lap_log) if e.get("lap") == rec["lap"]), None)
        if logged is None:
            self._hit_log[rec["lap"]] = field    # the lap is still being driven: on its row when it ends
        else:
            logged["incident"] = field
            self._rewrite_log_lap(logged)
        after = rec.get("damage_after")
        damaged = after is not None and after > (rec.get("damage_before") or 0)
        repair = ((self._damage or {}).get("repair_s") or 0) >= 1
        changed = took_tread or damaged or repair or rec.get("kind") in ("spin", "contact")
        over = snap.finished or self._final is not None
        ask = getattr(self.strategist, "request", None)
        if ask is not None and changed and not over and len(self._shown_plans) >= 2:
            ask(self._hit_reason(rec), rec["n"])

    def _hit_reason(self, rec: dict) -> str:
        """The hit in plain words, for Claude: "incident 1: spin on lap 12; tread lost FL 8.0 RL 5.1;
        damage 0 -> 3; repair 24 s"."""
        parts = [f"incident {rec['n']}: {rec['kind']} on lap {rec['lap']}"]
        lost = rec.get("lost_pct")
        if lost is not None:
            worst = sorted(((v, w) for w, v in zip(("FL", "FR", "RL", "RR"), lost) if v >= 1.0), reverse=True)
            parts.append("tread lost " + " ".join(f"{w} {v:.1f}" for v, w in worst) if worst
                         else "no tread lost to speak of")
        else:
            parts.append("tread not measured on track")
        if rec.get("points"):
            parts.append(f"{rec['points']} incident points")
        before, after = rec.get("damage_before"), rec.get("damage_after")
        if after is not None and after != before:
            parts.append(f"damage {before if before is not None else '?'} -> {after}")
        dmg = self._damage or {}
        if (dmg.get("repair_s") or 0) >= 1:
            parts.append(f"repair {round(dmg['repair_s'])} s" + (" (estimate)" if dmg.get("repair_from") == "estimate" else ""))
        elif dmg.get("repair_set") is False and (dmg.get("level") or 0) > 0:
            parts.append("pit menu set not to repair")
        return "; ".join(parts)

    def _rewrite_log_lap(self, entry: dict) -> None:
        """The lap's row was written before its hit settled: write it again with the hit on it."""
        if not self._log_file or not self._log_file.exists():
            return
        try:
            lines = self._log_file.read_text(encoding="utf-8").splitlines()
            for i in range(len(lines) - 1, 0, -1):
                row = json.loads(lines[i])
                if row.get("lap") == entry["lap"] and "type" not in row:
                    lines[i] = json.dumps(entry)
                    self._log_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
                    return
        except (OSError, ValueError):
            return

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
            # The game's name for the tyres the lap BEGAN on, as compound_cat below (on an in-lap with a
            # change of tyres, the name at the line would be the new ones').
            "compound": self._done_name if self._done_cat is not None else snap.tyre_compound,
            "pitted": lap_done["pitted"],
        }
        # The conditions of the lap (time-weighted means; None without weather) and the kind of tyre
        # it was driven on, so later sessions can be matched by conditions (history.py).
        entry.update(self.weather.lap_conditions())
        entry.update(self.penalties.lap_fields())
        # The tyre temperatures as the lap ended (FL FR RL RR, C), where the game gives them (radio.py).
        entry["tyre_temps_c"] = snap.extra.get("tyre_temps_c")
        # ... and the game's optimal temperature for each (Le Mans Ultimate), so a log shows the window.
        entry["tyre_optimal_c"] = snap.extra.get("tyre_optimal_c")
        stops = self.pitstops.take_for_log()
        if stops:
            entry["stops"] = stops
        hit = self._hit_log.pop(player.laps, None)
        if hit:
            entry["incident"] = hit
        cat = self._done_cat or compound_category(snap.tyre_compound)
        entry["compound_cat"] = None if cat == "unknown" else cat
        self.lap_log.append(entry)
        self._write_log(snap, player, entry)
        self._trigger = f"player completed lap {player.laps}"

    def session_file(self, track_name: str, suffix: str = "") -> Path | None:
        """logs\\<track>\\<stamp><suffix>.jsonl: the lap log (no suffix) and the radio log ("-radio")
        of this session share the stamp, fixed by whichever is written first. None with no logs."""
        if not self._log_dir:
            return None
        folder = self._log_dir / _slug(track_name)
        folder.mkdir(parents=True, exist_ok=True)
        if self._log_stamp is None:
            self._log_stamp = time.strftime("%Y%m%d-%H%M%S")
        return folder / f"{self._log_stamp}{suffix}.jsonl"

    def _write_log(self, snap: Snapshot, player: CarSnap, entry: dict) -> None:
        """One file per session, in a folder per track, so wear can be compared track by track."""
        if not self._log_dir:
            return
        if self._log_file is None:
            self._log_file = self.session_file(snap.track_name)
            header = {"type": "session", "track": snap.track_name, "cls": player.cls,
                      "started": time.strftime("%Y-%m-%d %H:%M"), "track_length_m": round(snap.track_length_m),
                      # Which game (or the simulator), and whether it gave the weather.
                      "game": (snap.weather.source if snap.weather else None) or snap.extra.get("game"),
                      "weather": self.weather.seen}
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
                           # Whole laps between the two (0 = on the same lap; None = not known).
                           "laps_apart": None if laps is None else int(laps),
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
            # The player's latest hit and the damage (hits.py; see strategist.SYSTEM).
            "incident": state.get("incident"),
            "damage": state.get("damage"),
            "driver_locked_plan": None if not state.get("guide") else {
                k: state["guide"][k] for k in ("name", "phase", "stop_lap", "laps_until", "warning")},
            "class_rivals": state["rivals"],
            "open_incidents": [{"sector": i["sector"], "car": i["number"], "seconds": i["duration_s"]}
                               for i in state["incidents"] if i["open"]],
            "recent_laps": self.lap_log[-6:],
            # The weather now (no forecast), every class car's kind of tyre, the lap-time crossover
            # and earlier sessions in these conditions: see strategist.SYSTEM.
            "weather": self._weather_summary(state.get("weather")),
            "tyre_compound": {"name": state.get("tyre_compound"), "cat": self.compounds.player_cat},
            "class_compounds": [{"number": r["number"], "cat": r.get("compound"), "from": r.get("compound_from"),
                                 "since_lap": r.get("compound_since_lap")}
                                for r in state["cars"] if r["cls"] == p.get("cls")],
            "crossover": None if not state.get("crossover") else {
                k: state["crossover"].get(k) for k in ("status", "to", "gain_s_per_lap", "gain_se_s", "evidence",
                                                       "thin", "cars", "laps", "horizon_laps", "benefit_s",
                                                       "extra_stop_s", "margin_s", "worth_s", "text", "why")},
            "history": self._hist_summary,
        }

    @staticmethod
    def _weather_summary(w: dict | None) -> dict | None:
        if not w:
            return None
        out = {k: w.get(k) for k in ("rain", "rain_words", "wetness", "wet_words", "wetness_min", "wetness_max",
                                     "trend", "raining", "drying", "dry_line", "track_temp_c", "air_temp_c",
                                     "declared_wet")}
        since = w.get("rain_since_s")
        out["rain_since_min"] = None if since is None else round(since / 60.0, 1)
        return out


def _slug(name: str) -> str:
    return "".join(ch.lower() if ch.isalnum() else "-" for ch in name).strip("-") or "unknown-track"


def _r(v: float | None, nd: int) -> float | None:
    return None if v is None else round(v, nd)


def _num(v) -> float | None:
    """A number from a source's extra, or None (bools and text are not numbers)."""
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else None
