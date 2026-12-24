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
import traceback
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
from .model import (NOT_IN_CAR, CarSnap, Snapshot, SourceNotReady, full_course_yellow, has_full_course_yellow,
                    not_driven, pits_closed, session_kind)
from .radio import end_laps
from .pitcalls import (WHEEL_WORDS, StopBox, kind_noun, next_stop, rejoin_point, setup as stop_setup, to_entry,
                       tyre_name)
from .plans import (RESERVE_LAPS, TYRE_CHANGE_PCT, Assumptions, build_plans, fixed_plan, follow_plan, stand_s,
                    stint_ratio, stop_cost_s)
from .punctures import PunctureWatch
from .rivallaps import RivalLaps
from . import racepace
from .racelength import RaceLength, Runner
from .rejoin import (RIVAL_SERVICE_S, STANDING_KPH, Field, Rival, after_box_unseen, entry_seen, new_pace,
                     own_cost_se, pit_lane_car, player_in_pit)
from .limits import TrackLimits
from .limiter import limiter_state
from .yellows import CarsOffAhead, yellow_state
from .hazards import CarsAhead
from .lostparts import LOST_REPAIR_DENTS, LostPartWatch, lost_text
from .damagecost import DamageCost
from .penalties import PenaltyTracker, SlowDownWatch
from .pitlog import STILL_KPH, PitStopTracker
from .sectors import SectorBests
from .strategist import Strategist
from .strategist import pick as strategist_pick
from .tyres import MIN_LAPS as TYRE_MIN_LAPS, TyreTracker
from .weather import CAT_WORDS, TRACK_WET_FROM, WeatherTracker, band, compound_category, forecast_view, mark_plans
from . import __version__
from . import bernie
from . import claudecheck
from . import datarun
from . import endgap
from . import menufuel
from . import pitbook
from . import pitcycle
from . import raceday
from . import raceplan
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
# The race plan the engineer follows (Engineer.set_baseline): "raceplan" is the plan picked before a
# race, followed only in a race; "datarun" is the practice data run's one stop, followed only in a
# session that is not a race.
BASELINE_KEYS = ("raceplan", "datarun")
# The margin every fill carries (plans.build_plans' margin_laps) is there for a race that drifts a
# little: the plan is worked with it, and where it does not fit with it, with less and less of it,
# down to none. Only a plan that does not fit with none is off the race (_base_guide).
BASELINE_MARGINS = (0.5, 0.4, 0.3, 0.2, 0.1, 0.0)
# The race has to stay off the plan this long (session time) before anything is done about it: one
# bad reading of the fuel is not a race that has changed. And that is not enough by itself: the burn
# figure only changes once a lap, so the plan is spread again at the first moment of a lap, when it
# has been off the race since some point of an earlier lap. Only a car that reads as unable to go
# past the end of this lap is not kept waiting for the line.
BASELINE_HOLD_S = 3.0
# ... and this long before a plan that cannot be spread again either is let go (that is not taken
# back), and a plan that was given one more stop has to fit as it was for this long before it is put
# back (at the first moment of a lap, like every change that can wait).
BASELINE_DROP_S = 10.0
# A stop that was added and then taken back is not added again until the plan is this much further
# from fitting than it was when the stop was added (a share of the burn: _base_short), or the car
# cannot wait.
BASELINE_GROW = 0.01
BASELINE_SHORT_MAX = 0.6                      # (how far from fitting is not measured past this)
# On the lap of a stop, what the stop takes is held as it was first shown unless it changes by more
# than the figures are said to (a percent of energy, a litre, 0.01 of ratio), and from this far round
# the lap it is not changed at all: the fill called is the fill taken.
BASELINE_FREEZE_FRAC = 0.75
# This much more fuel (L) or energy (%) in the car at the pit exit than at the pit entry, or a new set
# of tyres: the car was serviced, so the visit was a stop of the plan (a drive-through is not).
BASELINE_SERVED = 0.5
BASELINE_MAX_STOPS = 60
# A race run to the clock: the plan is taken to fit when it fits the race this many laps shorter
# than it reads (the reading leaves out the time the stops still to come will cost).
BASELINE_CLOCK_LAPS = 1.0
# The stand book's fuel stint lengths (_checked_stint): one shorter than this is not a stint length.
STINT_MIN_LAPS = 0.5
BASELINE_OFF = {"raceplan": "Race plan no longer fits: back to the engineer's own plans",
                "datarun": "Data run plan no longer fits: back to the engineer's own plans"}
# The practice data run (Engineer.data_run, datarun.py): the sessions it is not for (model.session_kind),
# and what its note says of the car book once the run is done.
DATARUN_NOT_IN = ("Race", "Qualifying")
DATARUN_SESSIONS_READ_S = 10.0                # the practice sessions done are read from the car book this often at most
DATARUN_SAVED = "Saved in the car book."
DATARUN_NOT_SAVED = "The car book could not be written: these figures are not saved."
DATARUN_NO_BOOK = "Not saved: the app has no logs folder to keep a car book in."
DATARUN_FAULT = "The data run was stopped by a fault in the app. Nothing it measured was saved."
# A car book entry's figures that hold only in the wetness the run was made in (Engineer._book_figures):
# a dry run's on a dry track, an inter or wet run's on a wet one.
BOOK_TRACK_FIGS = ("lap_s", "fuel_per_lap", "energy_per_lap", "fuel_ratio_lap", "wear_per_lap",
                   "fade_s_per_lap", "cold_tyre_s")
DATARUN_WRITE_TRIES = 4                       # a write that fails is tried this many times in all
# The chequered flag (state["chequered"]): a finish is on offer to the pages for this long (seconds of
# wall clock), so a page opened up to then still plays it, and one opened later never plays an old one.
CHEQUERED_SHOW_S = 15.0


def laps_words(n) -> str:
    """"1 lap", "4 laps": the finish line's lap count in words."""
    return f"{n} lap" if n == 1 else f"{n} laps"


class Engineer:
    def __init__(self, strategist: Strategist | None = None, log_dir: str | Path | None = "logs",
                 tyre_sets: int | None = None, team: teammod.Rules | None = None,
                 tracks_dir: str | Path | None = None, book: pitbook.Book | None = None):
        self.tyres = TyreTracker(allocation_sets=tyre_sets)
        # Punctures (punctures.py): the game's flat flags and the tyre pressures, corner by corner.
        self.punctures = PunctureWatch()
        # Lost parts (lostparts.py): a wheel or the bodywork off the car, as the game flags them.
        self.lost = LostPartWatch()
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
        # Stopped or slow cars on the road ahead (hazards.py), with the speed normally done at each spot.
        self.cars_ahead = CarsAhead()
        self.cars_off = CarsOffAhead()        # iRacing: cars off the track ahead, its yellow ahead (yellows.py)
        # The player's own hits: a spin or a crash that took tread or did damage (hits.py).
        self.hits = HitTracker()
        self._damage: dict | None = None         # the damage and its repair time, as last read
        # What the damage costs a lap, and whether repairing it at the next stop pays (damagecost.py;
        # Le Mans Ultimate, whose pit menu can be set not to repair).
        self.damage_cost = DamageCost()
        self._hit_log: dict[int, dict] = {}      # lap -> the "incident" field for its lap-log row
        # What a stop costs (stoptime.py): the repair a dent point, per class (this session's stops,
        # then the saved logs); the pit lane per track and class (the track file in `tracks_dir`, for
        # a live game); the game's estimate as last read, and the laps for measuring the pit lane.
        self.repair_rates = stoptime.RepairRates(Path(log_dir) if log_dir else None)
        self._tracks_dir = Path(tracks_dir) if tracks_dir else None
        self.lanes: stoptime.LaneBook | None = None
        self._lane_key: tuple | None = None      # (track, game) the LaneBook is for
        # The stand book (pitbook.py): what past stops took, learnt from the game's results files.
        # The Engineer only reads a frozen copy for this game and track (`_view`), taken when the
        # track is first seen; a book that changes after that is taken up only with no plan locked
        # and no car in the pit lane (_book_now), so no figure changes under a stop being judged.
        self.book = book
        self._view: pitbook.View | None = None
        self._view_rev: int | None = None        # the book's rev the view was taken at
        self._view_key: tuple | None = None
        self._seeded: set = set()                # (game, class) whose starting figures the book was given
        self._left: dict[int, dict] = {}         # car id -> its stops still to make (pitbook.stops_left)
        # car id -> (earliest, latest) lap of its next stop by the pit book's learnt stint lengths, for a
        # car with stops still to make whose own stints and its class's say nothing (_rejoin_field).
        self._book_due: dict[int, tuple[int, int]] = {}
        self._learnt_cache: tuple | None = None  # (key, state["stops"]["learnt"])
        # The book could not be read (_book_read): in words, for state["stops"]["learnt"]["problem"].
        self._book_problem: str | None = None
        self._game_stop: dict | None = None      # the game's estimate of the stop, this update
        self._cross_at: dict[int, float] = {}    # lap -> session time the player finished it
        self._spoiled_laps: set[int] = set()     # laps with a full-course yellow or a hit in them
        self._lane_measured: set[int] = set()    # stops (their n) whose pit lane has been measured
        self._entry_seen: dict[int, tuple[bool, float]] = {}   # car id -> (in the pits, lap frac) last update
        self._watch: dict[int, tuple[float, float]] = {}       # car id -> (first, last) time seen on the track
        self.pit_rejoin: dict | None = None      # the stop under way: where the car comes out (any stop)
        self._predicted: list[dict] = []         # the rejoin taken at each point before the stop under way
        self._stop_box = StopBox()               # Main's stop box: the countdown from 5 laps out, then the pits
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
        self._likely_to_go: float | None = None  # the laps to the flag as they most likely are, this update
        # The time to stand at the stop under way, latched in the pit lane (stoptime.StandClock: a
        # figure counting down as the crew works is not taken as a shorter stop). None on track.
        self._stand_clock: stoptime.StandClock | None = None
        self._lap_flags: dict = {}               # the lap in progress: was its lap-invalid flag seen clear
        # The game's word that a lap is invalid (Le Mans Ultimate) for the lap log and the clean-lap rule:
        # the lap in progress, whether the lap-invalid flag was seen clear on it, and the laps then seen
        # invalid, each with what said so ("lap_invalidated": the telemetry's mLapInvalidated set after
        # being clear; "count_lap_flag": the scoring's mCountLapFlag, lapcount.py).
        self._invalid_watch: dict = {}
        self._invalid_laps: dict[int, set[str]] = {}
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
        # Why the lap in progress was not driven live by the player for some of it (model.not_driven:
        # "monitor", "ai", iRacing's NOT_IN_CAR; the at-the-monitor or out-of-the-car one wins), or None.
        # The lap log says it (_log_lap).
        self._lap_not_driven: str | None = None
        self._lap_seen_at: float | None = None   # session time the lap in progress was first seen
        # Every car's pace laps, by the one rule for another car's laps (rivallaps.py; the radio's stint
        # pace keeps its own with the same rule).
        self.rival_laps = RivalLaps()
        self._flag_laps: int | None = None       # laps the player had done when the chequered flag came out
        self._final: dict | None = None          # the player's numbers as the car finished
        # The chequered flag on the Main and Pit screens (state["chequered"], _chequered_state): the
        # player seen racing before the flag (so a finish this engineer saw happen), and the finish.
        self._racing_seen = False
        self._chequered: dict | None = None      # {"id": a new number for each finish, "at": wall clock}
        self._wall = time.time                   # (the clock the flag's age is taken from; tests set it)
        self._best_sectors: dict[int, list[float]] = {}
        # The player's own valid sector times this session, and the latest best beaten (sectors.py).
        self.sectors = SectorBests()
        self.penalties = PenaltyTracker()        # penalties given to the player, served or cleared
        self.slow_down = SlowDownWatch()         # iRacing's furled black flag: a slow-down warning, no stop
        self.limits = TrackLimits()              # track limits points (Le Mans Ultimate; limits.py)
        self.pitstops = PitStopTracker()         # every stop the player makes (pitlog.py)
        self._stop_expect: dict | None = None
        # Per side: (car id, gap, closing rate, where the gap came from, whose stop is in the lap: "rival",
        # "player" or None) as the player last crossed the line.
        self._rival_line: dict[str, tuple[int, float | None, float | None, str, str | None]] = {}
        # The cars seen in the pit lane, or whose stop count went up, since the player last crossed the
        # line (and the stop counts last seen): a gap change over that lap is no closing rate.
        self._pit_since_line: set[int] = set()
        self._stops_seen: dict[int, int] = {}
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
        # The race plan to follow (set_baseline): a whole plan's stop laps and tyre choices, kept
        # until it can be used and worked again every update (_base_guide). `_base_in` is the one
        # thing another thread sets: (the plan,) or (None,) waiting to be taken up by update().
        self._base_in: tuple | None = None
        self._baseline: dict | None = None
        self._base_n = 0                         # the plans given so far (state["baseline"]["n"])
        self._base_changes = 0                   # ... and the times one was spread again (its "changed"["n"])
        self._base_lap_s: float | None = None    # the lap time the race is planned on (_ref_lap), this update
        self._base_cost: float | None = None     # the race plan's race time as followed now (_base_guide), for Ask Bernie
        # The rain check (claudecheck.RainCheck): Claude re-checks the race plan followed while it is
        # wet, through the same link as the plan picker; its answer waits in `_rain_take` for
        # _base_guide to work it out at the next update.
        self.rain = claudecheck.RainCheck(self.strategist)
        self._rain_take: dict | None = None
        # The practice data run (data_run, set_car_book; datarun.py), worked inside update() only
        # (_run_tick). `_run_in` and `_book_in` are the two things another thread sets: (True, minutes)
        # or (False, None) asked for, and (the car book,) given, each waiting to be taken up by update().
        self._run_in: tuple | None = None
        self._book_in: tuple | None = None
        self._car_book = None                    # datarun.CarBook, or None: nothing is kept
        self._run: datarun.DataRun | None = None  # the run that is on (done or not), None when off
        self._run_n = 0                          # the runs started this session
        self._run_lines: list[dict] = []         # the latest run's lines for the voice: {"key", "text", "at_s"}
        self._run_result: dict | None = None     # a finished run's figures, still to be written to the car book
        self._run_saved: str | None = None       # what became of them, in plain words (DATARUN_SAVED, ...)
        self._run_fault: str | None = None       # the run was dropped after a fault (DATARUN_FAULT)
        self._run_base = False                   # the plan followed now (_baseline) is the run's own
        self._run_hold: tuple | None = None      # ((lap, the stop), what it takes) as shown on the stop's lap
        self._run_ratio: float | None = None     # litres per 1% of energy as a run measured it this session
        self._run_was_pit = False                # the car was in the pits at the last update (a write tried again)
        # The stops made and the cold out-laps measured before the run's own stop: not the run's.
        self._run_marks: dict = {"stops": 0, "cold": ()}
        # The practice sessions done for this session's car (state["data_run_sessions"]): read from
        # the car book (CarBook.sessions, the dates only) when the car, track or tyre kind changes,
        # after a write, and every DATARUN_SESSIONS_READ_S (another copy of the app may write the
        # file): (key, the book, when it was read, what it said). The figures are read once a session
        # (_book_entry).
        self._ses_kept: tuple | None = None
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
        # For Claude (summary): where the burn figures come from and the laps they rest on (_burn_rates),
        # and the game's race forecast as last read with its age and the race's laps (_forecast_seen).
        self._burn_src: dict = {}
        self._burn_on_src: dict = {}             # ... after a change of kind of tyre (_burn_on)
        self._forecast_seen: dict | None = None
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
        # How the stops worked out against a class rival (pitcycle.py): said once, by the radio.
        self.pit_cycle = pitcycle.PitCycle()
        # Catch or defend at the end (endgap.py): with about 3 laps to go, once a race, by the radio.
        self.end_gap = endgap.EndGap()
        self._stops_started = False
        self._stop_models: dict[str, stopwatch.PitModel] = {}   # this update's, per class
        self._set_laps: dict[tuple, list] = {}   # the player's clean laps per set: key -> [(age, lap s, fuel mid-lap)]
        self._fade_own = False                   # a fade of the player's own measured on any set this session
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
        # The car book's entry for this car here (what a practice data run measured: datarun.CarBook),
        # read once a session for each (game, track, car, kind of tyre) and used by itself where
        # earlier sessions' figures or assumed ones would be: above those, below this session's own
        # (_book_entry). `_book_fig` is this update's figures for the kind fitted now (_book_figures).
        # `_practice_seen`: (game, track, car, class) -> whether any practice data is stored for it.
        self._book_entries: dict[tuple, dict | None] = {}
        self._book_fig: dict[str, dict] = {}
        self._practice_seen: dict[tuple, bool] = {}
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
        self._base_at: tuple | None = None       # (snap, player) of the update the race plan is worked in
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

    def set_baseline(self, plan: dict | None) -> dict | None:
        """Give the engineer a whole plan to follow (or take it away with None): {"key": "raceplan"
        (the race plan, followed only in a race) or "datarun" (the practice data run's stop, followed
        only in a session that is not a race), "name", "shape" (one of raceplan.NAMES), "stop_laps",
        "new_tyres" (one a stop: True, False, or None for the tyre rules to decide), "start", and
        optionally "tyre_corners" (one list a stop of the corners it changes, FL FR RL RR: a stop for
        some is then held as a tuple of them in new_tyres, called "Front Mediums. Keep Rears." and so on,
        and kept or worked again from the wear when the plan is spread again), "corner_wear" (each
        corner's wear a lap, FL FR RL RR, until the session has its own), "fig" (the plan's
        figures, for spreading it again), "kind" ("dry" or "wet": the conditions the plan was made
        in; a dry plan on a wet start says so once, and the plan is
        spread again on the other kind's figures after a change of tyre kind) and "timed" (True: the race
        was given in minutes; kept, and passed on, but it changes nothing now: every plan, and
        every plan spread again with a stop still to make, fits the race up to
        raceplan.EXTRA_LAPS laps longer, so a race that runs a lap or two longer than planned is
        followed as given)}.

        It is kept until it can be used: with no burn figure yet it waits, it is never dropped for
        that. While it is followed the stop laps and the tyre choices are the plan's and every fill
        and ratio is worked out live (plans.fixed_plan); state["guide"] follows it, so the calls and
        the screens do. A plan locked by the driver comes first and suspends it. Returns the plan as
        kept (a copy of its own: the engineer works on another), or None when it was taken away or
        is not a plan (nothing changes then; never raises). Safe to call from another thread: the
        plan is handed over to update() the way select_plan's is."""
        if plan is None:
            self._base_in = (None,)
            return None
        try:
            kept = self._checked_baseline(plan)
        except Exception:                          # noqa: BLE001 - what cannot be read as a plan is not a plan
            kept = None
        if kept is not None:
            self._base_in = (self._base_copy(kept),)
        return kept

    @staticmethod
    def _base_copy(plan: dict) -> dict:
        """A plan as _checked_baseline gives it, copied through: its lists and blocks are its own."""
        return {k: list(v) if isinstance(v, list) else dict(v) if isinstance(v, dict) else v for k, v in plan.items()}

    @staticmethod
    def _checked_baseline(plan) -> dict | None:
        """A plan for set_baseline as it is kept: a copy with only what is used, each of the kind it
        must be. None when it is not a plan: no known key, stop laps that are not whole laps in order."""
        if not isinstance(plan, dict) or plan.get("key") not in BASELINE_KEYS:
            return None
        laps = plan.get("stop_laps")
        if not isinstance(laps, (list, tuple)) or len(laps) > BASELINE_MAX_STOPS \
                or any(isinstance(n, bool) or not isinstance(n, int) or n < 1 for n in laps) \
                or any(b <= a for a, b in zip(laps, laps[1:])):
            return None
        tyres = plan.get("new_tyres") if isinstance(plan.get("new_tyres"), (list, tuple)) else []
        tyres = [t if isinstance(t, bool) else None for t in tyres[:len(laps)]]
        # A shape that is not known (or not given) is spread evenly when the plan has to be spread
        # again. One that is not text at all (a list, a number) is not a plan's.
        shape = plan.get("shape")
        if shape is not None and not isinstance(shape, str):
            return None
        shape = shape if shape in raceplan.NAMES else "even"
        name = plan.get("name") if isinstance(plan.get("name"), str) and plan["name"].strip() else None
        if name is None:
            name = raceplan.NAMES[shape] if plan["key"] == "raceplan" else "Practice data run"

        def numbers(block) -> dict:
            out = {}
            for k, v in (block.items() if isinstance(block, dict) else ()):
                try:
                    if isinstance(k, str) and _num(v) is not None:
                        out[k] = v
                except OverflowError:            # a whole number too large to be a float
                    pass
            return out

        tyres = tyres + [None] * (len(laps) - len(tyres))
        # A saved plan's corners at each stop ("Front Mediums. Keep Rears."): a stop that changes some
        # corners only keeps them, as a tuple in its place in "new_tyres" (plans.fixed_plan takes it),
        # so the calls and the stop box say them; each corner's wear a lap goes with them.
        corners = raceplan._stop_corners(plan.get("tyre_corners"), tyres) \
            if isinstance(plan.get("tyre_corners"), (list, tuple)) else None
        if corners is not None:
            tyres = [tuple(c) if 0 < len(c) < 4 else t for c, t in zip(corners, tyres)]
        kept = {"key": plan["key"], "name": name.strip()[:80], "shape": shape, "stop_laps": list(laps),
                "new_tyres": tyres,
                "start": numbers(plan.get("start")), "fig": numbers(plan.get("fig")),
                "timed": plan.get("timed") is True}
        if plan.get("kind") in ("dry", "wet"):
            kept["kind"] = plan["kind"]           # the conditions it was made in (a saved plan's)
        if corners is not None:
            kept["corners"] = True                # its tyres are planned corner by corner: re-worked so
            wear = plan.get("corner_wear")
            if isinstance(wear, (list, tuple)) and len(wear) == 4 and all(
                    not isinstance(c, bool) and _num(c) is not None and _num(c) >= 0 for c in wear):
                kept["corner_wear"] = [float(c) for c in wear]
        return kept

    # -- the practice data run (datarun.py) ---------------------------------
    def set_car_book(self, book) -> None:
        """Give the engineer the car book (a datarun.CarBook, or None: nothing is kept). A practice
        data run reads this car's entry from it, for the fuel ratio to start on, and writes what it
        measured into it as it goes (once a lap at most) and once more when the run is done, as one
        run. Safe to call from another thread, before the
        first update too: the book is handed over to update() the way select_plan's plan is."""
        self._book_in = (book,)

    def data_run(self, on: bool, minutes: int | None = None) -> bool:
        """Start a practice data run (True) or stop the one that is on (False): two stints with one
        stop between them for four new tyres and a fill to 100%, to measure this car (datarun.DataRun;
        state["data_run"]): the 60 kind starts light, the 90 kind full. Starting while the last run
        is done begins a new one. Only in a session that is not a race or qualifying: there, and before
        the first update has shown which session this is, it returns False and nothing changes
        (state["data_run"] stays None). A run is not started once the session is over either.
        `minutes`: the session length chosen for the run (datarun.RUN_MINUTES: 60 or 90, from Main's
        Practice Session button), kept by that run only; None plans on the game's clock as ever.

        Returns True when it was taken: the run starts, or stops, at the next update. Starting
        while a run is under way leaves that run as it is; stopping keeps what was measured (it goes
        to the car book). Safe to call from another thread: the wish is handed over to update() the
        way select_plan's plan is."""
        session = (self._last_state or {}).get("session") or {}
        if session.get("kind") is None or session["kind"] in DATARUN_NOT_IN:
            return False
        if on and session.get("finished"):
            return False
        self._run_in = (bool(on), minutes if type(minutes) is int and minutes in datarun.RUN_MINUTES else None)
        return True

    def close(self) -> None:
        """This engineer is done with (a new session's takes its place, the game went away or the
        session ended, the app stops or its console window is closed): a data run still under way is
        ended with what it has, and what a run measured is written to the car book if it has not
        been. Call it on the update loop's thread, or with the loop held (App._close_run). Never
        raises; calling it again does nothing more."""
        try:
            run = self._run
            if run is not None and run.active:
                run.end()
                self._run_collect(None)
                self._run_base_sync()
            self._run_write()
        except Exception:                          # noqa: BLE001 - never stops the app on its way out
            traceback.print_exc()

    # -- Ask Bernie (bernie.py) ---------------------------------------------
    def ask_in_pit(self) -> bool:
        """The car is in the pit lane at the latest update: nothing to ask about until the out-lap."""
        return bool(((self._last_state or {}).get("player") or {}).get("in_pit"))

    def ask_situation(self) -> dict | None:
        """What Ask Bernie looks at again when its answer is ready (bernie.situation_changes): the
        car in the pit lane, its pit stops so far, the damage level, the repair seconds, the tyres
        punctured and the wheels or the bodywork off, at the latest update. None before the first."""
        st = self._last_state
        if not st:
            return None
        me = st.get("player") or {}
        own = next((r for r in st.get("cars") or [] if r.get("id") == me.get("id")), {})
        dmg = st.get("damage") or {}
        return {"in_pit": bool(me.get("in_pit")), "pit_stops": own.get("pit_stops"),
                "damage": dmg.get("level"), "repair_s": dmg.get("repair_s"),
                "punctured": list((st.get("tyres") or {}).get("punctured") or []),
                "lost_wheels": list(dmg.get("lost_wheels") or []), "lost_bodywork": bool(dmg.get("lost_bodywork"))}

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
        # Nothing locked and the race plan followed (Execute Race Plan): the comparison is with it, by
        # its own name, as followed now (_base_guide's race time), never the engineer's own plans.
        b = self._baseline
        rp = None
        if self._locked is None and b is not None and b["key"] == "raceplan" and b["status"] == "following" \
                and self._base_cost is not None and (st.get("guide") or {}).get("key") == "raceplan":
            rp = {"name": b["name"], "est_time_cost_s": self._base_cost}
        plan = bernie.calc_plan(follow, race, plans=st.get("plans") or [],
                                recommended=(st.get("call") or {}).get("recommended"),
                                locked=self._locked, walk=self._walk, multi=ctx["multi"],
                                locked_cost=self._locked_cost if self._locked else None, field=field or None,
                                race_plan=rp)
        if plan is not None and isinstance(plan.get("ask"), dict):
            plan["ask"]["tyre_name"] = tyre_name(st)     # the tyres named as the box calls name them
            # The tyres this car has: Claude's answer never names another (bernie.validate).
            have = self._car_tyres(me)
            plan["ask"]["tyre_kinds"], plan["ask"]["tyre_list"] = have["kinds"], have["names"]
        return plan

    def ask_sums(self, plan: dict):
        """The app's own sums for Claude's choices at Ask Bernie's stop (bernie.app_sums), on the very
        numbers `plan` (ask_plan's) was worked out from: this update's race numbers for plans.fixed_plan
        (each wheel's tread and wear for a stop that changes some), and this update's rejoin field and
        the lap time the stop's rejoin was worked out at. Returns sums(choices) -> dict, to be called on
        any thread (none of it changes after this update), or None with nothing to work from. Call on
        the poll loop's thread, after ask_plan()."""
        ctx = self._ask_ctx
        if not ctx or not plan or not plan.get("stops"):
            return None
        race = ctx["race"]
        rctx = self._rejoin_ctx
        field = rctx[0] if rctx else None
        pace = self._walk_pace.get(id(plan["stops"][0]), rctx[2]) if rctx else None
        rates = list(self.tyres.per_lap)
        tread = list(self.tyres.tread) if self.tyres.tread is not None else None
        known = tread is not None and len(tread) == 4 and all(r is not None for r in rates)
        wheels = {"corner_tread": tread, "corner_rates": rates} if known else {}

        def fixed(stop_laps, new_tyres, first_fill, repair, free_after, keep_kind):
            numbers = dict(race, repair_s=(race.get("repair_s") or 0.0) if repair else 0.0)
            if keep_kind:
                numbers["change"] = None          # this stop keeps the kind of tyre on the car
            return fixed_plan(stop_laps=stop_laps, new_tyres=new_tyres, key=bernie.PLAN_KEY, name=bernie.PLAN_NAME,
                              made_now=stop_laps[0] <= race["current_lap"], first_fill=first_fill,
                              free_after=free_after, **wheels, **numbers)

        def sums(choices: dict) -> dict:
            return bernie.app_sums(plan, choices, fixed=fixed, field=field, pace=pace)
        return sums

    def _car_tyres(self, me: dict | None = None) -> dict:
        """bernie.car_tyres for the player's car: the game's list of its compounds, else its class."""
        if me is None:
            me = ((self._last_state or {}).get("player") or {})
        return bernie.car_tyres(self.compounds.available, me.get("cls"))

    def ask_payload(self, plan: dict) -> dict:
        """Everything Claude needs to work Ask Bernie's plan out (bernie.SYSTEM): the race picture the
        plan picker gets, and the fuel and energy, the tyres (wear per corner, compound, sets left, the
        cold out-lap, the fade), the damage and its repair, the pace and the cars around, the stops,
        the pit lane, the weather, penalties and track limits, the drivers, and the app's own plan."""
        st = self._last_state or {}
        uc_ = st.get("undercut") or {}
        recent = [t for t in list(self.lap_times)[-5:] if t]     # a deque: no slicing
        me = st.get("player") or {}
        # Each car's recent race pace ("pace_s": the middle of its last five laps that count, racepace.py)
        # beside its last and best lap: a single lap or a best lap is no race pace.
        keys = ("number", "cls", "place", "class_place", "gap_laps", "gap_s", "int_s", "gap_from", "int_from",
                "last_lap_s", "best_lap_s", "pace_s", "pit_stops", "in_pit", "compound")
        mine = [r for r in st.get("cars") or [] if r.get("cls") == me.get("cls")]
        near = [{k: r.get(k) for k in keys} for r in mine
                if abs((r.get("class_place") or 0) - (me.get("class_place") or 0)) <= 4]
        lead = min(mine, key=lambda r: r.get("class_place") or 999) if mine else None
        own = next((r for r in mine if r.get("id") == me.get("id")), {})
        cp = st.get("class_pace")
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
                     "best_lap_s": me.get("best_lap_s"), "avg_lap_s": me.get("avg_lap_s"),
                     "race_pace_s": own.get("pace_s")},
            "cars_around": near,
            # The class leader (in cars_around too when it is near) and the class's race pace: the fastest
            # recent race pace among the other class cars, by car number, and how far off it the player is
            # (racepace.class_pace; None outside a race or before the cars have three laps that count).
            "class_leader": None if lead is None else {k: lead.get(k) for k in keys},
            "class_pace": None if not cp else {k: cp.get(k) for k in ("mine_s", "fastest_s", "fastest_number",
                                                                      "off_s", "setting", "cars")}
            | {"leader_number": (cp.get("leader") or {}).get("number"),
               "leader_pace_s": (cp.get("leader") or {}).get("pace_s")},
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
        if self._book_in is not None:            # the car book, handed over by set_car_book
            self._take_book()
        player = next((c for c in snap.cars if c.id == snap.player_id), None)
        if player is None:                       # no cars, or not the player's (a source between sessions)
            if self._last_state is None:
                raise SourceNotReady(WAITING_FOR_CAR)
            return dict(self._last_state, waiting=WAITING_FOR_CAR, chequered=self._chequered_state())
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
        # The driver at the monitor or in the garage screen, or the AI driving the car (model.not_driven):
        # the car's laps are not clean ones, so no lap time, fuel, energy, wear, sector or practice figure
        # is taken from them (as in the pit lane or under a full-course yellow), and none feeds the
        # crossover or the pit lane. At the monitor the driving calls stop too (state["session"]["in_car"]).
        away = not_driven(snap)
        lap_done = None
        if self._final is None:                  # still racing, or flagged and on the way to the line
            lap_done = self._mark_lap(snap, player, fcy, away)
            self._note_invalid(snap, player)
            self.weather.update(snap.elapsed_s, snap.weather, lap_done)
            if lap_done or self._lap_cat is None:
                self._done_cat, self._done_name = self._lap_cat, self._lap_name
                self._lap_cat = compound_category(snap.tyre_compound)
                self._lap_name = snap.tyre_compound
            counts = not self._lap_dirty
            # Formation running and running under a full-course yellow (iRacing: behind the pace car) are
            # not racing pace: no provisional figure from them.
            racing = not (fcy or snap.extra.get("no_racing") or away)
            self.fuel.update(player.laps, player.lap_frac, snap.fuel_l, player.in_pit, counts, racing)
            self.energy.update(player.laps, player.lap_frac, snap.energy_pct, player.in_pit, counts, racing)
            self._note_burn_cats()
            if lap_done and self.fuel.last_lap_counted and self.energy.last_lap_counted:
                self.ratio_laps.append(self.fuel.last_lap_used / self.energy.last_lap_used)
            self.tyres.new_tyres_left = snap.extra.get("new_tyres_left")
            # The player's own hits, before the tyres: a lap with a hit in it never sets the wear rate.
            # A wheel or the bodywork off (lostparts.py) is major damage: only found out on the track
            # with the car driven live, and let go with the repair.
            lost = self.lost.update(snap.elapsed_s, player.in_pit, away, snap.extra.get("wheel_detached"),
                                    snap.extra.get("part_detached"))
            self._damage = self._damage_state(snap, self._per_dent(snap, player, lost), lost)
            closed = self.hits.update(snap, player, laps=player.laps, lap_frac=player.lap_frac,
                                      in_pit=player.in_pit, racing=racing, rates=self.tyres.per_lap,
                                      lap_s=self.lap_times[-1] if self.lap_times else None,
                                      now_s=snap.elapsed_s)
            if self.hits.opened_now and self.hits.incident is not None:
                # The plans as they stood before it, so the re-check can say what changed.
                self.hits.incident["stops_before"] = {
                    p.get("key") or p.get("id"): [st["lap"] for st in p.get("stops") or []]
                    for p in self._shown_plans}
            # (iRacing: the tyres changed in the stall, counted at once: the reader's "tyre_change".)
            self.tyres.update(player.laps, player.lap_frac, snap.tyre_tread_pct, player.in_pit,
                              counts and not self.hits.lap_hit, condition=self._wear_key(),
                              change=snap.extra.get("tyre_change"))
            if self.hits.opened_now and self.hits.spans_line:
                self.tyres.forget_last_lap()     # part of the lump went into the lap before the line
            # A puncture: never looked for in the pit lane, nor before the car has been on the track.
            self.punctures.update(snap.elapsed_s, player.in_pit, snap.extra.get("tyre_flat"),
                                  snap.extra.get("tyre_pressure_kpa"), snap.tyre_tread_pct)
            self.tyres.puncture = self.punctures.state()
            if fcy or away or self.hits.lap_hit or self._messy_now(snap, player):
                self._spoiled_laps.add(player.laps + 1)   # not a lap to measure the pit lane against
            if snap.extra.get("game") == "lmu":
                # What the damage costs a lap (damagecost.py): the dent total every update, and at the
                # line the lap just done when it is a clean lap with no hit or mess in it.
                self.damage_cost.update(
                    _num(snap.extra.get("damage")), in_pit=player.in_pit, lap_done=bool(lap_done),
                    lap_s=player.last_lap_s,
                    clean=bool(lap_done and lap_done["clean"]) and player.laps not in self._spoiled_laps)
                self._attach_cost()
            if closed is not None:
                self._hit_closed(snap, closed)
            self._time_lap(snap, player, lap_done)
            self.sectors.update(
                now=snap.elapsed_s, laps=player.laps, frac=player.lap_frac, in_pit=player.in_pit,
                spoiled=fcy or bool(away) or bool(snap.extra.get("no_racing")),
                lap_invalid=self._invalid_now(snap, player),
                cur=player.cur_sectors, last=player.last_sectors, last_lap=player.last_lap_s,
                ends=snap.extra.get("sector_ends"), lap_start=player.lap_start_s)
        else:
            self.weather.update(snap.elapsed_s, snap.weather, None)
        self.detector.update(snap)
        ahead = self.cars_ahead.update(snap, profile=self.profile, lap_s=min(self.lap_times, default=None),
                                       live=not away, fcy=fcy)
        off_ahead = self.cars_off.update(snap, live=not away, fcy=fcy)
        self._book_now(snap, player, order)
        # The car book's figures for this car here on the tyres fitted (read once a session).
        self._book_fig = self._book_figures(snap, player)
        pit = self._pit_times(snap, player)
        self.rival_laps.update(order, fcy, self.detector.stop_kph, not_live=player.id if away else None)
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
                                stop_kph=self.detector.stop_kph, book=self.compounds, player_away=bool(away),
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
        self._base_lap_s = ref_lap
        is_race = snap.extra.get("session", 10) >= 10
        rows = self._rows(order, player, ref_lap, race=is_race)
        me = next(r for r in rows if r["id"] == player.id)
        if self._final is None:                  # after the finish they stay as they were at the line
            self._update_rivals(player, order, ref_lap, crossed=bool(lap_done), race=is_race)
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
        self.slow_down.update(snap)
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
        # The most laps the race can still run (racelength.most: the forecast with twice the band of
        # doubt), never fewer than the held count: the quiet end of the race goes by it (radio.end_laps).
        most = self.race_length.most
        race_laps_most = None if race_laps is None else max(race_laps, most if most is not None else race_laps)
        # The damage measured: whether repairing it at the next stop pays (damagecost.py), asked once.
        self._damage_advice(snap, player, race_laps)
        if done and self._final is None:
            # The car has finished: from here the race numbers stay as they were at the line,
            # whatever the car does next (a slowing-down lap, a reset to the garage).
            self._final = {"laps": player.laps, "fuel_l": snap.fuel_l, "energy_pct": snap.energy_pct,
                           "early": self._stopped_early(snap, order[0])}
            self._note_chequered(snap, player)
        elif self._final is None and not snap.finished:
            self._racing_seen = True             # racing before the flag: a finish from here is one seen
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
            words = (f"Stopped after {laps_words(final['laps'])}. Fuel, energy and tyres are as the car stopped."
                     if final["early"] else
                     f"Finished: {laps_words(final['laps'])}. Fuel, energy and tyres are as the car crossed the line.")
            plan.update(laps_to_finish=0.0, fuel_to_finish_l=0.0, fuel_delta_l=fuel_l,
                        margin_laps=plan["laps_left"], status="finished", pit_in_laps=None,
                        stops_needed=None, fuel_to_add_l=None, advice=words)
        elif player.in_pit and plan["status"] in ("short", "tight"):
            # Standing in the pit box before the fuel goes in, the sums read "will not reach
            # the pits": true of the numbers, and no use to anyone.
            plan["advice"] = "In the pits."
        # The laps to the flag as they most likely are: the race length with no doubt in it
        # (racelength's plain forecast). The count the fuel goes by is held a lap up as soon as
        # the extra lap could be; the tyre warning (pitcalls) is said only when the tyres really
        # will reach the wear limit before the flag, so it goes by this one.
        likely = plan["laps_to_finish"]
        if (likely is not None and not final and race_laps is not None and laps_after
                and self.race_length.plain is not None):
            likely -= min(laps_after, max(0, race_laps - self.race_length.plain))
        plan["laps_to_finish_likely"] = likely
        self._likely_to_go = likely              # (_tyres_last_lap: the flag the tyres are judged to)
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
        # This update's tyre fade (_fade_ctx): for the plans' time on track, the cycle and the undercut.
        self._fctx = None if over else self._fade_ctx(player, order, fuel_rate or 0.0)
        race = dict(
            current_lap=player.laps + 1, lap_frac=player.lap_frac, laps_to_finish=plan["laps_to_finish"],
            fuel_l=fuel_l, fuel_per_lap=fuel_rate, capacity_l=snap.fuel_capacity_l,
            energy_pct=energy_pct, energy_per_lap=energy_rate,
            # Only the whole field slowed makes a stop cheap, not a local yellow (never in Le Mans
            # Ultimate: it has no full-course yellow), and only with the pits open: iRacing closes
            # them as its caution comes out, and a stop then is not allowed (model.pits_closed).
            yellow=fcy and not pits_closed(snap),
            tyre_tread=worst[1] if worst else None, tyre_rate=worst[2] if worst else None,
            tyre_threshold=self.tyres.threshold, tyre_sets_left=self.tyres.sets_left,
            tyre_change_tread=worn[1] if worn else None, tyre_change_rate=worn[2] if worn else None,
            assume=pit["assume"],
            fuel_ratio_lap=self._thirstiest_ratio() if ratio_mode else None,
            # The top of the menu as the game gives it, else as a practice data run read it.
            fuel_ratio_max=(snap.extra.get("fuel_ratio_max") or self._book_v("fuel_ratio_max", measured=False))
            if ratio_mode else None,
            crew=crew,                           # team races: driver swaps on the stops (None: one driver)
            # Damage: the repair the next stop has to make (0: none, or the damage is measured to cost
            # too little a lap to be worth it: _plan_repair_s), and after a hit the wear of the
            # fastest-wearing wheel for a new set (None: as usual).
            repair_s=self._plan_repair_s(),
            tyre_fresh_rate=fresh_rate,
            # What the plans lose on track as well as in the pits: the measured fade, fuel effect and
            # cold out-lap only (_plan_pace; None: nothing measured, the plans as before).
            pace=None if self._fctx is None else self._plan_pace(self._fctx, player),
        )
        plans = build_plans(**race) if not over else []
        # The lap-time crossover: weighed against the plans as they stand, and when it says change
        # tyres (now, or at the next stop) the plans are built again with the change in them. `race`
        # then carries it, so the locked plan and the undercut fit the same tyres.
        xo = None
        if not over:
            xo, plans = self._crossover(snap, player, order, ref_lap, race, plans)
        # The practice data run (data_run): fed and worked here, so the guide of this same update
        # follows its stop.
        self._run_tick(snap, player, lap_done, over, ref_lap, fuel_rate, energy_rate, pit)
        guide = self._guide(snap, player, plans, race, plan.get("limiting"), over, xo)
        if self._locked is not None and xo and guide and xo.get("call") == "box" \
                and (guide.get("stop_lap") is None or guide["stop_lap"] > race["current_lap"]):
            # A locked plan is the driver's: its countdown stays the one instruction (screen, voice and
            # the stop), and the lap times are said as news, "Wets quicker: locked plan stops lap 13",
            # with the "Box for wets" plan offered to lock instead (guide["alt"]). Never "box" twice.
            # (Only a plan the driver locked: a race plan that is followed with nothing locked gives
            # way to the call, as if there were no plan: _base_guide.)
            xo["call"] = None
            xo["locked_stop_lap"] = guide.get("stop_lap")
        self._walk = None
        self._car_cls = {c.id: c.cls for c in order}
        if not over:
            guide = self._add_rejoins(snap, order, player, ref_lap, pit["assume"], plans, guide)
        # The game's forecast for the race (Le Mans Ultimate's: weather.py), in a race only: each live
        # plan's stints it gives a chance of rain are marked ("Forecast rain 40% from lap 26, after the
        # lap 20 stop"), by laps of the race. A mark only: the plans, the calls and the crossover go by
        # the weather as it is. In practice and qualifying the race's forecast marks the race brief.
        forecast = _race_forecast(snap.extra.get("forecast"))
        if forecast and not over and snap.extra.get("session", 10) >= 10:
            mark_plans(plans, forecast, self._race_laps_now, player.laps)
        # What Claude is told of it (summary's "forecast"): how old the reading is (the reader's
        # seconds since it was read; None when the reader does not say) and, in a race, the race's laps.
        age = snap.extra.get("forecast_age_s")
        self._forecast_seen = None if not forecast else {
            "nodes": forecast, "age_s": _num(age),
            "race_laps": self._race_laps_now if snap.extra.get("session", 10) >= 10 else None}
        self._shown_plans = plans
        # Read before "practice": a session the car book has just been seen to hold is practice data
        # stored (_sessions_state), so the two never disagree in one update.
        sessions = self._sessions_state(snap, player)

        state = {
            "session": {
                "elapsed_s": round(snap.elapsed_s, 1), "time_left_s": round(snap.time_left_s, 1),
                "flag": snap.flag, "yellow_sectors": snap.yellow_sectors, "finished": snap.finished,
                # A full-course yellow is on (True or False), or None in a game that has none (Le Mans
                # Ultimate, the simulator): the pages then never say "Full course yellow", whatever
                # the sector lights show; they do not guess it from the flag (model.py).
                "full_course_yellow": fcy if has_full_course_yellow(snap) else None,
                # The pits closed under the caution (model.pits_closed: iRacing's PitsOpen false with
                # the caution out): True or False where the game gives both, else None. The screens
                # say "Pits closed"; the pit calls hold their box calls (pitcalls.py).
                "pits_closed": pits_closed(snap) if has_full_course_yellow(snap)
                and isinstance(snap.extra.get("pits_open"), bool) else None,
                "track": snap.track_name,
                # A race (not practice, qualifying or warm-up). A source that does not say is the simulator's race.
                "race": snap.extra.get("session", 10) >= 10,
                # ... and which it is, in a word for the header: "Practice", "Qualifying", "Warm-up",
                # "Race" or "Test day" (model.session_kind).
                "kind": session_kind(snap.extra),
                # The driver in the car (True), at the monitor or in the garage screen (False: the
                # driving calls stop, the garage's go on), or None when the game does not say; and
                # why the car is not driven live by the player now ("monitor", "ai"; iRacing's "replay",
                # "team-mate", "not in car", which Main shows: model.not_driven, NOT_IN_CAR).
                "in_car": snap.extra.get("in_realtime") if isinstance(snap.extra.get("in_realtime"), bool) else None,
                "not_driven": away,
            },
            "player": {
                # Once finished, "lap" is the number of laps completed (there is no lap in
                # progress any more); `laps_done` and `finished` say so outright.
                "id": player.id, "lap": final["laps"] if final else player.laps + 1,
                "laps_done": final["laps"] if final else player.laps, "finished": bool(final),
                "stopped_early": bool(final and final["early"]),      # out of the race, not over the line
                "race_laps": race_laps, "place": player.place,
                # The most laps the race can still run, for the quiet end of a race (radio.end_laps).
                "race_laps_most": race_laps_most,
                "class_place": me["class_place"], "cls": player.cls, "in_pit": player.in_pit,
                "fuel_l": round(fuel_l, 1), "fuel_capacity_l": snap.fuel_capacity_l,
                "energy_pct": None if energy_pct is None else round(energy_pct, 1),
                "fuel_per_lap": _r(fuel_rate, 2), "fuel_last_lap": _r(self.fuel.last_lap_used, 2),
                "energy_per_lap": _r(energy_rate, 2),
                "burn_provisional": self.fuel.provisional, "burn_laps": len(self.fuel.samples),
                # Where the burn rate comes from: "laps" (this session), "book" (a practice data run
                # for this car here: state["practice"]), "history" (earlier sessions in these
                # conditions), the last two until this session has a whole lap of its own; or None.
                "burn_from": burn_from,
                "avg_lap_s": _r(ref_lap, 3), "avg_lap_from": ref_from,
                "last_lap_s": _r(player.last_lap_s, 3), "best_lap_s": _r(player.best_lap_s, 3),
                # The player's best valid time in each sector this session (sectors.py).
                "best_sectors": [_r(b, 3) for b in self.sectors.best],
                **{k: _r(v, 2) if isinstance(v, float) else v for k, v in plan.items()},
            },
            # The latest sector best beaten this session, for the spoken call: {sector, time_s, lap, at_s}.
            "fastest_sector": None if self.sectors.last_new is None else dict(self.sectors.last_new),
            # The player has just crossed the line to finish a race: {"id", "age_s"} for CHEQUERED_SHOW_S,
            # then None (_chequered_state). The Main and Pit screens play the flag once for each id.
            "chequered": self._chequered_state(),
            "tyres": self.tyres.state(),
            # The player's latest hit while it still describes the car (hits.py), and the damage and
            # its repair time (None when the game says nothing about damage).
            "incident": incident,
            "damage": self._damage,
            # The car's condition as Le Mans Ultimate's RepairAndRefuel screen gives it ({"aero",
            # "suspension": FL FR RL RR, "brakes": FL FR RL RR}, each None when not given): the game's
            # own figures, scale not known, shown on the Pit screen as they come. None when not read.
            "condition": _condition(snap.extra.get("condition")),
            "tyre_compound": snap.tyre_compound,
            "rivals": self._rivals,
            "cars": rows,
            # The race pace of the player's class (racepace.class_pace): the fastest recent race pace
            # among the other class cars, the player's, how far off it the player is, the class leader's;
            # in a race only, None until the player and another class car have one. The radio's lap call
            # may say it ("Class pace: you're 0.3 off the fastest.").
            "class_pace": racepace.class_pace(rows, player.id) if is_race else None,
            "incidents": self.detector.incidents[-12:],
            "incident_count": len(self.detector.incidents),
            "hot_spots": self.detector.hot_spots()[:3],
            # Penalties (penalties.py): what is still to serve and every one this session; None when the
            # game does not say (the simulator, unless told to give one).
            "penalty": self.penalties.state(player.laps + 1),
            # iRacing's furled black flag (penalties.SlowDownWatch): {"on", "n", "done", "since_s"}, a
            # slow-down warning (never a penalty to serve, never a box call); None when the game does not say.
            "slow_down": self.slow_down.state(),
            # Track limits points (limits.py): {"known", "points", "limit", "steps", "steps_per_point",
            # "steps_per_penalty", "left", "level", "next_penalty", "over"}; known false when the game
            # does not say (iRacing, the simulator) or its figures make no sense (limits off).
            "track_limits": self.limits.state(),
            # The pit limiter (limiter.py): {"available", "on", "live", "near_pits", "in_pit", "speed_kph",
            # "show"}: Main shows it while "show" (in the pit lane, a car with one, driven live), and the
            # pit calls remind the driver at the pit entry and exit. None when the game gives none.
            "limiter": limiter_state(snap.extra.get("limiter"), player.in_pit, player.speed_kph),
            # Local yellows ahead (yellows.py): {"sector", "lit", "ahead", "lap", "slow", "watch"}: the sector
            # the car is in (the game's own sector number, extra["player_sector"], else the lap's sector
            # times), the sectors lit, those the car is in or comes to next; the calls say a sector
            # ahead once on its way up ("Yellow in sector two."), only where every yellow is local (Le Mans
            # Ultimate, the simulator). News only: never a reason to pit. None when the game gives no flags.
            "yellow_ahead": yellow_state(snap.yellow_sectors, player.cur_sectors, player.laps, player.in_pit,
                                         player.speed_kph, local_only=not has_full_course_yellow(snap),
                                         live=not away, racing=not snap.extra.get("no_racing"),
                                         game_sector=snap.extra.get("player_sector")),
            # Stopped or slow cars on the road ahead (hazards.py): {"watch", "quiet", "cars", "usual_from"}:
            # each car within 400 m ahead stopped or much slower than the speed normally done at its spot,
            # nearest first, with its side and whether it is off the track; "due" when the pit calls say it
            # ("Stopped car ahead, on the left."). Never a car in the pit lane, never in Lone Qualify.
            "car_ahead": ahead,
            # iRacing's yellow ahead (yellows.CarsOffAhead): {"watch", "quiet", "cars"}: the other cars off
            # the track and slow (CarIdxTrackSurface OffTrack) for a second, each with its distance ahead,
            # sector and "due" (400 to 1000 m ahead) when the pit calls say it ("Yellow in sector two, car
            # off the track."). None in a game without full-course cautions (Le Mans Ultimate, the simulator).
            "off_ahead": off_ahead,
            "plans": plans,
            # The game's forecast for the race (weather.forecast_view: {"from": "game", "points",
            # "peak", "text", "line"}), in any session; None when the game gives none (iRacing, the
            # simulator, Le Mans Ultimate before it answers).
            "forecast": forecast_view(forecast),
            # What the plans are ranked on beyond their stops: the measured fade, fuel effect and cold
            # out-lap (_plan_pace, plans.build_plans' `pace`); None when none is measured.
            "plan_pace": race.get("pace"),
            # The pit window for the next stop (plans.py pit_window): {"from", "to", "stops"}, or None.
            "pit_window": next((p.get("window") for p in plans if p.get("key") == "long"), None),
            "guide": guide,
            # The race plan the engineer was given and how it stands (set_baseline, _baseline_state);
            # None with no plan.
            "baseline": self._baseline_state(snap),
            # The practice data run (data_run; datarun.py): where it is, what to set in the garage,
            # its one stop and what it has measured so far; None when no run is on. And its lines
            # for the voice, each said once (pitcalls.datarun_calls); None before any run.
            "data_run": self._run_state(),
            "data_run_calls": self._run_calls_state(),
            # The practice data behind the figures (_practice_state): the car book's entry for this
            # car here, and "required" when no practice data is stored for it at all.
            "practice": self._practice_state(snap, player),
            # The practice sessions (kinds of data run: "60" light start, "90" full start, both needed)
            # the car book has completed for this session's car at this track on this kind of tyre:
            # {"track", "car", "car_known", "kind", "sessions": {"60": "YYYY-MM-DD" or None, "90": ...},
            # "missing": the ones still to do, "both_done"}; None when the car or track is not known
            # or there is no car book.
            "data_run_sessions": sessions,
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
            base = state["baseline"] or {}
            # (A data run that is on is quiet from the garage to the end of its second stint, with
            # its stop planned or not: the run's own stop is the plan. Not one turned on out on the
            # track, until the car comes in: _run_live.)
            run_on = self._run_live(player) is not None
            quiet = run_on or base.get("status") == "following" or (base.get("key") == "datarun"
                                                                    and base.get("status") == "waiting")
            if quiet:
                # A race plan is followed (or a data run is on): the choice among the plans is made,
                # so the plan picker is not asked to make it, and a re-check waiting to be sent is not sent later.
                drop = getattr(self.strategist, "drop_pending", None)
                if drop is not None:
                    drop()
            else:
                self.strategist.maybe_ask(self.summary(state), plans, self._trigger)
        state["call"] = self.strategist.current(plans)
        if not over and quiet and state["call"].get("source") == "calculated" \
                and getattr(self.strategist, "available", False) \
                and getattr(self.strategist, "state", None) in ("ready", "no_key"):
            # (Not the link's own "waiting" note: no answer is on its way.)
            state["call"]["note"] = "Not asked while the " + (
                "data run is on" if run_on or base.get("key") == "datarun" else "race plan is followed")
        state["claude_status"] = self.strategist.status
        state["next_stop"] = next_stop(state)
        down = [] if over else (state["tyres"] or {}).get("punctured") or []
        punct = [] if player.in_pit else down
        # A wheel or the bodywork off (lostparts.py, in state["damage"]): major damage, a stop to repair it.
        lost_dmg = None if over or not (self._damage or {}).get("major") else self._damage
        lost_now = None if player.in_pit else lost_dmg
        if punct:
            # A puncture: the stop is this lap, whatever the plan said, with at least that tyre new.
            self._puncture_stop(state["next_stop"], race, punct, player)
        if lost_now:
            # A part off: the stop is this lap too, and it repairs the car (with a puncture, the same stop).
            self._lost_stop(state["next_stop"], race, lost_now, player)
        if (punct or lost_now) and state["guide"]:
            # A locked plan's countdown on Main is the same stop: never "Box in 24 laps" beside it.
            state["guide"] = self._puncture_guide(state["guide"], state["next_stop"])
        if down and not punct:
            # In the pits with the tyre still down: "This stop" fits it (never "Keep These Tyres").
            state["guide"] = self._puncture_pit(state["next_stop"], state["guide"], down)
        if lost_dmg and not lost_now:
            # In the pits with the part still off: "This stop" repairs it.
            state["guide"] = self._lost_pit(state["next_stop"], state["guide"], lost_dmg)
        if not over and not lost_dmg:
            # The damage measured on the track: the next stop repairs it or not, as Bernie said
            # (damagecost.py). Said in the box calls ("Repair the damage." / "No repair.").
            self._advice_take(state["next_stop"])
        if not over:
            self._game_take(state["next_stop"], player, pit["assume"])
            self._plan_fill(state["next_stop"], snap, player, pit["assume"])
            self._note_predictions(state["next_stop"], player, snap)
        # What the stop takes as said and shown ("Energy 100% · Ratio 0.82 · 82 L", "All New Mediums"),
        # and Main's stop box: from 5 laps before the stop until the car leaves the pits (pitcalls.py).
        ns = state["next_stop"]
        ns["setup"] = stop_setup(ns.get("take"), tyre_name(state))
        ns["countdown"] = self._stop_box.update(state)
        state["player"].update(self._fuel_ratio(snap, ratio_mode, state["next_stop"]["take"], over))
        # A car without virtual energy: the pit menu's FUEL item as set against what the next stop needs
        # (menufuel.py: the Main page, the Pit screen's warning and "Pit menu fuel too low. Set 52 litres,
        # 5 laps."). Checked out on the track with a stop to come; in the pits only the setting is given.
        ns = state["next_stop"]
        state["player"].update(menufuel.menu_fuel_state(
            snap.extra.get("pit_menu_fuel"), ns.get("take"), fuel_l=fuel_l, fuel_per_lap=fuel_rate,
            capacity_l=snap.fuel_capacity_l,
            to_stop_laps=menufuel.laps_to_stop(ns.get("lap"), player.laps + 1, player.lap_frac),
            has_energy=energy_pct is not None or snap.extra.get("energy_target_set_pct") is not None,
            checked=not over and not player.in_pit and ns.get("laps_until") is not None))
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
                # A wheel or the bodywork off (lostparts.py): the stop's record says so, and no repair
                # rate a dent is learnt from it (_learn_repair, stoptime.log_repair_rates).
                "lost_part": bool(dmg.get("major")),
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
        # How the stops worked out against a class rival (pitcycle.py), for the radio to say once.
        state["pit_cycle"] = self._pit_cycle_tick(snap, player, order, ref_lap, state, over, fcy, is_race)
        # Catch or defend at the end (endgap.py): the gap to the class cars either side projected to the flag.
        state["end_gap"] = self._end_gap_tick(snap, player, order, state, lap_done, over, fcy, is_race)
        # The headline follows the pit screen's big call, in the same order (pit.html drawCall).
        if final:
            state["call"]["headline"] = f"{'Stopped' if final['early'] else 'Finished'}: {laps_words(final['laps'])}."
        elif over:
            state["call"]["headline"] = "Chequered flag. Finish this lap."
        elif player.in_pit and not plans:        # no fuel in yet, so nothing to plan from: not "need one clean lap"
            state["call"]["headline"] = "In the pits."
        elif lost_now:
            # A wheel or the bodywork off: the stop is this lap and repairs it (_lost_stop), as the voice says.
            state["call"]["headline"] = f"Box this lap: {lost_text(lost_now['lost_wheels'], lost_now['lost_bodywork'])}."
        elif punct:
            # A puncture: the stop is this lap (_puncture_stop), and the voice says the same.
            state["call"]["headline"] = f"Box this lap: puncture, {' and '.join(WHEEL_WORDS[w] for w in punct)}."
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
        # The rain check (claudecheck.py): Claude re-checks the race plan followed while it is wet.
        try:
            state["rain_check"] = self._rain_tick(state, player, race, over)
        except Exception:                          # noqa: BLE001 - Claude's check never stops an update
            traceback.print_exc()
            state["rain_check"] = None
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
               limiting: str | None, over: bool = False, xo: dict | None = None) -> dict | None:
        """Countdown and pit instruction for the plan the driver locked, re-worked every update. With
        nothing locked, the same for the race plan the engineer was given (set_baseline, _base_guide).
        `xo`: the lap-time crossover's call of this update (a race plan nobody locked gives way to
        its "Box for wets")."""
        if self._base_in is not None:              # a race plan handed over, or taken away
            (given,), self._base_in = self._base_in, None
            self._base_give(given)
            self._run_base = False                 # (not the data run's own: it gives its plan again, _run_base_sync)
        if over:
            self._locked = self.orders = self._select = self._last_guide = self._locked_cost = None
            self._base_cost = self._rain_take = None
            if self._baseline is not None:
                self._baseline.update(status="done", drift=None)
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
        left = self._was_in_pit and not player.in_pit
        if left:
            self._left_pit = True                  # dealt with below, once there are numbers to do it with
        self._was_in_pit = player.in_pit
        base = self._base_on(snap)
        if base is not None:
            self._base_wet_start(base, race)
        if base is None or base["key"] != "raceplan" or self._locked is not None:
            self._base_cost = None                 # (Ask Bernie compares with the race plan only while it is followed)
        # A practice data run that is on: its one stop is the plan, and the run itself says when that
        # stop is made, moved or given up (datarun.DataRun; _run_tick keeps the plan as the run has it).
        run = self._run_live(player)
        mine = run is not None and base is not None and base["key"] == "datarun"
        if base is not None and not mine:
            self._base_pit(base, snap, player, race["current_lap"], entered, left)
        lk = self._locked
        if lk is None and run is not None:         # nothing locked: the data run is the plan
            self._locked_cost = None
            self._left_pit = False
            return self._run_guide(base if mine else None, snap, player, race, entered, left)
        if lk is None and base is not None:        # nothing locked: the race plan is the plan
            self._locked_cost = None
            self._left_pit = False
            return self._base_guide(base, snap, player, plans, race, limiting, entered, left, xo)
        if lk is None:
            self.orders = self._pit_take = self._last_take = self._last_until = self._last_guide = None
            self._locked_cost = None
            self._left_pit = False
            return None
        if base is not None:
            base.update(status="suspended", drift=None)   # the driver's own choice comes first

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

    # -- the race plan (set_baseline) ---------------------------------------
    def _base_on(self, snap: Snapshot) -> dict | None:
        """The race plan while it is this session's to follow: the plan picked for a race only in a
        race, the practice data run's only in a session that is not one. None with no plan, with one
        for the other kind of session, and once it is done with."""
        b = self._baseline
        if b is None or b["status"] == "done":
            return None
        return b if (snap.extra.get("session", 10) >= 10) == (b["key"] == "raceplan") else None

    def _base_wet_start(self, b: dict, race: dict) -> None:
        """Whether the race plan, made dry (its "kind"), starts on a wet track: 10 % wet or more
        (weather.TRACK_WET_FROM) as the race's first lap is run. Decided once, at the first reading
        of the track on lap 1; a plan taken up later in the race does not start wet. The plan is
        followed all the same, and its stops are re-worked as the laps come in (pitcalls says so
        once: "Race plan was made dry. Stops will be re-worked as it goes.")."""
        if b["key"] != "raceplan" or b.get("wet_start") is not None:
            return
        if race["current_lap"] > 1:
            b["wet_start"] = False
            return
        w = self.weather.now
        if w is None or w.wetness is None:
            return
        b["wet_start"] = b.get("kind") == "dry" and w.wetness >= TRACK_WET_FROM

    def _base_other_kind(self, b: dict) -> str | None:
        """The kind of tyre on the car ("inter", "wet" or "dry") when it is not the kind the race plan
        was made for (its "kind"; a plan that does not say was made dry); else None."""
        kind = b.get("kind") or "dry"
        cat = self.compounds.player_cat
        if cat not in ("dry", "inter", "wet") or (cat == "dry") == (kind == "dry"):
            return None
        return cat

    def _kind_burn_laps(self, cat: str) -> bool:
        """This session has a counted lap of fuel burn on this kind of tyre."""
        return bool((self._burn_by_cat.get(cat) or {}).get("fuel"))

    def _base_kind_moved(self, b: dict) -> bool:
        """The weather has moved the race off the plan's conditions: a rain shower has begun this
        session, or the car is on another kind of tyre than the plan was made for (its "kind"; a
        plan that does not say was made dry: _base_other_kind)."""
        return bool(self.weather.episodes.get("rain", 0)) or self._base_other_kind(b) is not None

    def _base_pit(self, b: dict, snap: Snapshot, player: CarSnap, lap: int, entered: bool, left: bool) -> None:
        """A visit to the pit lane against the race plan, followed or not (a plan locked meanwhile):
        a visit the car was serviced in (fuel or energy went in, or a new set went on) is the plan's
        next stop made, on its lap or before it, with any stop whose lap the visit had passed. A
        drive-through makes none, nor a car first seen in its box or the garage. The stop is taken
        off as the car leaves the pit lane: in its box on the stop's lap it is still at that stop,
        whichever side of the line the box is."""
        if entered:
            b["pit"] = None if player.id in self._pit_unseen else {
                "lap": lap, "fuel": snap.fuel_l, "energy": snap.energy_pct, "sets": self.tyres.sets_used}
        elif left and b["pit"]:
            p, b["pit"] = b["pit"], None
            served = snap.fuel_l > p["fuel"] + BASELINE_SERVED or self.tyres.sets_used > p["sets"] or (
                snap.energy_pct is not None and p["energy"] is not None
                and snap.energy_pct > p["energy"] + BASELINE_SERVED)
            ts, b["tyre_stop"] = b["tyre_stop"], None
            before = list(b["stop_laps"])
            if served and b["stop_laps"]:
                made = max(1, sum(1 for n in b["stop_laps"] if n <= p["lap"]))
                del b["stop_laps"][:made], b["new_tyres"][:made]
            if served:
                # A stop made: the plan as it was before is behind, and so is what was held against it
                # (and the stops Claude's rain check gave are the engine's to re-work from here).
                b.update(was=None, spare=None, back=None, drift=None, by_claude=False)
                if ts is not None and ts["lap"] == p["lap"]:
                    # The stop was the crossover's ("Box for wets"), not one of the plan's on its lap:
                    # the plan is spread again from here, and says so once (_base_guide).
                    b["again"] = {"why": f"Stopped for {ts['word']} on lap {ts['lap']}.", "from": ts["from"] or before}
        if left:
            # Back on the track: the plan is looked at afresh (and a call for the other tyres
            # before the stop is behind: nothing to take back).
            b.update(at_lap=None, hold=None, called=None, xo_next=None, xo_back=None)

    def _base_guide(self, b: dict, snap: Snapshot, player: CarSnap, plans: list[dict], race: dict,
                    limiting: str | None, entered: bool, left: bool, xo: dict | None = None) -> dict | None:
        """The guide for the race plan (nothing locked): the countdown and pit instruction a locked
        plan gets, from plans.fixed_plan with the plan's stops still ahead, their tyre choices and
        the live race numbers, so every fill and ratio is worked out now and the next planned lap is
        kept after each stop. None while the plan waits (the data run's plan gives a guide with no
        stop instead: the practice plans stay quiet while it is on).

        A race in which nothing happens follows the plan as given. The rules that keep it so:

        - The plan fits while fixed_plan takes it with the margin every fill carries, or with less
          of it, down to none (BASELINE_MARGINS): a shortfall the margin covers changes nothing.
        - A race that runs a lap or two longer than the plan was made for fits it: every spread
          has room for raceplan.EXTRA_LAPS laps more in its last stint. Each fill is worked out on
          the race as it reads, so the last one reaches the real finish, and the others are sized
          for the stint to the next stop as ever.
        - A race run to the clock reads long (its length is counted at racing pace, without the
          time the stops still to come will cost, and with a lap of caution): there the plan also
          fits when it fits the race BASELINE_CLOCK_LAPS shorter than it reads, less the time of
          each of its stops still to come (_stops_laps; without that a short-first plan for a
          race that ran two laps long was spread again on lap 3), and a re-spread is
          made for that race and the race as it reads, both. With no stop left and the finish out
          of reach only as the race reads, nothing is done until the car's last chance to stop is
          this lap or the next.
        - A plan that does not fit even so is spread again over what is left of the race, in its own
          shape (raceplan.respread, with the driver's tyre choices and, with a stop still to make,
          room for raceplan.EXTRA_LAPS laps more, whatever the race), and `changed` says so. Not
          on a few seconds of a reading: the burn figure changes once a lap, so the plan is spread
          again at the first moment of a lap, when it has not fitted since some point of an
          earlier lap (and for BASELINE_HOLD_S). Only a car
          that reads as unable to go past the end of this lap is not kept waiting for the line
          (_base_urgent: BASELINE_HOLD_S then). A stop that was missed spreads it again at once.
          Until then the plan is shown as far as it goes (the same stops, the race a lap or two
          shorter), so the countdown stays live.
        - When that cannot be done either (for BASELINE_DROP_S; at once after a missed stop) the
          plan is let go (status "done", with its note) and the engineer's own plans take over.
        - A plan is spread again or let go only on a burn figure of this session's own (a lap
          counted): until then one that does not fit waits.
        - A stop that was added is taken back when the plan as it was fits again (for
          BASELINE_DROP_S, and at the first moment of a lap) before any stop is made, and is not
          added again unless the plan is further from fitting than it was then (BASELINE_GROW of
          the burn: _base_short) or the car cannot wait.
        - A plan that was spread again and has more stops than the live numbers need is spread
          again to the fewest, at the first moment of a lap.
        - On a lap whose stop has been shown as "box this lap" the plan is not changed: the stop is
          made, and the plan is looked at again after it. What that stop takes is held as first
          shown unless it changes by more than it is said to (_same_take), and not at all from
          BASELINE_FREEZE_FRAC of the lap: the fill called is the fill taken.
        - The lap-time crossover's "Box for wets" (`xo`) comes before a plan nobody locked: the
          stop is this lap, as with no plan, and after it the plan is spread again from there.

        Kept in `b` beside the plan: "drift" {"t", "lap"} (since when it has not fitted), "was" (the
        plan before a stop was added, with how far it was from fitting), "spare" (since when that
        one fits again), "back" (how far from fitting the plan was when a stop that has been taken
        back was added), "spread" (its laps are a re-spread's), "at_lap" (the lap last worked on
        the track), "called" (the lap whose stop has been shown), "hold" (that stop's take as
        held), "tyre_stop" and "again" (the crossover's stop, and the re-spread due after it)."""
        lap, now = race["current_lap"], snap.elapsed_s
        self._base_at = (snap, player)             # (for _base_spread: the other kind's figures)
        silent = b["status"] == "waiting"          # taken up now: stops whose lap has gone are behind
        back = b["status"] == "suspended"
        if back:                                   # unlocked: back to the plan, from where the race is now
            self.orders = self._pit_take = self._last_take = self._last_until = self._last_guide = None
            self._alt_seen = None
            b.update(status="following" if b.get("followed") else "waiting", at_lap=None, hold=None, called=None)
        if left:                                   # stop done: the countdown to the next planned one
            self._pit_take = self._last_take = self._last_until = None
        name = f"Race plan: {b['name']}" if b["key"] == "raceplan" else b["name"]
        out = {"key": b["key"], "name": name, "phase": "run", "headline": "", "sub": "",
               "stop_lap": None, "laps_until": None, "take": None, "then": [], "stops": [], "stop_count": 0,
               "tyre_risk": None, "warning": None, "alt": None, "drivers": None, "drivers_note": None, "save": None}
        laps, tyres = b["stop_laps"], b["new_tyres"]

        # A race run to the clock reads long: its length is counted at racing pace, without the time
        # the stops still to come will cost (and with a lap of caution: racelength.py). So there the
        # plan is taken to fit when it fits the race one lap shorter than it reads, and shorter
        # again by the time of each of its stops still to come (_stops_laps).
        slack = BASELINE_CLOCK_LAPS if self._clock_race(snap) else 0.0

        def worked(stop_laps: list[int], new_tyres: list, shorter: float | None = None) -> dict | None:
            """plans.fixed_plan for these stops from the live numbers, with the margin every fill
            carries and, where it does not fit with it, with less (BASELINE_MARGINS); then, in a
            race run to the clock, the same for the race a lap shorter than it reads, less the
            time of each stop still to come. `shorter`: the race taken exactly this many laps
            shorter (0: as it reads, and no shorter).

            In a race run to the clock with a stop after the next one still to come, the race a lap
            shorter is tried at the full margin before the margin is cut on the race as it reads:
            the next fill is then for the stint to a stop, which the race's length does not change,
            and a margin cut for a race that only reads long would be cut on that fill too (a car
            reached its next stop with 0.12 lap in hand that way). The last fill, made with no stop
            after it, still takes the race as it reads, with less margin, first."""
            ahead = [n for n in stop_laps if n >= lap]
            clock = slack + self._stops_laps(race, ahead) if slack else 0.0
            if shorter is not None:
                tries = [(shorter, margin) for margin in BASELINE_MARGINS]
            elif not slack:
                tries = [(0.0, margin) for margin in BASELINE_MARGINS]
            elif len(ahead) > 1:
                full = BASELINE_MARGINS[0]
                tries = [(0.0, full), (clock, full)] + [(less, margin) for less in (0.0, clock)
                                                        for margin in BASELINE_MARGINS[1:]]
            else:
                tries = [(less, margin) for less in (0.0, clock) for margin in BASELINE_MARGINS]
            # A stop for some corners only is made as the plan has it, each wheel followed through it
            # (_base_wheels); on another kind of tyre than the plan's every stop is all four.
            new_tyres, wheels = self._base_wheels(b, new_tyres)
            sets_left = self._base_sets_left(race, new_tyres)
            for less, margin in tries:
                numbers = dict(race, margin_laps=margin, tyre_sets_left=sets_left)
                if less and race["laps_to_finish"] is not None:
                    numbers["laps_to_finish"] = race["laps_to_finish"] - less
                # (made_now: a stop at the end of this lap is to be made, so it is taken while the
                # car reaches the pits at all, and its fill is sized from what it will have left.)
                got = fixed_plan(stop_laps=stop_laps, new_tyres=new_tyres, key=b["key"], name=name,
                                 made_now=True, **wheels, **numbers)
                if got is not None:
                    return got
            return None

        if player.in_pit:
            if b["status"] != "following":
                return self._base_idle(b, out)
            if self._pit_take is None or entered:
                on_plan = self._last_take is not None and self._last_until is not None and self._last_until <= 0
                early = None
                if not on_plan:                    # in before the planned lap: this stop in its place
                    rest = [(n, t) for n, t in zip(laps[1:], tyres[1:]) if n > lap]
                    first = tyres[0] if tyres else None
                    early = worked([lap] + [n for n, _ in rest], [first] + [t for _, t in rest]) \
                        or follow_plan(stop_lap=lap, fresh_tyres=bool(first), **race)
                self._pit_take = self._last_take if on_plan else (
                    early["stops"][0] if early and early["stops"] else self._last_take)
            out.update(phase="pit", headline="In the pits", sub="This stop:", take=self._pit_take, stop_lap=None)
            self.orders = {"stop_lap": lap, "take": self._pit_take, "fuel_target": None}
            self._last_guide = None                # what was shown before the stop is spent
            return out
        if not race["fuel_per_lap"] or race["laps_to_finish"] is None:
            # No burn figure or race length yet (the first lap): the plan is kept, and waits. Only
            # a planned stop at the end of this very lap is not left to wait for figures that come
            # too late for it: it is worked on the plan's own figures (_base_stand_in).
            stand_in = self._base_stand_in(b, snap, race, lap) if laps and laps[0] == lap else None
            if stand_in is None:
                return self._base_idle(b, out)
            race = stand_in

        why = None
        if laps and laps[0] < lap:
            entry = self.lanes.entry_frac()[0] if self.lanes is not None else stoptime.ENTRY_FRAC_DEFAULT
            go = to_entry(laps[0], lap, race["lap_frac"], entry)
            if silent:
                behind = sum(1 for n in laps if n < lap)
                del laps[:behind], tyres[:behind]
            elif go is not None and go >= 0.0:
                return self._base_idle(b, out)     # over the line, the pit entry still ahead: at that stop
            else:
                why = f"Lap {laps[0]} went by with another plan locked." if back else \
                    f"Missed the stop planned for lap {laps[0]}."
                self._last_guide = self.orders = None      # (it said box this lap: not on the lap after)
        # The first moment of a lap on the track (or of being back on it: after a stop, after a lock):
        # when a change that can wait is made, so it is made on a whole lap's burn figure and before
        # anything is said about the lap. Not on a lap whose stop has been shown: that stop is made.
        fresh = b["at_lap"] != lap
        b["at_lap"] = lap
        if b["called"] != lap:
            b["called"] = b["hold"] = None
        steady = b["called"] == lap
        own = bool(self.fuel.samples and (race["energy_pct"] is None or self.energy.samples))
        timed = b["timed"] or self._clock_race(snap)

        def fits(stop_laps: list[int], new_tyres: list) -> dict | None:
            """`worked`, for a plan the car is to go on with. With no stop in it, the finish out of
            reach as the race reads (in reach only if it is a lap shorter), and the car's last
            chance to stop this lap or the next, it does not fit: that is not left to chance."""
            got = worked(stop_laps, new_tyres)
            if got is not None and not stop_laps and slack and own and worked(stop_laps, new_tyres, 0.0) is None \
                    and self._base_urgent(race, lap, 1):
                return None
            return got

        def let_go() -> None:
            b.update(status="done", drift=None, note=BASELINE_OFF[b["key"]])
            self.orders = self._pit_take = self._last_take = self._last_until = self._last_guide = None
            self._alt_seen = None

        def take_up(got: dict, reason: str, old: list[int] | None = None, tyres_too: bool = False) -> dict:
            """The plan's laps and tyre choices replaced by a re-spread's (`got`: _base_spread), and
            `changed` saying so when the laps are not the ones the driver had (`old`: else the
            plan's as they were), or with `tyres_too` when only the tyres at its stops changed."""
            old = list(laps) if old is None else list(old)
            old_tyres = list(tyres)
            laps[:], tyres[:] = got["laps"], got["tyres"]
            b.update(spread=True, drift=None, by_claude=False)
            if list(laps) != old or (tyres_too and list(tyres) != old_tyres):
                self._base_changes += 1
                b["changed"] = {"n": self._base_changes, "at_lap": lap, "why": reason, "from": old, "to": list(laps)}
            return got["live"]

        b["tyre_stop"] = None                      # (set again below while the crossover says box)
        again, b["again"] = b["again"], None
        if again is not None and why is None and not silent:
            # The stop just made was the crossover's, not one of the plan's on its lap: the plan is
            # spread again from where the race is, and when that cannot be done the stops it has
            # left are kept if they fit, else it is let go.
            got = self._base_spread(b, race, worked, timed, slack) if own else None
            if got is None and worked(laps, tyres) is None:
                let_go()
                return None
            live = take_up(got or {"laps": list(laps), "tyres": list(tyres), "live": worked(laps, tyres)},
                           again["why"], again["from"])
        else:
            live = None if why else fits(laps, tyres)
        was = b["was"]
        if was is not None and (why or (was["laps"] and was["laps"][0] < lap)):
            b.update(was=None, spare=None)         # a stop missed, or the plan as it was has had its lap
        elif was is not None:
            # A stop was added when the plan stopped fitting, and none has been made since. When the
            # plan as it was fits again, and has for BASELINE_DROP_S, it is put back at the first
            # moment of a lap and the added stop is not made (whether or not the plan with the stop
            # in it still fits: a race back to its length can end before that stop's lap). How far
            # it was from fitting when the stop was added is kept: the stop is not added again for
            # less (see below).
            as_it_was = fits(was["laps"], was["tyres"])
            if as_it_was is None:
                b["spare"] = None
            else:
                if b["spare"] is None:
                    b["spare"] = now
                if fresh and not steady and now - b["spare"] >= BASELINE_DROP_S:
                    if list(laps) != list(was["laps"]):
                        self._base_changes += 1
                        b["changed"] = {"n": self._base_changes, "at_lap": lap, "from": list(laps),
                                        "to": list(was["laps"]),
                                        "why": "The stop that was added is not needed after all."}
                    laps[:], tyres[:] = was["laps"], was["tyres"]
                    b.update(was=None, spare=None, back=was["short"], spread=was["spread"], drift=None)
                    live = as_it_was
        if live is not None and fresh and not steady and own and (b["spread"] or self._base_kind_moved(b)) \
                and laps and not (b["was"] is not None and b["spare"] is not None) and not b.get("by_claude"):
            # A plan that was spread again, with a stop still to make: when the live numbers need
            # fewer stops than it has, it is spread again to the fewest. (A re-spread counts its
            # stops with more in hand than the plan needs to go on fitting, so this does not go
            # back and forth. Not while the plan as it was is on its way back: see above.) So is a
            # plan as saved once the weather has moved the race off the conditions it was made in
            # (a shower has begun, or the car is on the other kind of tyre: _base_kind_moved):
            # slower wet laps cut a race run to the clock short, and a stop can go.
            got = self._base_spread(b, race, worked, timed, slack)
            # (Never a stop the tyres on the car need: one added for them stays while they need it.)
            if got is not None and len(got["laps"]) < len(laps) and self._tyres_last_lap(race, got["live"]) is None:
                if b["was"] is not None:           # (an added stop goes this way too: not added again for less)
                    b.update(was=None, spare=None, back=b["was"]["short"])
                live = take_up(got, "Fewer stops are needed now.")
        # Claude's rain check (claudecheck.RainCheck), taken in at the last update (_rain_tick): its
        # stops are worked out here like any other plan, from the live numbers, and taken up only when
        # the engine can drive them (_rain_apply). While they are the plan, a stop is not taken off
        # again for "Fewer stops" (above) until the next stop is made or the plan changes otherwise.
        rain, self._rain_take = self._rain_take, None
        if rain is not None:
            live = self._rain_apply(rain, b, lap, live, steady, why, worked, take_up, race)
        # The tyres on the car will not reach the plan's next tyre stop (or the flag) inside the wear
        # limit, at the wear this set has measured as the laps come in (wets kept on a drying track
        # wear fast): the plan is changed so they do, rather than only warning. The latest stop by
        # then takes new tyres, else the next stop comes forward to the last lap they reach, else a
        # stop is added there (_base_tyre_stop). What it fits is new tyres of the kind on the car,
        # or the other kind when the crossover says so (`race` carries the change: the Mediums back
        # on a dry track); the crossover weighs boxing now for them against that stop.
        # (A race plan only: the practice data run's plan is there to run laps and measure.)
        # While the crossover's box for the other kind is on its way (boxing for it now already pays
        # against that tyre stop, its hold still running) and the tyres reach past this lap, the plan
        # is not changed to new tyres of the kind on the car first: "Plan changed. ... All New Wets."
        # and then "Box for Mediums." in the same lap was two calls that said opposite things. It is
        # looked at again through the lap (`tyre_wait`), and changed when the crossover drops it.
        wait, b["tyre_wait"] = b.get("tyre_wait") == lap, None
        if live is not None and (fresh or wait) and not steady and own and why is None and b["key"] == "raceplan":
            short = self._tyres_last_lap(race, live)
            if short is not None and self._xo_tyres_coming(xo, lap, short):
                b["tyre_wait"] = lap
                short = None
            if short is not None:
                got = self._base_tyre_stop(b, race, laps, tyres, short, worked)
                if got is not None:
                    end = next((n for n in laps if n > short), None)
                    live = take_up(got, "The tyres will not last to the finish." if end is None else
                                   f"The tyres will not last to lap {end}.", tyres_too=True)
        meanwhile = False
        if live is None:
            # The plan does not fit the race as it reads, or a stop was missed.
            if why is None and b["drift"] is None:
                b["drift"] = {"t": now, "lap": lap}
            held = None if why else now - b["drift"]["t"]
            if not own and not b.get("followed"):
                b["status"] = "waiting"            # not on a figure that is not this session's own
            # A missed stop is dealt with at once. A plan off the race, at the first moment of a lap
            # when it has been off since an earlier lap; at once only when the car cannot wait.
            urgent = bool(own and why is None and self._base_urgent(race, lap, 0 if laps else 1))
            due = own and (bool(why) or (held >= BASELINE_HOLD_S and not steady
                                          and (urgent or (fresh and lap > b["drift"]["lap"]))))
            got = self._base_spread(b, race, worked, timed, slack) if due else None
            if due and why is None and got is not None and not urgent and b["back"] is not None \
                    and len(got["laps"]) > len(laps) \
                    and self._base_short(race, laps, tyres) <= b["back"] + BASELINE_GROW:
                due = False                        # the stop that was taken back: not again for the same shortfall
            if not due or (got is None and why is None and held < BASELINE_DROP_S):
                # Not yet (letting go cannot be taken back: that is held longer). Meanwhile the plan
                # is shown as far as it goes, so its countdown stays live; one never followed waits.
                live = (worked(laps, tyres, 1.0) or worked(laps, tyres, 2.0)) if b.get("followed") and not why else None
                if live is None:
                    return self._base_idle(b, out, lap)
                meanwhile = True
            elif got is None:
                let_go()
                return None
            else:
                before = {"laps": list(laps), "tyres": list(tyres), "spread": b["spread"]}
                if why is None and b["was"] is None and len(got["laps"]) > len(laps):
                    # A stop more than the plan had: the plan as it was is kept, with how far it was
                    # from fitting, for putting back (see above).
                    b.update(was=dict(before, short=self._base_short(race, laps, tyres)), spare=None)
                live = take_up(got, why or self._base_why(before["laps"], race, limiting))
                if b["was"] is not None and len(laps) <= len(b["was"]["laps"]):
                    b.update(was=None, spare=None)     # no stop more than the plan had, after all
        b.update(status="following", followed=True)
        if not meanwhile:
            b["drift"] = None

        out.update(stop_count=live["stop_count"], tyre_risk=live["tyre_risk"],
                   drivers=live.get("drivers"), drivers_note=live.get("drivers_note"))
        ch = b["changed"]
        if ch and lap - ch["at_lap"] <= 1:         # shown through the lap after the change
            out["warning"] = f"Plan changed. {ch['why']}"
        # The crossover said the other tyres at the next stop (or now), and before that stop is made
        # it no longer does (the lap times turned back): "No wets after all" through the lap after,
        # as the voice takes it back (pitcalls). Not once the tyres on the car have changed (a new
        # episode), nor after a stop (_base_pit forgets the call).
        cat = self.compounds.player_cat
        ep = (xo or {}).get("episode")
        if xo and xo.get("status") in ("next_stop", "box") and xo.get("to") and xo["to"] != cat:
            b["xo_next"] = {"word": xo.get("to_word") or CAT_WORDS.get(xo["to"], "new tyres"), "ep": ep}
        elif b.get("xo_next") is not None:
            if b["xo_next"]["ep"] == ep:
                b["xo_back"] = {"word": b["xo_next"]["word"], "lap": lap}
            b["xo_next"] = None
        if b.get("xo_back") is not None and lap - b["xo_back"]["lap"] > 1:
            b["xo_back"] = None
        if b.get("xo_back") is not None and not out["warning"]:
            out["warning"] = f"No {b['xo_back']['word']} after all."
        # The lap-time crossover says box for the other tyres now, and the plan does not stop this
        # lap. Nobody locked the plan, so the call goes through as it does with no plan: the stop is
        # this lap, with what the engineer's own "Box for wets" plan takes (state["crossover"] keeps
        # its call, so the voice and the big call say "Box for wets"). The stop made, the plan is
        # spread again from there (_base_pit, `again`).
        first = live["stops"][0] if live["stops"] else None
        boxed = None
        if xo and xo.get("call") == "box" and (first is None or first["lap"] > lap):
            boxed = next((p for p in plans if p.get("crossover_box") and p.get("stops")), None) \
                or follow_plan(stop_lap=lap, fresh_tyres=True, **race)
        if boxed is not None and boxed.get("stops") and boxed["stops"][0]["lap"] == lap:
            b["tyre_stop"] = {"lap": lap, "from": list(laps), "word": xo.get("to_word") or "tyres"}
            live = dict(live, stops=boxed["stops"], stop_count=boxed["stop_count"], tyre_risk=boxed["tyre_risk"])
            first = boxed["stops"][0]
            out.update(stop_count=live["stop_count"], tyre_risk=live["tyre_risk"])
        if first is None:
            out.update(phase="done", headline="No more stops",
                       sub="The fuel lasts, but the tyres go past the wear limit before the finish."
                       if live["tyre_risk"] else "Run to the finish on what you have.")
            self._last_take = self._last_until = None
            self.orders = {"stop_lap": None, "take": None, "fuel_target": None}
        else:
            stop = first
            until = stop["lap"] - lap
            if until <= 0:
                # The stop is this lap: it is made as shown (see the rules above), and what it takes
                # is held unless it changes by more than it is said to, and from late in the lap
                # whatever it does.
                if b["hold"] is not None and self._same_take(b["hold"], stop, race["lap_frac"] >= BASELINE_FREEZE_FRAC):
                    stop = b["hold"]
                b.update(called=lap, hold=stop)
            out.update(
                phase="box" if until <= 0 else "run",
                headline="BOX THIS LAP" if until <= 0 else "Box next lap" if until == 1 else f"Box in {until} laps",
                sub=f"Pit at the end of lap {stop['lap']}.",
                stop_lap=stop["lap"], laps_until=max(0, until), take=stop,
                then=[s["lap"] for s in live["stops"][1:]], stops=[stop] + list(live["stops"][1:]))
            self._last_take, self._last_until = stop, until
            self.orders = {"stop_lap": stop["lap"], "take": stop, "fuel_target": None}

        # A quicker plan among the engineer's own is pointed out on the screen as for a locked plan,
        # once it has stayed quicker by 10 s or more for a while: never said.
        best = min(plans, key=lambda p: p["est_time_cost_s"]) if plans else None
        gain = live["est_time_cost_s"] - best["est_time_cost_s"] if best else 0.0
        if best and gain >= 10.0 and b["tyre_stop"] is None:
            if not self._alt_seen or self._alt_seen[0] != best["key"]:
                self._alt_seen = (best["key"], snap.elapsed_s)
            if snap.elapsed_s - self._alt_seen[1] >= 8.0:
                out["alt"] = {"id": best["id"], "name": best["name"], "gain_s": round(gain)}
        else:
            self._alt_seen = None
        self._base_cost = live.get("est_time_cost_s")      # (Ask Bernie's comparison: ask_plan)
        self._last_guide = out
        return out

    def _rain_tick(self, state: dict, player: CarSnap, race: dict, over: bool) -> dict:
        """The rain check, once an update after the guide (claudecheck.RainCheck): an answer that has
        come is handed to _base_guide for the next update (`_rain_take`) and its weather swing noted
        (the line said once, by the compound's own name); a new check is started when one is due. Only
        with the race plan followed and nothing locked, the Claude link up (a key, not --no-claude), the
        car on the track and the race's figures known. state["rain_check"] (RainCheck.state)."""
        rc = self.rain
        lap = race["current_lap"]
        b = self._baseline
        followed = (not over and b is not None and b["key"] == "raceplan" and b["status"] == "following"
                    and self._locked is None and self._race_plan_guide(state))
        wet = claudecheck.wet_now(self.weather)
        on = followed and rc.usable()
        got = rc.poll()
        if got is not None:
            if not got["ok"]:
                rc.done(lap, "failed", claudecheck.FAILED_WORDS, n=got["n"], why=got.get("why"))
            elif not followed:
                rc.done(lap, "dropped", "", n=got["n"], why="the race plan is no longer followed")
            else:
                old = self._rain_take
                if old is not None:                # an earlier answer still held (over a stop shown): the newer wins
                    rc.done(lap, "dropped", "", n=old.get("n"), why="a newer check came")
                self._rain_take = got
                to = {"wetter": "wet", "drying": "dry"}.get(got["answer"].get("swing"))
                cat = self.compounds.player_cat
                kinds = self._car_tyres(state.get("player"))["kinds"]
                if to is not None and ((cat in ("dry", "inter", "wet") and (cat == "dry") == (to == "dry"))
                                       or (kinds and to not in kinds)):
                    to = None                      # on that kind already, or the car has none of it
                rc.swung(to, kind_noun(state, to) if to else None, end=got.get("trigger") == "dry")
        if on and not player.in_pit and race["fuel_per_lap"] and race["laps_to_finish"] is not None:
            trigger = rc.due(lap, wet)
            if trigger is not None:
                payload, ctx = self._rain_payload(state, b, race, trigger, lap)
                rc.start(lap, trigger, payload, ctx)
        else:
            rc.forget_press()
        return rc.state(on, wet, lap)

    def _rain_payload(self, state: dict, b: dict, race: dict, trigger: str, lap: int) -> tuple[dict, dict]:
        """What Claude reads for the rain check (claudecheck.RAIN_SYSTEM), and what its answer is checked
        against (claudecheck.check_rain): the race picture the plan picker gets, the race plan as followed
        now (its stops still to make, their fills and tyres), the car's tyres, the last lap a stop can be
        on and the most stops (the plan's and two more)."""
        g = state.get("guide") or {}
        left = race["laps_to_finish"]
        last = lap + max(1, math.ceil(left)) - 1
        ahead = [n for n in b["stop_laps"] if n >= lap]
        most = min(BASELINE_MAX_STOPS, len(ahead) + 2)
        have = self._car_tyres(state.get("player"))
        summary = self.summary(state)
        stops = [{k: s.get(k) for k in ("lap", "energy_to_pct", "energy_laps", "fuel_ratio", "fuel_after_l", "add_l",
                                        "new_tyres", "compound", "compound_change", "est_stop_s")}
                 for s in g.get("stops") or []]
        payload = {"trigger": trigger, "lap": lap, "last_stop_lap": last, "most_stops": most,
                   "laps_to_finish": _r(left, 2), "race": summary,
                   "race_plan": dict(summary.get("race_plan") or {}, stops=stops), "tyres": have}
        ctx = {"lap": lap, "last_stop_lap": last, "most_stops": most, "kinds": have["kinds"], "names": have["names"],
               "no_fcy": summary.get("full_course_yellow") is None}
        return payload, ctx

    def _rain_apply(self, rain: dict, b: dict, lap: int, live: dict | None, steady: bool, why: str | None,
                    worked, take_up, race: dict | None = None) -> dict | None:
        """Claude's rain check (`rain`: claudecheck.RainCheck.poll's answer) against the race plan, in
        _base_guide: "keep" keeps it; stops given are worked out by `worked` (plans.fixed_plan from the
        live numbers, with the margins every fill carries) and taken up with `take_up` only when the
        engine can drive them ("Plan changed. Bernie re-checked the plan in the rain."). Never on a lap
        whose stop has been shown (the answer waits for the next lap), never after a missed stop, and
        not when it comes later than the lap after the one it was asked on. Returns the plan as live."""
        rc, a, n = self.rain, rain["answer"], rain.get("n")
        if why is not None or b["key"] != "raceplan":
            # A stop missed (the plan is spread again from here) or no race plan: the answer is about
            # a plan that is gone, so it is dropped with nothing on Main ("plan kept" would be wrong).
            rc.done(lap, "dropped", "", n=n, why=why or "the race plan is no longer followed")
            return live
        if lap - rain["lap"] > claudecheck.KEEP_LAPS:
            rc.done(lap, "late", claudecheck.LATE_WORDS, n=n, why="came after the lap it was asked for")
            return live
        if steady:                                 # the stop shown this lap is made first
            self._rain_take = rain
            return live
        laps, tyres = b["stop_laps"], b["new_tyres"]
        if a["keep"]:
            rc.done(lap, "kept", claudecheck.KEPT_WORDS, watch=a.get("watch"), n=n)
            return live
        new_laps, new_tyres = list(a["laps"]), list(a["tyres"])
        if new_laps and new_laps[0] <= lap:
            rc.done(lap, "late", claudecheck.LATE_WORDS, n=n, why=f"a stop on lap {new_laps[0]}, now under way")
            return live
        # (A stop for some corners only is new tyres to Claude's answer: the same stops and tyres.)
        if new_laps == list(laps) and new_tyres == [True if isinstance(t, tuple) else t
                                                    for t in (list(tyres) + [None] * len(laps))[:len(laps)]]:
            rc.done(lap, "kept", claudecheck.KEPT_WORDS, watch=a.get("watch"), n=n)
            return live
        new_tyres = self._base_corners(b, race, new_laps, new_tyres) if new_laps and race else new_tyres
        got = worked(new_laps, new_tyres)
        if got is None:
            rc.done(lap, "refused", claudecheck.REFUSED_WORDS, watch=a.get("watch"), n=n, to=new_laps,
                    why="the race engine cannot drive those stops")
            return live
        b.update(was=None, spare=None)             # (an added stop is not put back over Claude's plan)
        live = take_up({"laps": new_laps, "tyres": new_tyres, "live": got}, claudecheck.RAIN_WHY)
        b["by_claude"] = True
        words = "Bernie re-checked the plan: " + (f"box lap {new_laps[0]}." if new_laps else "no more stops.")
        rc.done(lap, "changed", words, watch=a.get("watch"), n=n, to=new_laps)
        return live

    def _base_idle(self, b: dict, out: dict, lap: int | None = None) -> dict | None:
        """The race plan cannot be worked at this moment. While it is followed, what was last shown
        stays, and the orders with it, as for a locked plan (the countdown to its stop still counts
        the laps: `lap`, the lap the car is on). While it waits there is no guide and the engineer's
        own plans show; but the data run's plan gives a guide with no stop in it, so the practice
        plans and their box calls stay quiet."""
        if b["status"] == "following":
            g = self._last_guide
            if g is None:
                self.orders = None
            elif lap is not None and g.get("stop_lap") is not None and g.get("phase") in ("run", "box"):
                until = g["stop_lap"] - lap
                if until >= 0 and until != g.get("laps_until"):
                    g = self._last_guide = dict(
                        g, phase="box" if until <= 0 else "run", laps_until=until,
                        headline="BOX THIS LAP" if until <= 0 else "Box next lap" if until == 1 else f"Box in {until} laps")
                    self._last_until = until
            return g
        self.orders = self._pit_take = self._last_take = self._last_until = self._last_guide = None
        if b["key"] != "datarun":
            return None
        out.update(headline="Waiting for a lap")
        return out

    def _base_stand_in(self, b: dict, snap: Snapshot, race: dict, lap: int) -> dict | None:
        """The race numbers for a planned stop at the end of this lap before the session has the
        figures to work it out (the first lap of a race: no burn figure or no race length yet).
        What is missing is taken from the plan's own figures: the burn, and the race length from the
        lap limit or the clock at the plan's lap time (the car finishes at the first time past the
        line after the clock runs out). Only on the track before BASELINE_FREEZE_FRAC of the lap
        (a car on the grid behind the line reads the end of the lap): later, what was shown stays.
        None when the plan has no such figures."""
        fig, frac = b["fig"], race["lap_frac"]
        if frac is None or not 0.0 <= frac < BASELINE_FREEZE_FRAC:
            return None
        got = dict(race)
        if not got["fuel_per_lap"]:
            fpl, epl = _num(fig.get("fuel_per_lap")), _num(fig.get("energy_per_lap"))
            if not fpl or fpl <= 0 or (race["energy_pct"] is not None and (not epl or epl <= 0)):
                return None
            got.update(fuel_per_lap=fpl, energy_per_lap=epl if race["energy_pct"] is not None else None)
            if got.get("fuel_ratio_lap") is None and _num(fig.get("fuel_ratio_lap")):
                got["fuel_ratio_lap"] = _num(fig["fuel_ratio_lap"])
        if got["laps_to_finish"] is None:
            rest, ends = 1.0 - frac, []
            max_laps = snap.extra.get("max_laps")
            if isinstance(max_laps, (int, float)) and not isinstance(max_laps, bool) and max_laps >= lap:
                ends.append(max_laps - (lap - 1) - frac)
            lap_s = _num(fig.get("lap_s"))
            if snap.time_left_s is not None and lap_s and lap_s > 0:
                ends.append(rest + max(0, math.ceil((snap.time_left_s - rest * lap_s) / lap_s - 1e-9)))
            if not ends:
                return None
            got["laps_to_finish"] = min(ends)
        return got

    def _base_why(self, laps: list[int], race: dict, limiting: str | None) -> str:
        """Why the race plan no longer fits the race, in words for the screens."""
        what = limiting or "fuel"
        if not laps:
            return f"Not enough {what} to reach the finish without another stop."
        if follow_plan(stop_lap=laps[0], **race) is None:
            return f"Cannot reach lap {laps[0]} on the {what} you have."
        if self._race_laps_now is not None and laps[-1] >= self._race_laps_now:
            return "The race is shorter than planned."
        return "A stint is now longer than the car can go on a full load."

    @staticmethod
    def _same_take(held: dict, now: dict, late: bool) -> bool:
        """Whether what a stop takes now is what was shown for it (`held`), near enough to leave what
        was shown alone: the same tyres (new or kept, the kind, a driver change), and the figures no
        further off than they are said to: a percent of energy, under a litre of fuel, 0.01 of
        ratio. `late`: late in the stop's lap the figures are held whatever they do."""
        if any(held.get(k) != now.get(k) for k in ("new_tyres", "corners", "compound", "compound_change", "swap_to")):
            return False
        if late:
            return True

        def near(key: str, by: float) -> bool:
            a, b = held.get(key), now.get(key)
            return a == b or (a is not None and b is not None and abs(a - b) <= by)

        return near("energy_to_pct", 1.0) and near("add_l", 0.95) and near("fuel_ratio", 0.0101)

    def _stops_laps(self, race: dict, stop_laps: list[int]) -> float:
        """The laps a race run to the clock reads long by for these stops still to come (in order):
        each one's time in the pit lane, with the hose on and filling for the stint after it, to
        the next stop or the finish (Assumptions: pit_lane_loss_s, stationary_s, refuel_l_per_s,
        energy_pct_per_s; a fill no more than a full tank), over the lap time the race is planned
        on, in whole laps, rounded down: stops worth 2.4 laps of time take 2 or 3 laps off the
        race, never fewer than 2. The time new tyres take is left out. Rounding down leaves up to a
        lap for stops quicker than counted (each fill is counted for the whole stint after it, not
        less what the car arrives with), so the race is not read shorter than it is while the
        assumed pit lane loss and service are near the real ones. Where the real stops are much
        quicker than assumed, with several still to come, the plan can be taken to fit a race a
        lap shorter than the real one (not seen in the simulated races; to be watched in a real
        LMU race to the clock). 0.0 with no lap time or race length yet."""
        a, lap_s, left = race.get("assume"), self._base_lap_s, race.get("laps_to_finish")
        if not stop_laps or a is None or not lap_s or lap_s <= 0.0 or left is None:
            return 0.0
        fuel, energy = race.get("fuel_per_lap") or 0.0, race.get("energy_per_lap") or 0.0
        tank = race.get("capacity_l") or 0.0
        end = (race.get("current_lap") or 1) - 1 + (race.get("lap_frac") or 0.0) + left - BASELINE_CLOCK_LAPS
        lost = 0.0
        for at, then in zip(stop_laps, list(stop_laps[1:]) + [end]):
            stint = max(0.0, then - at)
            litres = min(stint * fuel, tank) if tank > 0.0 else stint * fuel
            fill_s = max(litres / a.refuel_l_per_s if a.refuel_l_per_s > 0.0 else 0.0,
                         min(stint * energy, 100.0) / a.energy_pct_per_s if a.energy_pct_per_s > 0.0 else 0.0)
            lost += a.pit_lane_loss_s + a.stationary_s + fill_s
        return float(math.floor(lost / lap_s + 1e-9))

    def _clock_race(self, snap: Snapshot) -> bool:
        """The session ends at the clock, not at a lap limit: its length as it reads now can still
        move, and reads long (see _base_guide's BASELINE_CLOCK_LAPS)."""
        max_laps = snap.extra.get("max_laps")
        return bool(snap.time_left_s is not None and (not max_laps or self.race_length.clock_binds))

    @staticmethod
    def _base_urgent(race: dict, lap: int, ahead: int = 0) -> bool:
        """Whether the car, as its numbers read, cannot wait for the line: the last time past the pits
        it reaches is the end of this lap (or of one `ahead` laps on), or it reaches none."""
        latest = follow_plan(stop_lap=None, **race)
        if latest is None:
            return True
        return bool(latest["stops"]) and latest["stops"][0]["lap"] <= lap + ahead

    @staticmethod
    def _base_short(race: dict, laps: list[int], tyres: list) -> float:
        """How far the plan is from fitting the race: the share of the burn (fuel and energy alike)
        that would have to go for plans.fixed_plan to take these stops with no margin. 0 when it
        fits; BASELINE_SHORT_MAX when not even that much less would do (stops after the finish)."""
        def fits(less: float) -> bool:
            numbers = dict(race, margin_laps=0.0, fuel_per_lap=race["fuel_per_lap"] * (1.0 - less))
            if race["energy_per_lap"]:
                numbers["energy_per_lap"] = race["energy_per_lap"] * (1.0 - less)
            return fixed_plan(stop_laps=laps, new_tyres=tyres, **numbers) is not None

        if fits(0.0):
            return 0.0
        lo, hi = 0.0, BASELINE_SHORT_MAX
        if not fits(hi):
            return hi
        for _ in range(8):                         # (to about a thousandth of the burn)
            mid = (lo + hi) / 2.0
            lo, hi = (lo, mid) if fits(mid) else (mid, hi)
        return hi

    def _base_spread(self, b: dict, race: dict, worked, timed: bool, shorter: float = 0.0) -> dict | None:
        """The race plan's shape spread again over what is left of the race, from the live numbers
        (raceplan.respread), and worked (`worked`: plans.fixed_plan): {"laps", "tyres", "live"}.
        The driver's own tyre choices for the stops still to make go with it (kept where the stops
        are as many and the choices safe), and `timed` (a race run to the clock; passed on, though
        raceplan.respread now gives every race room for EXTRA_LAPS laps more with a stop still to
        make). `shorter` (a race that ends at the clock now: its length reads long,
        see _base_guide): spread for the race this much shorter than it reads and for the race as
        it reads, both; where that cannot be done, for the race as it reads. Nothing of the plan
        is changed here. None when the shape cannot be spread again, or cannot be followed as
        spread."""
        a = race["assume"]
        energy = race["energy_pct"] is not None
        fig = dict(b["fig"], fuel_per_lap=race["fuel_per_lap"], capacity_l=race["capacity_l"],
                   energy_per_lap=race["energy_per_lap"] if energy else None,
                   fuel_ratio_lap=race["fuel_ratio_lap"], tyre_limit_pct=race["tyre_threshold"],
                   pit_lane_loss_s=a.pit_lane_loss_s, stationary_s=a.stationary_s,
                   refuel_l_per_s=a.refuel_l_per_s, energy_pct_per_s=a.energy_pct_per_s,
                   tyre_change_s=a.tyre_change_s)
        if race["fuel_ratio_max"] is not None:
            fig["fuel_ratio_max"] = race["fuel_ratio_max"]
        tread, rate = race["tyre_tread"], race["tyre_rate"]
        other = self._base_other_kind(b)
        if other is not None:
            # The car is on another kind of tyre than the plan was made for (wets on a plan made dry):
            # the plan's own figures say nothing of these tyres. Until the new set has laps of its
            # own, its wear is the kind's own (this session's laps on it, else a practice data run's
            # or earlier sessions': _rate_for), never the plan's dry wear nor the old tyres' (the
            # out-lap still counts as a lap on the kind it began on: its rate is the old kind's);
            # with none known, none. So is its burn (_new_kind_burn) while the burn has no lap on
            # it, and the lap time is the one expected on it (_expect), else its own laps.
            for k in [k for k in fig if k.startswith("wear_")]:
                del fig[k]
            snap, player = self._base_at or (None, None)
            if not (self.tyres.wear_from == "laps" and str(self.tyres.condition or "").startswith(other + "-")):
                rate = self._rate_for(other, snap, player)
                tread = race["tyre_tread"] if rate is not None and rate == race["tyre_rate"] else None
            if snap is not None and not self._kind_burn_laps(other):
                fuel_new, energy_new = self._new_kind_burn(snap, player, other)
                if fuel_new:
                    fig["fuel_per_lap"] = fuel_new
                if energy and energy_new:
                    fig["energy_per_lap"] = energy_new
            lap_s = self._expect(other, snap.elapsed_s, 1) if snap is not None else None
            if lap_s or self._base_lap_s:
                fig["lap_s"] = lap_s or self._base_lap_s
        if rate:
            fig["wear_per_lap"] = rate
        # The set's age as its tread says it (so the wear limit is judged from the tread there is),
        # else the laps it has done.
        age = (100.0 - tread) / rate if tread is not None and rate else self.tyres.set_laps + race["lap_frac"]
        ends = [(race["laps_to_finish"], bool(timed))]
        if shorter and race["laps_to_finish"] - shorter > 1.0:
            ends.insert(0, (race["laps_to_finish"] - shorter, True))
        # (The plan's stops for some corners only are new tyres to the spread: their corners are put
        # back, or worked again, below.)
        keep = [True if isinstance(t, tuple) else t for t in b["new_tyres"]]
        try:
            got = None
            for to_go, one_more in ends:
                got = got or raceplan.respread(
                    b["shape"], fig=fig, current_lap=race["current_lap"],
                    lap_frac=min(max(race["lap_frac"], 0.0), 0.999), laps_to_finish=to_go,
                    fuel_l=race["fuel_l"], energy_pct=race["energy_pct"], tyre_laps=max(0.0, age),
                    tyre_sets_left=race["tyre_sets_left"], timed=one_more, keep_tyres=keep)
            laps = [int(n) for n in got["stop_laps"]] if got else None
            tyres = [t if isinstance(t, bool) else None for t in got["new_tyres"]] if got else None
        except Exception:                          # noqa: BLE001 - a plan that cannot be spread never stops an update
            traceback.print_exc()
            return None
        if laps is None:
            return None
        tyres = (tyres + [None] * len(laps))[:len(laps)]
        tyres = self._base_corners(b, race, laps, tyres)
        live = worked(laps, tyres)
        if live is None:
            return None
        return {"laps": laps, "tyres": tyres, "live": live}

    def _base_wheels(self, b: dict, tyres: list) -> tuple[list, dict]:
        """The race plan's tyre choices for plans.fixed_plan, with each wheel's tread now and wear a
        lap ({"corner_tread", "corner_rates"}: _base_wheel_figures) when a stop changes some corners
        only, so the walk follows each wheel through it. On another kind of tyre than the plan was
        made for (wets on a plan made dry) every such stop is all four: a stop on wets is always "All
        New Wets", and the plan's corners were planned on the other kind's wear."""
        tyres = list(tyres)
        if not any(isinstance(t, tuple) for t in tyres):
            return tyres, {}
        if self._base_other_kind(b) is not None:
            return [True if isinstance(t, tuple) else t for t in tyres], {}
        tread, rates = self._base_wheel_figures(b)
        return tyres, ({} if tread is None else {"corner_tread": tread, "corner_rates": rates})

    def _base_sets_left(self, race: dict, tyres: list) -> float | int | None:
        """The new sets left for plans.fixed_plan on a race plan whose stops change some corners only
        (a tuple in `tyres`): the new tyres left one by one, four to a set (two left are half a set,
        enough for "Front Mediums. Keep Rears."), where the whole sets (TyreTracker.sets_left) would
        count those two as none. As `race` has it otherwise, and when the sets are the other kind's (a
        change of tyre kind weighed: race["change"])."""
        sets = race.get("tyre_sets_left")
        left = self.tyres.tyres_left
        if left is None or race.get("change") or sets != self.tyres.sets_left \
                or not any(isinstance(t, tuple) for t in tyres):
            return sets
        return left / 4.0

    def _base_wheel_figures(self, b: dict) -> tuple[list | None, list | None]:
        """Each wheel's tread % now and wear a lap, FL FR RL RR: the wear this session's laps give, else
        the plan's own for that corner (its "corner_wear", from practice, the multiplier in). (None,
        None) while a wheel has neither, or the tread is not read."""
        tread = self.tyres.tread
        if not tread or len(tread) != 4:
            return None, None
        plan = b.get("corner_wear")
        rates = []
        for i, r in enumerate(self.tyres.per_lap):
            rates.append(r if r and r > 0 else plan[i] if plan else None)
        if any(r is None for r in rates):
            return None, None
        return [float(t) for t in tread], [float(r) for r in rates]

    def _base_corners(self, b: dict, race: dict, laps: list[int], tyres: list, keep: list | None = None) -> list:
        """The tyres at each stop of a race plan re-worked in the race (`laps`, `tyres`: the stops still
        to make and new tyres or not at each, as the spread gives them), corner by corner when the plan
        was planned so (a saved plan from the Race Day Brief with its corners: b["corners"]). The plan's
        own corners (`keep`; None: the plan's stops still to make, a missed one too, when they are as
        many as `laps`: stop for stop) are kept
        where they still hold: every corner above the wear limit to the flag and the race
        raceplan.EXTRA_LAPS longer, with the new tyres there are; else the corners are worked again
        from the wear now by the rule the plans before the race use (raceday.race_corners). A stop
        for some corners only is a tuple of them; all four True, none False. As given for any other
        plan, on another kind of tyre than the plan's (all four there: _base_wheels), and while a
        wheel's tread or wear is not known."""
        if not b.get("corners") or not laps or self._base_other_kind(b) is not None:
            return tyres
        tread, rates = self._base_wheel_figures(b)
        if tread is None or race.get("laps_to_finish") is None or race.get("lap_frac") is None:
            return tyres
        if keep is None:
            # The plan's stops still to make (a stop made is taken off as the car leaves the pits; a
            # stop missed is still here: the stop that takes its place takes its tyres).
            own = list(b["new_tyres"])
            keep = own if len(own) == len(laps) else None
        if keep is not None and any(t is None for t in keep):
            keep = None
        at = race["current_lap"] - 1 + race["lap_frac"]
        end = at + race["laps_to_finish"] + raceplan.EXTRA_LAPS
        marks = [float(n) for n in laps]
        runs = [marks[0] - at] + [y - x for x, y in zip(marks, marks[1:])] + [end - marks[-1]]
        a = race["assume"]
        fig = dict(b["fig"], fuel_per_lap=race["fuel_per_lap"], capacity_l=race["capacity_l"],
                   tyre_limit_pct=race["tyre_threshold"], tyre_change_s=a.tyre_change_s)
        got = raceday.race_corners(
            fig, runs=runs, tread=tread, rates=rates, tyres_left=self.tyres.tyres_left,
            keep=None if keep is None else [list(t) if isinstance(t, tuple) else list(raceplan.WHEELS) if t else []
                                            for t in keep])
        if got is None:
            return tyres
        return [c if 0 < len(c) < 4 else bool(c) for c in got["corners"]]

    def _baseline_state(self, snap: Snapshot) -> dict | None:
        """state["baseline"]: the race plan the engineer was given, for the screens and the calls:
        {"key", "name", "shape", "status": "waiting" (no burn figure it can be worked on yet) /
        "following" / "suspended" (a plan the driver locked comes first) / "done" (let go, with
        `note` saying why; or the session is over), "stop_laps" (the planned stops still to make),
        "next_lap", "changed": {"n", "at_lap", "why", "from", "to"} once it has been spread again
        (the latest time), "note", "n" (which plan this is of those given this session), and when the
        plan says the conditions it was made in: "kind" ("dry" or "wet") and "wet_start" (True: made
        dry, and the race started on a wet track)}. None with no plan, or one that is
        for the other kind of session (set_baseline)."""
        b = self._baseline
        if b is None or (snap.extra.get("session", 10) >= 10) != (b["key"] == "raceplan"):
            return None
        ch = b["changed"]
        return {"key": b["key"], "name": b["name"], "shape": b["shape"], "status": b["status"],
                "stop_laps": list(b["stop_laps"]),
                "next_lap": b["stop_laps"][0] if b["stop_laps"] and b["status"] != "done" else None,
                "changed": None if ch is None else dict(ch, **{"from": list(ch["from"]), "to": list(ch["to"])}),
                "note": b["note"], "n": b["n"],
                **({"kind": b["kind"], "wet_start": bool(b.get("wet_start"))} if b.get("kind") else {})}

    def _base_give(self, given: dict | None) -> None:
        """Take up a plan to follow (as _checked_baseline gives it), or take the one there away
        (None). On the update loop's thread only."""
        self._base_n += 1
        # (What _base_guide and _base_pit keep beside the plan: see _base_guide.)
        self._baseline = None if given is None else dict(
            self._base_copy(given), n=self._base_n, status="waiting", changed=None, note=None, pit=None,
            drift=None, was=None, spare=None, back=None, spread=False, at_lap=None,
            called=None, hold=None, tyre_stop=None, again=None, wet_start=None, xo_next=None, xo_back=None,
            by_claude=False, tyre_wait=None)
        if self._locked is None:                   # what the plan before it showed is spent
            self.orders = self._pit_take = self._last_take = self._last_until = self._last_guide = None

    # -- the practice data run, inside update() (datarun.py) -----------------
    def _run_live(self, player: CarSnap):
        """The data run when it is the plan: on, and begun (the car has been in the pits or the
        garage since it was turned on). One turned on out on the track waits for the car to come in,
        and meanwhile the engineer's own plans and their box calls go on as without it: a car on the
        track is never left without its fuel calls. None otherwise."""
        run = self._run
        if run is None or not run.active or (run.phase == "garage" and not player.in_pit):
            return None
        return run

    def _run_tick(self, snap: Snapshot, player: CarSnap, lap_done: dict | None, over: bool,
                  ref_lap: float | None, fuel_rate: float | None, energy_rate: float | None, pit: dict) -> None:
        """The practice data run, once an update, after the lap bookkeeping and before the guide.
        What another thread handed over is taken up (the car book, the wish to start or stop); the
        run is fed what this update already has (_run_feed); its lines for the voice, its plan and,
        once it is done, its figures are taken from it (_run_collect, _run_base_sync); and the
        figures go to the car book: as the run goes (_run_keep: its figures so far, once a lap at
        most and at the stop, so a run cut off with no end keeps them up to its last lap) and once
        more when it is done (_run_write: it completed, it was stopped, the session ended, the game
        went away, the app closed), all of them one run in the book.

        A fault in any of it never stops an update: the run is dropped and the state says so."""
        try:
            if self._book_in is not None:
                self._take_book()
            if self._run_in is not None:
                (on, minutes), self._run_in = self._run_in, None
                run = self._run
                if not on:
                    if run is not None:
                        run.end()                  # (a run that is done already stays as it ended)
                        self._run_collect(snap)
                        self._run = None
                elif session_kind(snap.extra) not in DATARUN_NOT_IN and not over \
                        and (run is None or not run.active):
                    self._run_begin(snap, player, minutes)
            if self._run is not None:
                self._run_feed(snap, player, lap_done, over, ref_lap, fuel_rate, energy_rate, pit)
                self._run_collect(snap)
            self._run_base_sync()
            went_in = player.in_pit and not self._run_was_pit
            self._run_was_pit = player.in_pit
            held = self._run_result
            if held is not None and (held["tries"] == 0 or went_in):
                self._run_write()                  # at once; one that failed, again as the car comes in
        except Exception:                          # noqa: BLE001 - a data run never stops an update
            traceback.print_exc()
            self._run = self._run_result = self._run_hold = None
            self._run_fault = DATARUN_FAULT
            if self._run_base:                     # its plan goes with it
                self._run_base = False
                self._base_give(None)

    def _run_begin(self, snap: Snapshot, player: CarSnap, minutes: int | None = None) -> None:
        """A new data run for the car and session as they are now. The car is its MODEL as the source
        gives it (extra["car"]; never an entry or team name), else the class stands in. `minutes`:
        the session length chosen for it (data_run), or None."""
        game, car = snap.extra.get("game"), snap.extra.get("car")
        car = car.strip() if isinstance(car, str) and car.strip() else None
        cat = self.compounds.player_cat
        kind = cat if cat in datarun.KINDS else "dry"
        entry = None
        if self._car_book is not None:
            try:
                entry = self._car_book.entry(game, snap.track_name, car or player.cls, kind)
            except Exception:                      # noqa: BLE001 - a book that cannot be read is no book
                entry = None
            # The book's burn and wear (kept at 1x) at this session's multipliers, for the run's load.
            entry = datarun.at_rules(entry, snap.extra.get("session_rules"))
        if self._run_result is not None:
            self._run_write()                      # the run before it, if its figures are still waiting
            self._run_result = None
        self._run = datarun.DataRun(game=game, track=snap.track_name, car=car, cls=player.cls, kind=kind,
                                    car_entry=entry, minutes=minutes, day=time.strftime("%Y-%m-%d"),
                                    keeps=self._car_book is not None)
        self._run_n += 1
        self._run_lines = []
        self._run_saved = self._run_fault = self._run_hold = None
        self._run_marks = {"stops": len(self.pitstops.stops), "cold": tuple(self._cold_samples)}

    def _run_feed(self, snap: Snapshot, player: CarSnap, lap_done: dict | None, over: bool,
                  ref_lap: float | None, fuel_rate: float | None, energy_rate: float | None, pit: dict) -> None:
        """Feed the run from what the update loop already has: the laps and the session clock, the
        fuel, energy and tyre trackers, the pit lane and the garage, the pit menu (its ratio, its
        top, a fuel item), the game's estimate of the stand and its pit figures, and what the
        engineer's own trackers measure at the run's stop (the pit lane, the cold out-lap, the wear)."""
        run = self._run
        x = snap.extra
        detail = player.pit_detail if isinstance(player.pit_detail, dict) else {}
        garage = detail.get("garage")
        marks = self._run_marks
        stops = self.pitstops.stops
        if run.phase not in ("run2", "done"):
            # Before the run's stop: the stops and cold out-laps there are now are not the run's.
            marks.update(stops=len(stops), cold=tuple(self._cold_samples))
        cat = self.compounds.player_cat
        if not player.in_pit and run.phase in ("run1", "box") and cat in datarun.KINDS:
            run.kind = cat                         # the kind of tyre the first stint is driven on
        energy_car = snap.energy_pct is not None
        rates = [r for r in self.tyres.rates(self.tyres.condition) if r]
        run.update(
            laps=player.laps, in_pit=player.in_pit, in_garage=garage if isinstance(garage, bool) else None,
            entry_seen=player.id not in self._pit_unseen,
            standing=player.in_pit and player.speed_kph < STILL_KPH,
            # The speed: the tank is read out of the pits once the car is moving (datarun.MOVING_KPH).
            speed_kph=player.speed_kph,
            elapsed_s=snap.elapsed_s, time_left_s=snap.time_left_s, over=over,
            fuel_l=snap.fuel_l, energy_pct=snap.energy_pct, capacity_l=snap.fuel_capacity_l,
            tyre_age=self.tyres.set_laps, tyre_set=self.tyres.sets_used,
            lap_s=ref_lap, fuel_per_lap=fuel_rate, energy_per_lap=energy_rate if energy_car else None,
            ratio_set=x.get("fuel_ratio_set"), ratio_max=x.get("fuel_ratio_max"),
            fuel_item=x.get("pit_menu_fuel_item"),
            # The game's estimate of the time stood still as the menu is set now, with the repair.
            est_stop_s=pit["shown"].get("game_stand_s"), pit_times=x.get("pit_times"),
            lane_loss_s=stops[-1].get("lane_loss_s") if len(stops) > marks["stops"] else None,
            cold_tyre_s=self._cold_samples[-1] if self._cold_samples
            and tuple(self._cold_samples) != marks["cold"] else None,
            wear_per_lap=max(rates) if rates else None,
            # The burn is this session's own laps (_burn_rates), not earlier sessions': a light
            # start then carries the usual margin, not a first run's.
            burn_measured=bool(self.fuel.samples) and (not energy_car or bool(self.energy.samples)),
            # The compound on the car, named as the box calls name it: the ratio line's tyres.
            tyre_name=tyre_name({"compounds": self.compounds.state()}),
            # Each corner's wear (FL, FR, RL, RR) and the car's compounds, for the car book: the
            # Race Day Brief plans each corner and names only tyres the car has.
            wear_rates=self.tyres.rates(self.tyres.condition), tyre_list=self.compounds.available,
            # The session's fuel use and tyre wear multipliers (the game's settings): the car book
            # keeps the run's burn and wear at 1x.
            rules=x.get("session_rules"),
            # Outside a race, the lap the car is on as the clock runs out still counts (the source's
            # clock_lap, then clock_lap_done once it is over the line): no time left, and the session
            # over with that lap done at the line.
            clock_out=bool(x.get("clock_lap") or x.get("clock_lap_done")), at_line=x.get("clock_lap_done") is True)
        if lap_done:
            corners = [tr.last_lap_used if tr.last_lap_counted and tr.last_lap_used else None
                       for tr in self.tyres.trackers]
            wear = [w for w in corners if w]
            # A lap with a spin, an off, a hit, a yellow where the car was or the game's lap-invalid
            # flag in it (_spoiled_laps, kept for the pit lane) is no lap to fit a lap time on either.
            clean = bool(lap_done["clean"]) and player.laps not in self._spoiled_laps
            w = self.weather.now                 # the track and air temperature, as the game gives them
            run.lap(lap=player.laps, lap_s=player.last_lap_s, clean=clean, fuel_l=snap.fuel_l,
                    fuel_used_l=self.fuel.last_lap_used if self.fuel.last_lap_counted else None,
                    energy_used=self.energy.last_lap_used if energy_car and self.energy.last_lap_counted else None,
                    tyre_age=self.tyres.set_laps, wear=max(wear) if wear else None,
                    track_temp_c=w.track_temp_c if w is not None else None,
                    air_temp_c=w.air_temp_c if w is not None else None, wear_corners=corners)

    def _run_collect(self, snap: Snapshot | None) -> None:
        """Take from the run what it has to give: its lines for the voice (kept for
        state["data_run_calls"], with the session time each was made), the ratio it has measured
        (the ordinary ratio calls use it for the rest of the session: _thirstiest_ratio) and, once
        it is done, its figures for the car book."""
        run = self._run
        now = None if snap is None else round(snap.elapsed_s, 1)
        for key, text in run.take_words():
            self._run_lines.append({"key": key, "text": text, "at_s": now})
        run.take_baseline()                        # (its plan is read as it stands: _run_base_sync)
        ratio = run.measured_ratio
        if ratio is not None:
            self._run_ratio = ratio
        got = run.take_progress()
        if got is not None and self._run_result is None:
            self._run_keep(got)                    # the figures so far, as the run goes (once a lap)
        res = run.take_result()
        if res is not None:
            self._run_result = {"res": res, "tries": 0}

    def _run_keep(self, got: dict) -> None:
        """A run's figures so far into the car book while it is on (datarun.DataRun.take_progress:
        once a lap at most, and at the stop), with the run's own mark, so the book keeps it as one
        run however often it is written and never as a practice session done (CarBook.put). A run
        cut off with no end (the app killed, the console window closed before the save) then has its
        figures in the book up to its last lap. A write that fails is not tried again: the next lap's
        figures go in its place (the note says they are not saved meanwhile). Never raises."""
        book = self._car_book
        if book is None:
            return
        try:
            ok = bool(book.put(got["game"], got["track"], got["car"], got["kind"], got["cls"], got["fig"],
                               time.strftime("%Y-%m-%d"), temps=got.get("temps"), session=None,
                               run=got.get("run"), tyres=got.get("tyres"), rules=got.get("rules")))
        except Exception:                          # noqa: BLE001 - a write that fails is a note, never a raise
            ok = False
        if ok:
            self._run_saved = None
            return
        problem = getattr(book, "problem", None)
        self._run_saved = f"{problem} {DATARUN_NOT_SAVED}" if isinstance(problem, str) and problem else DATARUN_NOT_SAVED

    def _run_base_sync(self) -> None:
        """The plan the engineer follows kept as the data run has it: given when the run has planned
        its stop, given again when the stop moves to another lap (the car went back to the garage,
        the stop's lap went by), taken away when the stop is made or the run is over. So a planned
        lap that goes by is never a race plan's missed stop, and nothing says "Plan changed"."""
        run = self._run
        want = run.baseline() if run is not None and run.active else None
        b = self._baseline
        mine = self._run_base and b is not None and b["key"] == "datarun"
        if want is None:
            if mine:
                self._base_give(None)
            self._run_base = False
        elif not mine or b["stop_laps"] != want["stop_laps"] or b["status"] == "done":
            kept = self._checked_baseline(want)
            if kept is not None:
                self._base_give(kept)
                self._run_base = True

    def _run_write(self) -> None:
        """A finished run's figures into the car book: one put (CarBook.put merges this run into the
        car's entry and saves the file; with the run's own mark, so the writes made as it went and
        this one are one run), and what became of it in plain words for the state. A put
        that fails is tried again as the car next comes into the pits and at close(), a few times
        at most; until one succeeds the note says the figures are not saved. Never raises."""
        held = self._run_result
        if held is None:
            return
        book = self._car_book
        if book is None:
            self._run_result, self._run_saved = None, DATARUN_NO_BOOK
            return
        held["tries"] += 1
        res = held["res"]
        try:
            ok = bool(book.put(res["game"], res["track"], res["car"], res["kind"], res["cls"], res["fig"],
                               time.strftime("%Y-%m-%d"), temps=res.get("temps"),
                               session=res.get("session"), run=res.get("run"), tyres=res.get("tyres"),
                               start=res.get("start"), rules=res.get("rules")))
        except Exception:                          # noqa: BLE001 - a write that fails is a note, never a raise
            ok = False
        if ok:
            self._run_result, self._run_saved = None, DATARUN_SAVED
            self._ses_kept = None                  # the sessions done are read again at once
            return
        problem = getattr(book, "problem", None)
        self._run_saved = f"{problem} {DATARUN_NOT_SAVED}" if isinstance(problem, str) and problem else DATARUN_NOT_SAVED
        # The end line of a run ended early says its figures are kept (datarun.KEPT_WORDS): not when
        # they could not be written. Changed before it is said (the first write is made in the same
        # update as the line); the line is said once a run whatever its words (PitCalls).
        kept = f" {datarun.KEPT_WORDS}"
        self._run_lines = [dict(x, text=x["text"].replace(kept, "")) if x.get("key") == "datarun_done"
                           and kept in x.get("text", "") else x for x in self._run_lines]
        if held["tries"] >= DATARUN_WRITE_TRIES:
            self._run_result = None

    def _run_state(self) -> dict | None:
        """state["data_run"]: the run as datarun.DataRun.state gives it ({"on", "phase", "start",
        "stop", "laps", "checks", "note", "car", "car_known"}), its note saying as well what became
        of its figures once it is done; None when no run is on."""
        run = self._run
        if run is None:
            return None
        st = run.state()
        if run.phase == "done" and self._run_saved:
            st["note"] = f"{st['note']} {self._run_saved}".strip()
        return st

    def _sessions_state(self, snap: Snapshot, player: CarSnap) -> dict | None:
        """state["data_run_sessions"]: the practice sessions the car book has completed for this
        session's car (its MODEL, else its class) at this track on the kind of tyre fitted:
        {"track", "car", "car_known", "kind", "sessions": {"60": "YYYY-MM-DD" or None, "90": ...},
        "missing": ["60", "90"] those still to do, "both_done", "done_words": "60 minute session
        done" (Main's green line, "" for none), "todo_words": "90 minute session still to do" (its
        yellow line, "" for none)}. A data run of this session that is done and completed its
        session counts at once, before the book is read again. None with no car book, or when the
        game, track or car is not known. Read from the book only now and then (_ses_kept); a book
        that cannot be read is no sessions. Never raises."""
        try:
            book = self._car_book
            game = snap.extra.get("game")
            model = snap.extra.get("car")
            model = model.strip() if isinstance(model, str) and model.strip() else None
            cat = self.compounds.player_cat
            kind = cat if cat in datarun.KINDS else "dry"
            car = model or player.cls
            key = datarun.book_key(game, snap.track_name, car, kind)
            if book is None or key is None:
                return None
            now = time.monotonic()
            kept = self._ses_kept
            if kept is None or kept[0] != key or kept[1] is not book or now - kept[2] >= DATARUN_SESSIONS_READ_S:
                done = datarun.sessions_of(book.sessions(game, snap.track_name, car, kind))
                if any(done.values()):
                    # The book has a session done for this car here (another copy of the app may
                    # have written it): "Practice Track Data Required" is looked up again
                    # (_practice_stored), never left showing above "90 minute session done".
                    seen = (game, snap.track_name, _car_model(snap.extra.get("car")) or player.cls, player.cls)
                    if self._practice_seen.get(seen) is False:
                        del self._practice_seen[seen]
                cls = raceplan.short_name(player.cls)
                name = raceplan.short_name(model)
                known = bool(name) and (not cls or name.lower() != cls.lower())
                kept = self._ses_kept = (key, book, now, {
                    "track": raceplan.short_name(snap.track_name), "car": name or cls,
                    "car_known": known, "kind": kind, "sessions": done})
            out = dict(kept[3], sessions=dict(kept[3]["sessions"]))
            run = self._run
            if run is not None and run.phase == "done" and run.session_done and run.session in datarun.SESSIONS \
                    and datarun.book_key(run.game, run.track, run.car, run.kind) == key \
                    and not out["sessions"].get(run.session):
                # Done just now: shown done at once, not after the book is next read.
                out["sessions"][run.session] = run.state()["sessions"].get(run.session) or time.strftime("%Y-%m-%d")
            out["missing"] = [k for k in datarun.SESSIONS if not out["sessions"][k]]
            out["both_done"] = not out["missing"]
            out["done_words"], out["todo_words"] = datarun.sessions_lines(out["sessions"])
            return out
        except Exception:                          # noqa: BLE001 - never stops an update
            return None

    def _run_calls_state(self) -> dict | None:
        """state["data_run_calls"]: the lines of the latest data run of this session for the voice
        (pitcalls.datarun_calls says each once): {"n": which run, "lines": [{"key": "datarun_start" /
        "datarun_ratio" / "datarun_garage" (and "datarun_garage2", ...) / "datarun_wait" / "datarun_done",
        "text", "at_s": the session time it was made}], "note": what became of its figures, or of the
        run after a fault, in plain words (None while there is nothing to say)}. It stays after the
        run is switched off, so the last line is still said and a write that failed still shows.
        None before any run."""
        if not self._run_n:
            return None
        return {"n": self._run_n, "lines": [dict(x) for x in self._run_lines],
                "note": self._run_fault or self._run_saved}

    def _run_guide(self, b: dict | None, snap: Snapshot, player: CarSnap, race: dict,
                   entered: bool, left: bool) -> dict:
        """The guide while a practice data run is on and nothing is locked: the run's one stop, with
        the countdown and pit instruction a locked plan gets, and nothing else. So the practice
        plans' own box-for-fuel calls are quiet from the garage to the end of the second stint.

        The stop is the run's own, read from it every update (datarun.DataRun.state): its lap, and
        what it takes (_run_take: four new tyres and a fill to 100%, in both kinds of run, so the
        stop always puts fuel in). The run says when the stop is made, when it moves and when there is
        none: in the garage (the start, or back there by the menu) and in the second stint there is
        no stop to count down to, and the guide says where the run is. On the stop's lap what it
        takes is held as first shown: the fill called is the fill taken. `b`: the run's plan as the
        engineer keeps it (state["baseline"]), for its status."""
        run = self._run
        lap = race["current_lap"]
        st = run.state()
        # The pit menu has a fuel ratio (and no fuel item): the stop is set as energy and ratio. Else
        # it is set in litres, whatever ratio the run has measured (the engineer's own rule: update).
        menu_ratio = (snap.energy_pct is not None and snap.extra.get("pit_menu_fuel_item") is False
                      and snap.extra.get("fuel_ratio_set") is not None)
        stop = st["stop"] if st["stop"] and not st["stop"].get("made") else None
        out = {"key": "datarun", "name": "Practice data run", "phase": "run", "headline": "Data run",
               "sub": st["note"] or "", "stop_lap": None, "laps_until": None, "take": None, "then": [],
               "stops": [], "stop_count": 0, "tyre_risk": None, "warning": None, "alt": None, "drivers": None,
               "drivers_note": None, "save": None}
        if b is not None and b["status"] == "suspended":   # unlocked: back to the run, from where it is now
            self.orders = self._pit_take = self._last_take = self._last_until = self._last_guide = None
            self._alt_seen = None
        if left:                                   # out of the pits: what the visit showed is spent
            self._pit_take = self._last_take = self._last_until = None
        if player.in_pit and run.phase == "box":
            # The stop under way: what it takes is what was shown on the way in, else (in before
            # the planned lap) the run's stop as it stands, worked for the car as it is now.
            if self._pit_take is None or entered:
                on_plan = self._last_take is not None and self._last_until is not None and self._last_until <= 0
                self._pit_take = self._last_take if on_plan else (
                    self._run_take(stop, lap, race, at_stop=True, menu_ratio=menu_ratio) if stop else self._last_take)
            out.update(phase="pit", headline="In the pits", sub="This stop:", take=self._pit_take)
            self.orders = {"stop_lap": lap, "take": self._pit_take, "fuel_target": None}
            self._last_guide = self._run_hold = None
            if b is not None:
                b.update(status="following", followed=True)
            return out
        if player.in_pit or stop is None or run.phase not in ("run1", "box"):
            # The garage, the second stint, or no stop planned (no lap time to plan it on yet, or
            # no time left for one): nothing to count down to.
            self._pit_take = self._last_take = self._last_until = self._run_hold = None
            self.orders = None if player.in_pit else {"stop_lap": None, "take": None, "fuel_target": None}
            if b is not None:
                b["status"] = "waiting"
            self._last_guide = out
            return out
        stop_lap = max(int(stop["lap"]), lap)
        until = stop_lap - lap
        what = (lap, stop_lap, stop.get("energy_to_pct"), stop.get("fuel_ratio"), stop.get("fuel_l"))
        if until <= 0 and self._run_hold is not None and self._run_hold[0] == what:
            take = dict(self._run_hold[1])
        else:
            take = self._run_take(stop, stop_lap, race, menu_ratio=menu_ratio)
            self._run_hold = (what, dict(take)) if until <= 0 else None
        out.update(
            phase="box" if until <= 0 else "run",
            headline="BOX THIS LAP" if until <= 0 else "Box next lap" if until == 1 else f"Box in {until} laps",
            sub=f"Pit at the end of lap {stop_lap}.", stop_lap=stop_lap, laps_until=until, take=take,
            stops=[take], stop_count=1)
        self._last_take, self._last_until = take, until
        self.orders = {"stop_lap": stop_lap, "take": take, "fuel_target": None}
        if b is not None:
            b.update(status="following", followed=True)
        self._last_guide = out
        return out

    @staticmethod
    def _run_take(stop: dict, stop_lap: int, race: dict, at_stop: bool = False, menu_ratio: bool = True) -> dict:
        """What the data run's stop takes, with the keys a stop of a plan has (plans.build_plans),
        so the box call, the Pit screen and a simulated driver read it as any other stop. The load
        is the run's own (datarun.fill_load: a fill to 100%): the energy target and the ratio as
        they are, four new tyres ("full_tank" True for a car without virtual energy, whose stop
        fills the tank), and for the litres the load in the tank after the stop less what will be on board
        when the car gets there (`at_stop`: it is there now). A car with a fuel item gets its litres
        up to the next 0.1 L, as they are set by hand. The time stopped is the plans' own sum.
        `menu_ratio` False: the pit menu has no fuel ratio (a fuel item, or not known), so no ratio
        is given, only the energy and the litres."""
        a = race["assume"]
        cap = race["capacity_l"]
        fpl, epl = race["fuel_per_lap"] or 0.0, race["energy_per_lap"] or 0.0
        to_go = 0.0 if at_stop else max(0.0, stop_lap - race["current_lap"] + 1.0 - race["lap_frac"])
        fuel_in = max(0.0, race["fuel_l"] - fpl * to_go)
        energy = race["energy_pct"]
        energy_in = None if energy is None else max(0.0, energy - epl * to_go)
        energy_to = ratio = None
        if energy is not None:
            energy_to = stop.get("energy_to_pct") if stop.get("energy_to_pct") is not None else 100
            ratio = stop.get("fuel_ratio") if menu_ratio else None
        if ratio is not None:
            load = energy_to * ratio               # the game fills the tank to the target x the ratio
        elif stop.get("fuel_l") is not None:
            load = stop["fuel_l"]
        elif stop.get("energy_laps") and fpl:      # no litres worked out: fuel for the laps the energy lasts
            load = (stop["energy_laps"] + RESERVE_LAPS) * fpl
        else:
            load = cap                             # nothing to work the load from: a full tank
        add = max(0.0, min(cap, load) - fuel_in)
        if ratio is None:                          # set by hand: the next 0.1 L up, and never past the tank
            room = max(0.0, math.floor(round((cap - fuel_in) * 10.0, 6)) / 10.0)
            add = min(math.ceil(round(add * 10.0, 6)) / 10.0, room)
        fill_s = a.stationary_s + add / a.refuel_l_per_s if round(add, 1) > 0 else 0.0
        if energy_in is not None:
            fill_s = max(fill_s, max(0.0, energy_to - energy_in) / a.energy_pct_per_s)
        repair = max(0.0, race.get("repair_s") or 0.0)
        # Four tyres on top of the fill, or alongside it in iRacing (plans.stand_s).
        stop_s = a.pit_lane_loss_s + stand_s(fill_s, a.tyre_change_s, a) if a.tyres_with_fuel \
            else a.pit_lane_loss_s + fill_s + a.tyre_change_s
        take = {"lap": stop_lap, "in_laps": round(to_go, 1), "add_l": round(add, 1), "energy_to_pct": energy_to,
                "new_tyres": True, "est_stop_s": round(stop_s + repair),
                "fuel_ratio": ratio, "fuel_after_l": None if ratio is None else round(fuel_in + add, 1),
                "swap_to": None, "swap_extra_s": None, "compound": None, "compound_name": None,
                "compound_change": False,
                "energy_laps": None if energy_to is None or not epl else round(energy_to / epl, 1)}
        if repair > 0:
            take["repair_s"] = round(repair)
        if energy is None and stop.get("fill") == "full":
            take["full_tank"] = True               # the stop fills the tank: said "Fuel, full tank."
        return take

    # -- helpers ------------------------------------------------------------
    def _pit_times(self, snap: Snapshot, player: CarSnap) -> dict:
        """Pit timing for the plans: the game's own figures when the source has them, else assumptions.
        The pit lane loss: the game's when a source sends it, else measured from the player's own
        stops at this track in this class (stoptime.LaneBook), else assumed (plans.Assumptions)."""
        # iRacing changes the tyres while the fuel goes in (stopwatch.PitModel's rule): a stop with both
        # stands the longer of the two in the plans as well. Le Mans Ultimate: the tyres on top.
        a, source = Assumptions(tyres_with_fuel=snap.extra.get("game") == "iracing"), "assumed"
        given = snap.extra.get("pit_times")
        if given:
            try:
                a, source = replace(a, **given), "game"
            except TypeError:                         # a name plans.py does not know: keep the assumptions
                pass
        # A practice data run for this car here (the car book): the stand it measured, where it was
        # more than datarun.STAND_APART_S out from the game's, takes the place of the game's figures
        # ("measured"); the game's own figures as the run read them fill in what the game does not
        # give now. "book" then speaks for the fuel, energy and tyre figures.
        # The game's own figures as given stay kept apart (`game_a`): they are what the stand book is
        # seeded with (_seed_book), whatever the car book puts in their place for the plans.
        from_game = source == "game"
        game_a = a if from_game else None
        for name in ("stationary_s", "refuel_l_per_s", "energy_pct_per_s", "tyre_change_s"):
            f = self._book_fig.get(name)
            if f is not None and (f["from"] == "measured" or not from_game or name not in given):
                a, source = replace(a, **{name: f["v"]}), "book"
        menu = snap.extra.get("pit_menu_stop_s")
        # `source` speaks for the fuel, energy and tyre figures. The pit lane loss gets a word
        # of its own: the game does not give it, so it is measured from the player's stops, or
        # the app's assumption, even when the rest is the game's -- unless a source sends it.
        lane_from = "game" if from_game and "pit_lane_loss_s" in given else "assumed"
        lanes = self.lanes
        lane_n = lane_how = None
        learnt = None if lane_from == "game" else self._learnt_lane(player.cls)
        book_lane = None if lane_from == "game" else self._book_v("pit_lane_loss_s")
        if lane_from != "game" and lanes is not None and lanes.loss_from(player.cls) == "measured":
            # Two of the player's own stops here agree (stoptime.LaneBook).
            a, lane_from = replace(a, pit_lane_loss_s=lanes.loss(player.cls)), "measured"
        elif book_lane is not None:
            # A practice data run's stop for this car here (the car book): above what other cars'
            # stops and the results files say, below a stop of the player's own here ("measured once").
            own = lanes.loss(player.cls) if lanes is not None else None
            if own is not None:
                a, lane_from = replace(a, pit_lane_loss_s=own), lanes.loss_from(player.cls)
            else:
                a, lane_from = replace(a, pit_lane_loss_s=book_lane), "book"
        elif learnt is not None:
            # Learnt: three or more results-file and drive-through samples that agree (the track's
            # LaneBook), else the stand book's figure for this track and class (pitbook.View.lane).
            # Before one stop of the player's own that nothing agrees with yet, and before what the
            # lane cost the other cars as timed live.
            a, lane_from = replace(a, pit_lane_loss_s=learnt[0]), "learnt"
            lane_n, lane_how = learnt[1], learnt[2]
        elif lane_from != "game" and lanes is not None and lanes.loss(player.cls) is not None:
            # "measured once": one stop of the player's own, until a second agrees.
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
        repair = self._stand_repair_s()
        if game_a is not None and source == "book":   # the swap as for the plans; the rest the game's as given
            game_a = replace(game_a, driver_swap_s=a.driver_swap_s, swap_with_fuel=a.swap_with_fuel)
        else:
            game_a = None
        return {"assume": a, "game_assume": game_a, "shown": {
            "source": source, "refuel_l_per_s": a.refuel_l_per_s, "energy_pct_per_s": a.energy_pct_per_s,
            "tyre_change_s": a.tyre_change_s, "stationary_s": a.stationary_s,
            "tyres_with_fuel": a.tyres_with_fuel,
            "pit_lane_loss_s": a.pit_lane_loss_s, "pit_lane_loss_source": lane_from,
            # "learnt": the samples that carry it, and what they were ("results and drive-throughs" /
            # "drive-throughs" / "stops less the base"). None otherwise.
            "pit_lane_loss_n": lane_n, "pit_lane_loss_how": lane_how,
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

    # -- the stand book (pitbook.py) ---------------------------------------------------------------
    def _book_now(self, snap: Snapshot, player: CarSnap, order: list[CarSnap]) -> None:
        """The stand book's figures for this game and track: a frozen copy, taken when the track is
        first seen. A book that has changed since (a race checked, past races read, the game's own
        figures seen) is taken up only with no plan locked and no car in the pit lane: a stop under
        way, or a plan the driver has locked, is always worked with the figures it began with."""
        if self.book is None:
            return
        game = snap.extra.get("game")
        key = (snap.track_name, game)
        fresh = key != self._view_key
        if not fresh and self.book.rev == self._view_rev:
            return
        if not fresh and (self._locked is not None or any(c.in_pit for c in order)):
            return
        self._view_key, self._view_rev = key, self.book.rev
        self._learnt_cache = None
        self._book_problem = None                # a book that has changed is tried again
        try:
            self._view = self.book.view(game, snap.track_name)
        except Exception as exc:                 # noqa: BLE001 - a bad book never stops an update
            self._book_failed(exc)

    def _book_read(self, read, default=None):
        """One read of the stand book's frozen copy: `read(view)`, or `default` (not known) with no
        copy. No read may raise out of an update: a book file that parses but holds one figure of the
        wrong shape (it can be edited by hand) raises from inside the sums, and would stop every
        update of the race ("Data stopped"). On any error the copy is dropped, so every sum carries
        on with today's figures (the game's own and the assumed ones) and they all agree; it is
        counted once (_book_failed) and the book is tried again only when it has changed (_book_now)."""
        view = self._view
        if view is None:
            return default
        try:
            return read(view)
        except Exception as exc:                 # noqa: BLE001 - a bad book never stops an update
            self._book_failed(exc)
            return default

    def _book_failed(self, exc: Exception, keep_view: bool = False) -> None:
        """The stand book raised: said once, in words (state["stops"]["learnt"]["problem"]) and with
        the error's trace in the console log. The copy is dropped, unless (`keep_view`) it was the
        book that could not take the game's own figures: what was read before that is still good."""
        if not keep_view:
            self._view = None
        self._learnt_cache = None
        self._book_problem = (f"The stand book could not take the game's own pit times ({type(exc).__name__})"
                              if keep_view else
                              f"The pit times learnt could not be read ({type(exc).__name__}): today's figures are used")
        traceback.print_exc()

    @staticmethod
    def _checked_model(view: pitbook.View, cls: str, today: stopwatch.PitModel) -> stopwatch.PitModel:
        """pitbook.View.model, checked where it is read (inside _book_read): the model is used in sums
        all through the update, outside the guard. So an answer that is not a PitModel with a number
        for every time (None where a model may have none) and its learnt parts each named in full
        raises here, and today's model stays."""
        got = view.model(cls, today)
        if not isinstance(got, stopwatch.PitModel):
            raise TypeError(f"the stand book's model is a {type(got).__name__}")
        for name, needed in (("base_s", True), ("tyres4_s", True), ("swap_s", True), ("fuel_tank_s", False),
                             ("energy_tank_s", False), ("tyres2_s", False), ("burn_frac", False)):
            v = getattr(got, name)
            if v is None and not needed:
                continue
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
                raise TypeError(f"the stand book's model has {name} {v!r}")
        if any(not isinstance(p, tuple) or len(p) < 4 or not isinstance(p[0], str) for p in got.parts):
            raise TypeError("the stand book's model has a part not named in full")
        for p in got.parts:
            # What a part says goes to the screens as it is (PitModel.shown): words and a count, or
            # nothing there. Anything else (a set, a list, a number that is not one) cannot be sent.
            count_ok = p[2] is None or (not isinstance(p[2], bool) and isinstance(p[2], (int, float))
                                        and math.isfinite(p[2]))
            if not count_ok or any(x is not None and not isinstance(x, str) for x in (p[1], p[3])):
                raise TypeError(f"the stand book's model has a part that cannot be shown: {p[0]}")
        return got

    @staticmethod
    def _checked_stint(view: pitbook.View, cls: str, race_min: float | None) -> dict | None:
        """The fuel stint lengths learnt for a class (pitbook.View.stint), checked where they are read
        (inside _book_read): {"laps", "lo", "hi"} as numbers, None with no fuel stint. They are used
        in _stops_left, outside the guard, so a length that is not a number raises here; and so does
        one under half a lap (no car stops that often: the stops still to make are the laps left
        over the stint length, and a length next to nothing makes that a number too large to be
        one)."""
        fuel = (view.stint(cls, race_min) or {}).get("fuel")
        if not fuel:
            return None
        got = {k: float(fuel[k]) for k in ("laps", "lo", "hi")}
        if not all(math.isfinite(v) and v >= STINT_MIN_LAPS for v in got.values()):
            raise ValueError(f"the stand book's stint lengths are {got}")
        return got

    def _seed_book(self, snap: Snapshot, player: CarSnap, model: stopwatch.PitModel) -> None:
        """The game's own pit timing for the player's class, given to the book once a session as its
        starting figures (what a figure the stops cannot show is held at)."""
        game = snap.extra.get("game")
        if self.book is None or model.source != "game" or (game, player.cls) in self._seeded:
            return
        self._seeded.add((game, player.cls))
        try:
            self.book.seed(game, player.cls, model.shown())
        except Exception as exc:                 # noqa: BLE001 - the book's own sums: never stop an update
            self._book_failed(exc, keep_view=True)

    def _learnt_lane(self, cls: str | None) -> tuple[float, int, str] | None:
        """The pit lane's loss as learnt: (seconds, samples, what they were), or None."""
        got = self.lanes.learnt(cls) if self.lanes is not None else None
        if got is not None:
            return got[0], got[1], "results and drive-throughs"

        def book_lane(view: pitbook.View) -> tuple[float, int, str] | None:
            lane = view.lane(cls)
            if lane is not None and stoptime.LANE_RANGE[0] <= lane["v"] <= stoptime.LANE_RANGE[1]:
                return float(lane["v"]), int(lane["n"]), str(lane.get("how") or "stops")
            return None
        return self._book_read(book_lane)

    def learn_lanes(self, track: str | None, game: str | None, rows: list) -> int:
        """Pit lane samples from a race's results file ([(class, "results" or "drive_through", seconds,
        "ai" / "online" / "own"), ...]), kept through the track's LaneBook: the only code that writes
        the track file's pit lane (this track's own book when it is the one loaded). Called from the
        update loop's thread (server.App), never while a stop is being measured."""
        if not rows or not track:
            return 0
        if self.lanes is not None and self._lane_key == (track, game):
            book = self.lanes
        else:
            book = stoptime.LaneBook(stoptime.track_file(self._tracks_dir, track, game))
        n = sum(1 for cls, kind, loss, src in rows if book.add_field(cls, kind, loss, src, save=False))
        book.save_if_dirty()
        return n

    def _learnt_service(self, snap: Snapshot, cls: str, same_class: bool, tank: float | None, lane_s: float,
                        base_s: float):
        """For undercut.rival_stop: what a car of the class is expected to stand at a stop by the
        stand book's figures, or None when the book has none sure enough for the class. The service
        (pitbook.next_service): fuel to the finish or a whole fill, four tyres when its set will have
        run about as long as sets run here, a swap when it has swapped before. `due`: the lap of the
        stop asked about: its next, or the one under way for a car in the pit lane (then the laps
        after it and the age of the set it came in on are that stop's own). Every read of the book
        goes through _book_read: a book that cannot be read gives None, never an error."""
        race_min = self._race_s / 60.0 if self._race_s else None

        def figures(view: pitbook.View) -> tuple | None:
            if view.part(cls, "fill") is None:
                return None
            stint = view.stint(cls, race_min) or {}
            return ((stint.get("tyre") or {}).get("laps"), (stint.get("fuel") or {}).get("laps"),
                    (view.part(cls, "tyres4") or {}).get("v"))
        got = self._book_read(figures)
        if got is None:
            return None
        tyre_stint, fuel_stint, t4 = got
        stint_laps = tank if same_class and tank else fuel_stint
        end = self._race_laps_now if same_class else None
        t4 = t4 or self._tyre_change_s or 18.0
        ids = {id(st): cid for cid, st in self.stints.cars.items()}

        def service(view: pitbook.View, st: uc.CarStint, due: int | None) -> dict | None:
            at = due if due is not None else st.laps + 1
            age = st.age() + max(0, at - (st.laps + 1)) if st.age_known else None
            changed = None if not st.kept or st.kept[-1] is None else not st.kept[-1]
            book = self.stopwatch.cars.get(ids.get(id(st)))
            swapped = bool(book and any((r.get("verdict") or {}).get("swap") for r in book.stops))
            fill, tyres, swap, sure = pitbook.next_service(
                laps_after=None if end is None or due is None else max(0.0, end - due), stint_laps=stint_laps,
                tyre_age=age, tyre_stint=tyre_stint, changed_last=changed, swapped=swapped)
            got = view.stand(cls, fill, tyres, swap, base_s=base_s)
            if got is None:
                return None
            stand, se, n = float(got[0]), float(got[1]), int(got[2])
            if not sure:
                se = math.hypot(se, t4 / 2.0)     # tyres or not: not known, so either way
            total = view.total(cls, fill, tyres, swap)
            return {"stand_s": stand, "se": se, "n": n, "total_s": None if total is None else float(total[0])}

        def learnt(st: uc.CarStint, due: int | None) -> dict | None:
            return self._book_read(lambda view: service(view, st, due))
        return learnt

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
        set during the lap, having been clear in it (a flag carried over the line is not counted), or
        the game's word that the lap will not count (mCountLapFlag: _invalid_now)."""
        lap = player.laps
        if self._lap_flags.get("lap") != lap:
            self._lap_flags = {"lap": lap, "clear": False}
        invalid = self._invalid_now(snap, player)
        if not invalid:
            self._lap_flags["clear"] = True
        if player.in_pit or lap < 1:
            return False
        sector = len(player.cur_sectors or ())
        ys = snap.yellow_sectors or []
        yellow = sector < len(ys) and bool(ys[sector])
        return (invalid and self._lap_flags["clear"]) or player.speed_kph < self.detector.stop_kph or yellow

    @staticmethod
    def _invalid_now(snap: Snapshot, player: CarSnap) -> bool:
        """Whether the game says now that the player's lap in progress will not count: its lap-invalid
        flag (extra["lap_invalid"], the telemetry's mLapInvalidated), or its count-lap flag gone below
        "count" on the lap (CarSnap.lap_counts False: mCountLapFlag, lapcount.py), the second word on
        it. In iRacing CarSnap.lap_counts False is the reader's own: the car off the track or a 1x on the
        lap (iracing_source.py)."""
        return bool(snap.extra.get("lap_invalid")) or getattr(player, "lap_counts", None) is False

    def _note_invalid(self, snap: Snapshot, player: CarSnap) -> None:
        """The game's word that the lap in progress is invalid: its lap-invalid flag (track limits, an
        off) set on it, having been clear on it (a flag carried over the line is the lap before's), or
        its count-lap flag gone below "count" on it (lapcount.py keeps the same rule). The lap goes in
        the lap log with "invalid" and what said so (_lap_invalid_from), and is no clean lap
        (_mark_lap): not for pace, best laps, comparisons, the practice data run or the car book, and
        the pace, sector and consistency keys leave it out, as the game does."""
        lap = player.laps + 1                    # the lap in progress, as its row will be numbered
        if self._invalid_watch.get("lap") != lap:
            self._invalid_watch = {"lap": lap, "clear": False}
        if not snap.extra.get("lap_invalid"):
            self._invalid_watch["clear"] = True
        elif self._invalid_watch["clear"]:
            self._invalid_laps.setdefault(lap, set()).add("lap_invalidated")
        if getattr(player, "lap_counts", None) is False:
            self._invalid_laps.setdefault(lap, set()).update(_counts_words(snap, "lap"))
        if len(self._invalid_laps) > 8:
            self._invalid_laps = {k: v for k, v in self._invalid_laps.items() if k >= lap - 4}

    def _lap_invalid_from(self, player: CarSnap, snap: Snapshot | None = None) -> list[str]:
        """What said the lap just completed (player.laps) is invalid: "count_lap_flag" (the game does not
        count it: mCountLapFlag, on the lap or in its verdict at the line, CarSnap.last_lap_counts),
        "lap_invalidated" (mLapInvalidated), or in iRacing "off_track" (the car left the track on it,
        PlayerTrackSurface) and "incident_1x" (a 1x on it, PlayerCarMyIncidentCount up by exactly 1):
        the reader's own inference, iracing_source.py; empty for a lap the game counts or does not say
        about."""
        found = set(self._invalid_laps.get(player.laps, ()))
        if getattr(player, "last_lap_counts", None) is False:
            found.update(_counts_words(snap, "last"))
        return sorted(found)

    def _learn_repair(self, snap: Snapshot, player: CarSnap, stop: dict) -> None:
        """A stop that repaired the car (Le Mans Ultimate): the seconds a dent point it took, for this
        class (stoptime.RepairRates). Not a stop made with a wheel or the bodywork off (its
        "lost_part": lostparts.py): that repair is not so many seconds a dent."""
        if snap.extra.get("game") != "lmu" or not stop.get("repaired") or stop.get("driver_change") \
                or stop.get("penalty_served") or stop.get("entry_seen") is False or stop.get("lost_part"):
            return                               # (first seen part-way through: the time it stood is not whole)
        self.repair_rates.learn(player.cls, stoptime.repair_rate(stop.get("still_s"), stop.get("menu_base_s"),
                                                                 stop.get("damage_before")))

    def _stand_now(self, take: dict | None, a: Assumptions) -> tuple[float, float, str]:
        """The time to stand still at the stop, as known now: (the part without the repair, the
        repair, where from). The game's live estimate of the menu as set (without its own repair)
        with the repair (state["damage"]: the game's figure above 0, else the app's estimate),
        "game"; else the stop as planned before the pit entry, without its planned repair, with the
        live one, "plan"; else an assumed service, "assumed". In the pit lane it is latched
        (_stand_in_pit): a figure that counts down as the crew works is not a shorter stop. The
        repair is _stand_repair_s: none when it was advised against and the menu is set so."""
        repair = self._stand_repair_s()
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

    # The new tyres a puncture takes: the axle of each tyre down ("Front Mediums. Keep Rears." for the
    # front left), so the two tyres on an axle stay alike; tyres down on both axles: all four.
    PUNCTURE_AXLE = {"FL": ("FL", "FR"), "FR": ("FL", "FR"), "RL": ("RL", "RR"), "RR": ("RL", "RR")}

    @staticmethod
    def _stop_fits(take: dict | None, corners: set) -> bool:
        """The stop's take fits new tyres on every one of `corners`."""
        if not take:
            return False
        if take.get("compound_change"):
            return True                                  # all four, of the other kind
        got = take.get("corners")
        if isinstance(got, list) and 0 < len(got) < 4:
            return corners <= set(got)
        return bool(take.get("new_tyres"))

    @classmethod
    def _puncture_want(cls, punct: list[str]) -> tuple[set, list[str]]:
        """The corners a puncture's stop fits new (PUNCTURE_AXLE): as a set, and in FL FR RL RR order."""
        want = set()
        for w in punct:
            want |= set(cls.PUNCTURE_AXLE[w])
        return want, [c for c in ("FL", "FR", "RL", "RR") if c in want]

    @classmethod
    def _puncture_fit(cls, take: dict, want: set, corners: list[str]) -> dict:
        """`take` as it is when it fits new tyres on `want`, else a copy that does (its fill kept)."""
        if cls._stop_fits(take, want):
            return take
        take = dict(take, new_tyres=True, compound_change=False)
        take.pop("corners", None)
        if len(corners) < 4:
            take["corners"] = corners
        return take

    @staticmethod
    def _puncture_guide(guide: dict, ns: dict) -> dict:
        """A locked plan's countdown (state["guide"]) made the puncture's or the lost part's stop (`ns`,
        from _puncture_stop, _lost_stop): this lap, with what that stop takes. A copy; the plan itself
        is not changed."""
        if guide.get("phase") not in ("run", "box"):
            return guide                                 # "BOX NOW" (no fuel for a lap) or "No more stops"
        return dict(guide, phase="box", headline="BOX THIS LAP", sub=f"Pit at the end of lap {ns['lap']}.",
                    stop_lap=ns["lap"], laps_until=0, take=ns["take"], then=list(ns.get("then") or []))

    def _puncture_pit(self, ns: dict, guide: dict | None, down: list[str]) -> dict | None:
        """In the pits with a tyre still punctured: the stop being made ("This stop", the stop box)
        fits new tyres on its axle at least, as the stop called for it did (its fill kept). `ns` is
        changed in place; returns the locked plan's guide to show (a copy when its take changes)."""
        want, corners = self._puncture_want(down)
        ns["puncture"] = list(down)
        if ns.get("take"):
            ns["take"] = self._puncture_fit(ns["take"], want, corners)
        if guide and guide.get("take"):
            fit = self._puncture_fit(guide["take"], want, corners)
            if fit is not guide["take"]:
                guide = dict(guide, take=fit)
        return guide

    def _puncture_stop(self, ns: dict, race: dict, punct: list[str], player: CarSnap) -> None:
        """A puncture (punctures.py): the next stop is made this lap and fits new tyres on the axle of
        each tyre down (PUNCTURE_AXLE), at least. A stop this lap that already does (all four new, or
        those corners) is kept as it is. Otherwise the rest of the race is planned from a stop this lap
        as the plans are (follow_plan; the corners through fixed_plan, else all four new); a plan that
        cannot fit them (no new set left) keeps its fill and fits them all the same: the tyre is down.
        With no burn figure yet (no plan can be made) the stop is the tyres alone. `ns`
        (state["next_stop"]) is changed in place; its "puncture" is the corners down."""
        lap = race["current_lap"]
        want, corners = self._puncture_want(punct)
        ns["puncture"] = list(punct)
        if ns.get("laps_until") == 0 and ns.get("lap") == lap and self._stop_fits(ns.get("take"), want):
            ns["phase"] = "box"
            return

        def this_lap(p):
            return bool(p and p["stops"] and p["stops"][0]["lap"] == lap)

        plan = first = None
        try:
            first = follow_plan(stop_lap=lap, **race)
            if this_lap(first) and self._stop_fits(first["stops"][0], want):
                plan = first
            elif this_lap(first) and len(corners) < 4:
                rates = self.tyres.per_lap
                known = self.tyres.tread is not None and all(r is not None for r in rates)
                plan = fixed_plan(stop_laps=[st["lap"] for st in first["stops"]], new_tyres=[corners],
                                  key="puncture", name="Puncture", made_now=True,
                                  corner_tread=self.tyres.tread if known else None,
                                  corner_rates=rates if known else None, **race)
            if not (this_lap(plan) and self._stop_fits(plan["stops"][0], want)):
                plan = follow_plan(stop_lap=lap, fresh_tyres=True, **race)
        except Exception:                                # noqa: BLE001 - a puncture call is never lost to the sums
            traceback.print_exc()
        best = next((p for p in (plan, first) if this_lap(p)), None)
        take, then = ({"lap": lap, "fuel_unknown": True}, []) if best is None else (best["stops"][0], [st["lap"] for st in best["stops"][1:]])
        take = self._puncture_fit(take, want, corners)
        ns.update(source=ns.get("source") or "puncture", phase="box", lap=lap, laps_until=0, take=take, then=then,
                  to_entry_laps=to_entry(lap, race["current_lap"], player.lap_frac, ns.get("entry_frac")))

    @staticmethod
    def _repair_fit(take: dict, dmg: dict) -> dict:
        """`take` as it is when it repairs the car (its "repair" True, with the repair's seconds in it),
        else a copy that does: "repair" True, and the repair (state["damage"]) added to its time stood
        when the stop had none in it. Its fill and tyres are kept."""
        if take.get("repair") is True and (take.get("repair_s") or not dmg.get("repair_s")):
            return take
        out = dict(take, repair=True)
        repair = round(dmg.get("repair_s") or 0.0)
        if not out.get("repair_s") and repair > 0:
            out["repair_s"] = repair
            if out.get("est_stop_s") is not None:
                out["est_stop_s"] = round(out["est_stop_s"] + repair)
        return out

    @staticmethod
    def _lost_of(dmg: dict) -> dict:
        return {"wheels": list(dmg.get("lost_wheels") or []), "bodywork": bool(dmg.get("lost_bodywork"))}

    def _lost_stop(self, ns: dict, race: dict, dmg: dict, player: CarSnap) -> None:
        """A wheel or the bodywork off (lostparts.py; `dmg` is state["damage"], "major"): the next
        stop is made this lap and repairs the car. A stop this lap already (a puncture's, the plan's)
        is kept, with the repair. Otherwise the rest of the race is planned from a stop this lap as the
        plans are (follow_plan: the repair, race["repair_s"], is in its time stood); with no burn
        figure yet the stop is the repair alone. `ns` (state["next_stop"]) is changed in place; its
        "lost" is what is off: {"wheels", "bodywork"}."""
        lap = race["current_lap"]
        ns["lost"] = self._lost_of(dmg)
        if ns.get("laps_until") == 0 and ns.get("lap") == lap and ns.get("take"):
            ns["take"] = self._repair_fit(ns["take"], dmg)
            ns["phase"] = "box"
            return
        first = None
        try:
            first = follow_plan(stop_lap=lap, **race)
        except Exception:                                # noqa: BLE001 - the call is never lost to the sums
            traceback.print_exc()
        if first and first["stops"] and first["stops"][0]["lap"] == lap:
            take, then = first["stops"][0], [st["lap"] for st in first["stops"][1:]]
        else:
            take, then = {"lap": lap, "fuel_unknown": True}, []
        ns.update(source=ns.get("source") or "damage", phase="box", lap=lap, laps_until=0,
                  take=self._repair_fit(take, dmg), then=then,
                  to_entry_laps=to_entry(lap, race["current_lap"], player.lap_frac, ns.get("entry_frac")))

    def _lost_pit(self, ns: dict, guide: dict | None, dmg: dict) -> dict | None:
        """In the pits with a wheel or the bodywork still off: the stop being made ("This stop", the
        stop box) repairs the car, as the stop called for it did. `ns` is changed in place; returns
        the locked plan's guide to show (a copy when its take changes)."""
        ns["lost"] = self._lost_of(dmg)
        if ns.get("take"):
            ns["take"] = self._repair_fit(ns["take"], dmg)
        if guide and guide.get("take"):
            fit = self._repair_fit(guide["take"], dmg)
            if fit is not guide["take"]:
                guide = dict(guide, take=fit)
        return guide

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
        estimate: iRacing) and no plan is locked: what the car takes is what the pit menu is set to.
        The plan's fill is the short end; the long end is the pit menu's fill where the game gives it
        (iRacing's PitSvFuel with fuel ticked, extra["pit_menu_fuel"]: the litres to add, up to the
        room in the tank; `fill_from` "menu"), else a full tank and full energy (`fill_from` "full"),
        and the range of the place (`hi`, `class_hi`) reaches the place after that longer stop
        (`fill_extra_s`: how much longer). In a Barcelona-shaped race without the estimate the plan's
        fill (energy to 75 %) stood 47 s, the menu's full fill 64 s: "Rejoin P14", and the car came
        out P19. A menu that puts in no more than the plan leaves the place as it is (the menu fuel
        check says when it is too little: menufuel.py). A locked plan's fill is the one the calls ask
        for."""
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
        menu = snap.extra.get("pit_menu_fuel") if snap.extra.get("game") == "iracing" else None
        menu_l = menu.get("set_l") if isinstance(menu, dict) and menu.get("add") else None
        if isinstance(menu_l, (int, float)) and not isinstance(menu_l, bool) and math.isfinite(menu_l) \
                and menu_l >= 0:
            # The pit menu's fuel (iRacing): the litres it adds, no more than the room in the tank.
            put = min(float(menu_l), max(0.0, cap - fuel_in))
            full_s, fill_from = (a.stationary_s + put / a.refuel_l_per_s if round(put, 1) > 0 else 0.0), "menu"
        else:
            full_s, fill_from = a.stationary_s + max(0.0, cap - fuel_in) / a.refuel_l_per_s, "full"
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
                 fill_extra_s=round(extra, 1), fill_from=fill_from)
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

    # -- the car book: what a practice data run measured for this car here (datarun.py) ---------------
    def _take_book(self) -> None:
        """The car book handed over by set_car_book, taken up (in update() only): the entries read
        from the book before are read again from this one."""
        (self._car_book,), self._book_in = self._book_in, None
        self._book_entries.clear()
        self._practice_seen.clear()

    def _book_entry(self, snap: Snapshot, player: CarSnap, cat: str | None = None) -> dict | None:
        """The car book's entry for this car at this track on this kind of tyre (`cat`, else the
        kind fitted; a kind not known is taken as dry, as for earlier sessions): what a practice data
        run measured (datarun.CarBook.entry). The car is its MODEL as the source gives it
        (extra["car"]), else the class stands in, as the data run keeps it. Read once a session for
        each game, track, car and kind, never at every update. A book that cannot be read is no book."""
        book = self._car_book
        if book is None:
            return None
        cat = cat or self.compounds.player_cat
        kind = cat if cat in datarun.KINDS else "dry"
        game = snap.extra.get("game")
        car = _car_model(snap.extra.get("car")) or player.cls
        # The burn and the wear at this session's multipliers (the book keeps them at 1x: datarun.at_rules);
        # read again when the game's session settings first answer.
        rules = datarun.multipliers(snap.extra.get("session_rules"))
        key = (game, snap.track_name, car, kind, rules["fuel_x"], rules["wear_x"])
        if key not in self._book_entries:
            try:
                got = book.entry(game, snap.track_name, car, kind)
            except Exception:                      # noqa: BLE001 - a book that cannot be read is no book
                got = None
            got = datarun.at_rules(got, rules) if isinstance(got, dict) and isinstance(got.get("fig"), dict) else None
            self._book_entries[key] = got
        return self._book_entries[key]

    def _book_figures(self, snap: Snapshot, player: CarSnap, cat: str | None = None,
                      any_wet: bool = False) -> dict[str, dict]:
        """The car book's figures for this car here on this kind of tyre (_book_entry): {name: {"v",
        "from": "measured" or "game"}} by raceplan.FIGURES' names, only those inside their range;
        {} with no entry. The lap, the burn, the wear, the fade and the out-lap (BOOK_TRACK_FIGS)
        only when the track now fits the kind as the run was made on it (a dry kind on a dry track,
        an inter or wet kind on a wet one), as for the wear (_seed_tyres); else earlier sessions in
        this wetness speak for them. `any_wet`: whatever the track is now (the dry reference)."""
        e = self._book_entry(snap, player, cat)
        cat = cat or self.compounds.player_cat
        fits = any_wet or ((cat if cat in datarun.KINDS else "dry") == "dry") == (self._band() == "dry")
        out: dict[str, dict] = {}
        for name, f in ((e or {}).get("fig") or {}).items():
            if not fits and name in BOOK_TRACK_FIGS:
                continue
            if isinstance(f, dict) and f.get("from") in ("measured", "game"):
                v = raceplan.values({name: f.get("v")}).get(name)
                if v is not None:
                    # (with the laps it rests on and the day it was measured: what Claude is told)
                    out[name] = {"v": v, "from": f["from"], "n": f.get("n"), "at": f.get("at")}
        return out

    def _book_v(self, name: str, measured: bool = True, fig: dict | None = None) -> float | None:
        """One figure of this update's car book figures (_book_fig, or `fig`): only one the run
        measured (`measured`), else the game's as the run read it too. None when there is none."""
        f = (self._book_fig if fig is None else fig).get(name)
        if f is None or (measured and f["from"] != "measured"):
            return None
        return f["v"]

    def _practice_state(self, snap: Snapshot, player: CarSnap) -> dict:
        """state["practice"]: the practice data behind this session's figures. {"book": the car book
        has this car here on the tyres fitted (its figures are used by themselves from lap 1, each
        until this session has its own), "at": the day that entry was measured ("YYYY-MM-DD"),
        "track_temp_c", "air_temp_c": what it was measured at (C; None when the game gave none),
        "required": no practice data is stored for this car here at all, so the figures are earlier
        sessions' (not practice) and assumed ones: the pages say "Practice Track Data Required"}."""
        e = self._book_entry(snap, player)
        return {"book": e is not None, "at": e.get("at") if e else None,
                "track_temp_c": e.get("track_temp_c") if e else None, "air_temp_c": e.get("air_temp_c") if e else None,
                "required": e is None and not self._practice_stored(snap, player)}

    def _practice_stored(self, snap: Snapshot, player: CarSnap) -> bool:
        """Whether there is practice data for this car at this track: the car book has it on any kind
        of tyre, or the lap logs hold an earlier practice session here in this class
        (history.has_practice), or this session is practice and has history.SEED_MIN_LAPS clean laps
        of its own, or a data run saved its figures this session. The book and the logs are read
        once a session for each car here, and again when none was found and the car book is then
        seen to hold a practice session done for it (_sessions_state)."""
        if self._run_saved == DATARUN_SAVED:
            return True
        if session_kind(snap.extra) in ("Practice", "Test day") \
                and sum(1 for e in self.lap_log if e.get("clean")) >= history.SEED_MIN_LAPS:
            return True
        game = snap.extra.get("game")
        car = _car_model(snap.extra.get("car")) or player.cls
        key = (game, snap.track_name, car, player.cls)
        if key not in self._practice_seen:
            found = False
            if self._car_book is not None:
                try:
                    found = self._car_book.newest(game, snap.track_name, car) is not None
                except Exception:                  # noqa: BLE001 - a book that cannot be read is no book
                    found = False
            if not found and self._log_dir:
                try:
                    found = history.has_practice(self._log_dir, _slug(snap.track_name), player.cls, game=game,
                                                 skip_file=self._log_file.name if self._log_file else None)
                except (OSError, ValueError, TypeError):
                    found = False
            self._practice_seen[key] = found
        return self._practice_seen[key]

    def _burn_rates(self, snap: Snapshot, player: CarSnap) -> tuple[float | None, float | None, str | None]:
        """Fuel and energy per lap for the plans, and where the fuel figure comes from. This session's
        own figure as soon as it has one counted lap; until then a practice data run's for this car
        here (the car book, "book"), else earlier sessions' in these conditions (seeded, "history"),
        and failing those the provisional figure from the lap in progress. After a change of kind of
        tyre, the laps on the kind fitted now (see _burn_on)."""
        fuel = self._burn_on("fuel", self.fuel.per_lap, snap.elapsed_s)
        energy = self._burn_on("energy", self.energy.per_lap, snap.elapsed_s)
        burn_from = "laps" if fuel else None
        # Where each figure comes from and the laps it rests on, for Claude (summary's "sources"):
        # this session's whole laps, the lap in progress (no whole lap yet), the car book or history.
        # After a change of kind of tyre (_burn_on): the laps on the kind fitted now, or what the plans
        # expected on it at the change.
        own = {}
        for k, v, t in (("fuel", fuel, self.fuel), ("energy", energy, self.energy)):
            on = self._burn_on_src.get(k)
            own[k] = None if not v else {"from": on[0], "laps": on[1]} if on else \
                {"from": "session" if t.samples else "lap_in_progress", "laps": len(t.samples)}
        if not self.fuel.samples or (snap.energy_pct is not None and not self.energy.samples):
            seed = self._history_seed(snap, player)
            book_fuel, book_energy = self._book_v("fuel_per_lap"), self._book_v("energy_per_lap")

            def book(name: str) -> dict:
                f = self._book_fig.get(name) or {}
                return {"from": "book", "laps": f.get("n"), "measured_on": f.get("at")}

            def hist() -> dict:
                return {"from": "history", "laps": seed.get("laps"), "sessions": seed.get("sessions")}
            if not self.fuel.samples and book_fuel:
                fuel, burn_from, own["fuel"] = book_fuel, "book", book("fuel_per_lap")
            elif seed and not self.fuel.samples and seed.get("fuel_per_lap"):
                fuel, burn_from, own["fuel"] = seed["fuel_per_lap"], "history", hist()
            if snap.energy_pct is not None and not self.energy.samples:
                if book_energy:
                    energy, own["energy"] = book_energy, book("energy_per_lap")
                elif seed and seed.get("energy_per_lap"):
                    energy, own["energy"] = seed["energy_per_lap"], hist()
        if snap.energy_pct is None:
            own["energy"] = None
        self._burn_src = own
        return fuel, energy, burn_from

    def _seed_tyres(self, snap: Snapshot, player: CarSnap) -> None:
        """No wear rate yet for the condition now: a practice data run's for this car here (the car
        book: the wheel that wears fastest, taken for all four), else earlier sessions' figure for
        it, if they have one."""
        key = self.tyres.condition
        if not key or key in self.tyres.seeds or any(r is not None for r in self.tyres.rates(key)):
            return
        cat = self.compounds.player_cat
        kind = cat if cat in datarun.KINDS else "dry"
        wear = self._book_v("wear_per_lap")
        if wear and key == f"{kind}-{'dry' if kind == 'dry' else 'wet'}":
            self.tyres.seed(key, [wear] * 4, "book", laps=(self._book_fig.get("wear_per_lap") or {}).get("n"))
            return
        seed = self._history_seed(snap, player)
        if seed and key.startswith(("dry" if cat == "unknown" else cat) + "-") \
                and (seed.get("band") != "dry") == key.endswith("-wet"):
            self.tyres.seed(key, seed.get("wear_per_lap"), laps=seed.get("laps"))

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
        # What changing now is weighed against: the plan the driver is on (the locked one; else the race
        # plan while it is followed, its own stops; else the one the calculated ranking recommends:
        # strategist.pick). Against the race plan's own stops, "Box for wets" is not understated as
        # "at the next stop" for a stop the race plan does not make, and the race plan's stop is
        # where the change goes when waiting for it pays.
        base = None
        lk = self._locked
        if plans and lk and race["fuel_per_lap"]:
            save = max(0.0, (1.0 - lk["fuel_target"] / race["fuel_per_lap"]) * 100.0) if lk["fuel_target"] else 0.0
            base = follow_plan(stop_lap=lk["stop_lap"], save_pct=save, fresh_tyres=lk["fresh_tyres"],
                               for_tyres=lk["for_tyres"], **race)
        if plans and base is None and lk is None:
            base = self._race_plan_base(snap, race)
        if plans and base is None:
            base = strategist_pick(plans)
        # The tyres on the car will not reach that plan's next tyre stop (or the flag) inside the wear
        # limit at the wear this set has measured (wets on a drying track wear fast): a stop for tyres
        # is needed anyway, at the last lap they reach. Changing kind now is weighed against that stop
        # (the tyre change is no extra cost of stopping now), not against a plan that has no stop.
        short = self._tyres_last_lap(race, base) if plans and base is not None else None
        if short is not None:
            first = base["stops"][0]["lap"] if base["stops"] else None
            at = short if first is None else min(short, first)
            base = follow_plan(stop_lap=at, fresh_tyres=True, **race) or base
        sizing: dict = {}

        def size(to: str, gain: float | None) -> dict:
            """The change to `to` as the plans will have it (crossover.assess weighs stopping now on
            it): the lap time expected on the new kind and, in a race the clock ends, how many laps fit
            after the stop at it; its burn; its sets and wear. Worked out once an update for each."""
            key = (to, gain)
            if key not in sizing:
                # (a practice data run on that kind for this car here, the car book, before earlier sessions)
                lap_s = self.crossover.expected_lap(
                    snap.elapsed_s, ref_lap=ref_lap, player_cat=cat, to=to, gain=gain,
                    history_lap=self._book_v("lap_s", fig=self._book_figures(snap, player, to))
                    or self._history_lap(snap, player, self._band(), to),
                    history_dry_ref=self._dry_reference(snap, player))
                fuel_new, energy_new = self._new_kind_burn(snap, player, to)
                max_laps = snap.extra.get("max_laps")
                # A race with a lap limit is sized on the clock only when the clock ends it first.
                timed = not max_laps or bool(self.race_length.clock_binds)
                sizing[key] = {
                    "to": to, "name": book.name_for(to), "gain_s_per_lap": gain or 0.0,
                    "sets_left": self.tyres.sets_left_for(to), "tyre_rate": self._rate_for(to, snap, player),
                    "laps_factor": ref_lap / lap_s if lap_s and ref_lap and timed else None,
                    "laps_max": max(0.0, max_laps - player.laps - player.lap_frac) if max_laps and timed else None,
                    "fuel_per_lap": fuel_new, "energy_per_lap": energy_new, "expected_lap_s": lap_s}
            return sizing[key]

        xo = self.crossover.assess(
            snap.elapsed_s, ref_lap=ref_lap, player_cat=cat, weather=self.weather, plans=plans, base=base,
            race=race, follow=follow_plan, in_pit=player.in_pit, has=book.has, sets_left=self.tyres.sets_left_for,
            history_laps=lambda kind, band_: self._xo_history_laps(snap, player, kind, band_),
            history_dry_ref=self._dry_reference(snap, player), others_on=others_on, available=book.available,
            size=size, dry_name=self._dry_name())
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

    def _dry_name(self) -> str | None:
        """The game's name of the car's dry compound ("Medium"), so the crossover's calls say "Box for
        Mediums" and never "slicks" when it is known: the compound on the car when it is a dry one,
        else the first dry one the car's own list has (a GT3 in Le Mans Ultimate: Medium and Wet).
        None when neither says (then "slicks")."""
        book = self.compounds
        for n in [book.player_name] + list(book.available or []):
            n = str(n or "").strip()
            if n and "/" not in n and compound_category(n) == "dry":
                return n
        return None

    def _tyres_last_lap(self, race: dict, plan: dict | None) -> int | None:
        """Whether the tyres on the car will not reach the first stop of `plan` that changes them (a
        stop for new tyres, a change of kind, or the corners with the worst wheel in them), else the
        flag (the laps to it as they most likely are), inside the wear limit, at the wear this set
        has measured: the worst wheel's tread and wear a lap from this session's own laps in these
        conditions (TyreTracker.wear_from "laps": wets on a drying track wear fast, and the rate
        follows as the laps come in; never a rate from earlier sessions, the car book or the other
        track state), on the kind of tyre on the car, once this set has run tyres.MIN_LAPS laps (just
        out on a new set, the lap it began on another kind still reads as that kind's: the Mediums
        fitted after wets are not judged on the wets' wear). The last lap whose end they reach inside
        the limit (a stop at the end of it; this lap at the soonest), when they will not; None when
        they will, or nothing is measured."""
        tread, rate, limit = race.get("tyre_tread"), race.get("tyre_rate"), race.get("tyre_threshold")
        to_go = self._likely_to_go
        if to_go is None:
            to_go = race.get("laps_to_finish")
        t = self.tyres
        if tread is None or not rate or rate <= 0 or limit is None or to_go is None or t.wear_from != "laps" \
                or t.set_laps < TYRE_MIN_LAPS or not str(t.condition or "").startswith(self.compounds.player_cat + "-"):
            return None
        lap = race["current_lap"]
        at = lap - 1 + (race.get("lap_frac") or 0.0)
        reach = at + max(0.0, (tread - limit) / rate)
        worst = self.tyres.worst()
        wheel = raceplan.WHEELS[worst[0]] if worst else None
        end = at + to_go
        for s in (plan or {}).get("stops") or []:
            corners = s.get("corners")
            part = isinstance(corners, (list, tuple)) and 0 < len(corners) < 4
            if s.get("compound_change") or (s.get("new_tyres") and (not part or wheel in corners)):
                end = min(end, float(s["lap"]))
                break
        if reach >= end - 1e-6:
            return None
        return max(lap, int(math.floor(reach + 1e-9)))

    def _xo_tyres_coming(self, xo: dict | None, lap: int, short: int) -> bool:
        """Whether the crossover's change to the other kind of tyre will see to tyres that will not
        last (_tyres_last_lap: they reach lap `short`), so the plan is not changed to new tyres of the
        kind on the car first: it says box for that kind now, or it is watching it and boxing for it
        now already pays (`worth_s` > 0: weighed against a tyre stop at `short`, _crossover) while its
        hold runs, and the tyres reach past this lap (on the lap they must stop, the plan is changed
        whatever)."""
        if not xo or not xo.get("to") or xo["to"] == self.compounds.player_cat:
            return False
        if xo.get("call") == "box":
            return True
        return xo.get("status") == "watch" and (xo.get("worth_s") or 0.0) > 0.0 and short > lap

    def _base_tyre_stop(self, b: dict, race: dict, laps: list[int], tyres: list, short: int,
                        worked) -> dict | None:
        """The race plan's stops with new tyres by lap `short` (the last lap the tyres on the car reach
        inside the wear limit: _tyres_last_lap), worked (`worked`: plans.fixed_plan from the live
        numbers): {"laps", "tyres", "live"}. The latest planned stop by then takes new tyres; else
        the next stop is moved to that lap, with new tyres; else a stop for new tyres is added there
        (no stop left, or the moved stop leaves a stint the car cannot run). A plan planned corner by
        corner (the Race Day Brief's) has its corners worked again for those stops (_base_corners:
        the plan's own where they now hold, else from the wear now by the brief's rule), and that is
        taken when it keeps the tyres inside the limit; else all four. None when none of these can
        be followed."""
        laps, tyres = list(laps), list(tyres)
        before = [i for i, n in enumerate(laps) if n <= short]
        tries = []
        if before:
            i = before[-1]
            tries.append((laps, tyres[:i] + [True] + tyres[i + 1:]))
        else:
            tries.append(([short] + laps[1:], [True] + tyres[1:]))
            tries.append(([short] + laps, [True] + tyres))
        first = None
        for stop_laps, new_tyres in tries:
            if not stop_laps or (len(stop_laps) > 1 and stop_laps[0] >= stop_laps[1]):
                continue
            for picked in (self._base_corners(b, race, stop_laps, new_tyres), new_tyres):
                live = worked(stop_laps, picked)
                if live is None:
                    continue
                got = {"laps": list(stop_laps), "tyres": list(picked), "live": live}
                if self._tyres_last_lap(race, live) is None:
                    return got
                first = first or got
        return first

    def _race_plan_base(self, snap: Snapshot, race: dict) -> dict | None:
        """The race plan as the crossover weighs a change of tyre kind against it: its own stops still
        to make and its tyre choices, from the live numbers (plans.fixed_plan, as _base_guide works
        it: with the margin every fill carries, else with none). Only while it is followed with
        nothing locked; None otherwise, or when it cannot be worked now."""
        b = self._base_on(snap)
        if b is None or b["key"] != "raceplan" or b["status"] != "following" or not race["fuel_per_lap"] \
                or race["laps_to_finish"] is None:
            return None
        for margin in (BASELINE_MARGINS[0], BASELINE_MARGINS[-1]):
            got = fixed_plan(stop_laps=b["stop_laps"], new_tyres=b["new_tyres"], key="raceplan",
                             name=f"Race plan: {b['name']}", made_now=True,
                             **dict(race, margin_laps=margin, tyre_sets_left=self._base_sets_left(race, b["new_tyres"])))
            if got is not None:
                return got
        return None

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

    def _rate_for(self, cat: str, snap: Snapshot | None = None, player: CarSnap | None = None) -> float | None:
        """Tyre wear per lap on another kind of tyre in the conditions now (the wheel that wears
        fastest, as all four are new after the change): for the plans after a change of kind."""
        w = self.weather.now
        wet = w.wetness if w is not None else None
        rates, _from = self.tyres.rates_for(f"{cat}-{'wet' if wet is not None and wet >= TRACK_WET_FROM else 'dry'}")
        known = [r for r in rates if r]
        if not known and snap is not None and player is not None:
            # None of its own: a practice data run on that kind for this car here (the car book).
            return self._book_v("wear_per_lap", fig=self._book_figures(snap, player, cat))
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
        """A dry lap on slicks: a practice data run's for this car here (the car book), else earlier
        sessions' here (the crossover's fallback for the player's dry pace when this session has no
        dry lap)."""
        book = self._book_v("lap_s", fig=self._book_figures(snap, player, "dry", any_wet=True))
        if book:
            return book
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
                word = xo.get("to_word") or CAT_WORDS.get(seen[1], seen[1])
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
            # Stops still to make, an estimate with its range (pitbook.stops_left); None: not known.
            row["stops_left"] = self._left.get(int(cid))
        out["learnt"] = self._learnt_state(models)
        return out

    def _learnt_state(self, models: dict) -> dict | None:
        """state["stops"]["learnt"]: the stand book's figures for the classes in the field at this
        track, each with where it came from, the stops that carry it and how sure (pitbook.View.summary).
        None with no book. Made again only when the view or the classes change. "problem": None, or
        in words why the book's figures are not in use (it could not be read: _book_read)."""
        if self._view is not None:
            race_min = round(self._race_s / 60.0) if self._race_s else None
            key = (id(self._view), tuple(sorted(models)), race_min)
            if self._learnt_cache is None or self._learnt_cache[0] != key:
                got = self._book_read(lambda view: {**view.summary([c for c in sorted(models) if c], race_min),
                                                    "problem": self._book_problem})
                self._learnt_cache = None if got is None else (key, got)
            if self._learnt_cache is not None:
                return self._learnt_cache[1]
        if self.book is None:
            return None
        return {"track": None, "rev": self.book.rev, "classes": {}, "problem": self._book_problem}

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
        cap = snap.fuel_capacity_l
        burns = []
        if self.fuel.per_lap and cap and cap > 0:
            burns.append(self.fuel.per_lap / cap)
        if self.energy.per_lap and snap.energy_pct is not None:
            burns.append(self.energy.per_lap / 100.0)

        def model_of(a: Assumptions, source: str) -> stopwatch.PitModel:
            fuel_tank = cap / a.refuel_l_per_s if cap and cap > 0 and a.refuel_l_per_s > 0 else None
            energy_tank = 100.0 / a.energy_pct_per_s if snap.energy_pct is not None and a.energy_pct_per_s > 0 else None
            return stopwatch.PitModel(
                base_s=a.stationary_s, fuel_tank_s=fuel_tank, energy_tank_s=energy_tank, tyres4_s=a.tyre_change_s,
                swap_s=a.driver_swap_s, swap_alongside=a.swap_with_fuel, burn_frac=max(burns) if burns else None,
                source=source, concurrent=snap.extra.get("game") == "iracing")

        mine = cls == player.cls
        got = model_of(pit["assume"], pit["shown"]["source"] if mine else "assumed")
        if mine:
            # The stand book is seeded with the game's own figures as given, even where a practice
            # data run's (the car book, source "book") stand in for them in the plans.
            game_a = pit.get("game_assume")
            self._seed_book(snap, player, got if game_a is None else model_of(game_a, "game"))
        if self._view is not None:
            # The figures learnt from past stops, where they are sure enough (pitbook.View.model): the
            # game's own for the player's class stay; each learnt figure is named in the model's parts.
            got = self._book_read(lambda view, today=got: self._checked_model(view, cls, today), got)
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
            seen = self.rival_laps.times(c.id)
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
            elif seen:
                own[c.id] = statistics.median(seen)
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
            stop_s = m.stop_s(a.pit_lane_loss_s)     # (the player's own lane + its stand: one lane on both sides)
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
                book = self._book_due.get(c.id) if due is None else None
                if book is not None:
                    # Nothing of its own or its class's says when, but the pit book says it has a stop
                    # still to make on stints of a length learnt here (the block Claude is sent: its stops
                    # made, its last stop's lap, its stops still to make and the stint lengths). Taken to
                    # stay out, it was counted ahead of a stop of ours however long its stint had run:
                    # a car due in before ours, or around it, does not stay ahead. Its next stop is taken
                    # at the latest lap of that range (a bound: the place counts it stopped only when it
                    # is surely in and out by then), and the earliest widens the range of the place
                    # ("P6 to P8") rather than guess. A tank (the player's class) can only bring the
                    # latest lap forward; a range past the finish is no stop.
                    lo_b, hi_b = max(book[0], c.laps + 1), book[1]
                    tank = self._tank_due.get(c.id)
                    if tank is not None:
                        hi_b = min(hi_b, tank)
                    end_b = self._race_laps_now
                    if end_b is not None:
                        hi_b = min(hi_b, end_b)
                    if hi_b >= c.laps + 1 and lo_b <= hi_b:
                        due, lo_lap, hi_lap, unknown, bound, tank_only = hi_b, lo_b, hi_b, True, True, True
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
        self._left = {}
        self._book_due = {}
        pit = self._stop_ctx[2] if getattr(self, "_stop_ctx", None) else None
        cars = {c.id: c for c in order}
        race_min = self._race_s / 60.0 if self._race_s else None
        me_x = player.laps + player.lap_frac
        for cls, ids in by_cls.items():
            stats = uc.class_stops(self.stints, ids)
            learnt = None
            if self._view is not None and pit is not None:
                m0 = self._stop_model(cls)
                learnt = self._learnt_service(snap, cls, cls == player.cls, tank, pit["assume"].pit_lane_loss_s,
                                              m0.base_s if m0 is not None else pit["assume"].stationary_s)
            seen_stint = self._book_read(lambda view: self._checked_stint(view, cls, race_min))
            # Earlier races here, when they can be this kind of race: never stops later than the
            # player's own range on a tank (same class only: another class runs another car).
            hist = self._class_history(snap, cls)
            if cls == player.cls:
                hist = uc.check_history(hist, tank)
                self._early_seen = uc.early_stops(stats, hist, tank)
            for cid in ids:
                st = self.stints.cars.get(cid)
                if st is not None:
                    out[cid] = uc.rival_stop(st, stats, hist, tank if cls == player.cls else None, learnt=learnt)
                    if cls == player.cls:
                        self._tank_due[cid] = uc.tank_stop(st, tank)
                    left = self._stops_left(cars[cid], st, stats, seen_stint, tank if cls == player.cls else None, me_x)
                    if left is not None:
                        self._left[cid] = left
                        # The pit book's stops still to make rest on the stint lengths learnt at this track
                        # (its own stints and its class's this race say nothing): with one or more still to
                        # make, its next stop falls between its last stop plus the shortest and the longest
                        # of them. For the rejoin sums (_rejoin_field), as a range only.
                        if left.get("from") == "learnt" and seen_stint and max(left["n"], left["hi"]) >= 1:
                            last = st.stops[-1] if st.stops else 0
                            self._book_due[cid] = (last + int(round(seen_stint["lo"])),
                                                   last + int(round(seen_stint["hi"])))
        return out

    def _stops_left(self, c: CarSnap, st: uc.CarStint, stats: dict, seen_stint: dict | None, tank: float | None,
                    me_x: float) -> dict | None:
        """A car's stops still to make (pitbook.stops_left): (laps left - laps still on its tank) over
        its stint length, rounded up, with the range its shortest and longest stints give. The stint:
        its own this race, else its class's this race, else the lengths learnt for the class at this
        track, else a tank's laps (the player's class). Its laps left: the race's laps for the player
        (as of the last update), scaled by how far it has run against the player. None when a figure
        is missing, or for a car first seen mid-stint with no stop since."""
        end = self._race_laps_now
        if end is None or (not st.stops and st.first_laps > 1):
            return None
        x = c.laps + c.lap_frac
        if me_x > 2.0 and x > 0:
            end = end * x / me_x
        own = st.lengths()
        pool = uc._usable(stats, "lengths") or uc._usable(stats, "first")
        if own:
            length, lo, hi, src = statistics.median(own), min(own), max(own), "its stints"
        elif pool:
            length, lo, hi, src = statistics.median(pool), min(pool), max(pool), "class"
        elif seen_stint:
            length, lo, hi, src = seen_stint["laps"], seen_stint["lo"], seen_stint["hi"], "learnt"
        elif tank:
            length, lo, hi, src = tank, tank, tank, "tank"
        else:
            return None
        got = pitbook.stops_left(end - x, x - (st.stops[-1] if st.stops else 0), length, lo, hi)
        return None if got is None else {**got, "from": src}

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
            # (Not one driven at the monitor or by the AI, model.not_driven: not the driver's cold tyres.)
            if cold["exit"] is not None and cold["exit"] < ends[0] and sectors and not lap_done.get("not_driven"):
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
        # Not measured from this session's laps yet: a practice data run's figure for this car here
        # (the car book), else assumed.
        book_c = None if fuel_c else self._book_v("fuel_s_per_l")
        c_fuel, fuel_from = (fuel_c[0], "laps") if fuel_c else (book_c, "book") if book_c is not None \
            else (uc.FUEL_S_PER_L, "assumed")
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
            self._fade_own = True
        elif not self._fade_own and self._book_v("fade_s_per_lap") is not None:
            # No fade of its own on any set yet: the practice data run's for this car stands in for it.
            pools.setdefault(player.cls, []).append(self._book_v("fade_s_per_lap"))
        cls_fade = {cls: statistics.median(v) for cls, v in pools.items()}
        pool = pools.get(player.cls) or []
        return {"c_fuel": c_fuel, "fuel_from": fuel_from,
                "fuel_se": uc.FUEL_SE_MEASURED if fuel_c or book_c is not None else uc.FUEL_SE_ASSUMED,
                "key": key, "done": done, "mine": mine, "fade": fade, "fades": fades, "cls_fade": cls_fade,
                "class_fade": cls_fade.get(player.cls),
                "class_fade_se": max(0.05, (max(pool) - min(pool)) / 2.0) if len(pool) > 1 else 0.15,
                "burn": burn, "player": player}

    # The lane loss figures that hold a cold out-lap already: in-lap and out-lap against ordinary laps
    # (the player's own stops, or a practice data run's: raceplan.py leaves the cold out-lap out too).
    LANE_HOLDS_COLD = ("measured", "measured once", "book")

    def _plan_pace(self, ctx: dict, player: CarSnap) -> dict | None:
        """What the live plans lose on track as well as in the pits (plans.build_plans' `pace`): only
        figures that were measured, never assumed ones. The fade: the player's own on the set on the
        car once it has uc.OFFER_MIN_LAPS clean laps (the laps an undercut is offered on), taken at
        the low end of its range (the fade less uc.t90 x its uncertainty, as the undercut is judged:
        a fade the laps cannot tell from noise counts for nothing). With the fuel effect measured it
        is taken off the laps; with it only assumed the laps are taken as they are (their trend, the
        fade less the fuel burnt off: never the assumed figure, and never more than the fade). Until
        the set has those laps, a practice data run's for this car here on these tyres (the car book).
        The fuel effect: measured from this session's laps, else the car book's. The cold out-lap:
        this session's out-laps on new sets, else the car book's, and only while the pit lane loss
        does not hold one already (LANE_HOLDS_COLD). The tyre age: the laps the set has done, and the
        part of this lap. Each figure None when not measured, and each says where it came from
        ("laps", "book" or None); None when none of the three is measured (the plans as before)."""
        fade, fade_from = None, None
        fuel_from = ctx.get("fuel_from") if ctx.get("fuel_from") in ("laps", "book") else None
        fuel = ctx.get("c_fuel") if fuel_from else None
        own = ctx.get("fade") if fuel_from else uc.fit_fade(ctx.get("mine") or [], 0.0)
        if own and own.get("laps", 0) >= uc.OFFER_MIN_LAPS:
            low = own["s_per_lap"] - uc.t90(own["laps"] - 2) * own["se"]
            if low > 0:
                fade, fade_from = low, "laps"
        elif self._book_v("fade_s_per_lap") is not None:
            fade, fade_from = self._book_v("fade_s_per_lap"), "book"
        cold, cold_from = None, None
        if getattr(self, "_lane_from", None) not in self.LANE_HOLDS_COLD:
            if self._cold_samples:
                cold, cold_from = statistics.median(self._cold_samples), "laps"
            elif self._book_v("cold_tyre_s") is not None:
                cold, cold_from = self._book_v("cold_tyre_s"), "book"
        if fade is None and fuel is None and cold is None:
            return None
        return {"fade_s_per_lap": None if fade is None else round(fade, 4), "fade_from": fade_from,
                "tyre_age_laps": round(max(0.0, (ctx.get("done") or 0) + player.lap_frac), 2),
                "fuel_s_per_l": None if fuel is None else round(fuel, 4), "fuel_from": fuel_from,
                "cold_tyre_s": None if cold is None else round(cold, 2), "cold_from": cold_from}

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
            # Its pace is the middle of its laps since its last stop (_rejoin_field): new tyres
            # take off its fade x their tyre age. With none (in the pits now, or just out) its pace is
            # already for new tyres (_rejoin_field): nothing more.
            n_c = len(uc.pace_laps(st.clean)[-5:])            # its pace laps (_rejoin_field)
            age = st.laps + 1 - st.start
            others[cid] = max(0.0, rate * (age - (n_c + 1) / 2.0)) if n_c and not self._pit_in.get(cid) else 0.0
            fades[cid] = rate
            worn[cid] = rate * (n_c + 1) / 2.0 if n_c else 0.0
        return {"fresh_s": fresh, "fade_s": rate_p, "fresh_by_car": others, "fade_by_car": fades,
                "worn_by_car": worn, "worn_s": worn_s, "cold_s": self._cold_or()}

    # -- the pit cycle result (pitcycle.py) ------------------------------------
    def _pit_cycle_tick(self, snap: Snapshot, player: CarSnap, order: list[CarSnap], ref_lap: float | None,
                        state: dict, over: bool, fcy: bool, is_race: bool) -> dict:
        """state["pit_cycle"]: how the stops worked out against a class rival (pitcycle.PitCycle), with
        the class cars directly ahead and behind, the undercut's and cover's cars (the attack's target
        on offer, the car behind whose risk is shown, the locked one's), every car's stop records
        (stopwatch.py), the player's repair and penalties as it goes in, and each watched car's gap
        (+: the player ahead), the same lap only. Only in a race, and nothing after the finish."""
        same = [c for c in order if c.cls == player.cls]
        i = same.index(player)
        neighbours = [same[j].id for j in (i - 1, i + 1) if 0 <= j < len(same)]
        u = state.get("undercut") or {}
        a, d = u.get("attack") or {}, u.get("defence") or {}
        targets = set()
        if a.get("offered") and (a.get("target") or {}).get("id") is not None:
            targets.add(a["target"]["id"])
        if d.get("risk") and (d.get("rival") or {}).get("id") is not None:
            targets.add(d["rival"]["id"])
        lk = (self._locked or {}).get("target") or {}
        if (self._locked or {}).get("key") in ("undercut", "cover") and lk.get("id") is not None:
            targets.add(lk["id"])
        cars = {c.id: c for c in same if c.id != player.id}
        gaps = {cid: self._cycle_gap(player, cars[cid], ref_lap)
                for cid in self.pit_cycle.watching(neighbours, targets) if cid in cars}
        pen = self.penalties
        own = {"repair_s": self._stand_repair_s() if self._damage else 0.0,
               "penalty_due": bool(pen.known and pen.outstanding > 0),
               "served_s": [e.get("served_s") for e in pen.events if e.get("how") == "served"]}

        def stops(cid: int) -> list:
            b = self.stopwatch.cars.get(cid)
            return list(b.stops) if b is not None else []

        self.pit_cycle.update(snap.elapsed_s, me=player, cars=cars, gaps=gaps, stops=stops,
                              lap_s=ref_lap or self._pace(player, None), race=is_race and not over,
                              quiet=fcy, own=own, neighbours=neighbours, targets=targets)
        return self.pit_cycle.state()

    # -- catch or defend at the end (endgap.py) ---------------------------------------------------
    def _end_gap_tick(self, snap: Snapshot, player: CarSnap, order: list[CarSnap], state: dict,
                      lap_done: dict | None, over: bool, fcy: bool, is_race: bool) -> dict:
        """state["end_gap"]: the catch-or-defend call (endgap.EndGap), fed the class cars either side as
        state["rivals"] has them (with their ids, whether each is about to pit and, at the line, its lap
        that lies over the player's lap just done), whether that lap was clean for the player (a clean
        lap, nothing spoiled in it, no more than endgap.PACE_OFF_FRAC off the player's pace), the laps to
        go (radio.end_laps: in a timed race only once sure) and whether the player still has a stop to
        make before the flag. Only in a race, and nothing after the finish."""
        same = [c for c in order if c.cls == player.cls]
        i = same.index(player)
        pairs = {"ahead": same[i - 1] if i > 0 else None, "behind": same[i + 1] if i + 1 < len(same) else None}
        crossed = bool(lap_done) and self._final is None
        sides = {}
        for side, car in pairs.items():
            r = (self._rivals or {}).get(side)
            if car is None or not r or r.get("number") != car.number:
                sides[side] = None
                continue
            left = self._left.get(car.id) or {}
            sides[side] = {"id": car.id, "number": car.number, "gap_s": r.get("gap_s"),
                           "laps_apart": r.get("laps_apart"), "closing_s_per_lap": r.get("closing_s_per_lap"),
                           "in_pit": car.in_pit, "stop_due": bool(car.in_pit or (left.get("n") or 0) >= 1),
                           # The car ahead's lap just finished, the car behind's next one: over the player's.
                           "their_lap": car.laps if side == "ahead" else car.laps + 1}
        lap_clean = False
        if crossed:
            recent = list(self.lap_times)[-5:]
            pace = statistics.median(recent) if recent else None
            lap_clean = bool(lap_done.get("clean")) and player.laps not in self._spoiled_laps \
                and player.last_lap_s is not None and pace is not None \
                and player.last_lap_s <= pace * (1.0 + endgap.PACE_OFF_FRAC)
        laps_left = end_laps(state)
        ns = state.get("next_stop") or {}
        until = ns.get("laps_until")
        phase = ns.get("phase")
        player_stop = bool(player.in_pit or phase in ("pit", "box") or (
            phase == "run" and (until is None or (laps_left is not None and until < laps_left - 1))))
        cars = {c.id: c for c in same}

        def rival_lap_ok(cid, n):
            car = cars.get(cid)
            if car is None:
                return False
            if car.laps < n:
                return None
            t = next((x["lap_time_s"] for x in self.rival_laps.laps(cid) if x["lap"] == n), None)
            if t is None:
                # No time for it yet (it may come a moment after the line): wait. A time, but not one
                # of its pace laps: no lap to judge the gap on (never a wait for one that will not come).
                return None if car.laps == n and not isinstance(car.last_lap_s, (int, float)) else False
            pace = self.rival_laps.pace(cid)
            return pace is None or t <= pace * (1.0 + endgap.PACE_OFF_FRAC)

        self.end_gap.update(snap.elapsed_s, sides=sides, crossed=crossed, lap=player.laps, lap_clean=lap_clean,
                            yellow=any(snap.yellow_sectors or ()), laps_left=laps_left, frac=player.lap_frac,
                            race=is_race and not over and self._final is None, quiet=fcy,
                            player_stop=player_stop, rival_lap_ok=rival_lap_ok)
        return self.end_gap.state()

    def _cycle_gap(self, player: CarSnap, car: CarSnap, ref_lap: float | None) -> float | None:
        """The gap between the player and a car of its class in seconds, + with the player ahead on
        the road: the game's own where it gives a valid one (_game_gap), else the app's estimate (the
        laps of time between them x the car behind's pace, as state["rivals"]). None when not known or
        a lap or more apart."""
        mine = player.laps + self.profile.time_fraction(player.lap_frac)
        theirs = car.laps + self.profile.time_fraction(car.lap_frac)
        front, back, sign = (player, car, 1.0) if mine >= theirs else (car, player, -1.0)
        laps = self._laps_behind(front, back)
        if laps is None or laps >= 1.0:
            return None
        pace = self._pace(back, ref_lap)
        game = self._game_gap(front, back, pace)
        gap = game if game is not None else (laps * pace if pace else None)
        return None if gap is None else sign * gap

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
        elif self._book_v("cold_tyre_s") is not None:   # a practice data run's out-lap (the car book)
            cold, cold_from, cold_se = self._book_v("cold_tyre_s"), "book", 0.3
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
                # "learnt": the past stops that carry the stand, and the whole stop (the lane and the
                # stand) when this track has a figure of its own; else None. To show only: every sum
                # uses the player's own lane + the stand (undercut.RivalStop.stop_s).
                "stand_n": m.stand_n, "stop_s": None if m.total_s is None else round(m.total_s, 1),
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
            their_stop = m.stop_s(lane)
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
                # (Without what the plans lose on track: the fade, the fuel and the cold tyres are in the gain.)
                later = (stop_cost_s(p) - stop_cost_s(base)) - (p0["est_stop_s"] - (b0["est_stop_s"] if b0 else 0.0))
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
        return self.rival_laps.times(ctx["player"].id)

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
            their_stop = m.stop_s(lane)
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
        """The cold out-lap: this session's, else a practice data run's (the car book), else assumed."""
        if self._cold_samples:
            return statistics.median(self._cold_samples)
        book = self._book_v("cold_tyre_s")
        return uc.COLD_TYRE_S if book is None else book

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
        ratio a practice data run measured for this car here (the car book), until this session
        has a counted lap of its own; else the ratio of the two rates (early estimates included)."""
        if self.ratio_laps:
            # A practice data run's measured ratio (its thirstiest clean lap) holds for the rest of
            # the session: the ratio asked for is never below what the run measured and said.
            return max(self.ratio_laps) if self._run_ratio is None else max(max(self.ratio_laps), self._run_ratio)
        book = self._book_v("fuel_ratio_lap")
        if book is not None and not self.fuel.samples:
            return book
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
        book_ratio = None
        if not self.ratio_laps and not self.fuel.samples:
            # No counted lap of its own yet: a practice data run's figures for this car here (the
            # car book), as the plans take them (_burn_rates, _thirstiest_ratio).
            got = [self._book_v(k) for k in ("fuel_per_lap", "energy_per_lap", "fuel_ratio_lap")]
            if all(x is not None for x in got):
                fpl, epl, book_ratio = got
        if not fpl or not epl:
            return out
        out["ratio_measured"] = round(statistics.median(self.ratio_laps) if self.ratio_laps
                                      else book_ratio if book_ratio is not None else fpl / epl, 3)
        cap = snap.fuel_capacity_l
        stop = take if take and take.get("fuel_ratio") is not None and take.get("energy_to_pct") else None
        energy = stop["energy_to_pct"] if stop else 100      # no stop ahead: what a full stint would need
        need, capped = stint_ratio(energy_to_pct=energy, fuel_per_lap=fpl, energy_per_lap=epl,
                                   lap_ratio=lap_ratio, capacity_l=cap,
                                   ratio_max=extra.get("fuel_ratio_max") or self._book_v("fuel_ratio_max", measured=False))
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

    def _note_chequered(self, snap: Snapshot, player: CarSnap) -> None:
        """The player's race has just ended (`_final` was set this update): the chequered flag for
        the Main and Pit screens if the car crossed the line to finish a race, and this engineer saw
        it happen. So never in practice, qualifying, warm-up or a test day; never for a car that
        stopped early (retired or put out: it did not take the flag); never for the leader's finish
        while the player still has a lap to drive (_player_done waits for the player's own); and
        never when the app or a new engineer only arrived after the line (the game already saying
        "finished" on the first look): the player must have been seen racing before the flag came
        out, or the lap count must have gone up under the flag (the crossing itself was seen).

        Nor for a car the game has put out of the race (CarSnap.out: Le Mans Ultimate's DNF or DQ,
        iRacing's reason out), which the game may call "finished" when the leader takes the flag; nor
        when the source says the car has not crossed the line under the flag (extra["player_took_flag"]
        False: iRacing calls every car finished at the cool-down, a car parked or in the garage too).
        A source that does not say (None, or no such key) is taken at its word on player_finished."""
        if session_kind(snap.extra) != "Race" or self._final.get("early"):
            return
        if player.out or snap.extra.get("player_took_flag") is False:
            return
        seen = self._racing_seen or (self._flag_laps is not None and player.laps > self._flag_laps)
        if not seen:
            return
        now = self._wall()
        self._chequered = {"id": int(now * 1000), "at": now}

    def _chequered_state(self) -> dict | None:
        """state["chequered"]: {"id", "age_s"} from the player's finish for CHEQUERED_SHOW_S of wall
        clock, then None, and None before it. "id" is the same on every update of one finish and new
        for the next (milliseconds of the wall clock at the line, so never the same again even after
        the app is restarted), so a page plays the flag once for each finish however often it asks.
        A page opened late (more than CHEQUERED_SHOW_S after the line, or after the app was started
        with the race already over) gets None and plays nothing. A new session's engineer has none."""
        c = self._chequered
        if c is None:
            return None
        age = self._wall() - c["at"]
        if not -1.0 <= age <= CHEQUERED_SHOW_S:   # (a clock set back: not shown either)
            return None
        return {"id": c["id"], "age_s": round(max(0.0, age), 1)}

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

    def _mark_lap(self, snap: Snapshot, player: CarSnap, fcy: bool = False, away: str | None = None) -> dict | None:
        """Lap bookkeeping, done before anything is measured. Returns what is known about the
        lap just completed (None if the car is still on the same lap).

        This holds the one rule for a representative lap, used for lap times, fuel, energy,
        tyre wear and the lap profile alike. A lap does not count if it is the first lap
        the app sees (it may have joined part-way round), the opening lap of a session (a
        standing or rolling start with the formation running, or the lap out of the
        garage), a lap with any time in the pits, or a lap with any of it under a
        full-course yellow (`fcy`; in iRacing, behind the pace car too): under one a lap
        takes twice as long on less than half the fuel, and three of those once read as fuel for 59 laps with 24
        in the car. Nor a lap with any of it not driven live by the player (`away`, model.not_driven: the
        driver at the monitor, the AI driving the car): it is not the driver's pace, fuel or wear.
        Nor a lap the game says is invalid or does not count (Le Mans Ultimate's mLapInvalidated and
        mCountLapFlag; iRacing's reader: off the track or a 1x: _note_invalid, _lap_invalid_from): it
        is no lap time, lap profile, practice data run or car book lap (the live fuel, energy and wear
        figures, counted as the lap is driven, still
        take it). An out-lap or an in-lap is no clean lap already; its count-lap flag is left aside, as
        CrewChief does.
        """
        done = None
        if self._lap is not None and player.laps != self._lap:
            invalid = self._lap_invalid_from(player, snap)
            done = {"clean": not self._lap_dirty and not player.in_pit and player.last_lap_s is not None
                    and not invalid,
                    "pitted": self._lap_pitted or player.in_pit, "not_driven": self._lap_not_driven,
                    "invalid": invalid}
            if done["clean"]:
                self.lap_times.append(player.last_lap_s)
                self._lap_time_cats.append(self._lap_cat)      # (the kind as that lap began)
        if self._lap is None or done:
            first_seen = self._lap is None
            self._lap = player.laps
            self._lap_seen_at = None if first_seen else snap.elapsed_s
            self._lap_dirty = first_seen or player.laps == 0 or player.in_pit or fcy or bool(away)
            self._lap_pitted = player.in_pit
            self._lap_not_driven = away
        else:
            if player.in_pit:
                self._lap_dirty = self._lap_pitted = True
            elif fcy:
                self._lap_dirty = True
            if away:
                self._lap_dirty = True
                if self._lap_not_driven not in ("monitor",) + NOT_IN_CAR:
                    self._lap_not_driven = away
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

    def _car_lap(self, car: CarSnap, fallback: float) -> float:
        """The lap time to expect from another car: the middle one of its last five pace laps (the one
        rule for another car's laps, rivallaps.py: no opening lap, no lap through the pits, under a
        full-course yellow or nearly stopped on, none the game did not count, none far off its pace,
        and only its present driver's)."""
        pace = self.rival_laps.pace(car.id)
        if pace is not None:
            return pace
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
        times = self.rival_laps.times(car.id)
        usual = statistics.median(times) if times else None
        # Only ordinary laps are kept, so the last lap was one if it is the newest of them.
        if usual and car.last_lap_s == times[-1] and car.last_lap_s <= usual * 1.03:
            return car.last_lap_s
        return self._car_lap(car, fallback) or car.best_lap_s or car.last_lap_s

    def _laps_behind(self, ahead: CarSnap, behind: CarSnap) -> float | None:
        """How far one car is behind another, in laps of TIME: whole laps count as whole laps,
        and the part of a lap between them is read off the lap profile (which falls back
        to the sector split, then to distance, until it has a lap to go on). Until the profile has a
        lap of its own, the game's own share of the lap's time where it gives one for both cars
        (CarSnap.est_frac: iRacing's CarIdxEstTime, from the first lap of a race and after a reset)."""
        tf = self.profile.time_fraction
        fa, fb = getattr(ahead, "est_frac", None), getattr(behind, "est_frac", None)
        if self.profile.source == "laps" or fa is None or fb is None:
            fa, fb = tf(ahead.lap_frac), tf(behind.lap_frac)
        laps = (ahead.laps + fa) - (behind.laps + fb)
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

    def _game_gap(self, ahead: CarSnap, behind: CarSnap, lap_s: float | None = None) -> float | None:
        """The game's own time gap from one car to another behind it, in a race, or None when there is
        no valid one and the app's own estimate (_gap) stands.

        Only for two cars on the same lap (less than a lap apart on the road, and the game saying so):
        the car behind's mTimeBehindNext when the two are next to each other in the overall places,
        else the difference of their mTimeBehindLeader when both are the same number of laps behind
        the leader (the difference is the gap whether the game counts the whole time or only the part
        after the whole laps). Never below 0, never a lap time or more (`lap_s`: the car behind's
        lap): either is a figure that does not fit the road. The caller keeps it to cars of the
        player's class: the estimate stays for other classes and for cars a lap or more apart.

        From CrewChief (GameStateMapper.cs, Le Mans Ultimate): the gap ahead as the game gives it, in
        a single-class race on the same lap. The game's figures match its own timing screen and need
        no assumed pace, so they do not jump with an odd last lap (an out-lap, traffic)."""
        laps = self._laps_behind(ahead, behind)
        if laps is None or laps >= 1.0 or behind.place <= ahead.place:
            return None
        nxt, lead_a, lead_b = behind.behind_next, ahead.behind_leader, behind.behind_leader
        if behind.place == ahead.place + 1 and nxt is not None and nxt[0] == 0:
            gap = nxt[1]
        elif lead_a is not None and lead_b is not None and lead_a[0] == lead_b[0]:
            gap = lead_b[1] - lead_a[1]
        else:
            return None
        if not math.isfinite(gap) or gap < 0.0 or (lap_s and gap >= lap_s):
            return None
        return gap

    @staticmethod
    def _best_gap(ahead: CarSnap, behind: CarSnap) -> float | None:
        """Outside a race (practice, qualifying, warm-up): how much slower the car behind's best lap is
        than the car ahead's, never below 0 (a car placed behind on a quicker lap is the places a moment
        behind: level). None when either has no lap time yet. The places there are by best lap and say
        nothing about the road, so neither does the gap. From CrewChief (GameStateData.cs
        setPracOrQualiDeltas: "not on track delta but diff on fastest time")."""
        a, b = ahead.best_lap_s, behind.best_lap_s
        if not a or not b:
            return None
        return round(max(0.0, b - a), 3)

    def _ref_lap(self, snap: Snapshot, player: CarSnap, order: list[CarSnap]) -> tuple[float | None, str | None]:
        """The lap time to plan the rest of the race on, and where it came from.

        In order: the player's own recent representative laps (see below); else a practice data
        run's for this car here ("book": the car book); else what the saved logs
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
            book = self._book_v("lap_s")         # a practice data run on these tyres (the car book)
            if book:
                return book, "book"
            hist = self._history_lap(snap, player, self._band(), cat)
            if hist:
                return hist, "history"
            return statistics.median_low(self.lap_times), "laps"
        # A practice data run for this car here on these tyres (the car book), else earlier sessions
        # in the conditions of now (wetness band, kind of tyre): a wet lap is never the dry
        # reference. Looked up once per conditions: they cannot change during a session.
        book = self._book_v("lap_s")
        if book:
            return book, "book"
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
        # Where the figure comes from, for Claude (_burn_rates' "sources"): None is the tracker's own
        # (its whole laps, else the lap in progress); else ("session", the laps on this kind) or
        # ("expected", None): what the plans worked out for this kind at the change.
        self._burn_on_src[what] = None
        if cat in (None, "unknown") or all(c in (cat, None, "unknown") for c in cats):
            return rate
        same = self._laps_on(cat, tracker.samples, cats)
        if same:
            self._burn_on_src[what] = ("session", len(same))
            return statistics.median(same)
        expected = self._expect(cat, now, 2 if what == "fuel" else 3)
        if expected:
            self._burn_on_src[what] = ("expected", None)
        return expected or rate

    def _new_kind_burn(self, snap: Snapshot, player: CarSnap, cat: str) -> tuple[float | None, float | None]:
        """Fuel and energy per lap to plan the laps after a change to this kind of tyre on: this session's
        clean laps on it, else a practice data run on it for this car here (the car book), else
        earlier sessions on it in the wetness of now; None for what none of them has."""
        by = self._burn_by_cat.get(cat) or {}
        fuel = statistics.median(by["fuel"]) if by.get("fuel") else None
        energy = statistics.median(by["energy"]) if by.get("energy") else None
        if fuel is None or (energy is None and snap.energy_pct is not None):
            # A practice data run on that kind of tyre for this car here (the car book) comes first.
            on = self._book_figures(snap, player, cat)
            fuel = fuel or self._book_v("fuel_per_lap", fig=on)
            energy = energy or self._book_v("energy_per_lap", fig=on)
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
        # iRacing's white-flag rule (a source that sends the white flag, in a race): a timed race ends at
        # the leader's first crossing after the white flag, which can be a lap after the first crossing
        # after the clock; the leader's laps at the flag once it is out (racelength.py).
        race = snap.extra.get("session", 10) >= 10
        white = race and snap.extra.get("white_flag") is not None
        return self.race_length.update(time_left_s=clock, me=me, leader=lead, now_s=snap.elapsed_s,
                                       leader_id=leader.id if lead else None, max_laps=max_laps,
                                       white_rule=white, end_laps=snap.extra.get("race_end_laps") if white else None)

    def _rows(self, order: list[CarSnap], player: CarSnap, ref_lap: float | None, race: bool = True) -> list[dict]:
        """The timing table's rows, in the order of the places. In a `race` a car's gap to the leader
        is never shown smaller than that of the car one place ahead of it. Each gap is the time THAT
        car needs to reach where the leader is, at its own pace, so two cars a few tenths apart on
        the road whose last laps differ by a second or two read the wrong way round over a long gap;
        and the game's places can be a moment behind the road when two cars swap. At Barcelona, 40 s
        behind the leader, the table read P5 +41.1, P6 +42.0, P7 +40.9 (just out on new tyres),
        P8 +45.2. Such a car is shown level with the car ahead of it (here +42.0): the places are
        the game's, and the column goes down the page in their order.

        In a race, a car of the player's class on the same lap as the leader (when the leader is of
        that class too), or as the car one place ahead (of that class too), has the game's own time
        gap where it gives a valid one (_game_gap: Le Mans Ultimate); "gap_from" and "int_from" say
        "game" or "estimate". Not in practice, qualifying or warm-up, where the places are by lap
        time and say nothing about the road: there each gap is the difference in best laps, to the
        thousandth (_best_gap), and the "from" is "best_lap", as the game's own standings show it."""
        leader = order[0]
        class_count: dict[str, int] = {}
        class_best = {}
        fastest: dict[str, float] = {}           # the quickest lap so far in each class
        for c in order:
            if c.best_lap_s:
                fastest[c.cls] = min(c.best_lap_s, fastest.get(c.cls, c.best_lap_s))
            # (No bests from a lap the game did not count: lapcount.py.)
            if c.last_sectors and getattr(c, "last_lap_counts", None) is not False:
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
            if not race:                         # places by best lap: best-lap differences
                gap = (0, 0.0) if c is leader else (0, self._best_gap(leader, c))
                interval = (0, 0.0) if prev is None else (0, self._best_gap(prev, c))
                gap_from = int_from = "best_lap"
            else:
                gap, gap_from = (0, 0.0) if c is leader else self._gap(leader, c, pace), "estimate"
                interval, int_from = (0, 0.0) if prev is None else self._gap(prev, c, pace), "estimate"
                if c.cls == player.cls:          # the game's own gaps, in the player's class only
                    g = None if c is leader or leader.cls != c.cls else self._game_gap(leader, c, pace)
                    if g is not None:
                        gap, gap_from = (0, round(g, 1)), "game"
                    g = None if prev is None or prev.cls != c.cls else self._game_gap(prev, c, pace)
                    if g is not None:
                        interval, int_from = (0, round(g, 1)), "game"
                if gap[0] == 0 and gap[1] is not None:
                    gap = (0, max(gap[1], floor))
                    floor = gap[1]
            flags = None
            if c.last_sectors and getattr(c, "last_lap_counts", None) is not False \
                    and c.id in self._best_sectors and c.cls in class_best:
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
                # Its recent race pace: the middle of its last five laps that count for pace (from three:
                # racepace.race_pace, by the one rule for another car's laps, rivallaps.py); None before.
                "pace_s": racepace.race_pace(self.rival_laps.times(c.id, racepace.PACE_LAPS)),
                # The game counted the last lap (False: track limits, a cut; None: not known): lapcount.py.
                "last_lap_counts": getattr(c, "last_lap_counts", None),
                "sectors": None if not c.last_sectors else [round(s, 1) for s in c.last_sectors],
                "sector_flags": flags,
                # Behind the leader, and behind the car one place ahead. The seconds are None
                # (a dash on the screen) when the car is laps down or the gap is not known. Where each
                # came from: "estimate" (the app's own), "game" (the game's timing) or "best_lap".
                "gap_laps": gap[0], "gap_s": gap[1], "int_laps": interval[0], "int_s": interval[1],
                "gap_from": gap_from, "int_from": int_from,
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
                # Fewer stops than before is a new car in the slot (iRacing: a driver taking over a car
                # slot another left starts from 0), not a stop.
                if c.cls == player.cls and c.pit_stops > seen:
                    who = "player" if c.id == player.id else f"class rival #{c.number}"
                    self._trigger = f"{who} pitted (stop {c.pit_stops})"

    @staticmethod
    def _damage_state(snap: Snapshot, per_dent: tuple[float, str] | None = None,
                      lost: dict | None = None) -> dict | None:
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
        "per_dent_s", "per_dent_from" and "game_repair_s" (the game's figure above 0, else None).

        A wheel or the bodywork off the car (`lost`: lostparts.LostPartWatch.state(), Le Mans
        Ultimate's mDetached flags) is major damage whatever the dent total says: the state is made
        with no dents at all, says "major": True, "lost_wheels" (FL FR RL RR order) and
        "lost_bodywork", and "lost_n" (the episode, for the call said once), and with no repair
        figure above 0 from the game the repair is at least LOST_REPAIR_DENTS dent points
        ("estimate"; the game's own figure wins). Those keys are there only with a part lost."""
        x = snap.extra
        level = _num(x.get("damage"))
        given = _num(x.get("pit_repair_s"))
        optional = _num(x.get("pit_opt_repair_s"))
        major = bool(lost and (lost.get("wheels") or lost.get("bodywork")))
        if not major and (level or 0) <= 0 and (given or 0) <= 0 and (optional or 0) <= 0:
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
            if major and game_s is None and repair < per * LOST_REPAIR_DENTS:
                repair, source = per * LOST_REPAIR_DENTS, "estimate"     # a part off: never a small repair
            out = {"level": None if level is None else int(level), "repair_s": round(repair, 1),
                   "repair_from": source, "repair_set": repair_set, "optional_s": optional,
                   "per_dent_s": round(per, 2), "per_dent_from": per_from,
                   "game_repair_s": None if game_s is None else round(game_s, 1)}
        else:
            if repair_set is False:
                repair, source = 0.0, None
            elif given is not None:
                repair, source = max(0.0, float(given)), "game"
            elif level is not None and level > 0:
                repair, source = REPAIR_S_PER_DENT * level, "estimate"
            else:
                repair, source = 0.0, None
            if major and source != "game" and repair < REPAIR_S_PER_DENT * LOST_REPAIR_DENTS:
                repair, source = REPAIR_S_PER_DENT * LOST_REPAIR_DENTS, "estimate"
            out = {"level": None if level is None else int(level), "repair_s": round(repair, 1),
                   "repair_from": source, "repair_set": repair_set, "optional_s": optional}
        if major:
            out.update(major=True, lost_wheels=list(lost.get("wheels") or []),
                       lost_bodywork=bool(lost.get("bodywork")), lost_n=lost.get("n"))
        return out

    def _damage_advice(self, snap: Snapshot, player: CarSnap, race_laps: int | None) -> None:
        """Once the damage's cost a lap is measured (damagecost.py): whether repairing it at the next
        stop pays, asked once an episode, in a race only, with the repair's seconds (state["damage"]),
        the laps after the next stop as last shown (the race's laps less the stop's lap) and the laps
        left. No advice with no stop to come, with a wheel or the bodywork off (repaired at once), or
        with nothing to repair. The cost and the advice go into state["damage"]["cost"]."""
        dc, dmg = self.damage_cost, self._damage
        if dmg is not None and snap.extra.get("game") == "lmu":
            ns = (self._last_state or {}).get("next_stop") or {}
            stop_lap = ns.get("lap") if ns.get("phase") in ("run", "box") else None
            if (dc.advice is None and snap.extra.get("session", 10) >= 10 and not dmg.get("major")
                    and race_laps is not None and isinstance(stop_lap, int) and stop_lap >= player.laps + 1
                    and race_laps >= stop_lap):
                dc.advise(dmg.get("repair_s") or 0.0, race_laps - stop_lap, race_laps - player.laps)
            self._attach_cost()

    def _attach_cost(self) -> None:
        """state["damage"]["cost"]: the damage's measured cost and the advice (damagecost.py), while
        there is damage and an episode."""
        cost = self.damage_cost.state()
        if self._damage is not None and cost is not None:
            self._damage = dict(self._damage, cost=cost)

    def _carry_on(self) -> bool:
        """The damage was measured not to be worth repairing at the next stop (damagecost.py), and it
        is not a wheel or the bodywork off (always repaired)."""
        dmg = self._damage or {}
        adv = (dmg.get("cost") or {}).get("advice")
        return adv is not None and adv["repair"] is False and not dmg.get("major")

    def _stand_repair_s(self) -> float:
        """The repair the stop being made (or counted down to) stands still for: state["damage"]'s,
        or 0 when it was measured not to be worth repairing and the pit menu's DAMAGE item is read as
        set not to repair, as advised (with the menu set to repair, or not read, it is counted)."""
        if self._carry_on() and (self._damage or {}).get("repair_set") is False:
            return 0.0
        return (self._damage or {}).get("repair_s") or 0.0

    def _plan_repair_s(self) -> float:
        """The repair the plans put in the next stop: state["damage"]'s, or 0 when the damage was
        measured to cost too little a lap to be worth repairing (damagecost.py; never for a wheel or
        the bodywork off)."""
        return 0.0 if self._carry_on() else (self._damage or {}).get("repair_s") or 0.0

    def _advice_take(self, ns: dict) -> None:
        """The next stop's take says whether it repairs the car ("repair" True or False) as the damage's
        measured cost advised, when nothing else said so already (Ask Bernie's plan, a part off).
        `ns` (state["next_stop"]) is changed in place."""
        adv = (((self._damage or {}).get("cost") or {}).get("advice"))
        take = ns.get("take")
        if adv is None or not isinstance(take, dict) or take.get("repair") is not None \
                or ns.get("phase") not in ("run", "box", "pit"):
            return
        ns["take"] = dict(take, repair=bool(adv["repair"]))

    def _per_dent(self, snap: Snapshot, player: CarSnap, lost: dict | None = None) -> tuple[float, str] | None:
        """The repair a dent point for the player's class (stoptime.RepairRates), when Le Mans
        Ultimate shows dents on the car, or a part off it (`lost`: lostparts.py). The saved logs are
        read once, in the background, as soon as the class is known (never in the update straight
        after a hit)."""
        if snap.extra.get("game") != "lmu":
            return None
        self.repair_rates.preload(player.cls, "lmu")
        if (_num(snap.extra.get("damage")) or 0) <= 0 and not lost:
            return None
        return self.repair_rates.rate(player.cls)

    def _fresh_rate(self) -> float | None:
        """After a hit that took tread (tyres.hit_marked): the wear per lap a new set is planned at,
        the fastest-wearing wheel's. A new set wears as the car did before the hit (the rates when
        it was marked), unless the car stays damaged on it (a damage level above 0 and the pit menu
        set not to repair, or the damage measured not to be worth repairing, _carry_on: the plans put
        no repair in that stop), so the stop that fits it does not repair the car): then as the car
        wears now, the raised rate after the hit. None (the plans as usual) with no such hit on this
        set, or no rate."""
        if not self.tyres.hit_marked:
            return None
        dmg = self._damage or {}
        damaged = (dmg.get("level") or 0) > 0 and (dmg.get("repair_set") is False or self._carry_on())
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
        if lap_done.get("not_driven"):
            # Some of the lap not driven live by the player: "monitor" (the driver at the monitor or in
            # the garage screen) or "ai" (the AI drove the car). Never a clean lap (_mark_lap).
            entry["not_driven"] = lap_done["not_driven"]
        if lap_done.get("invalid"):
            # The game said it is invalid (_note_invalid): what said so, "count_lap_flag" (mCountLapFlag:
            # the game does not count it) and "lap_invalidated" (mLapInvalidated), side by side.
            entry["invalid"] = True
            entry["invalid_from"] = list(lap_done["invalid"])
        if getattr(player, "last_lap_counts", None) is not None and snap.extra.get("game") != "iracing":
            entry["counted"] = player.last_lap_counts   # the game's count-lap flag over the lap (lapcount.py)
        # The conditions of the lap (time-weighted means; None without weather) and the kind of tyre
        # it was driven on, so later sessions can be matched by conditions (history.py).
        entry.update(self.weather.lap_conditions())
        entry.update(self.penalties.lap_fields())
        # The tyre temperatures as the lap ended (FL FR RL RR, C), where the game gives them (radio.py):
        # the figure the calls and screens use (in Le Mans Ultimate each point's inner layer averaged with
        # the carcass, else its surface, as CrewChief reads it), and what it was made from
        # ("inner_carcass", "surface" or "mixed"). None from iRacing: it measures them only in the
        # pit stall, so a lap never gets an old stall reading as its own (iracing_source.StallTyres).
        entry["tyre_temps_c"] = snap.extra.get("tyre_temps_c")
        entry["tyre_temps_from"] = snap.extra.get("tyre_temps_from")
        # ... and the game's optimal temperature for each (Le Mans Ultimate), kept as data only (the
        # calls judge on the class's lines, radio.temp_limits).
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
        # The game's own gap to the class car ahead or behind as the lap ended, beside the app's own
        # estimate (_update_rivals), when the game gave one: to see how far the two agree. Car numbers only.
        gaps = {side: {k: r.get(k) for k in ("number", "gap_s", "est_gap_s")}
                for side, r in (self._rivals or {}).items() if r and r.get("gap_from") == "game"}
        if gaps:
            entry["game_gaps"] = gaps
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
                      "max_laps": snap.extra.get("max_laps"),
                      # The car MODEL as the source gives it (extra["car"]: never an entry or team name;
                      # None when it is not known) and its tank, so a log says which car it measured.
                      "car": _car_model(snap.extra.get("car")),
                      "capacity_l": _r(snap.fuel_capacity_l, 1)}
            top = _num(snap.extra.get("fuel_ratio_max"))
            if top is not None:                  # the top of the pit menu's fuel ratio, when it was read
                header["fuel_ratio_max"] = top
            self._log_file.write_text(json.dumps(header) + "\n", encoding="utf-8")
        with self._log_file.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry) + "\n")

    def _update_rivals(self, player: CarSnap, order: list[CarSnap], ref_lap: float | None,
                       crossed: bool, race: bool = True) -> None:
        """The cars one place ahead and behind in the player's class, as they are right now.

        Who they are and the gaps are worked out afresh on every update: in a charge through
        the field they change many times a lap, and names kept from the last time over the
        line were wrong for most of it. The closing rate cannot be had that way. It is the
        change in the gap from one crossing of the line (`crossed`) to the next against
        the SAME car, so it is None until there have been two, and None again as soon as
        the car on that side is a different one.

        In a race each gap is the game's own where it gives a valid one (_game_gap; "gap_from" "game",
        with the app's own figure beside it as "est_gap_s" for the lap log), else the app's estimate
        ("estimate"); the closing rate needs the gap from the same one at both crossings (the game's
        figure against the estimate would be the difference of two sums, not the car closing in).
        Outside a race (practice, qualifying, warm-up) it is the difference in best laps
        ("best_lap", _best_gap): the places there are by best lap, so the cars are 0 laps apart and
        there is no closing rate.

        A stop is no pace: when the car on that side or the player was in the pit lane at any update
        of the lap between the two crossings (at either crossing too: a lap that crossed the pit lane),
        or its count of stops went up, there is no closing rate for that lap ("closing_s_per_lap"
        None) and "stop_in_lap" says whose stop it was ("rival", "player"; None with none). Up to 0.7.5
        a class car ahead that stopped and came out still ahead was "gained 28 seconds" on the radio,
        on Main and to Claude. Le Mans Ultimate and iRacing alike.
        """
        # Who was in the pit lane over the lap (kept for every car, race or not).
        pits = self._pit_since_line
        for c in order:
            before = self._stops_seen.get(c.id)
            if c.in_pit or (before is not None and c.pit_stops > before):
                pits.add(c.id)
            self._stops_seen[c.id] = c.pit_stops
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
            if not race:
                gap = self._best_gap(front, back)
                shown[side] = {"number": car.number, "driver": car.driver, "gap_s": gap,
                               "laps_apart": 0, "closing_s_per_lap": None, "gap_from": "best_lap",
                               "stop_in_lap": None, "pit_stops": car.pit_stops, "in_pit": car.in_pit,
                               "pace_s": racepace.race_pace(self.rival_laps.times(car.id, racepace.PACE_LAPS))}
                continue
            laps, pace = self._laps_behind(front, back), self._pace(back, ref_lap)
            gap = laps * pace if laps is not None and pace else None
            est, gap_from = gap, "estimate"
            game = self._game_gap(front, back, pace)
            if game is not None:
                gap, gap_from = game, "game"
            at_line = self._rival_line.get(side)
            if crossed:
                # The same car, and a gap from the same place (the game's against the game's, the
                # estimate against the estimate): two figures from different sums are no closing rate.
                same_car = at_line is not None and at_line[0] == car.id and at_line[3] == gap_from
                # A stop in the lap, the rival's or the player's: the gap's change is the stop, not pace.
                stop = "rival" if car.id in pits else "player" if player.id in pits else None
                # Positive = the gap shrank over the lap just done.
                closing = round(at_line[1] - gap, 2) if same_car and stop is None \
                    and None not in (at_line[1], gap) else None
                at_line = self._rival_line[side] = (car.id, gap, closing, gap_from,
                                                    stop if at_line is not None and at_line[0] == car.id else None)
            mine = at_line is not None and at_line[0] == car.id
            shown[side] = {"number": car.number, "driver": car.driver, "gap_s": _r(gap, 1),
                           # Whole laps between the two (0 = on the same lap; None = not known).
                           "laps_apart": None if laps is None else int(laps),
                           "closing_s_per_lap": at_line[2] if mine else None,
                           "stop_in_lap": at_line[4] if mine else None,
                           "gap_from": gap_from, "pit_stops": car.pit_stops, "in_pit": car.in_pit,
                           # Its recent race pace (racepace.race_pace), for Claude and Main.
                           "pace_s": racepace.race_pace(self.rival_laps.times(car.id, racepace.PACE_LAPS))}
            if gap_from == "game":
                shown[side]["est_gap_s"] = _r(est, 1)
        if crossed:
            # A new lap between crossings: the cars in the pit lane at this crossing are in it already.
            self._pit_since_line = {c.id for c in order if c.in_pit}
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
            # True while the game has the pits closed under the caution: no stop now (strategist.GLOSSARY).
            "pits_closed": state["session"].get("pits_closed"),
            "player": {k: p.get(k) for k in keep},
            "tyres": state["tyres"],
            # The player's latest hit and the damage (hits.py; see strategist.SYSTEM).
            "incident": state.get("incident"),
            "damage": state.get("damage"),
            # The plan the driver locked; with none, the race plan followed (Execute Race Plan), by
            # its own name and with its stops still to make: not a plan the driver locked.
            "driver_locked_plan": None if not state.get("guide") or self._race_plan_guide(state) else {
                k: state["guide"][k] for k in ("name", "phase", "stop_lap", "laps_until", "warning")},
            "race_plan": self._race_plan_summary(state),
            "class_rivals": state["rivals"],
            # The class's race pace (racepace.class_pace), by car number: see strategist.SYSTEM.
            "class_pace": None if not state.get("class_pace") else {
                k: state["class_pace"].get(k) for k in ("mine_s", "fastest_s", "fastest_number", "off_s", "setting")},
            "open_incidents": [{"sector": i["sector"], "car": i["number"], "seconds": i["duration_s"]}
                               for i in state["incidents"] if i["open"]],
            "recent_laps": self.lap_log[-6:],
            # The weather now, every class car's kind of tyre, the lap-time crossover and earlier
            # sessions in these conditions: see strategist.SYSTEM.
            "weather": self._weather_summary(state.get("weather")),
            # The game's own forecast for the race with how old the reading is, or that there is none
            # (_forecast_summary): see strategist.SYSTEM.
            "forecast": self._forecast_summary(),
            # Where the burn, the wear, the pit lane and the stand figures come from and how many laps
            # each rests on (_sources): see strategist.GLOSSARY.
            "sources": self._sources(state),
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
            # What pit stops take here by the stand book, and the stops so far of the class cars
            # around (pitbook.prompt_block: never over pitbook.PROMPT_CAP bytes): see strategist.SYSTEM.
            "pit_book": self._pit_book(state),
        }

    def _forecast_summary(self) -> dict:
        """The game's forecast for the race as Claude reads it: {"available": True, "from": "game",
        "points": [{"at": 0 to 1 of the race, "rain_pct", "lap": the race lap it falls on, in a race
        with its laps known}], "peak", "text" (weather.forecast_view's), "age_s": seconds since it was
        read (None: the reader does not say)}; {"available": False} with none (iRacing, the demo race,
        Le Mans Ultimate before it answers or when it gives none)."""
        seen = self._forecast_seen
        view = forecast_view(seen["nodes"]) if seen else None
        if not view:
            return {"available": False}
        total = _num(seen.get("race_laps"))
        points = []
        for n in view["points"]:
            p = dict(n)
            if total and total >= 1:
                p["lap"] = max(1, min(int(math.ceil(total)), int(math.floor(n["at"] * total + 1e-9)) + 1))
            points.append(p)
        age = seen.get("age_s")
        return {"available": True, "from": view["from"], "points": points, "peak": view["peak"],
                "text": view["text"], "age_s": None if age is None else round(age)}

    def _sources(self, state: dict) -> dict:
        """Where the figures Claude plans with come from and what they rest on (strategist.GLOSSARY):
        "fuel_per_lap" and "energy_per_lap" ({"from": "session" (this session's whole laps),
        "lap_in_progress" (no whole lap yet), "book" (the car book: a practice data run for this car
        here, "measured_on" its day), "history" (earlier sessions here in these conditions) or
        "expected" (just after a change of kind of tyre, what the plans worked out for the new kind:
        _burn_on), "laps": the laps it rests on, "provisional"}; None with no figure, energy None on a
        car with none); "tyre_wear_per_lap" (the same, and "other_conditions": this session on the same
        tyres on the other track state; "since_hit_laps" while the rate is being measured again after a
        hit); "pit_lane_loss" ({"s", "from": "game", "measured" (two or more of the player's own stops
        here agree: LaneBook.loss_n),
        "measured_once", "book", "learnt" (results files and drive-throughs, or the stand book), "seen"
        (other cars of the class this session) or "default" (the app's own assumption), "stops": the
        stops it rests on when known}); "stand" ({"from": "game", "book" or "default"}: the refuel
        rate, the tyre change and the fixed part of a stop)."""
        p = state.get("player") or {}
        t = state.get("tyres") or {}
        pt = state.get("pit_times") or {}
        practice = state.get("practice") or {}

        def burn(kind: str) -> dict | None:
            got = (self._burn_src or {}).get(kind)
            if not got:
                return None
            out = dict(got, provisional=got["from"] != "session")
            if out["from"] == "book" and not out.get("measured_on"):
                out["measured_on"] = practice.get("at")
            return out

        wear_from = {"laps": "session", "other conditions": "other_conditions"}.get(t.get("wear_from"), t.get("wear_from"))
        wear = None
        if wear_from:
            wear = {"from": wear_from, "laps": t.get("wear_laps"),
                    "provisional": wear_from != "session" or t.get("rate_since_hit") is not None,
                    "since_hit_laps": t.get("rate_since_hit")}
            if wear_from == "book":
                wear["measured_on"] = ((self._book_fig or {}).get("wear_per_lap") or {}).get("at") or practice.get("at")
        lane_from = pt.get("pit_lane_loss_source")
        lane = None
        if pt:
            count = getattr(self.lanes, "loss_n", None)    # the player's own stops that agree (LaneBook)
            own = count(p.get("cls")) if callable(count) else None
            n = pt.get("pit_lane_loss_n") if lane_from == "learnt" else \
                len(self._seen_lanes.get(p.get("cls")) or []) if lane_from == "seen" else \
                (own or 2) if lane_from == "measured" else 1 if lane_from == "measured once" else None
            lane = {"s": _r(_num(pt.get("pit_lane_loss_s")), 1),
                    "from": {"assumed": "default", "measured once": "measured_once"}.get(lane_from, lane_from),
                    "stops": n}
        stand = None if not pt else {"from": {"assumed": "default"}.get(pt.get("source"), pt.get("source"))}
        if stand and stand["from"] == "book":
            stand["measured_on"] = practice.get("at")
        return {"fuel_per_lap": burn("fuel"), "energy_per_lap": burn("energy"), "tyre_wear_per_lap": wear,
                "pit_lane_loss": lane, "stand": stand}

    @staticmethod
    def _race_plan_guide(state: dict) -> bool:
        """The guide is the race plan's (Execute Race Plan, followed with nothing locked)."""
        return (state.get("guide") or {}).get("key") == "raceplan"

    def _race_plan_summary(self, state: dict) -> dict | None:
        """The race plan followed now, for Claude: its own name, the conditions it was made in, its stops
        still to make and their tyres, the countdown to the next, any change; None when it is not the plan
        in force (none, another kind of session, or a plan the driver locked comes first)."""
        if not self._race_plan_guide(state):
            return None
        g, b = state["guide"], state.get("baseline") or {}
        kept = self._baseline or {}
        laps = list(b.get("stop_laps") or [])
        tyres = list(kept.get("new_tyres") or [])[:len(laps)] if kept.get("key") == "raceplan" else []
        tyres += [None] * (len(laps) - len(tyres))
        out = {"name": b.get("name") or g.get("name"), "kind": b.get("kind") or "dry",
               "stop_laps": laps, "new_tyres": [True if isinstance(t, tuple) else t for t in tyres],
               "phase": g.get("phase"), "stop_lap": g.get("stop_lap"), "laps_until": g.get("laps_until"),
               "warning": g.get("warning"), "est_time_cost_s": _r(self._base_cost, 1)}
        if any(isinstance(t, tuple) for t in tyres):
            # The stops for some corners only, as the plan has them ("Front Mediums. Keep Rears."):
            # the corners changed at each stop ([] none, all four a new set).
            out["tyre_corners"] = [list(t) if isinstance(t, tuple) else list(raceplan.WHEELS) if t else []
                                   for t in tyres]
        return out

    def _pit_book(self, state: dict) -> dict | None:
        """The stand book's block for the plan picker and Ask Bernie: car numbers only, never a name."""
        p = state.get("player") or {}
        cls = p.get("cls")
        rows = sorted((r for r in state.get("cars") or [] if r.get("cls") == cls),
                      key=lambda r: r.get("class_place") or 999)
        und = state.get("undercut") or (self._last_state or {}).get("undercut") or {}
        targets = {r.get("id") for r in und.get("rivals") or []}
        try:
            return pitbook.prompt_block(
                self._view, cls, state.get("stops"),
                [{"id": r.get("id"), "number": r.get("number"), "player": r.get("id") == p.get("id")} for r in rows],
                targets=targets, race_min=self._race_s / 60.0 if self._race_s else None)
        except Exception:                         # noqa: BLE001 - extra context only: never stop a question
            return None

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



def _counts_words(snap, which: str = "last") -> set[str]:
    """What a lap's CarSnap.lap_counts / last_lap_counts False stands for in the lap log's "invalid_from":
    iRacing's reader infers it from the car leaving the track ("off_track") or a 1x on the lap
    ("incident_1x"), saying which in extra["lap_invalid_why"] (`which`: "lap", the lap in progress, or
    "last", the lap completed last; "off_track" when it does not say); elsewhere it is the game's
    count-lap flag ("count_lap_flag", Le Mans Ultimate's mCountLapFlag)."""
    extra = (snap.extra or {}) if snap is not None else {}
    if extra.get("game") != "iracing":
        return {"count_lap_flag"}
    why = extra.get("lap_invalid_why")
    got = why.get(which) if isinstance(why, dict) else None
    words = {w for w in got if w in ("off_track", "incident_1x")} if isinstance(got, list) else set()
    return words or {"off_track"}


def _r(v: float | None, nd: int) -> float | None:
    return None if v is None else round(v, nd)


def _car_model(v) -> str | None:
    """The car model a source gives (extra["car"]) as the lap log keeps it: its text, trimmed and no
    longer than a car name in the car book; None when it is not text."""
    return v.strip()[:datarun.CAR_MAX] or None if isinstance(v, str) else None


def _race_forecast(given) -> list | None:
    """extra["forecast"] (lmu_source.parse_forecast) -> the race session's points, or None."""
    got = given.get("race") if isinstance(given, dict) else None
    return got if isinstance(got, list) and got else None


def _condition(c) -> dict | None:
    """extra["condition"] (lmu_source.parse_wearables) as state["condition"]: a copy, or None."""
    if not isinstance(c, dict):
        return None
    def four(v):
        got = [_num(x) for x in v] if isinstance(v, (list, tuple)) and len(v) == 4 else None
        return None if got is None or None in got else got
    out = {"aero": _num(c.get("aero")), "suspension": four(c.get("suspension")), "brakes": four(c.get("brakes"))}
    return out if any(v is not None for v in out.values()) else None


def _num(v) -> float | None:
    """A number from a source's extra, or None (bools and text are not numbers)."""
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else None
