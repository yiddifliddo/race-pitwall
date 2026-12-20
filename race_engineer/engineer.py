"""Turns raw telemetry snapshots into everything the second screen shows.

What a stop costs comes from stoptime.py: the pit lane measured per track and class from the
player's own stops (kept in the track file), the time stood still from the game's own estimate
with the repair (Le Mans Ultimate), and the repair a dent point learnt per class. Where the car
comes out is worked out every update for every stop of every plan, and in the pit lane for the
stop under way, any stop (state["pit_rejoin"]); the rejoin at one lap and half a lap before the
pit entry goes into the stop record (pitlog.py) and, with the stop's other moments, into
`pit_events` for the radio log."""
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
from .model import CarSnap, Snapshot, SourceNotReady, full_course_yellow, has_full_course_yellow, session_kind
from .pitcalls import WHEEL_WORDS, next_stop, rejoin_point, to_entry
from .plans import TYRE_CHANGE_PCT, Assumptions, build_plans, follow_plan, stint_ratio
from .racelength import RaceLength, Runner
from .rejoin import (RIVAL_SERVICE_S, STANDING_KPH, Field, Rival, after_box_unseen, entry_seen, new_pace,
                     own_cost_se, pit_lane_car, player_in_pit)
from .limits import TrackLimits
from .penalties import PenaltyTracker
from .pitlog import PitStopTracker
from .sectors import SectorBests
from .strategist import Strategist
from .strategist import pick as strategist_pick
from .tyres import TyreTracker
from .weather import CAT_WORDS, TRACK_WET_FROM, WeatherTracker, band, compound_category
from . import __version__
from . import bernie
from . import stoptime
from . import stopwatch
from . import team as teammod
from . import undercut as uc
# Damage the game gives a level for but no repair time (Le Mans Ultimate's dent severity, 0 to 16):
# the repair is reckoned at this many seconds a point (11), until stops that repaired the car say
# (stoptime.RepairRates, per car class) or the game's own pit estimate gives a figure above 0.
from .stoptime import REPAIR_S_PER_DENT

WAITING_FOR_CAR = "Waiting for your car's data"
# A hit that took this much tread off a wheel or more (beyond its wear) marks the tyres: the wear rate
# is measured again from the laps after it (tyres.mark_hit), and the plans are re-checked.
MARK_HIT_PCT = HIT_PCT
# What the plans expected on a kind of tyre a change was planned to is used after the change, until
# the new kind has a clean lap of its own, if the change was planned this recently (the stop, the
# out-lap and the first lap on the new tyres fit well inside it).
EXPECT_KEEP_S = 600.0
# The pit lane's loss seen in other cars' stops (_seen_lane): used once this many of the player's class
# agree on it (their middle), before the player has a stop of its own measured at this track; a figure
# outside this range, or a visit longer than this, is not a stop to measure the lane by.
LANE_SEEN_MIN = 3
LANE_SEEN_RANGE_S = (3.0, 120.0)
LANE_SEEN_MAX_VISIT_S = 300.0
# No game estimate of the stop and no plan locked: a full fill this much longer than the plan's widens
# the range of the place out (_plan_fill).
PLAN_FILL_MIN_S = 3.0


class Engineer:
    def __init__(self, strategist: Strategist | None = None, log_dir: str | Path | None = "logs",
                 tyre_sets: int | None = None, team: teammod.Rules | None = None,
                 tracks_dir: str | Path | None = None):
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
        # What a stop costs (stoptime.py): the repair a dent point, per class (this session's stops,
        # then the saved logs); the pit lane per track and class (the track file in `tracks_dir`, for
        # a live game); the game's estimate as last read, and the laps for measuring the pit lane.
        self.repair_rates = stoptime.RepairRates(Path(log_dir) if log_dir else None)
        self._tracks_dir = Path(tracks_dir) if tracks_dir else None
        self.lanes: stoptime.LaneBook | None = None
        self._lane_key: tuple | None = None      # (track, game) the LaneBook is for
        self._game_stop: dict | None = None      # the game's estimate of the stop, this update
        self._cross_at: dict[int, float] = {}    # lap -> session time the player finished it
        self._spoiled_laps: set[int] = set()     # laps with a full-course yellow or a hit in them
        self._lane_measured: set[int] = set()    # stops (their n) whose pit lane has been measured
        self._entry_seen: dict[int, tuple[bool, float]] = {}   # car id -> (in the pits, lap frac) last update
        self._watch: dict[int, tuple[float, float]] = {}       # car id -> (first, last) time seen on the track
        self.pit_rejoin: dict | None = None      # the stop under way: where the car comes out (any stop)
        self._predicted: list[dict] = []         # the rejoin taken at each point before the stop under way
        self.pit_events: list[dict] = []         # for the radio log: the game's estimate and the rejoin
        self._rejoin_ctx: tuple | None = None    # (Field, x now, reference lap) of this update's rejoin sums
        self._walk_pace: dict[int, float] = {}   # id of a stop -> the pace its rejoin was worked at
        self._walk_until: dict[int, float | None] = {}   # ... and when the next stop of its plan begins
        # The other cars' next stops and stands (undercut.rival_stop), made once an update, and their
        # class's stops in earlier races here (history.class_stops), read once a session per class.
        self._rmodel: dict[int, uc.RivalStop] = {}
        self._tank_due: dict[int, int | None] = {}  # the latest lap each class car can run to (uc.tank_stop)
        self._early_seen = False                 # a car of the player's class has stopped early (uc.early_stops)
        self._class_hist: dict[str, tuple] = {}  # class -> (the laps on a tank it was read for, what it read)
        self._race_s: float | None = None        # the session's length (s), as first seen
        self._tyre_change_s = 18.0               # four tyres, as the pit timing has it (the cover's "boxed")
        self._field_stops: dict[str, dict[str, list[int]]] = {}   # stops seen this lap, for its log row
        # Each other car's latest pit entry: {"lap", "went_in", "x_in"} (the reactive cover).
        self._stop_seen: dict[int, dict] = {}
        self._uc_summary: dict | None = None     # the undercut and the cover as last worked out (Claude)
        self._uc_off: dict | None = None         # a locked undercut or cover whose sums say no: since when
        self._off_note: dict | None = None       # the last call-off of a lock: {"check", "at"} (shown a few seconds)
        self._cover_said: dict | None = None     # the reactive cover on offer (said): withdrawn calls (engineer)
        self._withdrawn: tuple | None = None     # the last cover withdrawn, and when
        self._fctx: dict | None = None           # this update's tyre fade (_fade_ctx), for the cycle and the undercut
        self._car_cls: dict[int, str] = {}       # car id -> class, this update
        self._race_laps_now: int | None = None   # the player's laps in the race, this update (a stop due after: none)
        # The time to stand at the stop under way, latched in the pit lane (stoptime.StandClock: a
        # figure counting down as the crew works is not taken as a shorter stop). None on track.
        self._stand_clock: stoptime.StandClock | None = None
        self._lap_flags: dict = {}               # the lap in progress: was its lap-invalid flag seen clear
        # The game's lap-invalid flag (Le Mans Ultimate) for the lap log: the lap in progress, whether
        # the flag was seen clear on it, and the laps it was then seen set on ("invalid" in their rows).
        self._invalid_watch: dict = {}
        self._invalid_laps: set[int] = set()
        # When an update last had the player's car (time.monotonic()): the gaps key says nothing older.
        self.car_seen_at: float | None = None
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
        self.limits = TrackLimits()              # track limits points (Le Mans Ultimate; limits.py)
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
        self._ask_ctx: dict | None = None        # the latest update's numbers, for Ask Bernie (ask_plan)
        self._locked_cost: float | None = None   # the locked plan's race time as followed now (_guide), for Ask Bernie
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
        # Cars in the pit lane whose pit entry was not seen: first seen already in it (the app started,
        # or the game resumed a saved race, mid-stop), or standing still in the very update they were
        # first seen in it (no car is on the track one update and stopped in its box the next), or
        # seen in it after under two seconds on the track (rejoin.entry_seen, the test Stints and the
        # pit-stop log use too). Their `_pit_in` time is when they were first seen, not when they went
        # in (rejoin.player_in_pit).
        self._pit_unseen: set[int] = set()
        self._lane_from = "assumed"              # where the pit lane's loss came from (_pit_times), for the range
        # The pit lane's loss seen in the other cars' stops this session, per class (_seen_lane), and
        # which of the visits under way had a full-course yellow on (not counted), and when the last
        # update was (the time between updates: a stand is timed between two of them).
        self._seen_lanes: dict[str, list[float]] = {}
        self._pit_fcy: dict[int, bool] = {}
        self._fcy_now = False
        self._prev_s: float | None = None
        self._step_s: float | None = None
        # Tyre fade, rivals' stints and the undercut (undercut.py).
        self.stints = uc.Stints()                # every car's pit stops and clean laps this stint
        # Every car's stops, with what was seen and what each was for (stopwatch.py): fed the visits
        # Stints times, it gives Stints the tyre age from each stop's final verdict. The race's stops
        # file is opened (or resumed after a restart) at the first update of a race.
        self.stopwatch = stopwatch.FieldStops()
        self._stops_started = False
        self._stop_models: dict[str, stopwatch.PitModel] = {}   # this update's, per class
        self._set_laps: dict[tuple, list] = {}   # the player's clean laps per set: key -> [(age, lap s, fuel mid-lap)]
        self._uc_set: tuple | None = None        # the player's set (or stint) last seen
        self._uc_in_pit = False
        self._cold: dict | None = None           # the newest set's out-lap, while its cold-tyre cost is measured
        self._cold_samples: deque[float] = deque(maxlen=5)
        self._shown_offers: list[dict] = []      # the undercut and cover plans the screen last showed
        self._uc_shown = None                    # (target id, box lap) of the undercut on screen
        self._risk_shown = None                  # the car behind whose undercut risk is on screen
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

    def shown_plan(self, plan_id: str) -> dict | None:
        """The plan `plan_id` as last shown (the plans, the undercut and the cover on offer), or None."""
        return next((p for p in self._shown_plans + self._shown_offers if p["id"] == plan_id), None)

    def select_plan(self, plan_id: str | None, chosen: dict | None = None) -> dict | None:
        """Lock plan "A", "B" or "C", or the undercut "U" or cover "D" while on offer (or unlock
        with None). `chosen`: the very plan the driver was shown and told (server.key_action), so
        the plan locked is the one said, not one worked out a moment later. Returns the plan to be
        locked, or None when there is no such plan on offer (nothing changes then). Safe to call
        from another thread."""
        if not plan_id:
            self._select = ""
            return None
        if chosen is None or chosen.get("id") != plan_id:
            chosen = next((p for p in self._shown_plans + self._shown_offers if p["id"] == plan_id), None)
        if chosen:
            self._select = chosen                 # the plan as the driver saw it when they tapped
        return chosen

    # -- Ask Bernie (bernie.py) ---------------------------------------------
    def ask_in_pit(self) -> bool:
        """The car is in the pit lane at the latest update: nothing to ask about until the out-lap."""
        return bool(((self._last_state or {}).get("player") or {}).get("in_pit"))

    def ask_lap(self) -> int | None:
        """The lap in progress at the latest update (completed laps + 1), or None before the first:
        Ask Bernie says "Box this lap" or "Box next lap" against it."""
        race = (self._ask_ctx or {}).get("race") or {}
        lap = race.get("current_lap")
        if lap is None:
            lap = ((self._last_state or {}).get("player") or {}).get("lap")
        return lap if isinstance(lap, int) and not isinstance(lap, bool) else None

    def ask_plan(self) -> dict | None:
        """Ask Bernie's own sums: the whole race again with the stop at the end of next lap (this lap
        when the car cannot reach the next), from the latest update's live numbers, with the stop's
        time (the pit lane loss, the stand and any repair) and where the car rejoins. None when there
        is nothing to plan from. Call on the poll loop's thread, after update()."""
        ctx = self._ask_ctx
        st = self._last_state
        if not ctx or not st:
            return None
        race = ctx["race"]

        def follow(stop_lap: int, fresh: bool) -> dict | None:
            return follow_plan(stop_lap=stop_lap, fresh_tyres=fresh, **race)

        me = st.get("player") or {}
        cars = st.get("cars") or []
        field = len([c for c in cars if c.get("cls") == me.get("cls")]) if ctx["multi"] else len(cars)
        return bernie.calc_plan(follow, race, plans=st.get("plans") or [],
                                recommended=(st.get("call") or {}).get("recommended"),
                                locked=self._locked, walk=self._walk, multi=ctx["multi"],
                                locked_cost=self._locked_cost if self._locked else None, field=field or None)

    def ask_payload(self, plan: dict) -> dict:
        """Everything Claude needs to work Ask Bernie's plan out (bernie.SYSTEM): the race picture the
        plan picker gets, and the fuel and energy, the tyres (wear per corner, compound, sets left, the
        cold out-lap, the fade), the damage and its repair, the pace and the cars around, the stops,
        the pit lane, the weather, penalties and track limits, the drivers, and the app's own plan."""
        st = self._last_state or {}
        uc_ = st.get("undercut") or {}
        recent = [t for t in list(self.lap_times)[-5:] if t]     # a deque: no slicing
        me = st.get("player") or {}
        near = [{k: r.get(k) for k in ("number", "cls", "place", "class_place", "gap_laps", "gap_s", "int_s",
                                       "last_lap_s", "best_lap_s", "pit_stops", "in_pit", "compound")}
                for r in st.get("cars") or [] if r.get("cls") == me.get("cls")
                and abs((r.get("class_place") or 0) - (me.get("class_place") or 0)) <= 4]
        ask = plan["ask"]
        stops = [{k: s.get(k) for k in ("lap", "add_l", "energy_to_pct", "fuel_ratio", "new_tyres", "compound",
                                       "est_stop_s", "repair_s", "swap_to")} for s in plan.get("stops") or []]
        return {
            "box_lap": ask["box_lap"],
            "race": self.summary(st) if st else None,
            "calculated": {"stops": stops, "ask": {k: v for k, v in ask.items() if k not in ("source",)},
                           "est_time_cost_s": plan.get("est_time_cost_s"), "tyre_risk": plan.get("tyre_risk"),
                           "min_tread_pct": plan.get("min_tread_pct"), "drivers": plan.get("drivers")},
            "current_plan": ask.get("compare"),
            "plans": [{k: p.get(k) for k in ("id", "name", "stop_count", "est_time_cost_s", "tyre_risk")}
                      | {"stop_laps": [s["lap"] for s in p.get("stops") or []]} for p in st.get("plans") or []],
            "pace": {"last_lap_s": me.get("last_lap_s"), "avg5_s": round(sum(recent) / len(recent), 3) if recent else None,
                     "best_lap_s": me.get("best_lap_s"), "avg_lap_s": me.get("avg_lap_s")},
            "cars_around": near,
            "tyre_fade": uc_.get("fade"), "rival_stops": uc_.get("rivals"),
            "pit_times": st.get("pit_times"), "pit_window": st.get("pit_window"),
            "damage": st.get("damage"), "penalty": st.get("penalty"), "track_limits": st.get("track_limits"),
            "team": st.get("team"), "weather": self._weather_summary(st.get("weather")),
            "time_left_s": (st.get("session") or {}).get("time_left_s"),
            "laps_to_finish": me.get("laps_to_finish"), "race_laps": me.get("race_laps"),
        }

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
        self._lanes_for(snap)
        # The game's own estimate of the stop as its pit menu is set now (Le Mans Ultimate), read
        # again every update: in the pit lane and in the box too (stoptime.game_stop).
        self._game_stop = stoptime.game_stop(snap.extra)
        done = self._player_done(snap, player)
        # A full-course yellow: only when the source says the game has slowed the whole field
        # (iRacing's caution). Never from the flag or the sector lights: in Le Mans Ultimate a yellow
        # in all three sectors is three local yellows and the field is still racing (model.py).
        fcy = full_course_yellow(snap)
        lap_done = None
        if self._final is None:                  # still racing, or flagged and on the way to the line
            lap_done = self._mark_lap(snap, player, fcy)
            self._note_invalid(snap, player)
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
            self._damage = self._damage_state(snap, self._per_dent(snap, player))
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
            if fcy or self.hits.lap_hit or self._messy_now(snap, player):
                self._spoiled_laps.add(player.laps + 1)   # not a lap to measure the pit lane against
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
        pit = self._pit_times(snap, player)
        self._note_car_laps(order, fcy)
        self._stops_start(snap, player, order)
        self._stop_models = {}
        self._stop_ctx = (snap, player, pit)
        # Every car's readings for its stops (before Stints: a visit that ends now still has the
        # readings from before it), and the message stream's lines and the standings' field names.
        self.stopwatch.observe(snap.elapsed_s, order, own_id=player.id, step_s=self._step_s)
        self.stopwatch.stream(snap.extra.get("stream_events"))
        self.stopwatch.note_fields(snap.extra.get("standings_fields"))
        self.compounds.update(snap.elapsed_s, order, player, self.weather, snap.extra, snap.tyre_compound,
                              fcy=fcy, stop_kph=self.detector.stop_kph)
        # Every car's stops, timed in the box (a drive-through is not a stop; a short stand kept the
        # tyres), and the rival-stop model made from them (undercut.py).
        self.stints.update(order, fcy, self.detector.stop_kph, now_s=snap.elapsed_s,
                           tyre_change_s=pit["assume"].tyre_change_s, standing_kph=STANDING_KPH, own_id=player.id,
                           yellow_sectors=snap.yellow_sectors, sector_ends=snap.extra.get("sector_ends"),
                           step_s=self._step_s)
        self._tyre_change_s = pit["assume"].tyre_change_s
        # Each visit just finished: its stop record and provisional verdict; each final verdict due:
        # the tyre age it says (stopwatch.py).
        for car, visit in self.stints.take_visits():
            self.stopwatch.add_visit(car, visit, self._stop_model(car.cls), own=car.id == player.id)
        for rec in self.stopwatch.take_finals():
            v = rec.get("verdict") or {}
            if rec.get("counted") and not rec.get("drive_through") and not rec.get("partial"):
                self.stints.apply_tyres(rec["car"], rec.get("lap"), v.get("tyres"), v.get("side"))
        if self._race_s is None and snap.time_left_s > 0:
            self._race_s = snap.elapsed_s + snap.time_left_s     # the session's length, for earlier races
        for cls, kind, laps in self.stints.take_events():
            if snap.extra.get("session", 10) >= 10:          # a race's stops, for later races here
                self._field_stops.setdefault(cls, {}).setdefault(kind, []).append(laps)
        self._rmodel = self._rival_models(snap, order, player)
        if self._final is None:
            # Every class car's sectors and laps with the kind of tyre it ran them on (the crossover).
            self.crossover.note(snap.elapsed_s, order, player, fcy=fcy, yellow_sectors=snap.yellow_sectors,
                                stop_kph=self.detector.stop_kph, book=self.compounds,
                                sector_ends=snap.extra.get("sector_ends"),
                                wetness=snap.weather.wetness if snap.weather is not None else None)
            self._note_player_lap(snap, player, lap_done)
        self._fcy_now = fcy
        if self._prev_s is not None and 0.0 < snap.elapsed_s - self._prev_s < 5.0:
            self._step_s = snap.elapsed_s - self._prev_s
        self._prev_s = snap.elapsed_s
        self._note_pit_lane(snap, order, player)

        # After the lap bookkeeping, so the first update of a new lap already uses the lap just done.
        ref_lap, ref_from = self._ref_lap(snap, player, order)
        rows = self._rows(order, player, ref_lap, race=snap.extra.get("session", 10) >= 10)
        me = next(r for r in rows if r["id"] == player.id)
        if self._final is None:                  # after the finish they stay as they were at the line
            self._update_rivals(player, order, ref_lap, crossed=bool(lap_done))
        self._note_events(snap, player, order)
        if lap_done:
            self._log_lap(snap, player, me, lap_done)
            # When the lap just done ended (the game's own time for it, else when it was seen), for
            # timing an in-lap the game gives no time for; then the pit lane, once it can be measured.
            self._cross_at[player.laps] = player.lap_start_s if player.lap_start_s is not None else snap.elapsed_s
            self._measure_lane(player)
            if self.lanes is not None:
                self.lanes.save_if_dirty()       # the other cars' pit lane samples: one write a lap
        # Penalties: after the lap row, so one given at the line belongs to the lap that begins there.
        self.penalties.update(snap, player, player.laps + 1)
        self.limits.update(snap.extra)           # track limits points (limits.py)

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
        self._race_laps_now = race_laps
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
                                                 # (never in Le Mans Ultimate: it has no full-course yellow)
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
        self._car_cls = {c.id: c.cls for c in order}
        self._fctx = None if over else self._fade_ctx(player, order, fuel_rate or 0.0)
        if not over:
            guide = self._add_rejoins(snap, order, player, ref_lap, pit["assume"], plans, guide)
        self._shown_plans = plans

        state = {
            "session": {
                "elapsed_s": round(snap.elapsed_s, 1), "time_left_s": round(snap.time_left_s, 1),
                "flag": snap.flag, "yellow_sectors": snap.yellow_sectors, "finished": snap.finished,
                # A full-course yellow is on (True or False), or None in a game that has none (Le Mans
                # Ultimate, the simulator): the pages then never say "Full course yellow", whatever
                # the sector lights show; they do not guess it from the flag (model.py).
                "full_course_yellow": fcy if has_full_course_yellow(snap) else None,
                "track": snap.track_name,
                # A race (not practice, qualifying or warm-up). A source that does not say is the simulator's race.
                "race": snap.extra.get("session", 10) >= 10,
                # ... and which it is, in a word for the header: "Practice", "Qualifying", "Warm-up",
                # "Race" or "Test day" (model.session_kind).
                "kind": session_kind(snap.extra),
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
            # Track limits points (limits.py): {"known", "points", "limit", "steps", "steps_per_point",
            # "steps_per_penalty", "left", "level", "next_penalty", "over"}; known false when the game
            # does not say (iRacing, the simulator) or its figures make no sense (limits off).
            "track_limits": self.limits.state(),
            "plans": plans,
            # The pit window for the next stop (plans.py pit_window): {"from", "to", "stops"}, or None.
            "pit_window": next((p.get("window") for p in plans if p.get("key") == "long"), None),
            "guide": guide,
            # The stop under way (any stop, locked or not): where the car comes out, worked out afresh
            # every update from the time since the pit entry and the game's live estimate (rejoin.py).
            "pit_rejoin": self.pit_rejoin,
            "pit_times": pit["shown"],
            # The weather now and its trend (None when the source gives none), the compounds, and the
            # lap-time crossover between them (crossover.py; None after the finish).
            "weather": self.weather.state(),
            "compounds": self.compounds.state(),
            "crossover": xo,
            # Every car's stops in short (stopwatch.FieldStops.state): count, the last stop and what it
            # was for, how sure; how much the game shows of other cars. No names.
            "stops": self._stops_state(order),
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
        if not over:
            self._game_take(state["next_stop"], player, pit["assume"])
            self._plan_fill(state["next_stop"], snap, player, pit["assume"])
            self._note_predictions(state["next_stop"], player, snap)
        state["player"].update(self._fuel_ratio(snap, ratio_mode, state["next_stop"]["take"], over))
        # The pit-stop log (pitlog.py): what the stop was expected to be is the next stop as shown
        # before the car reached the pit lane.
        if not player.in_pit:
            ns = state["next_stop"]
            take = ns.get("take") or {}
            self._stop_expect = {"est_stop_s": take.get("est_stop_s"), "plan": ns.get("plan_name"),
                                 "add_l": take.get("add_l"), "energy_to_pct": take.get("energy_to_pct"),
                                 "new_tyres": take.get("new_tyres"), "repair_s": take.get("repair_s") or 0,
                                 "stand_from": take.get("stand_from") or ("plan" if take else None),
                                 "locked": ns.get("source") == "locked",
                                 # The rejoin taken one lap and half a lap before the pit entry.
                                 "predicted": [dict(x) for x in self._predicted]}
        if self._final is None:
            served = sum(1 for e in self.penalties.events if e["how"] == "served")
            had = len(self.pitstops.stops)
            dmg = self._damage or {}
            self.pitstops.update(snap, player, player.laps + 1, self._stop_expect, served, live={
                "game_stop": self._game_stop, "repair_s": dmg.get("repair_s"), "repair_from": dmg.get("repair_from"),
                "game_repair_s": stoptime.game_repair_s(snap.extra)[0], "class_place": me["class_place"],
                "rejoin": self.pit_rejoin,
                # The game's figure without the repair as latched in the pit lane (tyres added or a
                # bigger fill chosen in the box raise it; the work being done does not lower it): what
                # the repair a dent point is learnt against (stoptime.repair_rate).
                "stand_base_s": self._stand_clock.base_s if self._stand_clock is not None
                and self._stand_clock.source == "game" else None})
            self.pit_events.extend(self.pitstops.take_events())
            if len(self.pitstops.stops) > had:
                self._learn_repair(snap, player, self.pitstops.stops[-1])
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
        del self.pit_events[:-200]               # (the server writes them to the radio log as they come)
        # For Ask Bernie (ask_plan), worked out at a press from this update's numbers.
        self._ask_ctx = None if over else {"race": race, "multi": len({c.cls for c in order}) > 1}
        self._last_state = state
        self.car_seen_at = time.monotonic()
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
            self._locked = self.orders = self._select = self._last_guide = self._locked_cost = None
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
                    # The undercut's or cover's car, and how many stops it had made when locked: the
                    # lock is checked again against it every update (_recheck_locked).
                    "target": chosen.get("target") if chosen["key"] in ("undercut", "cover") else None,
                    "target_stops": len(getattr(self.stints.cars.get((chosen.get("target") or {}).get("id")),
                                                "stops", [])),
                    "reactive": bool(chosen.get("reactive")),     # a cover on a car seen boxing: kept to its lap
                    "due_lap": chosen.get("due_lap"),
                    # Ask Bernie with Claude's figures: what the first stop takes (bernie.validate).
                    "take_set": dict(chosen["take_set"]) if chosen.get("take_set") else None,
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
            self._locked_cost = None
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
            if lk["key"] in ("now", "undercut", "cover", bernie.PLAN_KEY) or (lk["key"] == "tyres" and not lk["for_tyres"]):
                lk.update(key="long", name="Run long")
            lk.update(fresh_tyres=False, note=None, accepted_gap_s=0.0, take_set=None)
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
        # What Ask Bernie compares with when the locked plan is not one of A, B, C (bernie.calc_plan).
        self._locked_cost = live.get("est_time_cost_s")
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
            ts = lk.get("take_set")
            if ts and ts.get("lap") == stop["lap"]:
                # Ask Bernie with Claude's figures: the fill, the energy, the corners, the repair and the
                # kind of tyre it gave (no change of kind unless it changes all four to another kind).
                stop = bernie.take_stop(stop, ts, self.tyres.compound_names)
                live = dict(live, stops=[stop] + live["stops"][1:])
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
    def _pit_times(self, snap: Snapshot, player: CarSnap) -> dict:
        """Pit timing for the plans: the game's own figures when the source has them, else assumptions.
        The pit lane loss: the game's when a source sends it, else measured from the player's own
        stops at this track in this class (stoptime.LaneBook), else assumed (plans.Assumptions)."""
        a, source = Assumptions(), "assumed"
        given = snap.extra.get("pit_times")
        if given:
            try:
                a, source = replace(a, **given), "game"
            except TypeError:                         # a name plans.py does not know: keep the assumptions
                pass
        menu = snap.extra.get("pit_menu_stop_s")
        # `source` speaks for the fuel, energy and tyre figures. The pit lane loss gets a word
        # of its own: the game does not give it, so it is measured from the player's stops, or
        # the app's assumption, even when the rest is the game's -- unless a source sends it.
        lane_from = "game" if source == "game" and "pit_lane_loss_s" in given else "assumed"
        lanes = self.lanes
        if lane_from != "game" and lanes is not None and lanes.loss(player.cls) is not None:
            # "measured" once two stops agree; "measured once" until then (stoptime.LaneBook).
            a, lane_from = replace(a, pit_lane_loss_s=lanes.loss(player.cls)), lanes.loss_from(player.cls)
        elif lane_from != "game" and len(self._seen_lanes.get(player.cls) or []) >= LANE_SEEN_MIN:
            # None of the player's own yet: the middle of what the lane cost the class's other cars this
            # session (_seen_lane), "seen". At Barcelona the 32 s assumed was 3 s more than the lane cost,
            # and every car stopping near the player's exit was put on the wrong side of it.
            # Whole seconds: each figure is timed from the updates (a stand between two of them), and
            # a game that times the stand another way reads a few tenths apart.
            a, lane_from = replace(a, pit_lane_loss_s=float(round(statistics.median(self._seen_lanes[player.cls])))), "seen"
        entry, entry_from = lanes.entry_frac() if lanes is not None else (stoptime.ENTRY_FRAC_DEFAULT, "assumed")
        self._lane_from = lane_from              # how sure the rejoin place is (rejoin.own_cost_se)
        # A driver swap: the game's figure once its pit-menu estimate has shown one, else assumed.
        swap = snap.extra.get("driver_swap_s")
        if isinstance(swap, (int, float)) and 0 < swap < 600:
            a = replace(a, driver_swap_s=float(swap))
        along = snap.extra.get("swap_alongside")
        if along is not None:
            a = replace(a, swap_with_fuel=bool(along))
        gs = self._game_stop
        repair = (self._damage or {}).get("repair_s") or 0.0
        return {"assume": a, "shown": {
            "source": source, "refuel_l_per_s": a.refuel_l_per_s, "energy_pct_per_s": a.energy_pct_per_s,
            "tyre_change_s": a.tyre_change_s, "stationary_s": a.stationary_s,
            "pit_lane_loss_s": a.pit_lane_loss_s, "pit_lane_loss_source": lane_from,
            # The drive from the pit entry to the box (measured, else None: the lane is split in half),
            # and where the pit lane begins as a share of the lap ("measured", "game" or "assumed").
            "to_box_s": lanes.to_box(player.cls) if lanes is not None else None,
            "entry_frac": entry, "entry_from": entry_from,
            "menu_stop_s": None if menu is None else round(menu, 1),
            # The game's estimate of the stop as the menu is set now, its parts, and the time stood
            # still it makes with the repair (the app's figure: see state["damage"]). None without it.
            "game_stop": gs, "game_stand_s": None if gs is None else round(gs["base_s"] + repair, 1),
            "driver_swap_s": a.driver_swap_s, "driver_swap_source": "game" if a.driver_swap_s == swap else "assumed",
            "swap_with_fuel": a.swap_with_fuel, "swap_with_fuel_source": "assumed" if along is None else "game"}}

    # -- what a stop costs (stoptime.py) ---------------------------------------------------------
    def _lanes_for(self, snap: Snapshot) -> None:
        """The pit lane book of this track (and game): loaded from its track file on the first update."""
        key = (snap.track_name, snap.extra.get("game"))
        if key != self._lane_key:
            self._lane_key = key
            self.lanes = stoptime.LaneBook(stoptime.track_file(self._tracks_dir, snap.track_name, key[1]))

    def _measure_lane(self, player: CarSnap) -> None:
        """The pit lane of each stop made, once the laps after it are done (stoptime.lane_loss): kept
        per class with the drive from the pit entry to the box, and saved in the track file."""
        if self.lanes is None:
            return
        for st in self.pitstops.stops:
            n, lap = st["n"], st["lap"]
            if n in self._lane_measured or player.laps < lap + 2:
                continue
            got = stoptime.lane_loss(self.lap_log, lap, st.get("still_s"), self._spoiled_laps, self._cross_at)
            if got is None and player.laps < lap + 1 + 2 * stoptime.AFTER_LAPS:
                continue                         # not yet: a clean lap after the out-lap is still to come
            if got is not None and got["after_laps"] < stoptime.AFTER_LAPS and \
                    player.laps < lap + 1 + 2 * stoptime.AFTER_LAPS:
                continue                         # one lap after it so far: wait for the second
            self._lane_measured.add(n)
            if got is None or st.get("penalty_served") or st.get("contact") or st.get("entry_seen") is False:
                continue                         # (first seen standing in its box: its drive in was not timed)
            to_box = None
            if st.get("box_at_s") is not None and st.get("in_s") is not None:
                to_box = max(0.0, st["box_at_s"] - st["in_s"])
            # Kept unless the stops kept already agree on a figure more than 4 s away (LaneBook.add_stop).
            if self.lanes.add_stop(player.cls, got["loss_s"], to_box):
                st["lane_loss_s"] = got["loss_s"]

    def _messy_now(self, snap: Snapshot, player: CarSnap) -> bool:
        """Whether the lap in progress is, at this moment, no lap to measure the pit lane against
        (the in-lap and the out-lap of a stop, and the ordinary laps either side): the car nearly
        stopped on track (a spin or an off; hits.py only sees one that took tread or did damage), a
        yellow in the sector the car is in, or the game's lap-invalid flag (track limits, an off)
        set during the lap, having been clear in it (a flag carried over the line is not counted)."""
        lap = player.laps
        if self._lap_flags.get("lap") != lap:
            self._lap_flags = {"lap": lap, "clear": False}
        invalid = bool(snap.extra.get("lap_invalid"))
        if not invalid:
            self._lap_flags["clear"] = True
        if player.in_pit or lap < 1:
            return False
        sector = len(player.cur_sectors or ())
        ys = snap.yellow_sectors or []
        yellow = sector < len(ys) and bool(ys[sector])
        return (invalid and self._lap_flags["clear"]) or player.speed_kph < self.detector.stop_kph or yellow

    def _note_invalid(self, snap: Snapshot, player: CarSnap) -> None:
        """The game's lap-invalid flag (track limits, an off) set on the lap in progress, having been
        clear on it (a flag carried over the line is the lap before's): the lap goes in the lap log
        with "invalid" (the pace, sector and consistency keys leave it out, as the game does)."""
        lap = player.laps + 1                    # the lap in progress, as its row will be numbered
        if self._invalid_watch.get("lap") != lap:
            self._invalid_watch = {"lap": lap, "clear": False}
        if not snap.extra.get("lap_invalid"):
            self._invalid_watch["clear"] = True
        elif self._invalid_watch["clear"]:
            self._invalid_laps.add(lap)
        if len(self._invalid_laps) > 8:
            self._invalid_laps = {k for k in self._invalid_laps if k >= lap - 4}

    def _learn_repair(self, snap: Snapshot, player: CarSnap, stop: dict) -> None:
        """A stop that repaired the car (Le Mans Ultimate): the seconds a dent point it took, for this
        class (stoptime.RepairRates)."""
        if snap.extra.get("game") != "lmu" or not stop.get("repaired") or stop.get("driver_change") \
                or stop.get("penalty_served") or stop.get("entry_seen") is False:
            return                               # (first seen part-way through: the time it stood is not whole)
        self.repair_rates.learn(player.cls, stoptime.repair_rate(stop.get("still_s"), stop.get("menu_base_s"),
                                                                 stop.get("damage_before")))

    def _stand_now(self, take: dict | None, a: Assumptions) -> tuple[float, float, str]:
        """The time to stand still at the stop, as known now: (the part without the repair, the
        repair, where from). The game's live estimate of the menu as set (without its own repair)
        with the repair (state["damage"]: the game's figure above 0, else the app's estimate),
        "game"; else the stop as planned before the pit entry, without its planned repair, with the
        live one, "plan"; else an assumed service, "assumed". In the pit lane it is latched
        (_stand_in_pit): a figure that counts down as the crew works is not a shorter stop."""
        repair = (self._damage or {}).get("repair_s") or 0.0
        gs = self._game_stop
        if gs is not None:
            return gs["base_s"], repair, "game"
        if take and take.get("est_stop_s") is not None:
            planned = take["est_stop_s"] - a.pit_lane_loss_s - (take.get("repair_s") or 0.0)
            return max(0.0, planned), repair, "plan"
        return RIVAL_SERVICE_S, repair, "assumed"

    def _stand_in_pit(self, snap: Snapshot, player: CarSnap, take: dict | None, a: Assumptions) -> tuple[float, str]:
        """The time to stand still at the stop under way, in all, and where from: the live figure
        (_stand_now) through the pit lane's latch (stoptime.StandClock), made at the pit entry."""
        base, repair, source = self._stand_now(take, a)
        if self._stand_clock is None:
            self._stand_clock = stoptime.StandClock()
        stand = self._stand_clock.update(snap.elapsed_s, base, repair, player.speed_kph < STANDING_KPH, source)
        return stand, source

    def _game_take(self, ns: dict, player: CarSnap, a: Assumptions) -> None:
        """The stop counted down to, from a lap out (and on the in-lap): its time stood still is the
        game's estimate of the menu as set now with the repair (Le Mans Ultimate), when the game gives
        one -- the crew does what the menu says -- with four tyres added when the plan changes them and
        the menu does not. Its `est_stop_s` and `rejoin` are worked out again from it (the plan's own
        figure is kept as `plan_stop_s`), so the screen and the calls say the same."""
        take, gs = ns.get("take"), self._game_stop
        until = ns.get("laps_until")
        if not take or gs is None or player.in_pit or until is None or until > 1 or take.get("stand_from") == "game":
            return
        base, repair, _ = self._stand_now(None, a)
        stand = base + repair
        if take.get("new_tyres") and not gs.get("tyres_s"):
            stand += a.tyre_change_s
        old = take.get("est_stop_s")
        est = round(a.pit_lane_loss_s + stand)
        take.update(plan_stop_s=old, est_stop_s=est, stand_s=round(stand, 1), stand_from="game")
        r, ctx = take.get("rejoin"), getattr(self, "_rejoin_ctx", None)
        if r and ctx and old is not None and r.get("t_s") is not None:
            field, x0, pace = ctx[0], ctx[1], self._walk_pace.get(id(take), ctx[2])
            t = r["t_s"] - old + est
            new = field.rejoin(t, take["lap"], pace)
            new["t_s"] = round(t, 1)
            until = self._walk_until.get(id(take))
            new["cycle"] = self._better_cycle(field, new, t, take["lap"], pace,
                                              None if until is None else until - old + est, take, False)
            take["rejoin"] = new

    def _plan_fill(self, ns: dict, snap: Snapshot, player: CarSnap, a: Assumptions) -> None:
        """The stop counted down to, from a lap out, when its time stood still is the plan's (no game
        estimate: iRacing) and no plan is locked: what the car takes is what the pit menu is set to,
        and the app cannot read it. The plan's fill is the short end; a full tank and full energy is
        the long end, and the range of the place (`hi`, `class_hi`) reaches the place after that
        longer stop (`fill_extra_s`: how much longer). In a Barcelona-shaped race without the
        estimate the plan's fill (energy to 75 %) stood 47 s, the menu's full fill 64 s: "Rejoin P14",
        and the car came out P19. A locked plan's fill is the one the calls ask for."""
        take = ns.get("take")
        until = ns.get("laps_until")
        if (not take or self._game_stop is not None or player.in_pit or ns.get("source") == "locked"
                or until is None or until > 1 or take.get("stand_from") == "game"):
            return
        r, ctx = take.get("rejoin"), getattr(self, "_rejoin_ctx", None)
        cap, burn = snap.fuel_capacity_l, self.fuel.per_lap
        if not r or not ctx or r.get("t_s") is None or not cap or not burn or take.get("add_l") is None:
            return
        to_line = max(0.0, take["lap"] - (player.laps + self.profile.time_fraction(player.lap_frac)))
        fuel_in = max(0.0, snap.fuel_l - burn * to_line)
        add = take["add_l"] or 0.0
        plan_s = a.stationary_s + add / a.refuel_l_per_s if round(add, 1) > 0 else 0.0
        full_s = a.stationary_s + max(0.0, cap - fuel_in) / a.refuel_l_per_s
        if snap.energy_pct is not None and self.energy.per_lap:
            e_in = max(0.0, snap.energy_pct - self.energy.per_lap * to_line)
            e_to = take.get("energy_to_pct")
            if e_to is not None:
                plan_s = max(plan_s, (e_to - e_in) / a.energy_pct_per_s)
            full_s = max(full_s, (100.0 - e_in) / a.energy_pct_per_s)
        extra = full_s - plan_s
        if extra < PLAN_FILL_MIN_S:
            return
        field, pace = ctx[0], self._walk_pace.get(id(take), ctx[2])
        longer = field.rejoin(r["t_s"] + extra, take["lap"], pace)
        r = dict(r, hi=max(r["hi"], longer["hi"]), class_hi=max(r["class_hi"], longer["class_hi"]),
                 fill_extra_s=round(extra, 1))
        take["rejoin"] = r

    def _note_predictions(self, ns: dict, player: CarSnap, snap: Snapshot) -> None:
        """The rejoin of the stop counted down to, taken at each point before the pit entry (one lap
        and half a lap: pitcalls.rejoin_point, the moments the calls say it), for the stop record and
        the radio log. Points of a stop that moved to another lap are dropped."""
        if player.in_pit:
            return
        lap = ns.get("lap")
        self._predicted = [x for x in self._predicted if x["lap"] == lap]
        point = rejoin_point(ns.get("to_entry_laps"), ns.get("laps_until"), ns.get("entry_frac"))
        r = (ns.get("take") or {}).get("rejoin")
        if point is None or not r or any(x["at"] == point for x in self._predicted):
            return
        take = ns["take"]
        x = {"at": point, "lap": lap, "session_s": round(snap.elapsed_s, 1), "place": r["place"],
             "class_place": r["class_place"], "t_s": r.get("t_s"), "est_stop_s": take.get("est_stop_s"),
             "stand_from": take.get("stand_from") or "plan", "repair_s": (self._damage or {}).get("repair_s"),
             "plan": ns.get("plan_name"), "locked": ns.get("source") == "locked"}
        self._predicted.append(x)
        self.pit_events.append({"what": "rejoin", "stop": len(self.pitstops.stops) + 1, "stop_lap": lap,
                                **{k: v for k, v in x.items() if k != "lap"}})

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

    def _note_pit_lane(self, snap: Snapshot, order: list[CarSnap], player: CarSnap) -> None:
        """When, and how far into the race, each car in the pit lane went in: where it comes out
        depends on it (see rejoin.py). And where the pit lane begins: the lap fraction at which a
        car moving round the lap is first seen in it (the player's own, saved; else any car's)."""
        tf = self.profile.time_fraction
        for c in order:
            was = self._entry_seen.get(c.id)
            self._entry_seen[c.id] = (c.in_pit, c.lap_frac)
            watch = self._watch.get(c.id)
            if not c.in_pit:
                self._watch[c.id] = (watch[0] if watch else snap.elapsed_s, snap.elapsed_s)
            # Seen to drive in: on the track in the last update, in the lane in this one, moving, and
            # watched on the track for a couple of seconds before (rejoin.entry_seen: not a car
            # standing in its box, nor one the app or the game picked up part-way down the lane).
            drove_in = was is not None and not was[0] and c.in_pit \
                and entry_seen(c.speed_kph, None if watch is None else watch[1] - watch[0])
            # (Only such a car says where the pit lane begins. The player's car picked up rolling
            # part-way down the lane would put that place in the track file as its own pit entry.)
            if drove_in and self.lanes is not None and (c.lap_frac - was[1]) % 1.0 < 0.02:
                self.lanes.add_entry(c.lap_frac, own=c.id == player.id)
            if not c.in_pit:
                seen = self._pit_in.pop(c.id, None)
                fcy = self._pit_fcy.pop(c.id, False) or self._fcy_now
                unseen = c.id in self._pit_unseen
                self._pit_unseen.discard(c.id)
                # (A visit first seen part-way through was not timed from its entry: no lane figure.)
                if seen is not None and c.id != player.id and not fcy and not unseen:
                    self._seen_lane(c, seen, snap.elapsed_s)
            else:
                if self._fcy_now:
                    self._pit_fcy[c.id] = True
                if c.id not in self._pit_in:
                    self._pit_in[c.id] = [snap.elapsed_s, c.laps + tf(c.lap_frac), None]
                    unseen = not drove_in
                    if unseen:
                        self._pit_unseen.add(c.id)
                    # Kept after it is out again: the reactive cover (_undercut) counts the car behind
                    # as where it went in, that long later, as if it had not stopped.
                    st_c = self.stints.cars.get(c.id)
                    # Its pace as it went in (the gap the cover is judged on stays as it was then: its
                    # in-lap, timed in the box, is not its pace).
                    # `entry_seen` False: "went_in" and "x_in" are when and where it was first seen, in
                    # its box or part-way down the lane, not its pit entry (the reactive cover leaves
                    # such a visit alone: _risks).
                    self._stop_seen[c.id] = {"lap": c.laps + (1 if c.lap_frac > 0.5 else 0),
                                             "went_in": snap.elapsed_s, "x_in": c.laps + tf(c.lap_frac),
                                             "start": st_c.start if st_c else 0, "pace": self._pace(c, None),
                                             "entry_seen": not unseen}
                if c.speed_kph < STANDING_KPH:    # standing in its box: how long (an overrun is kept)
                    seen = self._pit_in[c.id]
                    seen[2] = ((seen[2] or (snap.elapsed_s,))[0], snap.elapsed_s)

    def _seen_lane(self, c: CarSnap, seen: list, now_s: float) -> None:
        """Another car out of the pit lane: what the lane cost it, kept for its class. The visit took
        (now - went in) seconds; without it the car would have covered the same laps of time at its
        pace as it went in; the difference less the time it stood still (timed between two updates:
        one update's time added) is the lane's loss. A visit under a yellow, one far longer than a
        stop (a garage visit), or a figure outside LANE_SEEN_RANGE_S is not kept."""
        went_in, x_in, stood = seen
        pace = (self._stop_seen.get(c.id) or {}).get("pace")
        if not pace or now_s - went_in > LANE_SEEN_MAX_VISIT_S:
            return
        x_out = c.laps + self.profile.time_fraction(c.lap_frac)
        cost = (now_s - went_in) - (x_out - x_in) * pace
        lane = cost - ((stood[1] - stood[0] + (self._step_s or 0.0)) if stood else 0.0)
        if LANE_SEEN_RANGE_S[0] <= lane <= LANE_SEEN_RANGE_S[1]:
            self._seen_lanes.setdefault(c.cls, []).append(round(lane, 2))
            # The stop record's lane loss, and a sample for the track file's pit lane (kept for the
            # pit-time learning; not yet used for the figure): not a garage visit, a local yellow, a
            # penalty other than a drive-through, or a visit first seen half-way.
            rec = self.stopwatch.set_lane(c.id, lane)
            if rec is not None and self.lanes is not None and not (
                    rec.get("garage") or rec.get("yellow") or rec.get("partial") or rec.get("second_visit")
                    or (rec.get("penalty") and not rec.get("drive_through"))):
                self.lanes.add_field(c.cls, "drive_through" if rec.get("drive_through") else "field", lane,
                                     rec.get("control") or "unknown", save=False)

    # -- every car's stops (stopwatch.py) -------------------------------------------------------
    def _stops_start(self, snap: Snapshot, player: CarSnap, order: list[CarSnap] | None = None) -> None:
        """At the first update of a race: the race's facts for the stops file's header, and the stops
        file of this very race resumed if the app restarted (or started) in the middle of it (same
        game and track, written in the last 12 hours, the session's start within a minute, or an
        earlier start with the same race and a field that fits the file: a race paused for a while,
        stopwatch.FieldStops._resume)."""
        if self._stops_started or snap.extra.get("session", 10) < 10:
            return
        self._stops_started = True
        game = snap.extra.get("game") or (snap.weather.source if snap.weather else None)
        sw = self.stopwatch
        info = {"game": game, "track": snap.track_name, "class": player.cls,
                "race_s": round(snap.elapsed_s + snap.time_left_s) if snap.time_left_s > 0 else None,
                "max_laps": snap.extra.get("max_laps"),
                "session_start": round(sw.now_wall() - snap.elapsed_s, 1),
                "car_model": (player.pit_detail or {}).get("model"), "app_version": __version__}
        folder = path_fn = None
        if self._log_dir:
            folder = self._log_dir / _slug(snap.track_name)
            track = snap.track_name
            path_fn = lambda: self.session_file(track, "-stops")   # noqa: E731 (made when first written)
        if sw.start(info, path_fn, folder, now_s=snap.elapsed_s, cars=order):
            self.stints.restore(sw.restored_stints())

    def results_entry(self) -> dict | None:
        """This race for the pending list of results files (results_xml.Watcher): the lap log's stamp,
        the track, the class, the session's start (wall clock), the race's length, the player's lap
        times and the stops file's name (a resumed one keeps its older stamp). None when it
        is not a Le Mans Ultimate race (iRacing writes no results file), or no lap has been logged."""
        info = self.stopwatch.info or {}
        if not self._stops_started or info.get("game") != "lmu" or not self._log_stamp:
            return None
        laps = [[e["lap"], e["lap_time_s"]] for e in self.lap_log
                if isinstance(e.get("lap"), int) and isinstance(e.get("lap_time_s"), (int, float))
                and e["lap_time_s"] > 0]
        if not laps:
            return None
        # The stops file's own name: after a restart mid-race the stopwatch resumes an older file
        # whose stamp is not this lap log's.
        path = self.stopwatch.path
        return {"stamp": self._log_stamp, "track": info.get("track"), "class": info.get("class"),
                "session_start": info.get("session_start"), "race_s": info.get("race_s"), "laps": laps,
                "stops_file": path.name if path is not None else None}

    def _stops_state(self, order: list[CarSnap]) -> dict:
        """state["stops"]: stopwatch.FieldStops.state with the pit figures of every class in the field
        (made each update, so a screen always has them), and each car's `age_known` (False: its last
        stop's tyres are not known, so its tyre age is taken from that stop, as new: undercut.Stints)."""
        models = {}
        for c in order:
            if (c.cls or "") not in models:
                m = self._stop_model(c.cls)
                if m is not None:
                    models[c.cls or ""] = m
        out = self.stopwatch.state(order, self._stood_s, models)
        for cid, row in out["cars"].items():
            st = self.stints.cars.get(int(cid))
            row["age_known"] = st.age_known if st is not None else None
        return out

    def _stop_model(self, cls: str | None) -> stopwatch.PitModel | None:
        """What standing in the box takes for a class, this update (stopwatch.PitModel): the game's own
        pit timing for the player's class when it gives one, else plans.Assumptions; a whole tank's
        time from the player's tank (the best stand-in for another class's); the class's burn a lap as
        a share of the tank, from the player's (fuel and energy, the larger), for a hidden fill."""
        cls = cls or ""
        got = self._stop_models.get(cls)
        if got is not None or getattr(self, "_stop_ctx", None) is None:
            return got
        snap, player, pit = self._stop_ctx
        a = pit["assume"]
        cap = snap.fuel_capacity_l
        fuel_tank = cap / a.refuel_l_per_s if cap and cap > 0 and a.refuel_l_per_s > 0 else None
        energy_tank = 100.0 / a.energy_pct_per_s if snap.energy_pct is not None and a.energy_pct_per_s > 0 else None
        burns = []
        if self.fuel.per_lap and cap and cap > 0:
            burns.append(self.fuel.per_lap / cap)
        if self.energy.per_lap and snap.energy_pct is not None:
            burns.append(self.energy.per_lap / 100.0)
        mine = cls == player.cls
        got = stopwatch.PitModel(
            base_s=a.stationary_s, fuel_tank_s=fuel_tank, energy_tank_s=energy_tank, tyres4_s=a.tyre_change_s,
            swap_s=a.driver_swap_s, swap_alongside=a.swap_with_fuel, burn_frac=max(burns) if burns else None,
            source=pit["shown"]["source"] if mine else "assumed", concurrent=snap.extra.get("game") == "iracing")
        self._stop_models[cls] = got
        return got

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
        rates = (self._fctx or {}).get("cls_fade") or {}
        for c in order:
            seen = self._car_laps.get(c.id)
            st = self.stints.cars.get(c.id)
            # Another car's pace: its laps since its last new tyres (uc.Stints: in one race a car that
            # had stopped early was taken 5 s a lap slower than it was, from its worn-tyre laps before
            # the stop, and the place after the stops was 3 out). With none since (in the pits now,
            # or just out): its pace as it went in, less what new tyres give at its class's fade (its
            # laps then were about three laps back on its old set).
            since = [] if c.id == player.id or st is None or c.in_pit else \
                [t for _, t in uc.pace_laps(st.clean)[-5:]]
            ss = self._stop_seen.get(c.id)
            if since:
                own[c.id] = statistics.median(since)
            elif c.id != player.id and ss and ss.get("pace") and rates.get(c.cls) is not None \
                    and (c.in_pit or (st is not None and st.stops and st.stops[-1] == ss["lap"])):
                own[c.id] = ss["pace"] - rates[c.cls] * max(0, ss["lap"] - ss["start"] - 3)
            elif seen and seen[2]:
                own[c.id] = statistics.median(seen[2])
            if c.id in own and c.id != player.id:
                by_cls.setdefault(c.cls, []).append(own[c.id])
            if c.best_lap_s and c.id != player.id:
                best[c.cls] = min(c.best_lap_s, best.get(c.cls, c.best_lap_s))
        cls_pace = {cls: statistics.median(v) for cls, v in by_cls.items()}
        # The pit lane still to come after the box, for a car standing in its box past its time.
        to_box = self.lanes.to_box(player.cls) if self.lanes is not None else None
        after = max(0.0, a.pit_lane_loss_s - to_box) if to_box is not None else None   # (None: its own drive in)
        rivals = []
        for c in order:
            if c.id == player.id:
                continue
            pace = own.get(c.id) or cls_pace.get(c.cls) or best.get(c.cls) or ref_lap
            x_now = c.laps + tf(c.lap_frac)
            # The rival-stop model (undercut.rival_stop): its stand, and when it is due in.
            m = self._rmodel.get(c.id) or uc.RivalStop()
            stop_s = a.pit_lane_loss_s + m.stand_s
            if c.in_pit and c.id in self._pit_in:
                went_in, x_in, stood = self._pit_in[c.id]
                seen_in, after_c = c.id not in self._pit_unseen, after
                if not seen_in:
                    # First seen part-way through its stop (the app started, or the game resumed, with
                    # it in the lane or in its box): its drive in is over and is not charged, and how
                    # long it had stood is not known. From then: the lane after its box, and what is
                    # left of its stand (rejoin.pit_lane_car: half of it when first seen standing).
                    # The lane after ITS box is half the lane: where its box is in the lane is not
                    # known. The player's own drive to its box (`to_box`) says nothing about it: put
                    # with the road to this car's box it ran the wrong way, 11.5 s of a 32 s lane left
                    # for a car in the first box and 23 s for one in the last, each 15 to 20 s out.
                    after_c = after_box_unseen(a.pit_lane_loss_s, None)
                x, out, parked = pit_lane_car(now_s=snap.elapsed_s, went_in_s=went_in, x_in=x_in,
                                              x_now=x_now, stop_s=stop_s, standing=c.speed_kph < STANDING_KPH,
                                              stood=stood, stand_s=m.stand_s, after_s=after_c, entry_seen=seen_in)
                rivals.append(Rival(c.id, c.number, c.cls, x, pace, out, parked))
            else:
                # Due to stop (its own stints, else its class's stops this session, else earlier races
                # here): it is taken to stop at the end of that lap. Not known, or past the latest lap
                # seen: it stays out.
                # A stop due after the finish is no stop. The range of laps it could stop on (lo to hi)
                # and its stand's spread give the range of the place (Field.rejoin).
                due, lo_lap, hi_lap = m.next_lap(), m.lo, m.hi
                # The range of laps is a spread of the stops seen (its stints, the class's: the place
                # counts its share of them, Field.rejoin) or a bound (earlier races here, a tank).
                unknown, bound, tank_only = due is None, m.src == "history", False
                if due is None:
                    # Not known (or past the latest lap seen): a car of the player's class can run no
                    # further than a tank (uc.tank_stop). It is taken to run to that lap at the latest:
                    # every car started full, and in a 40-minute race the cars just behind the player
                    # had not stopped by its stop and were taken to stay out ("Rejoin P7"); they stopped
                    # on that same lap, as their tanks ran dry, and it came out P3.
                    # But a tank says only when it must stop at the latest: it could stop on any lap
                    # before that, and nothing seen says when. So the car stays not known ("if the cars
                    # ahead stay out") and the tank is a bound only (not shared out, not in the place
                    # after the stops: Field.cycle). Taken as a forecast, a field on 14 to 17 lap stints
                    # was put on its 32-lap tanks before any car had stopped, and "Rejoin P18" was said
                    # flat for a car that came out P11.
                    tank = self._tank_due.get(c.id)
                    if tank is not None and tank >= c.laps + 1:
                        due, lo_lap, hi_lap, unknown, bound, tank_only = tank, tank, tank, True, True, True
                if bound and due is not None and self._early_seen and c.cls == player.cls:
                    # A car of the class has stopped early this session (uc.early_stops): this one could
                    # too, on any lap, whatever its tank or earlier races say. It is still taken to stop
                    # when they say, but as not known: "Out P25 if the cars ahead stay out" (a cover at
                    # lap 13: three cars ahead made early stops on that lap with nothing to show it, and
                    # it came out P22). Without one, a car is taken to run as its tank or the earlier
                    # races say: in the 40-minute race every car ran its tank to the end, as the player did.
                    unknown = True
                end = self._race_laps_now
                if due is not None and end is not None and due > end:
                    due = None
                at = None if due is None else max(0.0, (due - x_now) * pace)
                # (Earlier races' stops only: a lap or two either way more -- that race may not have
                # been run as this one is: uc.HIST_DUE_SLACK_LAPS.)
                slack = uc.HIST_DUE_SLACK_LAPS if m.src == "history" and m.next_lap() is not None else 0
                lo = None if due is None or lo_lap is None else max(0.0, (lo_lap - slack - x_now) * pace)
                hi = None if due is None or hi_lap is None else \
                    max(0.0, (min(hi_lap + slack, end or (hi_lap + slack)) - x_now) * pace)
                rivals.append(Rival(c.id, c.number, c.cls, x_now, pace, stop_at_s=at, stop_s=stop_s,
                                    stop_lo_s=lo, stop_hi_s=hi, stand_se=m.stand_se, unknown=unknown,
                                    bound=bound, tank=tank_only))
        return Field(rivals, player.cls)

    def _entry_to_box_s(self, x_box: float, pace: float | None, to_box: float | None) -> float | None:
        """The time the road from the pit entry to a car's box takes at racing pace (`pace`: its lap
        time), for a car counted from its box (rejoin.after_box_unseen): the share of the lap's time
        between where the pit lane begins and `x_box` (laps of time: where it stands). None when the
        drive to the box or the pit entry has not been measured, or when it comes out longer than the
        drive in itself (a box the game puts somewhere else on the lap: not believed)."""
        if self.lanes is None or to_box is None or not pace:
            return None
        entry, entry_from = self.lanes.entry_frac()
        if entry_from == "assumed":
            return None
        raced = ((x_box - self.profile.time_fraction(entry)) % 1.0) * pace
        return raced if raced <= to_box else None

    def _rival_models(self, snap: Snapshot, order: list[CarSnap], player: CarSnap) -> dict[int, uc.RivalStop]:
        """Every other car's next stop and stand (undercut.rival_stop), from its own stops, its
        class's this session and earlier races here: made once an update, for the rejoin sums, the
        undercut and the cover alike."""
        by_cls: dict[str, list[int]] = {}
        for c in order:
            if c.id != player.id:
                by_cls.setdefault(c.cls, []).append(c.id)
        out = {}
        tank = self._tank_laps(snap)
        # The latest lap each car of the player's class can run to on a tank (uc.tank_stop): the
        # rejoin sums' bound on a car whose next stop is not known.
        self._tank_due = {}
        self._early_seen = False
        for cls, ids in by_cls.items():
            stats = uc.class_stops(self.stints, ids)
            # Earlier races here, when they can be this kind of race: never stops later than the
            # player's own range on a tank (same class only: another class runs another car).
            hist = self._class_history(snap, cls)
            if cls == player.cls:
                hist = uc.check_history(hist, tank)
                self._early_seen = uc.early_stops(stats, hist, tank)
            for cid in ids:
                st = self.stints.cars.get(cid)
                if st is not None:
                    out[cid] = uc.rival_stop(st, stats, hist, tank if cls == player.cls else None)
                    if cls == player.cls:
                        self._tank_due[cid] = uc.tank_stop(st, tank)
        return out

    def _tank_laps(self, snap: Snapshot) -> float | None:
        """The player's laps on a full tank (and full energy): what a car of its class can run
        between stops. None until the burn is measured."""
        got = []
        if self.fuel.per_lap and snap.fuel_capacity_l:
            got.append(snap.fuel_capacity_l / self.fuel.per_lap)
        if self.energy.per_lap and snap.energy_pct is not None:
            got.append(100.0 / self.energy.per_lap)
        return min(got) if got else None

    def _class_history(self, snap: Snapshot, cls: str) -> dict | None:
        """When the class's cars stopped in earlier races at this track (history.class_stops), of
        this length and fuel rate when the logs say (history._other_race): read once a session per
        class, and once more when the player's laps on a tank are first known; never at every update."""
        tank = self._tank_laps(snap)
        seen = self._class_hist.get(cls)
        if seen is None or (seen[0] is None and tank is not None):
            got = None
            if self._log_dir:
                try:
                    got = history.class_stops(self._log_dir, _slug(snap.track_name), cls,
                                              skip_file=self._log_file.name if self._log_file else None,
                                              game=snap.extra.get("game"), race_s=self._race_s, tank_laps=tank)
                except OSError:
                    got = None
            self._class_hist[cls] = (tank, got)
        return self._class_hist[cls][1]

    def _add_rejoins(self, snap: Snapshot, order: list[CarSnap], player: CarSnap, ref_lap: float | None,
                     a: Assumptions, plans: list[dict], guide: dict | None) -> dict | None:
        """Give every stop of every plan, and of the locked plan, `rejoin`: where the player comes
        out after it (rejoin.py). Worked out afresh on every update; None with no pace yet."""
        field = self._rejoin_field(snap, order, player, ref_lap, a, plans)
        if field is not None:
            # Every car on track slower than its pace on the way to its stop (its pace laps were on a
            # fresher set): the same terms as the place after the stops (_cycle_terms).
            wear = self._cycle_terms({"lap": player.laps + 1}, False)
            field.set_wear(wear.get("worn_by_car"), wear.get("fade_by_car"))
            # How sure the player's own stop cost is, for the range of every place said: a pit lane
            # loss only assumed (never measured here) is seconds out, and at Barcelona every 2.3 s was
            # a place. Nothing once the lane is measured or the game's (rejoin.own_cost_se).
            # (All of it is the lane's: left out for a car whose own stop, charged the same lane, is
            # over before the player is out: Field.rejoin.)
            field.own_se_s = field.own_lane_se_s = own_cost_se(self._lane_from)
        x0, lost0 = player.laps + self.profile.time_fraction(player.lap_frac), 0.0
        self.pit_rejoin = None
        if not player.in_pit:
            self._stand_clock = None
        if player.in_pit and player.id in self._pit_in:
            # Stopping now, any stop (locked or not): the stop under way ends `lost0` from now, and
            # the car comes out as if where it went in (rejoin.player_in_pit). The time to stand is
            # the game's live estimate with the repair, else the stop as planned before the pit entry.
            went_in, x_in, stood = self._pit_in[player.id]
            take = guide["take"] if guide and guide["phase"] == "pit" and guide["take"] else None
            stand, stand_from = self._stand_in_pit(snap, player, take or self._stop_expect, a)
            seen_in = player.id not in self._pit_unseen
            to_box = self.lanes.to_box(player.cls) if self.lanes is not None else None
            got = player_in_pit(now_s=snap.elapsed_s, went_in_s=went_in, lane_s=a.pit_lane_loss_s, stand_s=stand,
                                standing=player.speed_kph < STANDING_KPH, stood=stood, to_box_s=to_box,
                                entry_seen=seen_in,
                                entry_to_box_s=None if seen_in else self._entry_to_box_s(x_in, ref_lap, to_box))
            # How sure this stop's cost is: the lane's loss (as every stop's), the time to stand when
            # it is a flat guess (no pit menu estimate and no plan: the app started with the car in
            # its box), and, the pit entry not seen and no drive to the box measured, where in the
            # lane the box is (half the lane is taken to come after it: a quarter of it either way).
            # The guess at the stand counts only while the stand is still to come: once the car has
            # left its box the stand has been timed, and only the lane after the box is unsure (a
            # car that had stood 48 s and was 10 s from the pit exit was still said "P8 to P24"
            # where the lane alone gave "P9 to P20").
            own_se = own_cost_se(self._lane_from, stand_from if got["phase"] != "leaving" else None,
                                 0.0 if seen_in or to_box is not None else a.pit_lane_loss_s / 4.0)
            # Counted at the line of the stop's lap, as on the way to the stop (and as the other
            # cars' own stops are): the drive from the pit entry to that line is added to the time.
            line = math.floor(x_in) + (1 if x_in % 1.0 >= 0.5 else 0)
            # No lap time to go by yet (ref_lap None): the drive to the line cannot be timed, so it is
            # left out, and below there is no field either, so no place is given. The real case:
            # Watkins Glen, 18 December, the change from practice to qualifying. Every car was put in
            # its garage with its lap times wiped and the car's tyres read "Wet" there, so no saved lap
            # matched: this sum multiplied by nothing, every update failed, and the screens stayed
            # blank ("Data stopped") until a car of the class set a lap.
            x0, lost0 = float(line), got["out_in_s"] + ((line - x_in) * ref_lap if ref_lap else 0.0)
            # (No place while it is not known where in the lane the car is: first seen moving in it.)
            r = field.rejoin(lost0, x0, ref_lap, own_se_s=own_se) if field and got["known"] else None
            if r is not None:
                r["t_s"] = round(got["out_in_s"], 1)
                # The place once the cars ahead due in during the stint this stop's fill runs have
                # stopped (an estimate: "about P4 after the stops").
                fill = (self._stop_expect or {}).get("add_l")
                burn = self.fuel.per_lap
                until = lost0 + fill / burn * ref_lap if fill and burn else None
                here = {"lap": line, "add_l": 0.0, "new_tyres": (self._stop_expect or {}).get("new_tyres")}
                r["cycle"] = self._better_cycle(field, r, lost0, x0, ref_lap, until, here, False) if until else None
            self.pit_rejoin = {"place": r["place"] if r else None, "class_place": r["class_place"] if r else None,
                               "t_s": round(got["out_in_s"], 1), "cost_s": got["cost_s"], "phase": got["phase"],
                               "stand_s": round(stand, 1), "stand_from": stand_from, "stood_s": got["stood_s"],
                               "lane_loss_s": a.pit_lane_loss_s, "after_box_s": got["after_box_s"],
                               "repair_s": round(self._stand_clock.repair_s, 1), "rejoin": r,
                               "entry_seen": seen_in, "own_se_s": own_se}
            if r is not None:
                # The range of the place and "if the cars ahead stay out", for the call from the box
                # ("Out P7 to P11.": pitcalls.out_place_words reads them here, beside the place).
                self.pit_rejoin.update({k: r[k] for k in ("lo", "hi", "class_lo", "class_hi", "unknown")})
            if take:
                guide["take"] = dict(take, rejoin=r)
        self._rejoin_ctx = (field, x0, ref_lap) if field else None
        self._walk_pace = {}
        self._walk_until = {}

        def walk(stops: list[dict], save_pct: float) -> None:
            pace = (ref_lap + save_pct * a.save_cost_s_per_pct) if ref_lap else None
            # The player is slower than its pace on the way to its first stop as well (its pace laps
            # are a few laps back on this set, and the set fades on: _cycle_terms' worn_s): that stop,
            # and every one after it, comes that much later. At Barcelona the in-lap ran 0.5 s a lap
            # slower than the pace taken. (So the place after the stops is not given it again: first=False.)
            worn = self._cycle_terms(stops[0], True).get("worn_s", 0.0) if stops and not player.in_pit else 0.0
            lost, lines = lost0 + worn, []
            for s in stops:
                # Drive to the line at the end of its lap, after the time lost at the stops before.
                lines.append(max(0.0, s["lap"] - x0) * pace + lost if pace else None)
                lost += s["est_stop_s"]
            for j, s in enumerate(stops):
                if field is None:
                    s["rejoin"] = None
                    continue
                t = lines[j] + s["est_stop_s"]
                s["rejoin"] = field.rejoin(t, s["lap"], pace)
                s["rejoin"]["t_s"] = round(t, 1)          # seconds from now until it comes out
                # The place once the cars counted ahead, and due in before the next stop, have
                # stopped: an estimate, shown and said only when it is better than the exit place.
                until = lines[j + 1] if j + 1 < len(stops) else None
                self._walk_pace[id(s)] = pace
                self._walk_until[id(s)] = until
                s["rejoin"]["cycle"] = self._better_cycle(field, s["rejoin"], t, s["lap"], pace, until, s, False)

        self._walk = walk                        # for the undercut and cover plans, made later
        for p in plans:
            walk(p["stops"], p["save_pct"])
        if guide and guide["phase"] != "pit":
            walk(guide.get("stops") or [], (guide.get("save") or {}).get("still_to_find_pct") or 0.0)
        return guide

    def _better_cycle(self, field: Field, r: dict, t: float, x: float, pace: float, until: float | None,
                      stop: dict, first: bool = True) -> dict | None:
        """The place after the stops for a stop's rejoin `r` (_cycle: the same sum as the undercut's
        offer), kept only when it is a better place than the exit."""
        cyc = self._cycle(field, r, t, x, pace, until, stop, first=first)
        if not cyc:
            return None
        cyc.pop("ahead_of", None)
        key = "class_place" if field.multi else "place"
        return cyc if cyc[key] < r[key] else None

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

    def _fade_ctx(self, player: CarSnap, order: list[CarSnap], burn: float) -> dict:
        """Tyre fade for this update, made once and used by the undercut, the cover and the place
        after the stops alike: the fuel effect (measured, else assumed), the player's fade on its
        set, each other car's own fade and each class's (the middle of the cars' own, the player's
        included), with the trend a lap (the fade less the fuel burnt a lap)."""
        fuel_c = uc.fuel_effect(list(self._set_laps.values()))
        c_fuel, fuel_from = (fuel_c[0], "laps") if fuel_c else (uc.FUEL_S_PER_L, "assumed")
        key, done = self._player_set(player)
        mine = self._set_laps.get(key, [])
        fade = uc.fit_fade(mine, c_fuel)
        fades, pools = {}, {}
        for c in order:
            st = self.stints.cars.get(c.id)
            f = st.fade(c_fuel, burn) if st and c.id != player.id else None
            if f:
                fades[c.id] = f
                pools.setdefault(c.cls, []).append(f["s_per_lap"])
        if fade:
            pools.setdefault(player.cls, []).append(fade["s_per_lap"])
        cls_fade = {cls: statistics.median(v) for cls, v in pools.items()}
        pool = pools.get(player.cls) or []
        return {"c_fuel": c_fuel, "fuel_from": fuel_from, "fuel_se": uc.FUEL_SE_MEASURED if fuel_c else uc.FUEL_SE_ASSUMED,
                "key": key, "done": done, "mine": mine, "fade": fade, "fades": fades, "cls_fade": cls_fade,
                "class_fade": cls_fade.get(player.cls),
                "class_fade_se": max(0.05, (max(pool) - min(pool)) / 2.0) if len(pool) > 1 else 0.15,
                "burn": burn, "player": player}

    def _cycle_terms(self, stop: dict, first: bool = True) -> dict:
        """The fresh-tyre terms of Field.cycle for one of the player's stops, the same for the offers
        and the rejoin calls: every car laps quicker out of its stop by its fade x the tyre age of the
        laps its pace was measured on (the middle of its last five: about three laps back), and its
        fade a lap slower for each lap on the new set; the player as well, less the weight of the fuel
        it takes on (more than was on board on those laps), or slower still on its worn tyres when
        the stop keeps them. Every car is slower than its pace on the way to its next stop (its laps
        were on a fresher set: worn_by_car); the player too, before its first stop (`first`: worn_s).
        {} without a fade to go on (then nobody is quicker: as before)."""
        ctx = self._fctx
        if not ctx or ctx.get("class_fade") is None:
            return {}
        player, c_fuel, burn = ctx["player"], ctx["c_fuel"], ctx["burn"] or 0.0
        rate_p = ctx["fade"]["s_per_lap"] if ctx["fade"] else ctx["class_fade"]
        cur = player.laps + 1
        age_now = ctx["done"] + 1
        n_p = len(self._player_pace_laps())
        a_med = max(0.0, age_now - (n_p + 1) / 2.0) if n_p else max(0.0, age_now - 3)
        a_stop = age_now + max(0, stop["lap"] - cur)
        heavier = c_fuel * max(0.0, (stop.get("add_l") or 0.0) - burn * (max(0, stop["lap"] - cur) + 3))
        if stop.get("new_tyres"):
            fresh = rate_p * a_med - heavier
        else:
            fresh = -rate_p * max(0.0, a_stop - a_med) - heavier
        # The player is slower than its pace on the way to its stop too: its pace laps are (n+1)/2 laps
        # back, and its set loses its fade each lap more (the time it loses: its stop comes that late).
        to_stop = max(0.0, stop["lap"] - cur + (1.0 - ctx["player"].lap_frac))
        lag_p = (n_p + 1) / 2.0 if n_p else 3.0
        worn_s = rate_p * to_stop * (lag_p + to_stop / 2.0) if first and not ctx["player"].in_pit else 0.0
        others, fades, worn = {}, {}, {}
        for cid, st in self.stints.cars.items():
            if cid == player.id:
                continue
            cls = self._car_cls.get(cid)
            rate = ctx["cls_fade"].get(cls)
            if rate is None:
                continue
            # Its pace is the middle of its laps since its last stop (engineer._note_car_laps): new tyres
            # take off its fade x their tyre age. With none (in the pits now, or just out) its pace is
            # already for new tyres (_rejoin_field): nothing more.
            n_c = len(uc.pace_laps(st.clean)[-5:])            # its pace laps (_rejoin_field)
            age = st.laps + 1 - st.start
            others[cid] = max(0.0, rate * (age - (n_c + 1) / 2.0)) if n_c and not self._pit_in.get(cid) else 0.0
            fades[cid] = rate
            worn[cid] = rate * (n_c + 1) / 2.0 if n_c else 0.0
        return {"fresh_s": fresh, "fade_s": rate_p, "fresh_by_car": others, "fade_by_car": fades,
                "worn_by_car": worn, "worn_s": worn_s, "cold_s": self._cold_or()}

    def _stood_s(self, cid: int) -> float | None:
        """How long a car in the pit lane now has stood still in its box this visit (0 before it
        stands); None when it is not in the pit lane."""
        seen = self._pit_in.get(cid)
        if seen is None:
            return None
        return 0.0 if not seen[2] else seen[2][1] - seen[2][0]

    def _undercut(self, snap: Snapshot, player: CarSnap, order: list[CarSnap], ref_lap: float | None,
                  plans: list[dict], race: dict, state: dict) -> dict:
        """Tyre fade, the rivals' next stops, the undercut on the class car ahead (or the one ahead
        of that), and the risk of one from the class cars behind within reach: predicted from when
        they are due in, or seen as one stands in its box for tyres (the reactive cover). Every car's
        next stop and stand is the rival-stop model's (undercut.rival_stop, self._rmodel), as in the
        rejoin sums. The undercut and the cover come as plans "U" and "D" the driver can lock; they
        are never the recommendation, and none is offered while one is locked. A locked one is
        checked again every update against its car."""
        multi = len({c.cls for c in order}) > 1
        ctx = self._fctx or self._fade_ctx(player, order, race["fuel_per_lap"] or 0.0)
        c_fuel, fuel_from, fuel_se = ctx["c_fuel"], ctx["fuel_from"], ctx["fuel_se"]
        if self._cold_samples:
            cold, cold_from = statistics.median(self._cold_samples), "laps"
            cold_se = max(0.3, (max(self._cold_samples) - min(self._cold_samples)) / 2.0)
        else:
            cold, cold_from, cold_se = uc.COLD_TYRE_S, "assumed", uc.COLD_SE_ASSUMED
        done, mine, fade = ctx["done"], ctx["mine"], ctx["fade"]
        burn = race["fuel_per_lap"] or 0.0
        out = {"fade": {"s_per_lap": None if not fade else round(fade["s_per_lap"], 3),
                        "se": None if not fade else round(fade["se"], 3),
                        "laps": len(uc.pace_laps(mine)), "needed": uc.MIN_LAPS, "offer_needed": uc.OFFER_MIN_LAPS,
                        "fuel_s_per_l": round(c_fuel, 4), "fuel_from": fuel_from,
                        "cold_tyre_s": round(cold, 1), "cold_from": cold_from},
               "attack": None, "defence": None, "rivals": [], "plans": [], "locked_check": None}
        self._uc_summary = None
        stop = state["next_stop"]
        take = stop.get("take")
        if player.in_pit or not stop.get("source") or stop["phase"] in ("pit", "none") or \
                (stop["phase"] == "box" and stop.get("laps_until") is None):
            self._uc_off = None
            self._cover_said = None
            out["locked_check"] = self._off_latched(snap)
            return out                                   # nothing to plan against right now
        lane = race["assume"].pit_lane_loss_s
        cur, frac = player.laps + 1, self.profile.time_fraction(player.lap_frac)
        tf = self.profile.time_fraction
        # The first lap the player can still box at the end of: not this one once past its pit entry,
        # nor with less than uc.ENTRY_MARGIN_S to go to it (to read it, press the key and turn in).
        entry = (state.get("pit_times") or {}).get("entry_frac")
        go = to_entry(cur, cur, player.lap_frac, entry if entry is not None else stoptime.ENTRY_FRAC_DEFAULT)
        lap_s = ref_lap or self._pace(player, None) or 100.0
        first_box = cur if go is not None and go * lap_s > uc.ENTRY_MARGIN_S else cur + 1
        lk = self._locked or {}
        uc_lock = lk.get("key") in ("undercut", "cover") and bool(lk.get("target"))

        def box_words(lap: int | None) -> str:
            if lap is None:
                return "when the plan says"
            return "this lap" if lap == cur else "next lap" if lap == cur + 1 else f"lap {lap}"

        same = [c for c in order if c.cls == player.cls]
        i = same.index(player)
        fades = {cid: f for cid, f in ctx["fades"].items() if cid in {c.id for c in same}}
        class_fade, class_fade_se = ctx["class_fade"], ctx["class_fade_se"]
        trend = None if class_fade is None else class_fade - c_fuel * burn

        def age_on(st: uc.CarStint) -> int:
            """Tyre age on the player's lap in progress: the same lap for every car, so a car that has
            just crossed the line ahead of the player is not taken a lap further on than it."""
            return cur - st.start

        def projection(car: CarSnap) -> tuple[float, float, float, str] | None:
            """(lap time now, change per lap from here, fade, where the fade came from)."""
            st = self.stints.cars.get(car.id)
            f = fades.get(car.id)
            if f:
                return f["intercept"] + f["slope"] * age_on(st), f["slope"], f["s_per_lap"], "laps"
            if class_fade is None:
                return None
            recent = st.clean[-5:] if st else []
            if recent:
                now = statistics.median(t for _, t in recent) + trend * (age_on(st) - statistics.median(a for a, _ in recent))
            else:
                now = self._pace(car, ref_lap)
                if not now:
                    return None
            return now, trend, class_fade, "class"

        def now_pace(car: CarSnap) -> tuple[float, float] | None:
            """A car's lap time on the player's lap in progress from its last few clean laps, carried
            there at the class trend, and its uncertainty (undercut.pace_now)."""
            st = self.stints.cars.get(car.id)
            if st is None or trend is None:
                return None
            laps = uc.pace_laps(st.clean)
            if car.laps == player.laps + 1:
                # Just across the line ahead of the player: its newest lap is left out until the player
                # crosses too, so both cars' laps run to the same line (the gap does not jump by a
                # second as the car ahead crosses first, and again as the player does).
                laps = [x for x in laps if st.start + x[0] <= player.laps]
            return uc.pace_now([t + trend * (age_on(st) - a) for a, t in laps[-5:]])

        me = my_now = fuel_mid = None
        if fade:
            age_now = done + 1
            fuel_mid = snap.fuel_l + burn * (player.lap_frac - 0.5)
            now = fade["intercept"] + fade["slope"] * age_now + (c_fuel * fuel_mid if fade["fuel_corrected"] else 0.0)
            me = (now, fade["s_per_lap"] - c_fuel * burn)
            # For the gaps: the lap time now from the last few clean laps, carried on at the class's
            # fade (not each car's own 5-lap line, which can be far out stretched over several laps).
            my_now = uc.pace_now([t + class_fade * (age_now - a) + c_fuel * (fuel_mid - f) if f is not None
                                  else t + trend * (age_now - a) for a, t, f in uc.pace_laps(mine)[-5:]])
        for_tyres = bool(self._locked["for_tyres"]) if stop["source"] == "locked" and self._locked else \
            bool(next((p.get("for_tyres") for p in plans if p["id"] == stop.get("plan_id")), False))
        memo: dict = {}

        def follow(stop_lap: int | None, fresh: bool) -> dict | None:
            k = (stop_lap, fresh)
            if k not in memo:
                memo[k] = follow_plan(stop_lap=stop_lap, fresh_tyres=fresh, for_tyres=for_tyres, **race)
            return memo[k]

        best_cost = min((p["est_time_cost_s"] for p in plans), default=None)
        sets_ok = self.tyres.sets_left is None or self.tyres.sets_left > 0
        offers = []

        def offer(p: dict, plan_id: str, key_: str, name: str, fresh: bool) -> dict:
            o = dict(p, id=plan_id, key=key_, name=name, fresh_tyres=fresh, stops=[dict(s) for s in p["stops"]],
                     vs_best_s=None if best_cost is None else round(p["est_time_cost_s"] - best_cost, 1))
            if self._walk:
                self._walk(o["stops"], 0.0)
            return o

        def model(car: CarSnap) -> uc.RivalStop:
            return self._rmodel.get(car.id) or uc.RivalStop()

        def rival_row(side: str, car: CarSnap) -> None:
            st, m = self.stints.cars.get(car.id), model(car)
            proj = projection(car)
            out["rivals"].append({
                "side": side, "id": car.id, "number": car.number, "in_pit": car.in_pit,
                "due_lap": m.due, "due_from": m.src, "due_lo": m.lo, "due_hi": m.hi, "overdue": m.overdue,
                "stand_s": round(m.stand_s, 1), "stand_from": m.stand_from, "stops": len(st.stops) if st else 0,
                "fade_s_per_lap": None if not proj else round(proj[2], 3),
                "fade_se": round(fades[car.id]["se"], 3) if car.id in fades else None,
                "fade_from": None if not proj else proj[3]})

        # Under a full-course yellow every car's stop is cheap, the target's too: no undercut or cover
        # is worked out (the plans' "Pit now" is the call). iRacing's pits closed: none either.
        # (`yellow` is only ever a full-course yellow the game enforces: a local yellow, and any
        # yellow in Le Mans Ultimate, leaves the undercut and cover calls on.)
        gate = None
        if race.get("yellow"):
            gate = "yellow"
        elif snap.extra.get("pits_open") is False:
            gate = "closed"
        t_fade = uc.t90(fade["laps"] - 2) if fade else uc.t90(1)
        pace_me = self._pace(player, ref_lap)

        # -- the undercut ------------------------------------------------------
        def attack_on(car: CarSnap, fixed: int | None = None) -> dict:
            """The undercut on one car ahead: the best box lap (or the `fixed` one, for a locked
            undercut: then only whether they are due after it, not how early they could be), its gain
            against the gap at their stop, and why not when it does not work."""
            n, st, m = car.number, self.stints.cars.get(car.id), model(car)
            res = {"car": car, "m": m, "why": None, "best": None, "gap": None, "gap_se": 0.0, "known": True}
            lead = self._laps_behind(car, player)
            if car.in_pit:
                res["why"] = f"No undercut: #{n} is in the pits."
                return res
            if lead is None or lead >= 1.0 or not pace_me:
                res["why"] = (f"No undercut: #{n} is a lap or more ahead." if lead is not None and lead >= 1.0
                              else f"No undercut: the gap to #{n} is not known yet.")
                res["known"] = lead is not None and lead >= 1.0
                return res
            if m.due is None or st is None:
                res["why"] = f"No undercut on #{n}: their next stop is not known yet."
                res["known"] = False
                return res
            due, lo = m.due, m.lo
            if due <= cur:
                res["why"] = f"No undercut: #{n} is due to stop now."
                return res
            if fixed is None and lo - 1 < first_box:
                res["why"] = f"No undercut on #{n}: they could stop as soon as lap {lo} ({uc.due_words(m.src)})."
                return res
            ref = follow(due, True)
            latest = None if ref else follow(None, True)
            base = ref or latest
            late = None if ref or not latest or not latest["stops"] else latest["stops"][0]["lap"]
            their_now = now_pace(car)
            proj = projection(car)
            if my_now and their_now:
                gap = uc.project_gap(lead * pace_me, (my_now[0], trend), (their_now[0], trend), frac, cur, due)
                gap_se = math.hypot(my_now[1], their_now[1]) * ((1.0 - frac) + (due - cur))
            elif proj and me:                        # too few laps: their fade lines, as best there is
                gap = uc.project_gap(lead * pace_me, me, proj[:2], frac, cur, due)
                gap_se = 0.3 * ((1.0 - frac) + (due - cur))
            else:
                res["why"] = f"No undercut on #{n}: their pace is not known yet."
                res["known"] = False
                return res
            res.update(gap=gap, gap_se=gap_se)
            their_stop = lane + m.stand_s
            laps = [fixed] if fixed is not None else [due - k for k in range(1, uc.MAX_EARLY_LAPS + 1)]
            best = None
            far = False
            for lap in laps:
                k = due - lap
                if k < 1 or lap < first_box or (fixed is None and lap > lo - 1):
                    continue
                if fixed is None and lap > cur + uc.OFFER_HORIZON_LAPS:
                    far = True                   # too far off to promise a place: offered nearer the time
                    continue
                if base is None or (late is not None and lap > late):
                    continue
                p = follow(lap, True)
                if not p or not p["stops"] or p["stops"][0]["lap"] != lap or not p["stops"][0]["new_tyres"]:
                    continue
                p0, b0 = p["stops"][0], (base["stops"][0] if base["stops"] else None)
                # What the earlier stop costs later in the race (beyond its own stop): a bigger fill
                # at a later stop, an extra stop. The stops themselves are weighed against theirs.
                later = (p["est_time_cost_s"] - base["est_time_cost_s"]) - (p0["est_stop_s"] - (b0["est_stop_s"] if b0 else 0.0))
                age_at = done + 1 + (lap - cur)
                stop_diff = p0["est_stop_s"] - their_stop
                gain = uc.undercut_gain(laps_early=k, fade=fade["s_per_lap"], age_at_stop=age_at, fuel_s_per_l=c_fuel,
                                        add_l=p0["add_l"], cold_s=cold, extra_cost_s=later, stop_diff_s=stop_diff)
                # If they stop as early as they have been seen to (lo), fewer laps on new tyres.
                per_lap = fade["s_per_lap"] * age_at - c_fuel * p0["add_l"]
                gain_lo_k = gain - max(0, k - max(0, lo - lap)) * per_lap if lo <= lap + k else gain
                se = uc.gain_se(laps_early=k, age_at_stop=age_at, fade_se=fade["se"], fuel_se=fuel_se, burn_l=burn,
                                add_l=p0["add_l"], cold_se=cold_se, stand_se=m.stand_se)
                # The low end: if they stop as early as seen, less t x the uncertainty of the gain
                # and the gap together. The range shown is this low end to the gain's high end.
                low = min(gain, gain_lo_k) - t_fade * math.hypot(se, gap_se)
                score = low - gap
                cand = {"gain": gain, "se": se, "k": k, "lap": lap, "plan": p, "age_at": age_at, "score": score,
                        "low": low, "high": gain + t_fade * se,
                        "extra_stop": p["stop_count"] > base["stop_count"], "stop_diff": stop_diff,
                        "your_stop": p0["est_stop_s"], "their_stop": their_stop, "repair": p0.get("repair_s") or 0}
                if best is None or score > best["score"] + 1e-9:
                    best = cand
            res["best"] = best
            if best is None and far:
                res["why"] = f"No undercut on #{n} yet: they're due lap {due} ({uc.due_words(m.src)})."
                return res
            if best is None:
                res["why"] = (f"No undercut needed: you stop at lap {late}, {due - late} laps before #{n} is due."
                              if late is not None and late < due - uc.MAX_EARLY_LAPS else
                              "No undercut: no earlier stop on new tyres reaches the finish.")
                res["known"] = fixed is None
                return res
            k = best["k"]
            rng = uc.range_words(best["low"], best["high"])
            rep = f", with {best['repair']:.0f} s of repair in your stop" if best["repair"] > 0 else ""
            if gap <= 0.0:
                res["why"] = f"No undercut needed: on pace you catch #{n} before their stop on lap {due}."
            elif best["score"] <= uc.UNDERCUT_MARGIN_S - (uc.HOLD_S if self._uc_shown == (car.id, best["lap"]) else 0.0):
                # Offered only if the gain beats the gap at the low end of both (and if they stop as
                # early as seen). An offer on screen stays until it is HOLD_S worse: no flicker.
                if best["extra_stop"]:
                    res["why"] = "No undercut: boxing early needs an extra stop."
                elif best["repair"] > 0 and best["score"] + best["repair"] > uc.UNDERCUT_MARGIN_S:
                    res["why"] = f"No undercut on #{n}: your stop needs about {best['repair']:.0f} s of repair."
                else:
                    res["why"] = (f"No undercut: #{n} will be {gap:.1f} s ahead at their stop on lap {due}. "
                                  f"Boxing {k} lap{'s' if k != 1 else ''} early gains {rng}{rep}.")
            elif best["gain"] > 0 and best["se"] > uc.HOLD_SHARE * best["gain"]:
                res["why"] = f"No undercut on #{n} yet: gain {rng} on a {gap:.1f} s gap, not sure enough."
            return res

        attack = {"target": None, "offered": False, "text": None, "box_lap": None, "laps_early": None,
                  "gain_s": None, "gain_se_s": None, "gain_lo_s": None, "gain_hi_s": None, "gap_s": None,
                  "gap_se_s": None, "due_lap": None, "due_from": None, "due_lo": None, "your_stop_s": None,
                  "their_stop_s": None, "after": None, "plan_id": None}
        aheads = [(side, same[j]) for side, j in (("ahead", i - 1), ("ahead2", i - 2)) if 0 <= j < len(same)]
        for side, car in aheads:
            rival_row(side, car)
        n_laps = len(uc.pace_laps(mine))
        if not aheads:
            attack["text"] = "No undercut: nobody ahead in your class."
        elif gate:
            attack["text"] = ("No undercut under the full-course yellow: every car's stop is cheap now."
                              if gate == "yellow" else "No undercut: the pits are closed.")
        elif not take:
            attack["text"] = "No undercut: no stop planned."
        elif take.get("new_tyres") is None:
            attack["text"] = "No undercut: tyre wear not measured yet."
        elif not fade or not me or n_laps < uc.OFFER_MIN_LAPS:
            attack["text"] = f"Need {uc.OFFER_MIN_LAPS} clean laps on this set ({n_laps} so far)."
        else:
            # The car on offer is looked at first, so the offer does not swap between the two cars
            # ahead while both work (the reason shown, when neither does, is the nearer car's).
            shown_id = self._uc_shown[0] if self._uc_shown else None
            looked = {}
            for _side, car in sorted(aheads, key=lambda sc: 0 if sc[1].id == shown_id else 1):
                looked[car.id] = attack_on(car)
                if looked[car.id]["why"] is None:
                    break
            res = next((x for x in looked.values() if x["why"] is None), None) or looked.get(aheads[0][1].id) \
                or next(iter(looked.values()))
            car, m, best = res["car"], res["m"], res["best"]
            attack["target"] = {"id": car.id, "number": car.number,
                                "side": "ahead" if car is aheads[0][1] else "ahead2"}
            attack.update(due_lap=m.due, due_from=m.src, due_lo=m.lo)
            if best:
                lo_g, hi_g = best["low"], best["high"]
                attack.update(box_lap=best["lap"], laps_early=best["k"], gain_s=round(best["gain"], 1),
                              gain_se_s=round(best["se"], 1), gain_lo_s=round(lo_g, 1), gain_hi_s=round(hi_g, 1),
                              gap_s=round(res["gap"], 1), gap_se_s=round(res["gap_se"], 1),
                              your_stop_s=best["your_stop"], their_stop_s=round(best["their_stop"], 1))
            if res["why"]:
                attack["text"] = res["why"]
            elif uc_lock:
                # One at a time: no new undercut is offered while an undercut or a cover is locked (the
                # locked one's own line is shown, below).
                attack["text"] = None
            else:
                n, lap, k = car.number, best["lap"], best["k"]
                u = offer(best["plan"], "U", "undercut", f"Undercut #{n}", True)
                r = u["stops"][0].get("rejoin")
                after = self._after_target(car, u["stops"][0])
                # "Ahead of #n" only on their own stops or the class's this session: an earlier race's
                # stop lap may be another race's (it was three laps out in one), and the place rests on it.
                firm = m.src in ("its stints", "class")
                if after:
                    after["target_behind"] = bool(after["target_behind"] and firm)
                attack["after"] = after
                where = uc.place_words(r, multi)
                once = uc.after_words(after, multi)
                tail = ", ".join(w for w in (where, once) if w)
                text = (f"Undercut #{n}: box {box_words(lap)}, {k} lap{'s' if k != 1 else ''} before they're due "
                        f"(lap {m.due}, {uc.due_words(m.src)}). Gain {uc.range_words(attack['gain_lo_s'], attack['gain_hi_s'])}"
                        f" on a {res['gap']:.1f} s gap.")
                if tail:
                    text += " " + tail + (f", ahead of #{n}." if after and after["target_behind"] else ".")
                u.update(idea=text, target={"id": car.id, "number": n}, due_lap=m.due, due_from=m.src,
                         gain_s=attack["gain_s"], gap_s=attack["gap_s"], after=after)
                attack.update(offered=True, text=text, plan_id="U")
                offers.append(u)
        self._uc_shown = (attack["target"]["id"], attack["box_lap"]) if attack["offered"] else None
        out["attack"] = attack

        # -- the risk of being undercut by a class car behind ---------------------
        defence, risks = None, {}
        plan_lap = stop.get("lap")
        my_stop = (take or {}).get("est_stop_s")
        behind = same[i + 1:]
        cover_ctx = {"my_now": my_now, "trend": trend, "frac": frac, "cur": cur, "t": uc.t90(30),
                     "cold": cold, "cold_se": cold_se, "fuel_se": fuel_se, "burn": burn}
        if behind and take and plan_lap and my_stop is not None and me and my_now and trend is not None:
            defence = {"rival": None, "risk": False, "text": None, "box_lap": None, "gain_s": None, "gain_se_s": None,
                       "gap_s": None, "gap_se_s": None, "plan_id": None, "due_lap": None, "due_from": None,
                       "reactive": False, "cover_ok": None, "checked": [], "not_known": [], "in_lane": [],
                       "withdrawn": None}
            if gate:
                defence["text"] = ("No cover call under the full-course yellow: every car's stop is cheap now."
                                   if gate == "yellow" else "No cover call: the pits are closed.")
            else:
                risks = self._risks(snap, player, behind, model, projection, now_pace, plan_lap, my_stop, cur, frac,
                                    first_box, lane, trend, my_now, burn, c_fuel, fuel_se, cold, cold_se, take,
                                    class_fade, class_fade_se, fades, ref_lap, defence, rival_row)
                worst = max(risks.values(), key=lambda r: r["gain"] - r["gap"], default=None)
                shown = risks.get(self._risk_shown)
                if shown is not None and worst is not None and \
                        (worst["gain"] - worst["gap"]) - (shown["gain"] - shown["gap"]) < uc.HOLD_S:
                    worst = shown                # the car on screen stays until another is clearly worse
                if worst is not None:
                    self._cover(worst, defence, follow, offer, offers, take, plan_lap, cur, first_box, sets_ok,
                                box_words, lane, cover_ctx)
                elif defence["in_lane"]:
                    n_ = defence["in_lane"][0]
                    defence["text"] = f"#{n_} is in the pit lane: the cover is worked out once they stand for tyres."
            out["defence"] = defence
        self._risk_shown = (defence or {}).get("rival", {}).get("id") if (defence or {}).get("risk") else None

        # One lock at a time: while an undercut or a cover is locked no new one is offered, except the
        # cover on the locked cover's own car once it has boxed early (what to lock instead).
        if uc_lock:
            keep = [o for o in offers if o["id"] == "D" and lk["key"] == "cover" and o.get("reactive")
                    and o["target"]["id"] == lk["target"]["id"]]
            if defence and defence.get("plan_id") == "D" and not keep:
                what = "undercut" if lk["key"] == "undercut" else "cover"
                defence.update(plan_id=None, cover_ok=None,
                               text=f"{defence['text']} Not offered: the {what} on #{lk['target']['number']} is locked.")
            offers = keep
        self._note_withdrawn(snap, defence, offers, lk, cur)
        if defence is not None and not defence.get("withdrawn") and self._withdrawn \
                and snap.elapsed_s - self._withdrawn[1] <= uc.UC_OFF_SHOW_S:
            defence["withdrawn"] = self._withdrawn[0]     # on the screens a few seconds (said once)
        out["plans"] = offers

        # -- a locked undercut or cover, checked again against its car ------------
        if lk.get("key") == "cover" and lk.get("target") and take and my_now and trend is not None and not gate:
            # The cover's risk is checked against the stop it covers: the recommended plan's, not the
            # locked one (on the cover's own lap there is nothing left to cover).
            rec = (state.get("call") or {}).get("recommended")
            base = next((p for p in plans if p["id"] == rec), None) or (strategist_pick(plans) if plans else None)
            b0 = base["stops"][0] if base and base["stops"] else None
            tcar = next((c for c in behind if c.id == lk["target"]["id"]), None)
            if b0 and tcar is not None:
                risks = self._risks(snap, player, [tcar], model, projection, now_pace, b0["lap"], b0["est_stop_s"], cur,
                                    frac, first_box, lane, trend, my_now, burn, c_fuel, fuel_se, cold, cold_se, b0,
                                    class_fade, class_fade_se, fades, ref_lap,
                                    {"checked": [], "not_known": [], "in_lane": []}, lambda *_: None)
        out["locked_check"] = self._recheck_locked(snap, order, state, plans, offers, attack_on, risks, first_box,
                                                   follow, gate, box_words)
        lc = out["locked_check"] or {}
        if lc.get("text") and not lc.get("off") and lk.get("key") == "undercut":
            attack["text"] = lc["text"]          # a locked undercut that holds: its own line, as it is now
        elif uc_lock and lk.get("key") == "cover" and not attack["text"]:
            attack["text"] = f"No undercut offered while the cover on #{lk['target']['number']} is locked."
        self._uc_summary = {
            "attack": {k: attack.get(k) for k in ("target", "offered", "text", "box_lap", "due_lap", "due_from",
                                                  "gain_s", "gain_lo_s", "gain_hi_s", "gap_s", "your_stop_s",
                                                  "their_stop_s")},
            "defence": None if not defence else {k: defence.get(k) for k in (
                "rival", "risk", "reactive", "text", "box_lap", "due_lap", "due_from", "gain_s", "gap_s", "cover_ok")},
            "locked_check": out["locked_check"]}
        return out

    def _note_withdrawn(self, snap: Snapshot, defence: dict | None, offers: list, lk: dict, cur: int) -> None:
        """A reactive cover that was offered ("#89 has boxed. Cover: box this lap.") and is no longer
        (its sums no longer hold): said once, so the driver is not left boxing on a call taken back
        ("Cover on #89 off: covering does not keep you ahead."). Not when it was locked, nor once the
        lap it said has gone by."""
        d = next((o for o in offers if o["id"] == "D" and o.get("reactive")), None)
        said = self._cover_said
        if d is not None:
            self._cover_said = {"id": d["target"]["id"], "number": d["target"]["number"], "due": d["due_lap"],
                                "box": d["stops"][0]["lap"]}
            return
        if said is None:
            return
        self._cover_said = None
        # Locked (this cover, or anything: no offer is made while one is locked), its lap gone by, or
        # nothing behind to judge: not taken back.
        if lk.get("key") in ("undercut", "cover") or cur > said["box"] or defence is None:
            return
        why = "no undercut risk from them now."
        if (defence.get("rival") or {}).get("id") == said["id"] and defence.get("why_short"):
            why = defence["why_short"]
        defence["withdrawn"] = {"id": said["id"], "number": said["number"], "due_lap": said["due"],
                                "text": f"Cover on #{said['number']} off: {why}"}
        self._withdrawn = (defence["withdrawn"], snap.elapsed_s)

    def _after_target(self, car: CarSnap, stop: dict) -> dict | None:
        """Where the player is once the undercut's target and the cars counted ahead of the player
        as it comes out (due in before its next stop) have made their stops: the same sum as the
        rejoin call's (_cycle, rejoin.Field.cycle), with the target in it. An estimate (their stops are
        the model's). {"place", "class_place", "lo", "hi", "class_lo", "class_hi", "t_s",
        "target_behind", "estimate"}; None when not known."""
        ctx, r = self._rejoin_ctx, stop.get("rejoin")
        if not ctx or not r or r.get("t_s") is None:
            return None
        field = ctx[0]
        if field.stop_done_s(car.id) is None:
            return None
        got = self._cycle(field, r, r["t_s"], stop["lap"], self._walk_pace.get(id(stop), ctx[2]),
                          self._walk_until.get(id(stop)), stop, include=(car.id,), first=False)
        if got is None:
            return None
        return dict(got, target_behind=got["ahead_of"].get(car.id) is False)

    def _player_pace_laps(self) -> list[float]:
        """The player's pace laps for the place after the stops: its last five clean laps on this set
        (as the other cars' since their last new tyres), else its last five ordinary laps."""
        ctx = self._fctx
        if not ctx:
            return []
        mine = [x[1] for x in uc.pace_laps(ctx["mine"])[-5:]]
        if len(mine) >= 3:
            return mine
        seen = self._car_laps.get(ctx["player"].id)
        return list(seen[2]) if seen else []

    def _cycle(self, field: Field, r: dict, t: float, x: float, pace: float, until: float | None, stop: dict,
               include: tuple = (), first: bool = True) -> dict | None:
        """The place once the cars ahead that are due in have stopped (rejoin.Field.cycle), with the
        fresh-tyre terms (_cycle_terms): one sum for the undercut's offer and for the rejoin call.
        After its stop the player laps as the other cars' pace is taken (the middle of its last five
        ordinary laps). With a range: the place if every car still to stop stands as short as the
        class's stands go (lo), and as long (hi), each at the model's stand -/+ its spread.
        {"place", "class_place", "lo", "hi", "class_lo", "class_hi", "t_s", "cars", "ahead_of",
        "estimate"}; None when no car is still to stop."""
        mine = self._player_pace_laps()
        pace = statistics.median(mine) if mine else pace
        terms = self._cycle_terms(stop, first)
        got = field.cycle(t, x, pace, until, include=include, **terms)
        if got is None:
            return None
        ahead = {cid: field.ahead_of(cid, got["t_s"], self._cycle_x(got, t, x, pace, terms),
                                     terms.get("fresh_by_car", 0.0), terms.get("fade_by_car", 0.0),
                                     terms.get("worn_by_car")) for cid in include}
        # The range: every car still to stop standing as short and as long as its stands go, and
        # stopping at the earliest and the latest lap its stop could be (a later stop is more laps on
        # worn tyres: it can go either way for the player).
        alts = [got]
        for sign in (-1.0, 1.0):
            for due in ("lo", "hi"):
                alts.append(field.with_stands(self._rmodel, sign, due).cycle(t, x, pace, until, include=include,
                                                                             **terms) or got)
        # Cars ahead then whose next stop is not known (an early stopper; no class stints or earlier
        # races to go on) are taken to stay out: each could stop and fall behind, so the best end of
        # the range is that many places better.
        out = dict(got, ahead_of=ahead,
                   lo=max(1, min(a["place"] for a in alts) - got.get("unknown", 0)), hi=max(a["place"] for a in alts),
                   class_lo=max(1, min(a["class_place"] for a in alts) - got.get("class_unknown", 0)),
                   class_hi=max(a["class_place"] for a in alts))
        return out

    @staticmethod
    def _cycle_x(got: dict, t: float, x: float, pace: float, terms: dict) -> float:
        """Where the player is (laps of time) at the end of a cycle `got`, as Field.cycle has it."""
        span = max(0.0, got["t_s"] - t - terms.get("worn_s", 0.0) - terms.get("cold_s", 0.0))
        return x + span / new_pace(max(0.5 * pace, pace - terms.get("fresh_s", 0.0)), terms.get("fade_s", 0.0), span)

    def _risks(self, snap, player, behind, model, projection, now_pace, plan_lap, my_stop, cur, frac, first_box,
               lane, trend, my_now, burn, c_fuel, fuel_se, cold, cold_se, take, class_fade, class_fade_se, fades,
               ref_lap, defence, rival_row) -> dict:
        """The risk from every class car behind within reach (one pit loss, `my_stop`, plus
        uc.REACH_MARGIN_S): the gain IT makes by boxing before the player's stop at `plan_lap` (its
        fade, its fuel, its own stop against the player's, as the model has it), against the gap at
        the player's stop with its uncertainty. A car seen standing in its box for tyres since the
        player's last stop (reactive: longer than its expected stand without tyres plus 0.6 of a
        tyre change, then its verdict: stopwatch.py; a drive-through, a stop-go, a splash or a
        fuel-only stop is never one) at its stop lap, with its pace and the gap as they
        were when it went in; one due in (predicted) at every lap it could be due before the player's
        stop. {car id: the worst case found for it}."""
        tfr = self.profile.time_fraction
        reach = my_stop + uc.REACH_MARGIN_S
        mine_st = self.stints.cars.get(player.id)
        my_last = mine_st.stops[-1] if mine_st and mine_st.stops else 0
        x_me = player.laps + tfr(player.lap_frac)
        held = {self._risk_shown, ((self._locked or {}).get("target") or {}).get("id")
                if (self._locked or {}).get("key") == "cover" else None}
        out = {}
        for j, car in enumerate(behind):
            st, m = self.stints.cars.get(car.id), model(car)
            pace_b = self._pace(car, ref_lap)
            if st is None or not pace_b:
                continue
            seen = self._stop_seen.get(car.id)
            # (Not a visit whose pit entry was not seen: first seen in its box, a resumed race, a tow
            # or a reset. The cover is judged on the gap as the car went in and on how long it has
            # stood, and neither is known for it: it is left alone until it is out, then judged by
            # when it is next due, as any car.)
            boxing = bool(seen and seen.get("entry_seen", True) and st.stops and seen["lap"] == st.stops[-1]
                          and seen["lap"] >= cur - 1 and seen["lap"] > my_last and seen["lap"] < plan_lap)
            reactive = False
            if boxing:
                stood = self._stood_s(car.id)
                if car.in_pit:
                    # Stood longer than its expected stand without tyres for its likely fill, plus 0.6 of
                    # a four-tyre change: a stop for tyres. Before that it is in the lane (a splash or a
                    # fuel-only stop never counts: stopwatch.FieldStops.boxed_for_tyres).
                    reactive = self.stopwatch.boxed_for_tyres(car.id, stood, self._stop_model(car.cls), seen["lap"])
                    if not reactive:
                        defence["in_lane"].append(car.number)     # not yet known to be a stop for tyres
                        continue
                else:
                    # Out again: its verdict decides. Tyres changed, seen or a strong guess: it reacted;
                    # kept or not known: it did not.
                    reactive = self.stopwatch.reacted(car.id, seen["lap"])
                    if not reactive:
                        continue                 # a splash that kept the tyres: no undercut from it
            if reactive:
                pace_b = seen.get("pace") or pace_b
                x_virtual = seen["x_in"] + (snap.elapsed_s - seen["went_in"]) / pace_b
                lag = x_me - x_virtual
                laps_d, start = [seen["lap"]], seen["start"]
                if "now" not in seen:
                    seen["now"] = now_pace(car)          # its pace before the stop, as first seen standing
                theirs = seen.get("now")
            else:
                if car.in_pit:
                    continue
                lag = self._laps_behind(player, car)
                if lag is None or lag >= 1.0:
                    continue
                start = st.start
                laps_d = []
                if m.due is None:
                    if lag * pace_b <= reach:
                        defence["not_known"].append(car.number)
                elif not m.overdue:
                    # Laps it could box on before the player's stop, no further off than the horizon.
                    laps_d = list(range(max(m.lo, cur), min(m.hi, plan_lap - 1, cur + uc.OFFER_HORIZON_LAPS) + 1))
                theirs = now_pace(car)
            if lag <= 0 or lag * pace_b > reach:
                continue
            rival_row("behind" if j == 0 else f"behind{j + 1}", car)
            defence["checked"].append(car.number)
            if not laps_d:
                continue
            r_now, r_se = (theirs[0], theirs[1]) if theirs else (pace_b, 0.3)
            gap = uc.project_gap(lag * pace_b, (r_now, trend), (my_now[0], trend), frac, cur, plan_lap)
            gap_se = math.hypot(my_now[1], r_se) * ((1.0 - frac) + (plan_lap - cur))
            f = fades.get(car.id)
            fade_r, fade_se = (f["s_per_lap"], f["se"]) if f else (class_fade, class_fade_se)
            own = st.lengths()
            stint = (statistics.median(own) if own else (m.due - (st.stops[-1] if st.stops else 0)) if m.due
                     else None)
            add_r = burn * stint if burn and stint else (take.get("add_l") or 0.0)
            their_stop = lane + m.stand_s
            for d in laps_d:
                k = plan_lap - d
                if k < 1:
                    continue
                age_at = d - start
                gain = uc.undercut_gain(laps_early=k, fade=fade_r, age_at_stop=age_at, fuel_s_per_l=c_fuel,
                                        add_l=add_r, cold_s=cold, extra_cost_s=0.0, stop_diff_s=their_stop - my_stop)
                se = uc.gain_se(laps_early=k, age_at_stop=age_at, fade_se=fade_se, fuel_se=fuel_se, burn_l=burn,
                                add_l=add_r, cold_se=cold_se, stand_se=m.stand_se)
                # A risk when its gain, with the margin, beats the gap less its uncertainty (a risk on
                # screen, or the locked cover's car, stays until it is HOLD_S clear: no flicker).
                hold = uc.HOLD_S if car.id in held else 0.0
                if gain + uc.UNDERCUT_MARGIN_S + hold > gap - gap_se:
                    prev = out.get(car.id)
                    if prev is None or gain - gap > prev["gain"] - prev["gap"]:
                        out[car.id] = {"car": car, "m": m, "d": d, "gain": gain, "se": se, "gap": gap,
                                       "gap_se": gap_se, "reactive": reactive, "lag": lag, "pace": pace_b,
                                       "r_now": r_now, "r_se": r_se, "fade": fade_r, "fade_se": fade_se,
                                       "start": start, "add": add_r, "their_stop": their_stop}
        return out

    def _cover(self, w: dict, defence: dict, follow, offer, offers: list, take: dict, plan_lap: int, cur: int,
               first_box: int, sets_ok: bool, box_words, lane: float, cc: dict) -> None:
        """The cover for the worst risk `w`: box on the lap the car behind is due (or, seen standing in
        its box for tyres, the first lap the player can), when that keeps the player ahead and adds no
        stop. It is judged at the cover's own lap b: the gap then (carried b laps, not to the planned
        stop) against what they still gain if the player boxes then (any laps they get on new tyres
        first, and their stop against the player's), at the low end of both (t x their uncertainty,
        their stand's included). A cover on screen stays until it is HOLD_S short (no flicker).
        Offered as plan "D"."""
        car, m, d = w["car"], w["m"], w["d"]
        n = car.number
        b = max(d, first_box)
        defence.update(rival={"id": car.id, "number": n}, risk=True, box_lap=b, gain_s=round(w["gain"], 1),
                       gain_se_s=round(w["se"], 1), gap_s=round(w["gap"], 1), gap_se_s=round(w["gap_se"], 1),
                       due_lap=d, due_from="seen boxing" if w["reactive"] else m.src, reactive=w["reactive"])
        head = (f"#{n} has boxed." if w["reactive"] else
                f"Undercut risk: #{n} could get ahead by boxing lap {d} ({uc.due_words(m.src)}).")
        why = None
        cover = None
        if b >= plan_lap:
            why = f"You box lap {plan_lap} anyway."
        else:
            planned = follow(plan_lap, bool(take.get("new_tyres")))
            cover = follow(b, sets_ok)
            if not cover or not cover["stops"] or cover["stops"][0]["lap"] != b:
                cover, why = None, "Covering does not reach the finish."
            elif planned and cover["stop_count"] > planned["stop_count"]:
                cover, why = None, "Covering needs an extra stop."
            else:
                mine = cover["stops"][0]["est_stop_s"]
                k = b - d
                # What they still gain if the player boxes on lap b: k laps on new tyres (none when on
                # the same lap: then only the stops differ), against the gap at that line.
                if k >= 1:
                    gain_b = uc.undercut_gain(laps_early=k, fade=w["fade"], age_at_stop=d - w["start"], fuel_s_per_l=0.0,
                                              add_l=0.0, cold_s=cc["cold"], extra_cost_s=0.0,
                                              stop_diff_s=w["their_stop"] - mine)
                    se_b = uc.gain_se(laps_early=k, age_at_stop=d - w["start"], fade_se=w["fade_se"], fuel_se=0.0,
                                      burn_l=0.0, add_l=0.0, cold_se=cc["cold_se"], stand_se=m.stand_se)
                else:
                    gain_b, se_b = mine - w["their_stop"], m.stand_se
                gap_b = uc.project_gap(w["lag"] * w["pace"], (w["r_now"], cc["trend"]), (cc["my_now"][0], cc["trend"]),
                                       cc["frac"], cur, b)
                gap_b_se = math.hypot(cc["my_now"][1], w["r_se"]) * ((1.0 - cc["frac"]) + (b - cur))
                hold = uc.HOLD_S if self._cover_said and self._cover_said["id"] == car.id else 0.0
                ok = gain_b + uc.UNDERCUT_MARGIN_S - hold + cc["t"] * math.hypot(se_b, gap_b_se) <= gap_b
                defence.update(cover_ok=ok, cover_gap_s=round(gap_b, 1), cover_gap_se_s=round(gap_b_se, 1),
                               cover_gain_s=round(gain_b, 1), cover_gain_se_s=round(se_b, 1))
                if not ok:
                    cover = None
                    why = ("Covering does not keep you ahead: your stop is "
                           f"{mine - w['their_stop']:.0f} s longer." if mine - w["their_stop"] > 1.0
                           else "Covering does not keep you ahead.")
        defence["why"] = why
        defence["why_short"] = (None if why is None else
                                "it no longer keeps you ahead." if why.startswith("Covering does not keep") else
                                "it needs an extra stop." if "extra stop" in why else
                                "it does not reach the finish." if "finish" in why else
                                f"you box lap {plan_lap} anyway." if "anyway" in why else None)
        if cover:
            if w["reactive"]:
                text = f"{head} Cover: box {box_words(b)}."
            else:
                text = f"{head} Cover it: box lap {b}."
            dplan = offer(cover, "D", "cover", f"Cover #{n}", sets_ok)
            dplan.update(idea=text, target={"id": car.id, "number": n}, due_lap=d,
                         due_from=defence["due_from"], gain_s=defence["gain_s"], gap_s=defence["gap_s"],
                         reactive=w["reactive"])
            offers.append(dplan)
            defence.update(plan_id="D", cover_ok=True)
        else:
            text = f"{head} {why}" if why else head
        defence["text"] = text

    def _cold_or(self) -> float:
        return statistics.median(self._cold_samples) if self._cold_samples else uc.COLD_TYRE_S

    def _off_latched(self, snap: Snapshot) -> dict | None:
        """The last call-off of a locked undercut or cover, for a few seconds after (the lock has gone
        back to the plan by then): so the screens show it and the voice says it once."""
        note = self._off_note
        if note is None:
            return None
        if snap.elapsed_s - note["at"] > uc.UC_OFF_SHOW_S:
            self._off_note = None
            return None
        return dict(note["check"])

    def _recheck_locked(self, snap: Snapshot, order: list[CarSnap], state: dict, plans: list[dict],
                        offers: list[dict], attack_on, risks: dict, first_box: int, follow, gate,
                        box_words) -> dict | None:
        """A locked undercut or cover, checked again every update against its car, with a hold of its
        own (never the offer's): kept while the sums are only unsure or not known for a moment, and
        while its car is in the pit lane without having stood in its box (a drive-through). Off at
        once when the undercut's car has stood in its box before the player's stop, or a yellow or the
        pits closed make the sums void; off when the middle of the gain has stayed short of the gap
        for UC_OFF_HOLD_S. A reactive cover (its car had boxed when it was locked) is kept to the
        player's box lap; off only if that stop turns out a drive-through. When off, the lock goes
        back to the plan to follow instead (the recommended plan, or the cover on the cover's own car
        that has now boxed early), and the call says so: "Undercut on #93 off: they've boxed. Now plan
        B, box lap 24." (pitcalls.py says it once)."""
        lk = self._locked
        guide = state.get("guide")
        if not lk or lk.get("key") not in ("undercut", "cover") or not lk.get("target") or not guide \
                or guide.get("phase") == "pit":
            self._uc_off = None
            note = self._off_latched(snap)
            if note and guide and guide.get("phase") != "pit" and note["text"] not in (guide.get("warning") or ""):
                guide["warning"] = note["text"] if not guide.get("warning") else f"{note['text']} {guide['warning']}"
            return note
        tid, n = lk["target"]["id"], lk["target"]["number"]
        car = next((c for c in order if c.id == tid), None)
        st = self.stints.cars.get(tid)
        if car is None or st is None:
            return None
        box = lk.get("stop_lap")
        stood = self._stood_s(tid)
        # Boxed: standing in its box now, or out again with a stop counted since the lock (a
        # drive-through is taken off the stops as it leaves: Stints._left).
        in_box = car.in_pit and stood is not None and stood >= uc.DRIVE_THROUGH_S
        stopped = in_box or (not car.in_pit and len(st.stops) > lk.get("target_stops", 0))
        their_lap = st.stops[-1] if st.stops else None
        gate_words = ("full-course yellow, every stop is cheap now" if gate == "yellow" else "the pits are closed")
        why = kind = keep = None
        if lk["key"] == "undercut":
            if stopped and (box is None or their_lap is None or their_lap <= box):
                why, kind = f"Undercut on #{n} off: they've boxed.", "boxed"
            elif gate:
                why, kind = f"Undercut on #{n} off: {gate_words}.", "gate"
            elif car.in_pit:
                keep = f"Undercut #{n} locked: box {box_words(box)}. #{n} is in the pit lane."
            elif box is not None and box >= first_box:
                res = attack_on(car, fixed=box)
                m, b = res["m"], res["best"]
                if m.due is not None and m.due <= box:
                    why = f"Undercut on #{n} off: they're now due lap {m.due} ({uc.due_words(m.src)}), before your box."
                    kind = "sums"
                elif b is not None and res["gap"] is not None:
                    if b["gain"] < res["gap"]:
                        why = (f"Undercut on #{n} off: the gap at their stop is now {res['gap']:.1f} seconds, "
                               f"more than the {b['gain']:.0f} it gains.")          # (said: words, not "s")
                        kind = "sums"
                    else:
                        keep = (f"Undercut #{n} locked: box {box_words(box)}. Gain "
                                f"{uc.range_words(b['low'], b['high'])} on a {res['gap']:.1f} s gap.")
                # Not known for a moment (the gap, their pace, their stop): kept, its line without figures.
            if keep is None and why is None:
                keep = f"Undercut #{n} locked: box {box_words(box)}."
        else:
            reactive_lock = bool(lk.get("reactive"))
            if reactive_lock and len(st.stops) < lk.get("target_stops", 0):
                why, kind = f"Cover on #{n} off: they did not stop (a drive-through).", "boxed"
            elif reactive_lock or (stopped and box is not None and their_lap is not None and their_lap >= box):
                keep = f"Cover #{n} locked: box {box_words(box)}."       # the cover answers their stop
            elif stopped and box is not None and their_lap is not None and their_lap < box:
                why, kind = f"Cover on #{n}: they've boxed early.", "boxed"
            elif gate:
                why, kind = f"Cover on #{n} off: {gate_words}.", "gate"
            elif car.in_pit:
                keep = f"Cover #{n} locked: box {box_words(box)}. #{n} is in the pit lane."
            elif tid not in risks:
                why, kind = f"Cover on #{n} off: no undercut risk from them now.", "sums"
            else:
                keep = f"Cover #{n} locked: box {box_words(box)}."
        now = snap.elapsed_s
        if why is None:
            self._uc_off = None
            return {"off": False, "target": tid, "box_lap": box, "text": keep}
        if kind == "sums":
            if not self._uc_off or self._uc_off.get("key") != (tid, box):
                self._uc_off = {"key": (tid, box), "since": now}
            if now - self._uc_off["since"] < uc.UC_OFF_HOLD_S:
                return {"off": False, "target": tid, "box_lap": box, "doubt": why,
                        "text": f"{'Undercut' if lk['key'] == 'undercut' else 'Cover'} #{n} locked: box {box_words(box)}."}
        self._uc_off = None
        # What to follow instead, locked at once (the next update): the cover now on offer on the
        # cover's own car (it boxed early), else the recommended plan.
        alt, choice = None, None
        d = next((o for o in offers if o["id"] == "D"), None) if lk["key"] == "cover" else None
        if d is not None:
            alt, choice = {"id": "D", "name": d["name"], "gain_s": 0}, d
            then = f"Cover now: box {box_words(d['stops'][0]['lap'])}." if d["stops"] else ""
        else:
            rec = (state.get("call") or {}).get("recommended")
            p = next((x for x in plans if x["id"] == rec), None) or (strategist_pick(plans) if plans else None)
            then = ""
            if p is not None:
                live = follow(box, True) if box is not None else None
                gain = (live["est_time_cost_s"] - p["est_time_cost_s"]) if live else 0.0
                alt, choice = {"id": p["id"], "name": p["name"], "gain_s": round(max(0.0, gain))}, p
                lap = p["stops"][0]["lap"] if p["stops"] else None
                then = f"Now plan {p['id']}, " + (f"box {box_words(lap)}." if lap is not None else "no stop.")
        text = f"{why} {then}".strip()
        guide["warning"] = text if not guide.get("warning") else f"{text} {guide['warning']}"
        if alt is not None:
            guide["alt"] = alt
            self._select = choice              # the lock goes to it at the next update
        ns = state.get("next_stop")
        if ns is not None and ns.get("source") == "locked":
            ns["warning"] = guide["warning"]
        check = {"off": True, "why": kind, "text": text, "target": tid, "number": n, "box_lap": box,
                 "plan": lk["key"], "alt": alt}
        self._off_note = {"check": check, "at": now}
        return check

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

    def _rows(self, order: list[CarSnap], player: CarSnap, ref_lap: float | None, race: bool = True) -> list[dict]:
        """The timing table's rows, in the order of the places. In a `race` a car's gap to the leader
        is never shown smaller than that of the car one place ahead of it. Each gap is the time THAT
        car needs to reach where the leader is, at its own pace, so two cars a few tenths apart on
        the road whose last laps differ by a second or two read the wrong way round over a long gap;
        and the game's places can be a moment behind the road when two cars swap. At Barcelona, 40 s
        behind the leader, the table read P5 +41.1, P6 +42.0, P7 +40.9 (just out on new tyres),
        P8 +45.2. Such a car is shown level with the car ahead of it (here +42.0): the places are
        the game's, and the column goes down the page in their order. (Not in practice or
        qualifying, where the places are by lap time and say nothing about the road.)"""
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
        floor = 0.0                              # the largest gap in seconds shown so far (a race)
        for c in order:
            class_count[c.cls] = class_count.get(c.cls, 0) + 1
            # Until the car has an ordinary lap of its own: the reference lap, which is for the
            # player's class, or the quickest lap in the car's own class.
            pace = self._pace(c, ref_lap if c.cls == player.cls else fastest.get(c.cls) or ref_lap)
            gap = (0, 0.0) if c is leader else self._gap(leader, c, pace)
            if race and gap[0] == 0 and gap[1] is not None:
                gap = (0, max(gap[1], floor))
                floor = gap[1]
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
        """Remember the latest thing worth re-asking Claude about. A change of flag is one where the
        game has full-course yellows (iRacing: its yellow flag is the caution itself, and a stop
        under it is cheap), and the finish in any game. In a game with none (Le Mans Ultimate, the
        demo race) a change to or from yellow is not: a yellow there never changes the plans, so a
        paid call whose only stated reason was "flag changed to yellow", beside `full_course_yellow`
        null, could only invite an answer that rested on the yellow. In the demo race that was one
        call every time a car stopped on track."""
        if snap.flag != self._last_flag:
            was, self._last_flag = self._last_flag, snap.flag
            if has_full_course_yellow(snap) or "finish" in (was, snap.flag):
                self._trigger = f"flag changed to {snap.flag} at {snap.elapsed_s:.0f}s"
        for c in order:
            seen = self._pits_seen.get(c.id, 0)
            if c.pit_stops != seen:
                self._pits_seen[c.id] = c.pit_stops
                if c.cls == player.cls:
                    who = "player" if c.id == player.id else f"class rival #{c.number}"
                    self._trigger = f"{who} pitted (stop {c.pit_stops})"

    @staticmethod
    def _damage_state(snap: Snapshot, per_dent: tuple[float, str] | None = None) -> dict | None:
        """The car's damage and what repairing it adds to the next stop, or None when there is no
        damage: no damage level (or level 0), no repair time above 0 and no optional repair above 0
        (a clean car, whatever the game sends).

        iRacing (and the simulator), whose repair figure is real: the repair time is 0 when the pit
        menu is set not to repair; else the game's own figure whenever it gives one, 0 included
        ("game": 0 is nothing to repair); else, with no figure from the game, REPAIR_S_PER_DENT a
        point of damage ("estimate"); else 0.

        Le Mans Ultimate (extra["game"] "lmu"): the game's figure when it gives one above 0 (the pit
        estimate's damage part, else the seconds in the menu's DAMAGE text, "Repair Body (30s)":
        stoptime.game_repair_s), "game". With dents on the car and the game saying 0 or nothing, or
        the menu read as "Do Not Repair", the 0 is not trusted (it read 0 with 3 dents on the car and
        the stop stood 33 s longer): the dent level times `per_dent` ((seconds a dent, "learnt" or
        "assumed"): stoptime.RepairRates, else REPAIR_S_PER_DENT), "estimate". It then also says
        "per_dent_s", "per_dent_from" and "game_repair_s" (the game's figure above 0, else None)."""
        x = snap.extra
        level = _num(x.get("damage"))
        given = _num(x.get("pit_repair_s"))
        optional = _num(x.get("pit_opt_repair_s"))
        if (level or 0) <= 0 and (given or 0) <= 0 and (optional or 0) <= 0:
            return None
        repair_set = x.get("repair_set")
        repair_set = repair_set if isinstance(repair_set, bool) else None
        if x.get("game") == "lmu":
            game_s, _ = stoptime.game_repair_s(x)
            per, per_from = per_dent or (REPAIR_S_PER_DENT, "assumed")
            if (level or 0) > 0 and game_s is None:
                repair, source = per * level, "estimate"
            elif game_s is not None:
                repair, source = game_s, "game"
            else:
                repair, source = 0.0, None
            return {"level": None if level is None else int(level), "repair_s": round(repair, 1),
                    "repair_from": source, "repair_set": repair_set, "optional_s": optional,
                    "per_dent_s": round(per, 2), "per_dent_from": per_from,
                    "game_repair_s": None if game_s is None else round(game_s, 1)}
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

    def _per_dent(self, snap: Snapshot, player: CarSnap) -> tuple[float, str] | None:
        """The repair a dent point for the player's class (stoptime.RepairRates), when Le Mans
        Ultimate shows dents on the car. The saved logs are read once, in the background, as soon as
        the class is known (never in the update straight after a hit)."""
        if snap.extra.get("game") != "lmu":
            return None
        self.repair_rates.preload(player.cls, "lmu")
        if (_num(snap.extra.get("damage")) or 0) <= 0:
            return None
        return self.repair_rates.rate(player.cls)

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
        (MARK_HIT_PCT or more off a wheel), damage (kind "damage" too: a dent with nothing hit still
        adds its repair to the stop), a repair of a second or more to make, or a spin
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
        if player.laps in self._invalid_laps:
            entry["invalid"] = True               # the game's lap-invalid flag was set on it (_note_invalid)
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
        if self._field_stops:
            # The other cars' stops made on this lap, by class: the laps of their first stops and the
            # stint lengths (history.class_stops reads them back for later races at this track), with
            # the player's laps on a full tank, so a race at another fuel rate is told apart.
            entry["field_stops"], self._field_stops = self._field_stops, {}
            tank = self._tank_laps(snap)
            if tank:
                entry["tank_laps"] = round(tank, 1)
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
                      "weather": self.weather.seen,
                      # A race (not practice or qualifying): only a race's stops say when cars stop.
                      "race": snap.extra.get("session", 10) >= 10,
                      "session_kind": session_kind(snap.extra),     # "Practice", "Qualifying", "Race", ...
                      # Its length (s) and lap limit, so a later race of another length is told apart.
                      "race_s": None if self._race_s is None else round(self._race_s),
                      "max_laps": snap.extra.get("max_laps")}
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
            # True or False in a game with full-course yellows; None in one with none, where a yellow
            # is only ever local and never a cheap stop (strategist.SYSTEM).
            "full_course_yellow": state["session"].get("full_course_yellow"),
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
            # The undercut on the car ahead and the risk of one from behind, as worked out at the last
            # update (they come after Claude is asked in an update): see strategist.SYSTEM.
            "undercut": self._uc_summary,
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
